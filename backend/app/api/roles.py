from __future__ import annotations

import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.models import AccessRole, RoleDepartment, RolePermission, User
from app.rbac import (
    ACTION_MANAGE_USERS,
    ALL_PERMISSIONS,
    SECTION_LABELS,
    accessible_department_ids,
    require_permission,
    role_all_departments,
    sync_user_departments,
    user_is_admin,
    user_permissions,
)
from app.schemas import (
    AccessRoleCreateRequest,
    AccessRoleOut,
    AccessRoleUpdateRequest,
    PermissionCatalogItem,
)

router = APIRouter(prefix="/roles", tags=["roles"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    base = _SLUG_RE.sub("-", name.strip().lower()).strip("-") or "role"
    return base[:60]


def _role_out(role: AccessRole, users_count: int = 0) -> AccessRoleOut:
    return AccessRoleOut(
        id=role.id,
        name=role.name,
        slug=role.slug,
        is_system=role.is_system,
        all_departments=role.all_departments,
        own_only=role.own_only,
        permissions=sorted({p.code for p in (role.permissions or [])}),
        department_ids=(
            []
            if role.all_departments
            else [rd.department_id for rd in (role.department_access or [])]
        ),
        users_count=users_count,
        created_at=role.created_at,
    )


async def _load_role(db: AsyncSession, role_id: int) -> AccessRole | None:
    return (
        await db.execute(
            select(AccessRole)
            .options(
                selectinload(AccessRole.permissions),
                selectinload(AccessRole.department_access),
            )
            .where(AccessRole.id == role_id)
        )
    ).scalar_one_or_none()


async def _set_role_departments(
    db: AsyncSession, role_id: int, department_ids: list[int]
) -> None:
    await db.execute(delete(RoleDepartment).where(RoleDepartment.role_id == role_id))
    await db.flush()
    for department_id in set(department_ids):
        db.add(RoleDepartment(role_id=role_id, department_id=department_id))


async def _sync_role_users(db: AsyncSession, role: AccessRole) -> None:
    """Visited users inherit the role's departments as routing memberships."""
    users = (
        await db.execute(select(User).where(User.access_role_id == role.id))
    ).scalars().all()
    for user in users:
        await sync_user_departments(db, user, role)


async def _assert_role_within_actor(
    db: AsyncSession,
    actor: User,
    *,
    role: AccessRole | None = None,
    codes: set[str] | None = None,
    all_departments: bool | None = None,
    department_ids: list[int] | None = None,
) -> None:
    """Non-admins may not edit system roles or grant scopes/rights they lack."""
    if user_is_admin(actor):
        return
    if role is not None and role.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Системную роль может менять только администратор",
        )
    if codes is not None and codes - user_permissions(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нельзя выдать права, которых нет у вас",
        )
    if all_departments and not role_all_departments(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нельзя выдать доступ ко всем отделам",
        )
    if department_ids:
        allowed = await accessible_department_ids(actor, db)
        if allowed is not None and not set(department_ids).issubset(set(allowed)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя выдать доступ к недоступным вам отделам",
            )


@router.get("/permissions", response_model=list[PermissionCatalogItem])
async def permission_catalog(
    _: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> list[PermissionCatalogItem]:
    return [
        PermissionCatalogItem(
            code=c,
            label=SECTION_LABELS.get(c, c),
            group="section" if c.startswith("section.") else "action",
        )
        for c in ALL_PERMISSIONS
    ]


@router.get("", response_model=list[AccessRoleOut])
async def list_roles(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> list[AccessRoleOut]:
    result = await db.execute(
        select(AccessRole)
        .options(
            selectinload(AccessRole.permissions),
            selectinload(AccessRole.department_access),
        )
        .order_by(AccessRole.id.asc())
    )
    counts = dict(
        (
            await db.execute(
                select(User.access_role_id, func.count())
                .where(User.access_role_id.is_not(None))
                .group_by(User.access_role_id)
            )
        ).all()
    )
    return [_role_out(r, int(counts.get(r.id, 0))) for r in result.scalars().all()]


@router.post("", response_model=AccessRoleOut, status_code=status.HTTP_201_CREATED)
async def create_role(
    body: AccessRoleCreateRequest,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> AccessRoleOut:
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Укажите название роли")
    slug = _slugify(name)
    exists = await db.execute(select(AccessRole).where(AccessRole.slug == slug))
    if exists.scalar_one_or_none():
        slug = f"{slug[:50]}-{uuid4().hex[:6]}"

    codes = {c for c in body.permissions if c in ALL_PERMISSIONS}
    await _assert_role_within_actor(
        db,
        current,
        codes=codes,
        all_departments=body.all_departments,
        department_ids=body.department_ids,
    )
    if not body.all_departments and not body.department_ids:
        raise HTTPException(
            status_code=400,
            detail="Выберите хотя бы один отдел — иначе роль не увидит данных",
        )
    role = AccessRole(
        name=name,
        slug=slug,
        is_system=False,
        all_departments=body.all_departments,
        own_only=body.own_only,
    )
    db.add(role)
    await db.flush()
    for code in codes:
        db.add(RolePermission(role_id=role.id, code=code))
    if not body.all_departments and body.department_ids:
        await _set_role_departments(db, role.id, body.department_ids)
    await db.commit()
    loaded = await _load_role(db, role.id)
    assert loaded is not None
    return _role_out(loaded)


@router.patch("/{role_id}", response_model=AccessRoleOut)
async def update_role(
    role_id: int,
    body: AccessRoleUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> AccessRoleOut:
    role = await _load_role(db, role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    if role.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Системную роль нельзя менять — создайте копию",
        )

    codes = (
        {c for c in body.permissions if c in ALL_PERMISSIONS}
        if body.permissions is not None
        else None
    )
    await _assert_role_within_actor(
        db,
        current,
        role=role,
        codes=codes,
        all_departments=body.all_departments,
        department_ids=body.department_ids,
    )
    next_all = (
        body.all_departments
        if body.all_departments is not None
        else role.all_departments
    )
    next_departments = (
        body.department_ids
        if body.department_ids is not None
        else [rd.department_id for rd in (role.department_access or [])]
    )
    if not next_all and not next_departments:
        raise HTTPException(
            status_code=400,
            detail="Выберите хотя бы один отдел — иначе роль не увидит данных",
        )

    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Укажите название роли")
        role.name = name
    if body.all_departments is not None:
        role.all_departments = body.all_departments
        if body.all_departments:
            await _set_role_departments(db, role.id, [])
    if body.own_only is not None:
        role.own_only = body.own_only
    if codes is not None:
        await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
        await db.flush()
        for code in codes:
            db.add(RolePermission(role_id=role.id, code=code))
    if body.department_ids is not None and not role.all_departments:
        await _set_role_departments(db, role.id, body.department_ids)
    await db.flush()

    loaded = await _load_role(db, role_id)
    assert loaded is not None
    await _sync_role_users(db, loaded)
    await db.commit()
    loaded = await _load_role(db, role_id)
    assert loaded is not None
    return _role_out(loaded)


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> None:
    role = await db.get(AccessRole, role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    if role.is_system:
        raise HTTPException(status_code=400, detail="Системную роль нельзя удалить")
    users = (
        await db.execute(select(User.id).where(User.access_role_id == role_id).limit(1))
    ).scalar_one_or_none()
    if users is not None:
        raise HTTPException(status_code=400, detail="Роль назначена сотрудникам")
    await db.delete(role)
    await db.commit()
