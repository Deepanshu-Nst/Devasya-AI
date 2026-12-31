"""HTTP client for the collab document mutation service (contract section 3).

Every call carries ``Authorization: Bearer <HS256 JWT>`` with claims ``iss``, ``aud``,
``sub`` (user), ``ws``, ``page``, ``op``, ``body`` (sha256 of the exact request bytes),
``iat``, ``exp`` (<= iat + 60) and ``jti``. Collab verifies the token and then authorizes the
user against the database itself, so this client never decides who may edit.

Request and response bodies (document text, operations) are never logged: only ids, status
codes, durations and error classes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

import httpx
import jwt
from pydantic import ValidationError

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, ForbiddenError, NotFoundError
from devasya_api.documents.models import ApplyResult, Snapshot

logger = logging.getLogger("devasya_api.documents")

ISSUER = "devasya-api"
AUDIENCE = "devasya-collab-internal"
TOKEN_TTL_SECONDS = 60
_SNAPSHOT_PATH = "/internal/v1/documents/snapshot"
_APPLY_PATH = "/internal/v1/documents/apply"


class DocumentServiceUnavailableError(AppError):
    """503: the collab document service is not configured or not reachable."""

    code = "document_service_unavailable"
    status_code = 503

    def __init__(self, message: str = "The document service is not available.") -> None:
        super().__init__(message)


class DocumentService(Protocol):
    """What the changeset service and tools need from the document service."""

    async def snapshot(self, *, user_id: UUID, workspace_id: UUID, page_id: UUID) -> Snapshot: ...

    async def apply(
        self,
        *,
        user_id: UUID,
        workspace_id: UUID,
        page_id: UUID,
        changeset_id: UUID,
        source_revision: int,
        operations: list[dict[str, Any]],
    ) -> ApplyResult: ...


def encode_body(body: dict[str, Any]) -> bytes:
    """The exact bytes that are hashed, signed and sent."""
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()


def sign_request(
    secret: str,
    *,
    user_id: UUID,
    workspace_id: UUID,
    page_id: UUID,
    op: Literal["snapshot", "apply"],
    body: bytes,
    now: float | None = None,
) -> str:
    issued = int(now if now is not None else time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(user_id),
        "ws": str(workspace_id),
        "page": str(page_id),
        "op": op,
        "body": hashlib.sha256(body).hexdigest(),
        "iat": issued,
        "exp": issued + TOKEN_TTL_SECONDS,
        "jti": uuid4().hex,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


class HttpDocumentClient:
    """``DocumentService`` over HTTP. ``transport`` is for tests (``httpx.MockTransport``)."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None):
        self._url = (settings.collab_internal_url or "").rstrip("/")
        secret = settings.collab_internal_secret
        self._secret = secret.get_secret_value() if secret is not None else ""
        self._timeout = settings.collab_internal_timeout_seconds
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self._url and len(self._secret) >= 32)

    async def snapshot(self, *, user_id: UUID, workspace_id: UUID, page_id: UUID) -> Snapshot:
        body = {
            "workspace_id": str(workspace_id),
            "page_id": str(page_id),
            "user_id": str(user_id),
        }
        data = await self._post(_SNAPSHOT_PATH, "snapshot", user_id, workspace_id, page_id, body)
        try:
            return Snapshot.model_validate(data)
        except ValidationError:
            logger.warning("document snapshot response invalid")
            raise DocumentServiceUnavailableError from None

    async def apply(
        self,
        *,
        user_id: UUID,
        workspace_id: UUID,
        page_id: UUID,
        changeset_id: UUID,
        source_revision: int,
        operations: list[dict[str, Any]],
    ) -> ApplyResult:
        body = {
            "workspace_id": str(workspace_id),
            "page_id": str(page_id),
            "user_id": str(user_id),
            "changeset_id": str(changeset_id),
            "source_revision": source_revision,
            "operations": operations,
        }
        data = await self._post(_APPLY_PATH, "apply", user_id, workspace_id, page_id, body)
        try:
            return ApplyResult.model_validate(data)
        except ValidationError:
            logger.warning("document apply response invalid")
            raise DocumentServiceUnavailableError from None

    async def _post(
        self,
        path: str,
        op: Literal["snapshot", "apply"],
        user_id: UUID,
        workspace_id: UUID,
        page_id: UUID,
        body: dict[str, Any],
    ) -> Any:
        if not self.configured:
            raise DocumentServiceUnavailableError
        raw = encode_body(body)
        token = sign_request(
            self._secret,
            user_id=user_id,
            workspace_id=workspace_id,
            page_id=page_id,
            op=op,
            body=raw,
        )
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport, follow_redirects=False
            ) as client:
                response = await client.post(
                    self._url + path,
                    content=raw,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json",
                    },
                )
        except httpx.HTTPError as exc:
            logger.warning(
                "document service unreachable", extra={"op": op, "error_class": type(exc).__name__}
            )
            raise DocumentServiceUnavailableError from None
        logger.info(
            "document service call",
            extra={
                "op": op,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return _handle(response)


def _error_code(response: httpx.Response) -> str | None:
    try:
        data = response.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    error = data.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return str(error["code"])
    if isinstance(error, str):
        return error
    code = data.get("code")
    return code if isinstance(code, str) else None


def _handle(response: httpx.Response) -> Any:
    status = response.status_code
    if status == 200:
        try:
            return response.json()
        except ValueError:
            raise DocumentServiceUnavailableError from None
    code = _error_code(response)
    if status == 403:
        raise ForbiddenError
    if status == 409 and code == "page_archived":
        raise AppError("The page is archived.", code="page_archived", status_code=409)
    if status == 404 and code == "not_found":
        raise NotFoundError("Page not found.")
    # 401 (secret mismatch), 404 without a page error (internal API disabled), 5xx, anything
    # else: the service cannot be used right now.
    logger.warning("document service rejected request", extra={"status": status, "code": code})
    raise DocumentServiceUnavailableError
