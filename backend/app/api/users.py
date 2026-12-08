from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.deps import get_current_user
from app.models import (
    AccessRole,
    Appeal,
    Channel,
    ChatMessage,
    Dialog,
    MailingCampaign,
    MailingTemplate,
    MessageTemplate,
    OutboundWebhook,
    Role,
    TemplateCategory,
    User,
)
from app.rbac import (
    ACTION_MANAGE_USERS,
    SECTION_CHATS,
    SECTION_EMPLOYEES,
    accessible_department_ids,
    load_user_rbac,
    require_permission,
    role_all_departments,
    sync_user_departments,
    user_can,
    user_is_admin,
    user_permissions,
)
from app.realtime.hub import hub
from app.schemas import UserCreateRequest, UserOut, UserUpdateRequest
from app.security import hash_password
from app.serializers_user import user_to_out

router = APIRouter(prefix="/users", tags=["users"])


async def _load_user(db: AsyncSession, user_id: int) -> User | None:
    result = await db.execute(
        select(User)
        .options(
            selectinload(User.access_role).selectinload(AccessRole.permissions),
            selectinload(User.access_role).selectinload(AccessRole.department_access),
            selectinload(User.department_memberships),
        )
        .where(User.id == user_id)
    )
    return result.scalar_one_or_none()


async def _load_role_for_grant(db: AsyncSession, role_id: int) -> AccessRole | None:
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


async def _ensure_can_grant_role(
    db: AsyncSession, actor: User, role_row: AccessRole | None
) -> None:
    """Non-admins cannot escalate: no admin role, no rights/scopes they lack."""
    if role_row is None or user_is_admin(actor):
        return
    if role_row.slug == Role.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только администратор может назначать администраторов",
        )
    if role_row.all_departments and not role_all_departments(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нельзя выдать роль с доступом ко всем отделам",
        )
    role_departments = {rd.department_id for rd in (role_row.department_access or [])}
    if not role_row.all_departments and role_departments:
        allowed = await accessible_department_ids(actor, db)
        if allowed is not None and not role_departments.issubset(set(allowed)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нельзя выдать роль с недоступными вам отделами",
            )
    extra = {p.code for p in (role_row.permissions or [])} - user_permissions(actor)
    if extra:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Нельзя выдать права, которых нет у вас",
        )


@router.get("", response_model=list[UserOut])
async def list_users(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
    include_inactive: bool = False,
) -> list[UserOut]:
    loaded = await load_user_rbac(db, user)
    can_manage = user_can(loaded, ACTION_MANAGE_USERS)
    can_list = can_manage or user_can(loaded, SECTION_EMPLOYEES) or user_can(loaded, SECTION_CHATS)
    if not can_list:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")

    stmt = (
        select(User)
        .options(
            selectinload(User.access_role).selectinload(AccessRole.permissions),
            selectinload(User.access_role).selectinload(AccessRole.department_access),
            selectinload(User.department_memberships),
        )
        .order_by(User.id.asc())
    )
    if include_inactive and not can_manage:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")
    if not include_inactive:
        stmt = stmt.where(User.is_active.is_(True))
    result = await db.execute(stmt)
    return [user_to_out(u) for u in result.scalars().all()]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreateRequest,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> UserOut:
    email = body.email.strip().lower()
    exists = await db.execute(select(User).where(User.email == email))
    if exists.scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already used")

    access_role_id = body.access_role_id
    legacy_role = body.role.value if body.role else Role.OPERATOR.value
    role_row: AccessRole | None = None
    if access_role_id is None:
        role_row = (
            await db.execute(
                select(AccessRole)
                .options(
                    selectinload(AccessRole.permissions),
                    selectinload(AccessRole.department_access),
                )
                .where(AccessRole.slug == legacy_role)
            )
        ).scalar_one_or_none()
        if role_row:
            access_role_id = role_row.id
    else:
        role_row = await _load_role_for_grant(db, access_role_id)
        if role_row is None:
            raise HTTPException(status_code=400, detail="Роль не найдена")
        if role_row.slug in {Role.ADMIN.value, Role.OPERATOR.value, Role.VIEWER.value}:
            legacy_role = role_row.slug
    await _ensure_can_grant_role(db, current, role_row)

    user = User(
        email=email,
        name=body.name.strip(),
        password_hash=hash_password(body.password),
        role=legacy_role,
        access_role_id=access_role_id,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await sync_user_departments(db, user, role_row)
    await db.commit()
    loaded = await _load_user(db, user.id)
    assert loaded is not None
    return user_to_out(loaded)


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(
    user_id: int,
    body: UserUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> UserOut:
    user = await _load_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.id != current.id and user_is_admin(user) and not user_is_admin(current):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только администратор может изменять администратора",
        )

    revoke_sessions = False
    granted_role: AccessRole | None = None
    if body.name is not None:
        user.name = body.name.strip()
    if body.email is not None:
        email = body.email.strip().lower()
        if email != user.email:
            exists = await db.execute(select(User).where(User.email == email, User.id != user.id))
            if exists.scalar_one_or_none():
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already used")
            user.email = email
    if body.access_role_id is not None:
        role_row = await _load_role_for_grant(db, body.access_role_id)
        if role_row is None:
            raise HTTPException(status_code=400, detail="Роль не найдена")
        if user.id == current.id and role_row.slug != Role.ADMIN.value and user.role == Role.ADMIN.value:
            raise HTTPException(status_code=400, detail="Cannot demote yourself")
        await _ensure_can_grant_role(db, current, role_row)
        user.access_role_id = role_row.id
        granted_role = role_row
        if role_row.slug in {Role.ADMIN.value, Role.OPERATOR.value, Role.VIEWER.value}:
            user.role = role_row.slug
    elif body.role is not None:
        if user.id == current.id and body.role != Role.ADMIN:
            raise HTTPException(status_code=400, detail="Cannot demote yourself")
        role_row = (
            await db.execute(
                select(AccessRole)
                .options(selectinload(AccessRole.permissions))
                .where(AccessRole.slug == body.role.value)
            )
        ).scalar_one_or_none()
        if role_row is not None:
            await _ensure_can_grant_role(db, current, role_row)
            user.access_role_id = role_row.id
            granted_role = role_row
        elif not user_is_admin(current):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Только администратор может менять системную роль",
            )
        user.role = body.role.value
    if body.is_active is not None:
        if user.id == current.id and not body.is_active:
            raise HTTPException(status_code=400, detail="Cannot deactivate yourself")
        if user.is_active and not body.is_active:
            user.token_version = int(user.token_version or 0) + 1
            revoke_sessions = True
        user.is_active = body.is_active
    if body.password:
        if user.id != current.id and not user_is_admin(current):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Только администратор может менять пароль другому сотруднику",
            )
        user.password_hash = hash_password(body.password)
        user.token_version = int(user.token_version or 0) + 1
        revoke_sessions = True
    if granted_role is not None:
        await sync_user_departments(db, user, granted_role)

    await db.commit()
    if revoke_sessions:
        await hub.disconnect_user(user_id)
    loaded = await _load_user(db, user_id)
    assert loaded is not None
    return user_to_out(loaded)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_permission(ACTION_MANAGE_USERS)),
) -> None:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.id == current.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Нельзя удалить самого себя")

    is_admin = user.role == Role.ADMIN.value
    if not is_admin and user.access_role_id is not None:
        role_row = await db.get(AccessRole, user.access_role_id)
        is_admin = bool(role_row and role_row.slug == Role.ADMIN.value)
    if is_admin and not user_is_admin(current):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только администратор может удалить администратора",
        )
    if is_admin:
        admin_role_ids = list(
            (
                await db.execute(select(AccessRole.id).where(AccessRole.slug == Role.ADMIN.value))
            ).scalars().all()
        )
        admin_filter = [User.role == Role.ADMIN.value]
        if admin_role_ids:
            admin_filter.append(User.access_role_id.in_(admin_role_ids))
        other_admins = await db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.id != user.id, User.is_active.is_(True), or_(*admin_filter))
        )
        if not other_admins:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Нельзя удалить последнего администратора",
            )

    # Personal templates / categories belong to the user — remove with them.
    cat_ids = (
        await db.execute(select(TemplateCategory.id).where(TemplateCategory.created_by_id == user_id))
    ).scalars().all()
    if cat_ids:
        await db.execute(
            update(MessageTemplate)
            .where(MessageTemplate.category_id.in_(cat_ids))
            .values(category_id=None)
        )
    await db.execute(delete(MessageTemplate).where(MessageTemplate.created_by_id == user_id))
    await db.execute(delete(TemplateCategory).where(TemplateCategory.created_by_id == user_id))

    # Detach nullable FKs so history stays, but the user row can be removed.
    await db.execute(update(Channel).where(Channel.created_by_id == user_id).values(created_by_id=None))
    await db.execute(update(Dialog).where(Dialog.assignee_id == user_id).values(assignee_id=None))
    await db.execute(update(Appeal).where(Appeal.closed_by_id == user_id).values(closed_by_id=None))
    await db.execute(
        update(ChatMessage).where(ChatMessage.operator_id == user_id).values(operator_id=None)
    )
    await db.execute(
        update(OutboundWebhook)
        .where(OutboundWebhook.created_by_id == user_id)
        .values(created_by_id=None)
    )
    await db.execute(
        update(MailingTemplate)
        .where(MailingTemplate.created_by_id == user_id)
        .values(created_by_id=None)
    )
    await db.execute(
        update(MailingCampaign)
        .where(MailingCampaign.created_by_id == user_id)
        .values(created_by_id=None)
    )

    await db.delete(user)
    await db.commit()
    await hub.disconnect_user(user_id)
