"""Roles and the permission matrix (m2-integration-contract.md section 3).

The matrix is enforced in the service layer *and* by RLS policies. Neither replaces the other.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class Permission(StrEnum):
    READ_WORKSPACE = "read_workspace"
    EDIT_PAGES = "edit_pages"  # create / rename / re-icon / move / archive
    RENAME_WORKSPACE = "rename_workspace"
    MANAGE_MEMBERS = "manage_members"


_MATRIX: dict[Permission, frozenset[Role]] = {
    Permission.READ_WORKSPACE: frozenset({Role.OWNER, Role.EDITOR, Role.VIEWER}),
    Permission.EDIT_PAGES: frozenset({Role.OWNER, Role.EDITOR}),
    Permission.RENAME_WORKSPACE: frozenset({Role.OWNER}),
    Permission.MANAGE_MEMBERS: frozenset({Role.OWNER}),
}


def can(role: Role, permission: Permission) -> bool:
    return role in _MATRIX[permission]
