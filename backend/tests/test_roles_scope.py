"""Role visibility scope: departments drive chats, appeals and channels."""

from __future__ import annotations

import asyncio

from app.models import AccessRole, Role, RoleDepartment, User, UserDepartment
from app.rbac import (
    accessible_channel_ids,
    accessible_department_ids,
    role_all_departments,
)


def _role(*, all_departments: bool, department_ids: list[int] | None = None) -> AccessRole:
    role = AccessRole(
        id=10,
        name="Продажи",
        slug="prodazhi",
        is_system=False,
        all_departments=all_departments,
    )
    role.department_access = [
        RoleDepartment(role_id=10, department_id=did) for did in (department_ids or [])
    ]
    return role


def _user(role: AccessRole | None) -> User:
    user = User(id=1, email="t@x", name="T", password_hash="x", role=Role.OPERATOR.value)
    user.access_role = role
    return user


def test_all_departments_bypasses_department_and_channel_scope() -> None:
    user = _user(_role(all_departments=True, department_ids=[2, 3]))

    assert role_all_departments(user) is True
    assert asyncio.run(accessible_department_ids(user, None)) is None
    assert asyncio.run(accessible_channel_ids(user, None)) is None


def test_restricted_role_sees_only_selected_departments() -> None:
    user = _user(_role(all_departments=False, department_ids=[2]))

    assert role_all_departments(user) is False
    assert asyncio.run(accessible_department_ids(user, None)) == [2]


def test_role_without_departments_sees_nothing() -> None:
    user = _user(_role(all_departments=False))

    assert asyncio.run(accessible_department_ids(user, None)) == []
    assert asyncio.run(accessible_channel_ids(user, None)) == []


def test_legacy_user_without_role_falls_back_to_memberships() -> None:
    user = _user(None)
    user.department_memberships = [UserDepartment(user_id=1, department_id=3)]

    assert asyncio.run(accessible_department_ids(user, None)) == [3]
