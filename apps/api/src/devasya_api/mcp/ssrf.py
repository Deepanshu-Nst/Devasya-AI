"""SSRF guard for the MCP client (contract section 6).

Owners supply the URL of an external MCP server and the API connects to it from inside our
network, so every connection goes through three layers:

1. ``validate_url``: syntax only (scheme, no credentials/query/fragment, sane host, blocked
   metadata names, legacy decimal/octal/hex IPv4 forms normalised).
2. ``resolve_and_check``: DNS resolution where *every* returned address must be public
   (``classify_address``), unless ``host:port`` is on the development/test allow-list.
3. ``PinnedTransport``: an httpx2 transport whose network backend connects only to the IP that
   was validated in step 2 (the hostname is still used for TLS SNI/verification and the
   ``Host`` header). There is no second DNS lookup, so DNS rebinding cannot swap the address.
   Redirects are refused and response bodies are size capped.

Error messages never include resolved addresses or the URL.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import ssl
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

import certifi
import httpcore2
import httpx2

from devasya_api.core.config import Settings

Resolver = Callable[[str, int], Awaitable[list[str]]]
"""``(host, port) -> addresses``. Replaceable in tests; the default uses ``getaddrinfo``."""

MAX_URL_LENGTH: Final = 2048

_BLOCKED_HOSTS: Final = frozenset(
    {
        "localhost",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "instance-data.ec2.internal",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)
_BLOCKED_SUFFIXES: Final = (
    ".localhost",
    ".local",
    ".internal",
    ".localdomain",
    ".home.arpa",
    ".lan",
    ".intranet",
    ".corp",
    ".svc",
    ".cluster.local",
)
_HOST_CHARS = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*")
_NUMERIC_PART = re.compile(r"0[xX][0-9a-fA-F]*|[0-9]+")

# Networks that ``ipaddress.is_global`` already excludes, listed so the intent is visible and
# so an embedded IPv4 inside a translation prefix is checked as that IPv4.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")


class UrlNotAllowedError(Exception):
    """The URL (or an address it resolves to) may not be connected to."""

    code = "url_not_allowed"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class ResponseTooLargeError(httpx2.TransportError):
    """A response body exceeded the configured cap."""


class RedirectBlockedError(httpx2.TransportError):
    """The server answered with a redirect; redirects are never followed."""


@dataclass(frozen=True, slots=True)
class ParsedUrl:
    scheme: str
    host: str  # lower-case ASCII, no trailing dot, no brackets
    port: int
    literal_ip: str | None
    path: str

    @property
    def authority(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    @property
    def url(self) -> str:
        default = 443 if self.scheme == "https" else 80
        host = f"[{self.host}]" if ":" in self.host else self.host
        netloc = host if self.port == default else f"{host}:{self.port}"
        return f"{self.scheme}://{netloc}{self.path}"


@dataclass(frozen=True, slots=True)
class ValidatedTarget:
    """A URL whose connection address has been validated and fixed."""

    parsed: ParsedUrl
    address: str  # the single IP every connection for this target uses

    @property
    def url(self) -> str:
        return self.parsed.url


# --------------------------------------------------------------------------- address policy
def parse_legacy_ipv4(host: str) -> ipaddress.IPv4Address | None:
    """Parse ``inet_aton`` style IPv4 (``2130706433``, ``0177.0.0.1``, ``0x7f.1``, ``127.1``).

    Returns ``None`` when ``host`` is not a numeric literal at all (a normal hostname) and
    raises ``ValueError`` when it looks numeric but is malformed or out of range. Browsers and
    libc resolvers accept these forms, so they must not slip past a string comparison.
    """
    parts = host.split(".")
    if not 1 <= len(parts) <= 4 or not all(_NUMERIC_PART.fullmatch(p) for p in parts):
        return None
    values: list[int] = []
    for part in parts:
        if part[:2] in ("0x", "0X"):
            values.append(int(part[2:] or "0", 16))
        elif len(part) > 1 and part.startswith("0"):
            if any(c in "89" for c in part):
                raise ValueError("bad octal")
            values.append(int(part, 8))
        else:
            values.append(int(part, 10))
    *head, tail = values
    if any(v > 255 for v in head) or tail >= 256 ** (5 - len(values)):
        raise ValueError("out of range")
    number = tail
    for index, value in enumerate(head):
        number += value << (8 * (3 - index))
    return ipaddress.IPv4Address(number)


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    packed = ip.packed
    if ip in _NAT64:
        return ipaddress.IPv4Address(packed[12:])
    if ip in _SIX_TO_FOUR:
        return ipaddress.IPv4Address(packed[2:6])
    if packed[:12] == b"\x00" * 12:  # IPv4-compatible ::a.b.c.d (deprecated)
        return ipaddress.IPv4Address(packed[12:])
    return None


def classify_address(raw: str) -> str | None:
    """Return why ``raw`` is not a public address, or ``None`` when it is public."""
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(raw)
    except ValueError:
        return "not_an_ip"
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _NAT64_LOCAL:
            return "translation_prefix"
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return classify_address(str(embedded))
        if ip.scope_id is not None:
            return "scoped"
    if ip.is_loopback:
        return "loopback"
    if ip.is_unspecified:
        return "unspecified"
    if ip.is_link_local:
        return "link_local"
    if ip.is_multicast:
        return "multicast"
    if ip.is_private:
        return "private"
    if not ip.is_global:  # CGNAT 100.64/10, 192.0.0.0/24, reserved, documentation, ...
        return "not_global"
    return None


# --------------------------------------------------------------------------- URL validation
def validate_url(url: str, settings: Settings) -> ParsedUrl:
    """Syntax checks only: no network access."""
    if not url or len(url) > MAX_URL_LENGTH or any(ord(c) < 33 or ord(c) > 126 for c in url):
        raise UrlNotAllowedError("invalid_url")
    try:
        parts = urlsplit(url)
        port = parts.port
        hostname = parts.hostname
    except ValueError:
        raise UrlNotAllowedError("invalid_url") from None
    scheme = parts.scheme.lower()
    if scheme == "http" and settings.mcp_client_allow_http:
        pass
    elif scheme != "https":
        raise UrlNotAllowedError("scheme_not_allowed")
    if "@" in parts.netloc or parts.username or parts.password:
        raise UrlNotAllowedError("userinfo_not_allowed")
    if parts.query or parts.fragment or "\\" in url or "%" in (hostname or ""):
        raise UrlNotAllowedError("query_not_allowed")
    if not hostname:
        raise UrlNotAllowedError("invalid_url")
    host = hostname.lower().rstrip(".")
    resolved_port = port if port is not None else (443 if scheme == "https" else 80)
    if not 1 <= resolved_port <= 65535:
        raise UrlNotAllowedError("invalid_url")
    path = parts.path or "/"

    literal: str | None = None
    if ":" in host:
        try:
            literal = str(ipaddress.IPv6Address(host))
        except ValueError:
            raise UrlNotAllowedError("invalid_url") from None
        host = literal
    else:
        try:
            legacy = parse_legacy_ipv4(host)
        except ValueError:
            raise UrlNotAllowedError("invalid_ip_literal") from None
        if legacy is not None:
            literal = str(legacy)
            host = literal
        elif _NUMERIC_PART.fullmatch(host.rsplit(".", 1)[-1]):
            # A numeric last label can never be a real TLD: it is a malformed IP literal.
            raise UrlNotAllowedError("invalid_ip_literal")
        else:
            try:
                host = host.encode("idna").decode("ascii")
            except UnicodeError:
                raise UrlNotAllowedError("invalid_host") from None
            if not _HOST_CHARS.fullmatch(host) or len(host) > 253:
                raise UrlNotAllowedError("invalid_host")
    return ParsedUrl(scheme, host, resolved_port, literal, path)


def _allowed_private(parsed: ParsedUrl, settings: Settings) -> bool:
    """Operator allow-list for local integrations: development/test only."""
    if settings.app_env not in ("development", "test"):
        return False
    allowed = {entry.strip().lower() for entry in settings.mcp_client_allowed_private_hosts}
    return parsed.authority in allowed


def _hostname_blocked(host: str) -> bool:
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_SUFFIXES):
        return True
    return "." not in host  # single-label names are intranet names


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    seen: dict[str, None] = {}
    for info in infos:
        seen.setdefault(str(info[4][0]).split("%", 1)[0], None)
    return list(seen)


async def resolve_and_check(
    url: str,
    settings: Settings,
    resolver: Resolver | None = None,
    *,
    timeout: float = 5.0,  # noqa: ASYNC109 - applied with asyncio.timeout below
) -> ValidatedTarget:
    """Validate ``url`` and fix the single address connections will use."""
    parsed = validate_url(url, settings)
    allowed = _allowed_private(parsed, settings)
    if parsed.literal_ip is None and not allowed and _hostname_blocked(parsed.host):
        raise UrlNotAllowedError("host_blocked")
    if parsed.literal_ip is not None:
        addresses = [parsed.literal_ip]
    else:
        try:
            async with asyncio.timeout(timeout):
                addresses = await (resolver or system_resolver)(parsed.host, parsed.port)
        except (OSError, TimeoutError):
            raise UrlNotAllowedError("dns_failed") from None
    if not addresses:
        raise UrlNotAllowedError("dns_failed")
    # Every address must pass, not just the one that will be used: a name that also resolves
    # to an internal address is rejected outright.
    normalised: list[str] = []
    for raw in addresses:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            raise UrlNotAllowedError("dns_failed") from None
        normalised.append(str(ip))
        if not allowed and classify_address(str(ip)) is not None:
            raise UrlNotAllowedError("address_not_allowed")
    return ValidatedTarget(parsed, normalised[0])


# --------------------------------------------------------------------------- pinned transport
class _PinnedBackend(httpcore2.AsyncNetworkBackend):
    """Network backend that ignores DNS and connects to one validated address."""

    def __init__(self, target: ValidatedTarget) -> None:
        self._target = target
        self._inner = httpcore2.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore backend interface
        local_address: str | None = None,
        socket_options: Iterable[httpcore2.SOCKET_OPTION] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        if host.lower().rstrip(".") != self._target.parsed.host or port != self._target.parsed.port:
            # Defence in depth: nothing but the validated origin may be dialled.
            raise httpcore2.ConnectError("origin does not match the validated target")
        return await self._inner.connect_tcp(
            self._target.address,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - httpcore backend interface
        socket_options: Iterable[httpcore2.SOCKET_OPTION] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        raise httpcore2.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _CappedStream(httpx2.AsyncByteStream):
    def __init__(self, inner: httpx2.AsyncByteStream, cap: int) -> None:
        self._inner = inner
        self._cap = cap

    async def __aiter__(self) -> AsyncIterator[bytes]:
        total = 0
        async for chunk in self._inner:
            total += len(chunk)
            if total > self._cap:
                raise ResponseTooLargeError("response exceeded the size limit")
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class PinnedTransport(httpx2.AsyncHTTPTransport):
    """httpx2 transport pinned to one validated address.

    * connections go to ``target.address`` only (see ``_PinnedBackend``); TLS still verifies the
      certificate against the hostname from the URL;
    * proxies and environment settings are ignored (a proxy would resolve names itself);
    * any 3xx response is an error, unless ``pass_redirects`` is set: then the 3xx response is
      returned (never followed) so a caller can validate the next hop itself with
      ``resolve_and_check`` (web search page fetches do this);
    * response bodies above ``max_response_bytes`` abort the read.
    """

    def __init__(
        self, target: ValidatedTarget, *, max_response_bytes: int, pass_redirects: bool = False
    ) -> None:
        super().__init__(trust_env=False, http2=False, retries=0)
        self._target = target
        self._max_response_bytes = max_response_bytes
        self._pass_redirects = pass_redirects
        # httpx2 does not expose a network backend hook: replace the pool it created with an
        # equivalent httpcore2 pool that uses the pinned backend. The attribute is exercised
        # by the SSRF tests, which fail if it ever stops being honoured.
        self._pool = httpcore2.AsyncConnectionPool(
            # certifi's CA bundle, not the OS store: identical verification everywhere, and it
            # works where the macOS keychain is not readable (sandboxes, minimal containers).
            ssl_context=ssl.create_default_context(cafile=certifi.where()),
            max_connections=10,
            max_keepalive_connections=5,
            keepalive_expiry=30.0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=_PinnedBackend(target),
        )

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        url = request.url
        if (
            url.scheme != self._target.parsed.scheme
            or url.host.lower().strip("[]") != self._target.parsed.host
            or (url.port or (443 if url.scheme == "https" else 80)) != self._target.parsed.port
        ):
            raise httpx2.ConnectError("request does not match the validated target")
        response = await super().handle_async_request(request)
        if 300 <= response.status_code < 400 and not self._pass_redirects:
            await response.aclose()
            raise RedirectBlockedError("redirects are not followed")
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise httpx2.ReadError("unexpected response stream")
        return httpx2.Response(
            status_code=response.status_code,
            headers=response.headers,
            stream=_CappedStream(response.stream, self._max_response_bytes),
            extensions=response.extensions,
        )
