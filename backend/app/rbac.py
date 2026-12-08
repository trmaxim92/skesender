from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.deps import get_current_user
from app.models import (
    AccessRole,
    Channel,
    Department,
    Role,
    RoleDepartment,
    RolePermission,
    User,
    UserDepartment,
)

# Permission codes
SECTION_CHATS = "section.chats"
SECTION_APPEALS = "section.appeals"
SECTION_CONTACTS = "section.contacts"
SECTION_MAILING = "section.mailing"
SECTION_CHANNELS = "section.channels"
SECTION_EMPLOYEES = "section.employees"
SECTION_WEBHOOKS = "section.webhooks"
SECTION_SETTINGS = "section.settings"
SECTION_KNOWLEDGE = "section.knowledge"
ACTION_WRITE = "action.write"
ACTION_MANAGE_CHANNELS = "action.manage_channels"
ACTION_MANAGE_USERS = "action.manage_users"
ACTION_DELETE_APPEALS = "action.delete_appeals"

ALL_PERMISSIONS: tuple[str, ...] = (
    SECTION_CHATS,
    SECTION_APPEALS,
    SECTION_CONTACTS,
    SECTION_MAILING,
    SECTION_CHANNELS,
    SECTION_EMPLOYEES,
    SECTION_WEBHOOKS,
    SECTION_SETTINGS,
    SECTION_KNOWLEDGE,
    ACTION_WRITE,
    ACTION_MANAGE_CHANNELS,
    ACTION_MANAGE_USERS,
    ACTION_DELETE_APPEALS,
)

SECTION_LABELS: dict[str, str] = {
    SECTION_CHATS: "Чаты",
    SECTION_APPEALS: "Обращения",
    SECTION_CONTACTS: "Клиенты",
    SECTION_MAILING: "Рассылки",
    SECTION_CHANNELS: "Раздел «Каналы» (настройки)",
    SECTION_EMPLOYEES: "Сотрудники",
    SECTION_WEBHOOKS: "Webhooks",
    SECTION_SETTINGS: "Настройки",
    SECTION_KNOWLEDGE: "База знаний",
    ACTION_WRITE: "Запись (ответы, рассылки)",
    ACTION_MANAGE_CHANNELS: "Управление каналами",
    ACTION_MANAGE_USERS: "Управление сотрудниками и ролями",
    ACTION_DELETE_APPEALS: "Удаление обращений",
}

LEGACY_PERMISSIONS: dict[str, set[str]] = {
    Role.ADMIN.value: set(ALL_PERMISSIONS),
    Role.OPERATOR.value: {
        SECTION_CHATS,
        SECTION_APPEALS,
        SECTION_CONTACTS,
        SECTION_MAILING,
        SECTION_KNOWLEDGE,
        ACTION_WRITE,
    },
    Role.VIEWER.value: {
        SECTION_CHATS,
        SECTION_APPEALS,
        SECTION_CONTACTS,
        SECTION_KNOWLEDGE,
    },
}

SYSTEM_ROLE_DEFS: tuple[dict, ...] = (
    {
        "slug": "admin",
        "name": "Админ",
        "all_departments": True,
        "permissions": list(ALL_PERMISSIONS),
    },
    {
        "slug": "operator",
        "name": "Оператор",
        "all_departments": True,
        "permissions": [
            SECTION_CHATS,
            SECTION_APPEALS,
            SECTION_CONTACTS,
            SECTION_MAILING,
            SECTION_KNOWLEDGE,
            ACTION_WRITE,
        ],
    },
    {
        "slug": "viewer",
        "name": "Наблюдатель",
        "all_departments": True,
        "permissions": [SECTION_CHATS, SECTION_APPEALS, SECTION_CONTACTS, SECTION_KNOWLEDGE],
    },
)


def _legacy_permissions(user: User) -> set[str]:
    return set(LEGACY_PERMISSIONS.get(user.role, LEGACY_PERMISSIONS[Role.OPERATOR.value]))


def user_permissions(user: User) -> set[str]:
    role = getattr(user, "access_role", None)
    if role is not None:
        return {p.code for p in (role.permissions or [])}
    return _legacy_permissions(user)


def user_can(user: User, code: str) -> bool:
    return code in user_permissions(user)


def user_is_admin(user: User) -> bool:
    """True only for the built-in admin role (system slug=admin)."""
    role = getattr(user, "access_role", None)
    if role is not None:
        return bool(role.is_system and role.slug == Role.ADMIN.value)
    return user.role == Role.ADMIN.value


def role_all_departments(user: User) -> bool:
    """True when the role sees every department (and therefore every channel)."""
    role = getattr(user, "access_role", None)
    if role is not None:
        return bool(role.all_departments)
    return user.role == Role.ADMIN.value


def role_own_only(user: User) -> bool:
    """True when the role only sees entities assigned to the user."""
    role = getattr(user, "access_role", None)
    if role is not None:
        return bool(role.own_only)
    return False


def ensure_own_access(user: User, assignee_id: int | None) -> None:
    """Own-only roles may touch only entities assigned to them."""
    if role_own_only(user) and assignee_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нет доступа к чужому обращению",
        )


async def accessible_department_ids(user: User, db: AsyncSession) -> list[int] | None:
    """None means all departments. Scope comes from the access role."""
    if role_all_departments(user):
        return None
    role = getattr(user, "access_role", None)
    if role is not None:
        if "department_access" in (role.__dict__ or {}):
            return [rd.department_id for rd in (role.department_access or [])]
        result = await db.execute(
            select(RoleDepartment.department_id).where(RoleDepartment.role_id == role.id)
        )
        return list(result.scalars().all())
    # Legacy fallback for users without an access role: personal memberships.
    if "department_memberships" not in (user.__dict__ or {}):
        result = await db.execute(
            select(UserDepartment.department_id).where(UserDepartment.user_id == user.id)
        )
        return list(result.scalars().all())
    return [m.department_id for m in (user.department_memberships or [])]


async def accessible_channel_ids(user: User, db: AsyncSession) -> list[int] | None:
    """None means all channels. Channels are visible via their department."""
    dept_ids = await accessible_department_ids(user, db)
    if dept_ids is None:
        return None
    if not dept_ids:
        return []
    result = await db.execute(select(Channel.id).where(Channel.department_id.in_(dept_ids)))
    return list(result.scalars().all())


async def sync_user_departments(db: AsyncSession, user: User, role: AccessRole | None) -> None:
    """Keep routing memberships aligned with the role's visibility scope."""
    if role is not None and role.all_departments:
        department_ids = list(
            (
                await db.execute(select(Department.id).where(Department.is_active.is_(True)))
            ).scalars().all()
        )
    elif role is not None:
        if "department_access" in (role.__dict__ or {}):
            department_ids = [rd.department_id for rd in (role.department_access or [])]
        else:
            department_ids = list(
                (
                    await db.execute(
                        select(RoleDepartment.department_id).where(
                            RoleDepartment.role_id == role.id
                        )
                    )
                ).scalars().all()
            )
    else:
        return
    await db.execute(delete(UserDepartment).where(UserDepartment.user_id == user.id))
    await db.flush()
    for department_id in set(department_ids):
        db.add(UserDepartment(user_id=user.id, department_id=department_id))


async def load_user_rbac(db: AsyncSession, user: User) -> User:
    result = await db.execute(
        select(User)
        .options(
            selectinload(User.access_role).selectinload(AccessRole.permissions),
            selectinload(User.access_role).selectinload(AccessRole.department_access),
            selectinload(User.department_memberships),
            selectinload(User.presence_status),
        )
        .where(User.id == user.id)
    )
    loaded = result.scalar_one()
    return loaded


def require_permission(code: str):
    async def _dep(
        user: User = Depends(get_current_user),
    ) -> User:
        # get_current_user already ran load_user_rbac — no second SELECT.
        if not user_can(user, code):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")
        return user

    return _dep


async def ensure_channel_access(user: User, channel_id: int, db: AsyncSession) -> None:
    ids = await accessible_channel_ids(user, db)
    if ids is not None and channel_id not in ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Нет доступа к каналу")


async def seed_access_roles(session: AsyncSession) -> dict[str, AccessRole]:
    """Create system roles if missing; sync missing permissions for system roles."""
    by_slug: dict[str, AccessRole] = {}
    for spec in SYSTEM_ROLE_DEFS:
        result = await session.execute(select(AccessRole).where(AccessRole.slug == spec["slug"]))
        role = result.scalar_one_or_none()
        if role is None:
            role = AccessRole(
                name=spec["name"],
                slug=spec["slug"],
                is_system=True,
                all_departments=spec["all_departments"],
            )
            session.add(role)
            await session.flush()
            for code in spec["permissions"]:
                session.add(RolePermission(role_id=role.id, code=code))
        elif role.slug == Role.ADMIN.value:
            # Built-in roles are locked through the API. Self-heal only the
            # admin role so a bad edit can never lock everyone out.
            role.all_departments = True
            role.own_only = False
            existing = set(
                (
                    await session.execute(
                        select(RolePermission.code).where(RolePermission.role_id == role.id)
                    )
                ).scalars().all()
            )
            for code in spec["permissions"]:
                if code not in existing:
                    session.add(RolePermission(role_id=role.id, code=code))
        elif role.slug == Role.VIEWER.value:
            # «Наблюдатель» — вся компания. Наблюдатель по отделу — копия роли.
            if not role.all_departments or role.own_only:
                role.all_departments = True
                role.own_only = False
                await session.execute(
                    delete(RoleDepartment).where(RoleDepartment.role_id == role.id)
                )
        by_slug[spec["slug"]] = role
    await session.flush()

    # Grant knowledge base to any custom role that already has chats.
    chats_role_ids = (
        await session.execute(
            select(RolePermission.role_id).where(RolePermission.code == SECTION_CHATS)
        )
    ).scalars().all()
    if chats_role_ids:
        have_kb = set(
            (
                await session.execute(
                    select(RolePermission.role_id).where(
                        RolePermission.code == SECTION_KNOWLEDGE
                    )
                )
            ).scalars().all()
        )
        for rid in set(chats_role_ids):
            if rid not in have_kb:
                session.add(RolePermission(role_id=rid, code=SECTION_KNOWLEDGE))
        await session.flush()

    return by_slug


async def migrate_users_to_access_roles(
    session: AsyncSession, by_slug: dict[str, AccessRole]
) -> None:
    result = await session.execute(select(User).where(User.access_role_id.is_(None)))
    for user in result.scalars().all():
        slug = user.role if user.role in by_slug else Role.OPERATOR.value
        user.access_role_id = by_slug[slug].id
