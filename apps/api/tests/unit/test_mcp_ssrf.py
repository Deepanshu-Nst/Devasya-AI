"""SSRF guard for the MCP client: URL policy, DNS checks, address pinning, redirects, caps."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import httpx2
import pytest

from devasya_api.core.config import Settings
from devasya_api.mcp.ssrf import (
    ParsedUrl,
    PinnedTransport,
    RedirectBlockedError,
    ResponseTooLargeError,
    UrlNotAllowedError,
    ValidatedTarget,
    classify_address,
    parse_legacy_ipv4,
    resolve_and_check,
    validate_url,
)


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, app_env="test")


def resolver_for(*addresses: str):  # type: ignore[no-untyped-def]
    async def resolve(host: str, port: int) -> list[str]:
        return list(addresses)

    return resolve


async def rejected(url: str, settings: Settings, *addresses: str) -> str:
    with pytest.raises(UrlNotAllowedError) as caught:
        await resolve_and_check(url, settings, resolver_for(*(addresses or ("93.184.216.34",))))
    return caught.value.reason


# ------------------------------------------------------------------ literal addresses
@pytest.mark.parametrize(
    "url",
    [
        "https://localhost/mcp",
        "https://LOCALHOST./mcp",
        "https://foo.localhost/mcp",
        "https://127.0.0.1/mcp",
        "https://127.8.9.10/mcp",
        "https://127.255.255.254/mcp",
        "https://[::1]/mcp",
        "https://10.0.0.1/mcp",
        "https://10.255.255.255/mcp",
        "https://172.16.0.1/mcp",
        "https://172.31.255.255/mcp",
        "https://192.168.0.1/mcp",
        "https://192.168.255.254/mcp",
        "https://169.254.169.254/latest/meta-data/",
        "https://169.254.0.1/mcp",
        "https://100.64.0.1/mcp",
        "https://100.127.255.254/mcp",
        "https://0.0.0.0/mcp",
        "https://[::]/mcp",
        "https://224.0.0.1/mcp",
        "https://240.0.0.1/mcp",
        "https://192.0.2.10/mcp",
        "https://198.18.0.1/mcp",
        "https://[fd00::1]/mcp",
        "https://[fe80::1]/mcp",
        "https://[ff02::1]/mcp",
        "https://[::ffff:127.0.0.1]/mcp",
        "https://[::ffff:7f00:1]/mcp",
        "https://[::ffff:10.0.0.1]/mcp",
        "https://[::ffff:169.254.169.254]/mcp",
        "https://[64:ff9b::7f00:1]/mcp",
        "https://[2002:7f00:1::]/mcp",
        "https://[2002:a9fe:a9fe::1]/mcp",
        "https://[::127.0.0.1]/mcp",
    ],
)
async def test_private_and_special_literals_are_rejected(url: str, settings: Settings) -> None:
    await rejected(url, settings)


@pytest.mark.parametrize(
    ("url", "decoded"),
    [
        ("https://2130706433/mcp", "127.0.0.1"),  # decimal
        ("https://0177.0.0.1/mcp", "127.0.0.1"),  # octal
        ("https://0x7f.0.0.1/mcp", "127.0.0.1"),  # hex
        ("https://0x7f000001/mcp", "127.0.0.1"),
        ("https://127.1/mcp", "127.0.0.1"),  # short form
        ("https://017700000001/mcp", "127.0.0.1"),
        ("https://0xa9fea9fe/mcp", "169.254.169.254"),
        ("https://2852039166/mcp", "169.254.169.254"),
        ("https://167772161/mcp", "10.0.0.1"),
        ("https://0300.0250.0.1/mcp", "192.168.0.1"),
    ],
)
async def test_decimal_octal_and_hex_ipv4_forms_are_decoded_and_rejected(
    url: str, decoded: str, settings: Settings
) -> None:
    assert str(parse_legacy_ipv4(validate_url(url, settings).host)) == decoded
    await rejected(url, settings)


@pytest.mark.parametrize("host", ["999.1.1.1", "0x1ffffffff", "08.1.1.1", "1.2.3.4.5"])
async def test_malformed_numeric_hosts_never_pass(host: str, settings: Settings) -> None:
    with pytest.raises(UrlNotAllowedError):
        await resolve_and_check(f"https://{host}/mcp", settings, resolver_for("93.184.216.34"))


@pytest.mark.parametrize(
    "url",
    [
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://METADATA.GOOGLE.INTERNAL/",
        "https://metadata/",
        "https://instance-data/latest/",
        "https://metadata.goog/",
        "https://service.internal/mcp",
        "https://printer.local/mcp",
        "https://intranet/mcp",  # single-label name
        "https://kubernetes.default.svc/mcp",
    ],
)
async def test_internal_hostnames_are_rejected_before_dns(url: str, settings: Settings) -> None:
    assert await rejected(url, settings) in {"host_blocked"}


# ------------------------------------------------------------------ DNS
async def test_name_resolving_to_a_private_address_is_rejected(settings: Settings) -> None:
    for address in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "::ffff:10.0.0.5"):
        assert await rejected("https://mcp.example.com/mcp", settings, address) == (
            "address_not_allowed"
        )


async def test_every_resolved_address_must_be_public(settings: Settings) -> None:
    reason = await rejected("https://mcp.example.com/mcp", settings, "93.184.216.34", "10.0.0.5")
    assert reason == "address_not_allowed"


async def test_public_names_resolve_and_pin_the_first_address(settings: Settings) -> None:
    target = await resolve_and_check(
        "https://MCP.Example.com./mcp", settings, resolver_for("93.184.216.34", "2606:2800::1")
    )
    assert target.address == "93.184.216.34"
    assert target.parsed.host == "mcp.example.com"
    assert target.url == "https://mcp.example.com/mcp"


async def test_public_ipv6_literal_is_allowed(settings: Settings) -> None:
    target = await resolve_and_check("https://[2606:4700:4700::1111]/mcp", settings)
    assert target.address == "2606:4700:4700::1111"


async def test_dns_failure_and_empty_answers_are_rejected(settings: Settings) -> None:
    async def failing(host: str, port: int) -> list[str]:
        raise OSError("nxdomain")

    with pytest.raises(UrlNotAllowedError) as caught:
        await resolve_and_check("https://nope.example.com/mcp", settings, failing)
    assert caught.value.reason == "dns_failed"
    with pytest.raises(UrlNotAllowedError) as empty:
        await resolve_and_check("https://nope.example.com/mcp", settings, resolver_for())
    assert empty.value.reason == "dns_failed"


async def test_resolution_happens_once_so_rebinding_cannot_change_the_address(
    settings: Settings,
) -> None:
    answers = [["93.184.216.34"], ["127.0.0.1"]]
    calls = 0

    async def rebinding(host: str, port: int) -> list[str]:
        nonlocal calls
        calls += 1
        return answers.pop(0)

    target = await resolve_and_check("https://rebind.example.com/mcp", settings, rebinding)
    assert target.address == "93.184.216.34"
    assert calls == 1  # PinnedTransport never resolves again (see the pinning tests below)


# ------------------------------------------------------------------ URL shape
@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/mcp",  # plain http without MCP_CLIENT_ALLOW_HTTP
        "ftp://example.com/mcp",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "gopher://example.com/",
        "https://user:pw@example.com/mcp",
        "https://example.com@127.0.0.1/mcp",
        "https://example.com/mcp?token=abc",
        "https://example.com/mcp#frag",
        "https://example.com\\@127.0.0.1/",
        "https:///mcp",
        "https://exa mple.com/",
        "https://example.com:99999/mcp",
        "https://example.com:0/mcp",
        "",
        "https://" + "a" * 300 + ".example.com/",
        "https://example.com/" + "a" * 2100,
        "https://exämple.com/mcp",  # non-ASCII must be sent as punycode
    ],
)
async def test_malformed_or_forbidden_urls_are_rejected(url: str, settings: Settings) -> None:
    with pytest.raises(UrlNotAllowedError):
        await resolve_and_check(url, settings, resolver_for("93.184.216.34"))


async def test_http_requires_the_dev_flag() -> None:
    allowed = Settings(_env_file=None, app_env="test", mcp_client_allow_http=True)
    target = await resolve_and_check(
        "http://example.com/mcp", allowed, resolver_for("93.184.216.34")
    )
    assert target.parsed.scheme == "http"
    assert target.parsed.port == 80


# ------------------------------------------------------------------ allow-list
async def test_private_allow_list_needs_exact_host_and_port_in_dev_or_test() -> None:
    allow = Settings(
        _env_file=None,
        app_env="test",
        mcp_client_allow_http=True,
        mcp_client_allowed_private_hosts=["127.0.0.1:9000", "localhost:9001"],
    )
    ok = await resolve_and_check("http://127.0.0.1:9000/mcp", allow)
    assert ok.address == "127.0.0.1"
    ok = await resolve_and_check("http://localhost:9001/mcp", allow, resolver_for("127.0.0.1"))
    assert ok.address == "127.0.0.1"
    for url in ("http://127.0.0.1:9002/mcp", "http://127.0.0.1/mcp", "http://10.0.0.1:9000/mcp"):
        with pytest.raises(UrlNotAllowedError):
            await resolve_and_check(url, allow, resolver_for("127.0.0.1"))


async def test_private_allow_list_is_ignored_outside_dev_and_test() -> None:
    base = Settings(
        _env_file=None,
        app_env="test",
        mcp_client_allow_http=True,
        mcp_client_allowed_private_hosts=["127.0.0.1:9000"],
    )
    for env in ("staging", "production"):
        deployed = base.model_copy(update={"app_env": env})
        with pytest.raises(UrlNotAllowedError):
            await resolve_and_check("http://127.0.0.1:9000/mcp", deployed)


def test_classify_address_accepts_only_public_space() -> None:
    assert classify_address("93.184.216.34") is None
    assert classify_address("2606:4700:4700::1111") is None
    assert classify_address("::ffff:93.184.216.34") is None
    assert classify_address("100.63.255.255") is None
    assert classify_address("100.64.0.0") is not None
    assert classify_address("not an ip") == "not_an_ip"


# ------------------------------------------------------------------ pinned transport (real sockets)
async def _serve(handler_bytes: bytes) -> tuple[asyncio.Server, int, list[bytes]]:
    seen: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seen.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(handler_bytes)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = int(server.sockets[0].getsockname()[1])
    return server, port, seen


def pinned(port: int, host: str = "pinned.example.test", cap: int = 10_000) -> PinnedTransport:
    target = ValidatedTarget(ParsedUrl("http", host, port, None, "/"), "127.0.0.1")
    return PinnedTransport(target, max_response_bytes=cap)


@pytest.fixture
async def ok_server() -> AsyncIterator[tuple[int, list[bytes]]]:
    body = b"hello"
    server, port, seen = await _serve(
        b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\n" + body
    )
    try:
        yield port, seen
    finally:
        server.close()
        await server.wait_closed()


async def test_connection_goes_to_the_pinned_ip_not_to_dns(
    ok_server: tuple[int, list[bytes]],
) -> None:
    port, seen = ok_server
    # "pinned.example.test" does not resolve anywhere: the request can only succeed if the
    # transport dials the pinned address instead of resolving the name.
    async with httpx2.AsyncClient(transport=pinned(port)) as client:
        response = await client.get(f"http://pinned.example.test:{port}/")
    assert response.text == "hello"
    assert b"Host: pinned.example.test" in seen[0]  # Host header keeps the original name


async def test_requests_for_any_other_origin_are_refused(
    ok_server: tuple[int, list[bytes]],
) -> None:
    port, seen = ok_server
    async with httpx2.AsyncClient(transport=pinned(port)) as client:
        for url in (
            f"http://other.example.test:{port}/",
            f"http://127.0.0.1:{port}/",
            f"http://pinned.example.test:{port + 1}/",
            f"https://pinned.example.test:{port}/",
        ):
            with pytest.raises(httpx2.ConnectError):
                await client.get(url)
    assert seen == []


async def test_redirects_to_private_addresses_are_never_followed() -> None:
    for location in ("http://169.254.169.254/latest/meta-data/", "http://10.0.0.1/", "/local"):
        server, port, seen = await _serve(
            f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\n"
            "Connection: close\r\n\r\n".encode()
        )
        try:
            async with httpx2.AsyncClient(transport=pinned(port), follow_redirects=True) as client:
                with pytest.raises(RedirectBlockedError):
                    await client.get(f"http://pinned.example.test:{port}/")
            assert len(seen) == 1  # exactly one request: the redirect target was never contacted
        finally:
            server.close()
            await server.wait_closed()


async def test_response_bodies_above_the_cap_abort_the_read() -> None:
    body = b"x" * 5000
    server, port, _ = await _serve(
        b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\nConnection: close\r\n\r\n" + body
    )
    try:
        async with httpx2.AsyncClient(transport=pinned(port, cap=1000)) as client:
            with pytest.raises(ResponseTooLargeError):
                await client.get(f"http://pinned.example.test:{port}/")
    finally:
        server.close()
        await server.wait_closed()
