"""Members/invitations schemas, token hashing, e-mail normalisation, cursor packing."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from devasya_api.domain.members import (
    InvitationCreate,
    MemberRoleUpdate,
    TokenBody,
    normalize_email,
)
from devasya_api.services.invitations import generate_token, hash_token
from devasya_api.services.members import _pack_key, _unpack_key


def test_normalize_email_strips_and_lowercases() -> None:
    assert normalize_email("  Ada.Lovelace@Example.COM \n") == "ada.lovelace@example.com"


@pytest.mark.parametrize(
    "value",
    ["", "a", "ab", "no-at-sign", "a@b@c", "sp ace@x.test", "@x.test", "x@", "a" * 320 + "@b"],
)
def test_normalize_email_rejects_bad_shapes(value: str) -> None:
    with pytest.raises(ValueError, match="invalid e-mail"):
        normalize_email(value)


def test_normalize_email_accepts_maximum_length() -> None:
    email = "a" * 310 + "@bcdef.com"
    assert len(email) == 320
    assert normalize_email(email) == email


def test_invitation_create_normalises_and_restricts_roles() -> None:
    body = InvitationCreate(email=" X@Y.Test ", role="viewer")
    assert body.email == "x@y.test"
    for bad in ({"email": "x@y.test", "role": "owner"}, {"email": "x@y.test"}):
        with pytest.raises(ValidationError):
            InvitationCreate.model_validate(bad)
    with pytest.raises(ValidationError):
        InvitationCreate.model_validate({"email": "x@y.test", "role": "viewer", "id": 1})


def test_member_role_update_rejects_owner() -> None:
    assert MemberRoleUpdate(role="editor").role == "editor"
    with pytest.raises(ValidationError):
        MemberRoleUpdate.model_validate({"role": "owner"})


def test_token_body_bounds() -> None:
    assert TokenBody.model_validate({"token": "t"}).token == "t"  # noqa: S105
    for bad in ("", "x" * 513):
        with pytest.raises(ValidationError):
            TokenBody(token=bad)


def test_token_generation_and_hashing() -> None:
    tokens = {generate_token() for _ in range(50)}
    assert len(tokens) == 50
    token = next(iter(tokens))
    assert len(token) >= 43
    digest = hash_token(token)
    assert digest == hashlib.sha256(token.encode()).digest()
    assert len(digest) == 32
    assert hash_token(token + "x") != digest


def test_member_cursor_key_round_trip_and_ordering() -> None:
    joined = datetime(2026, 3, 4, 5, 6, 7, 123456, tzinfo=UTC)
    for role, rank in (("owner", 0), ("editor", 1), ("viewer", 2)):
        assert _unpack_key(_pack_key(role, joined)) == (rank, joined)
    later = datetime(2026, 3, 4, 5, 6, 8, tzinfo=UTC)
    assert _pack_key("owner", later) < _pack_key("editor", joined)
    assert uuid4()
