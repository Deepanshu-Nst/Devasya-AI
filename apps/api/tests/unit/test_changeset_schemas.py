"""Operation schemas, diff preview, restore sanitising and the collab client (unit)."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any
from uuid import uuid4

import httpx
import jwt
import pytest
from pydantic import TypeAdapter, ValidationError

from devasya_api.core.config import Settings
from devasya_api.core.errors import ForbiddenError, NotFoundError
from devasya_api.documents.client import (
    AUDIENCE,
    ISSUER,
    DocumentServiceUnavailableError,
    HttpDocumentClient,
)
from devasya_api.documents.diff import check_operations, preview_diff
from devasya_api.documents.models import SnapshotBlock
from devasya_api.domain.changesets import (
    BlockSpec,
    ChangesetPreview,
    DocOp,
    TitleChange,
    ToolDocOp,
    public_operations,
)

SECRET = "s" * 40
TOOL_OP = TypeAdapter(ToolDocOp)
ANY_OP = TypeAdapter(DocOp)


def block(block_id: str, text: str, depth: int = 0, fp: str | None = None) -> SnapshotBlock:
    return SnapshotBlock(
        block_id=block_id,
        type="paragraph",
        text=text,
        depth=depth,
        fingerprint=fp or f"fp-{block_id}-{text}",
    )


# --------------------------------------------------------------------------- schemas
def test_tool_ops_reject_restore_and_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python({"op": "restore", "block_id": "b1", "state": "AAAA"})
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python(
            {"op": "delete_block", "block_id": "b1", "expected_fingerprint": "fp-12345", "x": 1}
        )
    # The collab-generated form is accepted only by the full DocOp union.
    assert ANY_OP.validate_python({"op": "restore", "block_id": "b1", "state": "AAAA"})


def test_insert_op_limits_and_block_depth() -> None:
    ok = {
        "op": "insert_blocks",
        "position": {"at": "end"},
        "blocks": [{"id": "n1", "type": "paragraph", "text": "x"}],
    }
    assert TOOL_OP.validate_python(ok)
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python({**ok, "blocks": []})
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python(
            {**ok, "blocks": [{"id": f"n{i}", "type": "paragraph"} for i in range(201)]}
        )
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python({**ok, "position": {"at": "middle"}})
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python({**ok, "blocks": [{"id": "n1", "type": "table", "text": "x"}]})
    deep: dict[str, Any] = {"id": "d4", "type": "paragraph", "text": "x"}
    for level in (3, 2, 1, 0):
        deep = {"id": f"d{level}", "type": "bulletListItem", "text": "x", "children": [deep]}
    with pytest.raises(ValidationError):
        BlockSpec.model_validate(deep)  # 4 levels of children


def test_update_requires_fingerprint_and_bounded_text() -> None:
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python({"op": "update_block", "block_id": "b", "block": {"text": "x"}})
    with pytest.raises(ValidationError):
        TOOL_OP.validate_python(
            {
                "op": "update_block",
                "block_id": "b",
                "expected_fingerprint": "fp-12345",
                "block": {"text": "x" * 20001},
            }
        )


def test_public_operations_never_expose_restore_payloads() -> None:
    shown = public_operations(
        [{"op": "restore", "block_id": "b1", "state": "AAAA", "expected_fingerprint": "f"}]
    )
    assert shown == [{"op": "restore", "block_id": "b1"}]


def test_title_change_keeps_the_contract_field_name() -> None:
    preview = ChangesetPreview(page_title="P", title_change=TitleChange(**{"from": "A", "to": "B"}))
    dumped = preview.model_dump(mode="json", by_alias=True)
    assert dumped["title_change"] == {"from": "A", "to": "B"}
    assert ChangesetPreview.model_validate(dumped).title_change == preview.title_change


# --------------------------------------------------------------------------- diff
def test_diff_insert_update_delete_with_context() -> None:
    blocks = [block(f"b{i}", f"text {i}") for i in range(6)]
    ops: list[dict[str, Any]] = [
        {
            "op": "update_block",
            "block_id": "b1",
            "expected_fingerprint": blocks[1].fingerprint,
            "block": {"text": "new"},
        },
        {"op": "delete_block", "block_id": "b4", "expected_fingerprint": blocks[4].fingerprint},
        {
            "op": "insert_blocks",
            "position": {"after_block_id": "b2"},
            "blocks": [{"id": "n1", "type": "paragraph", "text": "inserted"}],
        },
    ]
    entries, truncated = preview_diff(blocks, ops)
    assert not truncated
    kinds = [(e.kind, v.text) for e in entries if (v := e.after or e.before) is not None]
    assert ("changed", "new") in kinds
    assert ("removed", "text 4") in kinds
    assert ("added", "inserted") in kinds
    changed = next(e for e in entries if e.kind == "changed")
    assert changed.before is not None
    assert changed.before.text == "text 1"
    # Context only: b0..b5 minus blocks far from a change would be dropped; here all 6 are near.
    assert [e.kind for e in entries].count("unchanged") >= 1


def test_diff_drops_far_unchanged_blocks() -> None:
    blocks = [block(f"b{i}", f"t{i}") for i in range(10)]
    ops = [{"op": "delete_block", "block_id": "b9", "expected_fingerprint": blocks[9].fingerprint}]
    entries, _ = preview_diff(blocks, ops)
    assert [e.kind for e in entries] == ["unchanged", "removed"]


def test_diff_insert_after_parent_goes_after_its_children() -> None:
    blocks = [block("p", "parent"), block("c", "child", depth=1), block("q", "next")]
    ops: list[dict[str, Any]] = [
        {
            "op": "insert_blocks",
            "position": {"after_block_id": "p"},
            "blocks": [{"id": "n", "type": "paragraph", "text": "new"}],
        }
    ]
    entries, _ = preview_diff(blocks, ops)
    assert [v.text for e in entries if (v := e.after or e.before) is not None] == [
        "child",
        "new",
        "next",
    ]


def test_check_operations_reports_collab_style_conflicts() -> None:
    blocks = [block("b1", "one"), block("b2", "two")]
    ops: list[dict[str, Any]] = [
        {
            "op": "update_block",
            "block_id": "b1",
            "expected_fingerprint": "stale",
            "block": {"text": "x"},
        },
        {"op": "delete_block", "block_id": "ghost", "expected_fingerprint": "fp-12345"},
        {
            "op": "insert_blocks",
            "position": {"after_block_id": "nope"},
            "blocks": [{"id": "n1", "type": "paragraph", "text": "x"}],
        },
        {
            "op": "insert_blocks",
            "position": {"at": "end"},
            "blocks": [{"id": "b2", "type": "paragraph", "text": "x"}],
        },
    ]
    reasons = [(c.index, c.reason) for c in check_operations(blocks, ops)]
    assert reasons == [(0, "changed"), (1, "missing"), (2, "anchor_missing"), (3, "duplicate_id")]
    clean = [
        {"op": "delete_block", "block_id": "b1", "expected_fingerprint": blocks[0].fingerprint}
    ]
    assert check_operations(blocks, clean) == []


# --------------------------------------------------------------------------- collab client
def settings(**extra: Any) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        collab_internal_url="http://collab.test",
        collab_internal_secret=SECRET,
        **extra,
    )


async def test_requests_are_signed_per_contract() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = request.content
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={"revision": 3, "blocks": []})

    client = HttpDocumentClient(settings(), transport=httpx.MockTransport(handler))
    user, ws, page = uuid4(), uuid4(), uuid4()
    snap = await client.snapshot(user_id=user, workspace_id=ws, page_id=page)
    assert snap.revision == 3
    assert seen["path"] == "/internal/v1/documents/snapshot"
    claims = jwt.decode(
        seen["auth"].removeprefix("Bearer "),
        SECRET,
        algorithms=["HS256"],
        audience=AUDIENCE,
        issuer=ISSUER,
    )
    assert claims["sub"] == str(user)
    assert claims["ws"] == str(ws)
    assert claims["page"] == str(page)
    assert claims["op"] == "snapshot"
    assert claims["body"] == hashlib.sha256(seen["body"]).hexdigest()
    assert 0 < claims["exp"] - claims["iat"] <= 60
    assert claims["jti"]
    assert json.loads(seen["body"]) == {
        "workspace_id": str(ws),
        "page_id": str(page),
        "user_id": str(user),
    }


async def test_apply_body_matches_claims_and_each_token_has_a_new_jti() -> None:
    jtis: list[str] = []
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        claims = jwt.decode(
            request.headers["authorization"].removeprefix("Bearer "),
            SECRET,
            algorithms=["HS256"],
            audience=AUDIENCE,
        )
        jtis.append(claims["jti"])
        assert claims["op"] == "apply"
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "status": "applied",
                "revision": 7,
                "inverse_operations": [{"op": "restore", "block_id": "b"}],
            },
        )

    client = HttpDocumentClient(settings(), transport=httpx.MockTransport(handler))
    args: dict[str, Any] = {
        "user_id": uuid4(),
        "workspace_id": uuid4(),
        "page_id": uuid4(),
        "changeset_id": uuid4(),
        "source_revision": 2,
        "operations": [{"op": "delete_block", "block_id": "b", "expected_fingerprint": "fp-12345"}],
    }
    first = await client.apply(**args)
    await client.apply(**args)
    assert first.status == "applied"
    assert first.revision == 7
    assert len(set(jtis)) == 2
    assert bodies[0]["changeset_id"] == str(args["changeset_id"])
    assert bodies[0]["source_revision"] == 2


async def test_unconfigured_or_unreachable_is_503_document_service_unavailable() -> None:
    args = {"user_id": uuid4(), "workspace_id": uuid4(), "page_id": uuid4()}
    unset = HttpDocumentClient(
        Settings(_env_file=None, app_env="test", collab_internal_secret=None)
    )
    with pytest.raises(DocumentServiceUnavailableError) as info:
        await unset.snapshot(**args)
    assert info.value.status_code == 503
    assert info.value.code == "document_service_unavailable"

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    down = HttpDocumentClient(settings(), transport=httpx.MockTransport(boom))
    with pytest.raises(DocumentServiceUnavailableError):
        await down.snapshot(**args)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (403, {"error": {"code": "forbidden"}}, ForbiddenError),
        (404, {"error": {"code": "not_found"}}, NotFoundError),
        (404, {}, DocumentServiceUnavailableError),  # internal API disabled on the collab side
        (401, {"error": {"code": "unauthorized"}}, DocumentServiceUnavailableError),
        (500, {"error": "boom"}, DocumentServiceUnavailableError),
    ],
)
async def test_error_statuses_map_to_stable_errors(
    status: int, body: dict[str, Any], error: type[Exception]
) -> None:
    client = HttpDocumentClient(
        settings(), transport=httpx.MockTransport(lambda r: httpx.Response(status, json=body))
    )
    with pytest.raises(error):
        await client.snapshot(user_id=uuid4(), workspace_id=uuid4(), page_id=uuid4())


async def test_malformed_response_is_unavailable_and_bodies_are_never_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_text = "TOP-SECRET-DOCUMENT-TEXT"  # noqa: S105 - marker string, not a credential
    client = HttpDocumentClient(
        settings(),
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"nonsense": secret_text})
        ),
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(DocumentServiceUnavailableError):
        await client.apply(
            user_id=uuid4(),
            workspace_id=uuid4(),
            page_id=uuid4(),
            changeset_id=uuid4(),
            source_revision=0,
            operations=[
                {
                    "op": "insert_blocks",
                    "position": {"at": "end"},
                    "blocks": [{"id": "x", "type": "paragraph", "text": secret_text}],
                }
            ],
        )
    assert secret_text not in caplog.text
