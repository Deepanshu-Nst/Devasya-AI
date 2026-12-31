from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from devasya_api.core.errors import AppError
from devasya_api.db.errors import translate_db_error
from devasya_api.domain.roles import Permission, Role, can
from devasya_api.domain.schemas import PageCreate, PageUpdate
from devasya_api.services.pagination import (
    decode_int_cursor,
    decode_time_cursor,
    encode_cursor,
)
from devasya_api.services.positions import STEP, plan_position


def test_position_append_and_prepend_and_gap() -> None:
    assert plan_position([], 0).position == STEP
    assert plan_position([1024, 2048], 2).position == 3072
    assert plan_position([1024, 2048], 0).position == 0
    assert plan_position([1024, 2048], 1).position == 1536


def test_position_renumbers_when_no_gap() -> None:
    plan = plan_position([10, 11, 12], 1)
    assert plan.renumbered == [1024, 3072, 4096]
    assert plan.position == 2048
    # order is preserved: before < new < after
    assert plan.renumbered[0] < plan.position < plan.renumbered[1]


def test_position_index_bounds() -> None:
    with pytest.raises(ValueError, match="index"):
        plan_position([1], 3)


def test_cursor_round_trip_and_rejection() -> None:
    rid = uuid4()
    assert decode_int_cursor(encode_cursor(-5, rid)) == (-5, rid)
    now = datetime.now(UTC)
    assert decode_time_cursor(encode_cursor(now, rid)) == (now, rid)
    for bad in ["!!!", "e30", encode_cursor(1, rid)[:-3]]:
        with pytest.raises(AppError) as err:
            decode_int_cursor(bad)
        assert err.value.status_code == 422
    with pytest.raises(AppError):
        decode_time_cursor(encode_cursor(1, rid))


def test_permission_matrix() -> None:
    assert can(Role.OWNER, Permission.RENAME_WORKSPACE)
    assert not can(Role.EDITOR, Permission.RENAME_WORKSPACE)
    assert can(Role.EDITOR, Permission.EDIT_PAGES)
    assert not can(Role.VIEWER, Permission.EDIT_PAGES)
    assert can(Role.VIEWER, Permission.READ_WORKSPACE)
    assert not can(Role.EDITOR, Permission.MANAGE_MEMBERS)


def test_request_schemas_reject_workspace_id_and_empty_patch() -> None:
    with pytest.raises(ValidationError):
        PageCreate.model_validate({"title": "x", "workspace_id": str(uuid4())})
    with pytest.raises(ValidationError):
        PageUpdate.model_validate({})
    with pytest.raises(ValidationError):
        PageUpdate.model_validate({"title": None})
    with pytest.raises(ValidationError):
        PageCreate.model_validate({"title": "x" * 501})
    with pytest.raises(ValidationError):
        PageCreate.model_validate({"icon": ""})
    assert PageUpdate.model_validate({"icon": None}).icon is None


class _Cause(Exception):  # noqa: N818
    def __init__(self, sqlstate: str, constraint: str | None) -> None:
        super().__init__("secret sql text")
        self.sqlstate = sqlstate
        self.constraint_name = constraint


def _db_error(sqlstate: str, constraint: str | None = None) -> DBAPIError:
    orig = Exception("wrapper")
    orig.__cause__ = _Cause(sqlstate, constraint)
    return DBAPIError("SELECT secret FROM t", {}, orig)


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "status", "code"),
    [
        ("23514", "ck_pages_no_cycle", 409, "page_hierarchy_cycle"),
        ("23514", "ck_pages_not_own_parent", 409, "page_hierarchy_cycle"),
        ("23505", "uq_workspaces_slug", 409, "conflict"),
        ("23503", "fk_x", 409, "conflict"),
        ("42501", None, 403, "forbidden"),
        ("23514", "ck_pages_title_length", 422, "validation_error"),
    ],
)
def test_db_error_mapping(sqlstate: str, constraint: str | None, status: int, code: str) -> None:
    mapped = translate_db_error(_db_error(sqlstate, constraint))
    assert mapped is not None
    assert (mapped.status_code, mapped.code) == (status, code)
    assert "secret" not in mapped.message


def test_unknown_db_error_not_mapped() -> None:
    assert translate_db_error(_db_error("XX000")) is None
