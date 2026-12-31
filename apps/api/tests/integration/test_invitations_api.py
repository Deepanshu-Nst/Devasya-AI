"""Invitations and acceptance on real PostgreSQL (restricted roles, fake Supabase verifier)."""

# ruff: noqa: PT018

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.conftest import Actor, Api, World
from tests.integration.members_support import (
    FakeEmailVerifier,
    insert_short_lived_invitation,
    install_verifier,
    invite,
    sha256,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def verifier(app: FastAPI) -> FakeEmailVerifier:
    return install_verifier(app)


def _inv(ws: UUID, inv_id: str | None = None) -> str:
    return f"/workspaces/{ws}/invitations" + (f"/{inv_id}" if inv_id else "")


async def _setup_invitee(
    api: Api, verifier: FakeEmailVerifier, make_actor: Any, email: str | None = None
) -> tuple[Actor, str]:
    actor: Actor = make_actor("Invitee")
    email = email or f"invitee-{uuid4().hex[:10]}@example.test"
    verifier.set(actor, email)
    return actor, email


async def test_create_returns_url_once_and_hides_token(api: Api, world: World) -> None:
    r = await api.post(
        world.a, _inv(world.ws_a), {"email": "  New.Person@Example.TEST ", "role": "viewer"}
    )
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    body = r.json()
    inv = body["invitation"]
    assert inv["email"] == "new.person@example.test" and inv["role"] == "viewer"
    assert inv["status"] == "pending" and inv["invited_by"] == str(world.a.user_id)
    assert body["invite_url"].startswith("http://localhost:3000/invite#token=")
    token = body["invite_url"].split("#token=")[1]
    assert len(token) >= 43
    listing = (await api.get(world.a, _inv(world.ws_a))).json()
    assert [i["id"] for i in listing["items"]] == [inv["id"]]
    assert token not in str(listing) and "invite_url" not in str(listing)


async def test_create_validation(api: Api, world: World) -> None:
    for body in (
        {"email": "nope", "role": "viewer"},
        {"email": "a@b", "role": "owner"},
        {"email": "a" * 320 + "@b.test", "role": "viewer"},
        {"email": "x@y.test"},
        {"email": "x@y.test", "role": "viewer", "workspace_id": str(uuid4())},
    ):
        assert (await api.post(world.a, _inv(world.ws_a), body)).status_code == 422


async def test_only_owners_manage_invitations(api: Api, world: World) -> None:
    inv, _ = await invite(api, world.a, world.ws_a, "x@example.test")
    for actor in (world.editor, world.viewer):
        assert (await api.get(actor, _inv(world.ws_a))).status_code == 403
        r = await api.post(actor, _inv(world.ws_a), {"email": "y@example.test", "role": "viewer"})
        assert r.status_code == 403
        assert (await api.delete(actor, _inv(world.ws_a, inv["id"]))).status_code == 403
    for call in (
        api.get(world.b, _inv(world.ws_a)),
        api.post(world.b, _inv(world.ws_a), {"email": "y@example.test", "role": "viewer"}),
        api.delete(world.b, _inv(world.ws_a, inv["id"])),
    ):
        assert (await call).status_code == 404


async def test_reinvite_revokes_previous_open_invitation(api: Api, world: World) -> None:
    first, token1 = await invite(api, world.a, world.ws_a, "dup@example.test")
    second, token2 = await invite(api, world.a, world.ws_a, "DUP@example.test", "viewer")
    assert first["id"] != second["id"] and token1 != token2
    items = (await api.get(world.a, _inv(world.ws_a))).json()["items"]
    assert [i["id"] for i in items] == [second["id"]]
    assert (await api.post(world.a, "/invitations/preview", {"token": token1})).json()[
        "status"
    ] == "revoked"
    assert (await api.post(world.a, "/invitations/preview", {"token": token2})).json()[
        "status"
    ] == "pending"


async def test_list_newest_first_with_pagination(api: Api, world: World) -> None:
    ids = [
        (await invite(api, world.a, world.ws_a, f"p{i}@example.test"))[0]["id"] for i in range(3)
    ]
    seen: list[str] = []
    cursor: str | None = None
    while True:
        params: dict[str, Any] = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        body = (await api.get(world.a, _inv(world.ws_a), **params)).json()
        seen += [i["id"] for i in body["items"]]
        cursor = body["next_cursor"]
        if not cursor:
            break
    assert seen == list(reversed(ids))


async def test_revoke_is_idempotent_and_scoped(api: Api, world: World) -> None:
    inv, token = await invite(api, world.a, world.ws_a, "rev@example.test")
    path = _inv(world.ws_a, inv["id"])
    assert (await api.delete(world.a, path)).status_code == 204
    assert (await api.delete(world.a, path)).status_code == 204
    assert (await api.get(world.a, _inv(world.ws_a))).json()["items"] == []
    preview = (await api.post(world.a, "/invitations/preview", {"token": token})).json()
    assert preview["status"] == "revoked"
    assert (await api.delete(world.a, _inv(world.ws_a, str(uuid4())))).status_code == 404


async def test_cross_workspace_invitations_are_untouchable(api: Api, world: World) -> None:
    inv_b, token_b = await invite(api, world.b, world.ws_b, "b@example.test")
    assert (await api.get(world.a, _inv(world.ws_b))).status_code == 404
    assert (await api.delete(world.a, _inv(world.ws_b, inv_b["id"]))).status_code == 404
    # Own workspace id with another tenant's invitation id: not found, and still pending.
    assert (await api.delete(world.a, _inv(world.ws_a, inv_b["id"]))).status_code == 404
    assert (await api.post(world.b, "/invitations/preview", {"token": token_b})).json()[
        "status"
    ] == "pending"
    assert [i["id"] for i in (await api.get(world.b, _inv(world.ws_b))).json()["items"]] == [
        inv_b["id"]
    ]


async def test_token_hash_is_not_selectable_by_the_app_role(
    api: Api, world: World, as_user: Any
) -> None:
    await invite(api, world.a, world.ws_a, "hash@example.test")
    with pytest.raises(DBAPIError) as exc:
        async with as_user(world.a.user_id) as s:
            await s.execute(text("SELECT token_hash FROM workspace_invitations"))
    assert getattr(exc.value.orig, "sqlstate", None) == "42501" or "permission denied" in str(
        exc.value
    )
    with pytest.raises(DBAPIError):
        async with as_user(world.a.user_id) as s:
            await s.execute(text("SELECT * FROM workspace_invitations"))


async def test_preview_and_invalid_tokens(api: Api, world: World) -> None:
    inv, token = await invite(api, world.a, world.ws_a, "pv@example.test", "viewer")
    # Any signed-in user (a non-member) can preview with the token.
    r = await api.post(world.b, "/invitations/preview", {"token": token})
    assert r.status_code == 200
    body = r.json()
    assert body["workspace_id"] == str(world.ws_a) and body["role"] == "viewer"
    assert body["status"] == "pending" and body["workspace_name"]
    assert "email" not in body
    r = await api.post(world.b, "/invitations/preview", {"token": "nope"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "invitation_not_found"
    assert (await api.post(world.b, "/invitations/preview", {})).status_code == 422
    assert (await api.post(world.b, "/invitations/preview", {"token": ""})).status_code == 422
    assert inv["id"]


async def test_accept_flow_and_idempotency(
    api: Api, world: World, make_actor: Any, verifier: FakeEmailVerifier
) -> None:
    invitee, email = await _setup_invitee(api, verifier, make_actor)
    _, token = await invite(api, world.a, world.ws_a, email.upper(), "viewer")
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "accepted"
    assert body["workspace"]["id"] == str(world.ws_a) and body["workspace"]["role"] == "viewer"
    assert verifier.calls == 1
    # Same user again: idempotent, still one membership.
    again = await api.post(invitee, "/invitations/accept", {"token": token})
    assert again.status_code == 200 and again.json()["status"] == "accepted"
    members = (await api.get(world.a, f"/workspaces/{world.ws_a}/members")).json()["items"]
    assert [m["user_id"] for m in members].count(str(invitee.user_id)) == 1
    assert (await api.get(world.a, _inv(world.ws_a))).json()["items"] == []
    # Another user with the same (verified) e-mail cannot reuse a consumed link.
    other: Actor = make_actor("Other")
    verifier.set(other, email)
    r = await api.post(other, "/invitations/accept", {"token": token})
    assert r.status_code == 404 and r.json()["error"]["code"] == "invitation_not_found"
    assert (await api.post(other, "/invitations/preview", {"token": token})).json()[
        "status"
    ] == "accepted"
    # Invitee can read the workspace now.
    assert (await api.get(invitee, f"/workspaces/{world.ws_a}")).status_code == 200


async def test_accept_when_already_member_reports_already_member(
    api: Api, world: World, verifier: FakeEmailVerifier
) -> None:
    verifier.set(world.editor, "eddie@example.test")
    _, token = await invite(api, world.a, world.ws_a, "eddie@example.test", "viewer")
    r = await api.post(world.editor, "/invitations/accept", {"token": token})
    assert r.status_code == 200 and r.json()["status"] == "already_member"
    assert r.json()["workspace"]["role"] == "editor"  # existing role is kept


async def test_removed_member_cannot_replay_consumed_link(
    api: Api, world: World, make_actor: Any, verifier: FakeEmailVerifier
) -> None:
    invitee, email = await _setup_invitee(api, verifier, make_actor)
    _, token = await invite(api, world.a, world.ws_a, email)
    assert (await api.post(invitee, "/invitations/accept", {"token": token})).status_code == 200
    await api.delete(world.a, f"/workspaces/{world.ws_a}/members/{invitee.user_id}")
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 404
    assert (await api.get(invitee, f"/workspaces/{world.ws_a}")).status_code == 404


async def test_accept_error_matrix(
    api: Api, world: World, make_actor: Any, verifier: FakeEmailVerifier
) -> None:
    invitee, email = await _setup_invitee(api, verifier, make_actor)
    _, token = await invite(api, world.a, world.ws_a, email)

    r = await api.post(invitee, "/invitations/accept", {"token": "unknown-token"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "invitation_not_found"

    wrong, _ = await _setup_invitee(api, verifier, make_actor, "someone-else@example.test")
    r = await api.post(wrong, "/invitations/accept", {"token": token})
    assert r.status_code == 403 and r.json()["error"]["code"] == "invitation_email_mismatch"

    unverified: Actor = make_actor("Unverified")
    verifier.set(unverified, None)
    r = await api.post(unverified, "/invitations/accept", {"token": token})
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_not_verified"

    verifier.unavailable = True
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 503 and r.json()["error"]["code"] == "auth_unavailable"
    verifier.unavailable = False

    # Nothing above created a membership.
    members = (await api.get(world.a, f"/workspaces/{world.ws_a}/members")).json()["items"]
    assert len(members) == 3

    inv_list = (await api.get(world.a, _inv(world.ws_a))).json()["items"]
    await api.delete(world.a, _inv(world.ws_a, inv_list[0]["id"]))
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 410 and r.json()["error"]["code"] == "invitation_revoked"


async def test_expired_invitation(
    api: Api, world: World, make_actor: Any, as_user: Any, verifier: FakeEmailVerifier
) -> None:
    invitee, email = await _setup_invitee(api, verifier, make_actor)
    token = "short-lived-" + uuid4().hex
    await insert_short_lived_invitation(as_user, world.a, world.ws_a, email, token, seconds=1)
    await asyncio.sleep(1.5)
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 410 and r.json()["error"]["code"] == "invitation_expired"
    preview = (await api.post(invitee, "/invitations/preview", {"token": token})).json()
    assert preview["status"] == "expired"
    items = (await api.get(world.a, _inv(world.ws_a))).json()["items"]
    assert [i["status"] for i in items] == ["expired"]
    # Re-inviting replaces the expired open invitation.
    await invite(api, world.a, world.ws_a, email)
    items = (await api.get(world.a, _inv(world.ws_a))).json()["items"]
    assert [i["status"] for i in items] == ["pending"]
    assert sha256(token)  # helper sanity


async def test_concurrent_double_accept_creates_one_membership(
    api: Api, world: World, make_actor: Any, verifier: FakeEmailVerifier
) -> None:
    invitee, email = await _setup_invitee(api, verifier, make_actor)
    _, token = await invite(api, world.a, world.ws_a, email)
    results = await asyncio.gather(
        *(api.post(invitee, "/invitations/accept", {"token": token}) for _ in range(6))
    )
    assert [r.status_code for r in results] == [200] * 6
    members = (await api.get(world.a, f"/workspaces/{world.ws_a}/members")).json()["items"]
    assert [m["user_id"] for m in members].count(str(invitee.user_id)) == 1


async def test_concurrent_accept_by_two_users_only_one_wins(
    api: Api, world: World, make_actor: Any, verifier: FakeEmailVerifier
) -> None:
    first, email = await _setup_invitee(api, verifier, make_actor)
    second: Actor = make_actor("Second")
    verifier.set(second, email)
    _, token = await invite(api, world.a, world.ws_a, email)
    results = await asyncio.gather(
        api.post(first, "/invitations/accept", {"token": token}),
        api.post(second, "/invitations/accept", {"token": token}),
    )
    assert sorted(r.status_code for r in results) == [200, 404]
    members = (await api.get(world.a, f"/workspaces/{world.ws_a}/members")).json()["items"]
    assert len(members) == 4


async def test_accept_requires_authentication_and_verifier_config(
    api: Api, world: World, make_actor: Any
) -> None:
    r = await api.client.post("/api/v1/invitations/accept", json={"token": "x"})
    assert r.status_code == 401
    # No verifier installed and no publishable key configured: fail closed with 503.
    invitee: Actor = make_actor("NoKey")
    _, token = await invite(api, world.a, world.ws_a, "nokey@example.test")
    r = await api.post(invitee, "/invitations/accept", {"token": token})
    assert r.status_code == 503 and r.json()["error"]["code"] == "auth_unavailable"
