from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class ChannelTransport(StrEnum):
    MAXBOT = "maxbot"
    MAX = "max"
    TELEGRAM = "telegram"
    TGAPI = "tgapi"
    AVITO = "avito"
    VK = "vk"
    WEBCHAT = "webchat"


class ChannelStatus(StrEnum):
    ONLINE = "online"
    CONNECTING = "connecting"
    QR_PENDING = "qr_pending"
    OFFLINE = "offline"
    ERROR = "error"


class MessageDirection(StrEnum):
    IN = "in"
    OUT = "out"


class MessageStatus(StrEnum):
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class AttachmentKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    FILE = "file"


class AppealStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class FieldScope(StrEnum):
    CLIENT = "client"
    APPEAL = "appeal"
    # Same FieldDefinition catalog as CLIENT; values keyed by contact.id (avoids dialog id clash).
    CONTACT = "contact"
    # Appeal-scope FieldDefinitions; values keyed by contact.id.
    CONTACT_APPEAL = "contact_appeal"


class FieldType(StrEnum):
    TEXT = "text"
    TEXTAREA = "textarea"
    NUMBER = "number"
    PHONE = "phone"
    SELECT = "select"
    DATE = "date"
    BOOL = "bool"
    LINK = "link"


class TemplateKind(StrEnum):
    GENERAL = "general"
    APPEAL_CLOSED = "appeal_closed"


class PresenceStatusSlug(StrEnum):
    """Reserved system slugs — custom statuses use free-form slugs."""

    ONLINE = "online"
    OFFLINE = "offline"
    TRAINING = "training"


class AppealStatusSlug(StrEnum):
    """Reserved system slugs for appeal workflow statuses."""

    NEW = "new"
    IN_WORK = "in_work"
    NO_ANSWER = "no_answer"
    CALLBACK = "callback"
    REJECTED = "rejected"
    AGREED = "agreed"
    CLOSED = "closed"


class MailingCampaignStatus(StrEnum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"


class MailingRecipientKind(StrEnum):
    USERNAME = "username"
    PHONE = "phone"
    UNKNOWN = "unknown"


class MailingRecipientStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"


class WebhookOutboxStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    DEAD = "dead"


class ContactStatus(StrEnum):
    NEW = "new"
    IN_WORK = "in_work"
    DONE = "done"


class ContactCallOutcome(StrEnum):
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"
    REJECTED = "rejected"
    AGREED = "agreed"
    CALLBACK = "callback"


class PresenceStatus(Base):
    """Operator presence mode — runtime overlay that can only tighten role rights."""

    __tablename__ = "presence_statuses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    color: Mapped[str] = mapped_column(String(16), default="#9ca3af")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Rules (status may only restrict relative to role permissions).
    participates_in_routing: Mapped[bool] = mapped_column(Boolean, default=False)
    can_write_chats: Mapped[bool] = mapped_column(Boolean, default=True)
    on_duty: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    users: Mapped[list["User"]] = relationship(back_populates="presence_status")


class AppealStatusDef(Base):
    """Configurable appeal workflow status (replaces hardcoded call outcomes)."""

    __tablename__ = "appeal_statuses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    color: Mapped[str] = mapped_column(String(16), default="#9ca3af")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_terminal: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_callback: Mapped[bool] = mapped_column(Boolean, default=False)
    counts_as_open: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    appeals: Mapped[list["Appeal"]] = relationship(back_populates="status_def")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default=Role.OPERATOR.value)
    access_role_id: Mapped[int | None] = mapped_column(
        ForeignKey("access_roles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    presence_status_id: Mapped[int | None] = mapped_column(
        ForeignKey("presence_statuses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Composer shortcut: ctrl_enter | enter | button
    send_mode: Mapped[str] = mapped_column(String(16), default="ctrl_enter")
    # Bumped on password change / deactivation to invalidate existing JWTs.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    access_role: Mapped["AccessRole | None"] = relationship(back_populates="users")
    presence_status: Mapped["PresenceStatus | None"] = relationship(back_populates="users")
    department_memberships: Mapped[list["UserDepartment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    channels: Mapped[list["Channel"]] = relationship(back_populates="created_by")
    assigned_dialogs: Mapped[list["Dialog"]] = relationship(back_populates="assignee")
    closed_appeals: Mapped[list["Appeal"]] = relationship(back_populates="closed_by")
    assigned_contacts: Mapped[list["Contact"]] = relationship(
        back_populates="assignee",
        foreign_keys="Contact.assignee_id",
    )


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    members: Mapped[list["UserDepartment"]] = relationship(
        back_populates="department", cascade="all, delete-orphan"
    )
    channels: Mapped[list["Channel"]] = relationship(back_populates="department")
    field_definitions: Mapped[list["FieldDefinition"]] = relationship(
        back_populates="department", cascade="all, delete-orphan"
    )


class UserDepartment(Base):
    __tablename__ = "user_departments"
    __table_args__ = (UniqueConstraint("user_id", "department_id", name="uq_user_department"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), index=True
    )

    user: Mapped[User] = relationship(back_populates="department_memberships")
    department: Mapped[Department] = relationship(back_populates="members")


class AccessRole(Base):
    __tablename__ = "access_roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    # Visibility scope: all departments (True) or only department_access (False).
    all_departments: Mapped[bool] = mapped_column(Boolean, default=True)
    # Own-only scope: chats/appeals/contacts assigned to the user.
    own_only: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    permissions: Mapped[list["RolePermission"]] = relationship(
        back_populates="role", cascade="all, delete-orphan"
    )
    department_access: Mapped[list["RoleDepartment"]] = relationship(
        back_populates="role", cascade="all, delete-orphan"
    )
    users: Mapped[list[User]] = relationship(back_populates="access_role")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "code", name="uq_role_permission_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("access_roles.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(64), index=True)

    role: Mapped[AccessRole] = relationship(back_populates="permissions")


class RoleDepartment(Base):
    __tablename__ = "role_departments"
    __table_args__ = (UniqueConstraint("role_id", "department_id", name="uq_role_department"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("access_roles.id", ondelete="CASCADE"), index=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), index=True
    )

    role: Mapped[AccessRole] = relationship(back_populates="department_access")
    department: Mapped["Department"] = relationship()


class Channel(Base):
    __tablename__ = "channels"
    __table_args__ = (UniqueConstraint("transport", "external_id", name="uq_channel_transport_external"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    transport: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32), default=ChannelStatus.OFFLINE.value)
    identity: Mapped[str] = mapped_column(String(255), default="")
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    poll_marker: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    created_by: Mapped[User | None] = relationship(back_populates="channels")
    department: Mapped[Department | None] = relationship(back_populates="channels")
    dialogs: Mapped[list["Dialog"]] = relationship(
        back_populates="channel",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ChannelEvent(Base):
    """Connection / reconnect / error trail for channel diagnostics."""

    __tablename__ = "channel_events"
    __table_args__ = (
        Index("ix_channel_events_channel_created", "channel_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), index=True
    )
    level: Mapped[str] = mapped_column(String(16), default="info")  # info|warn|error
    kind: Mapped[str] = mapped_column(String(32), index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class Dialog(Base):
    __tablename__ = "dialogs"
    __table_args__ = (
        UniqueConstraint("channel_id", "external_chat_id", name="uq_dialog_channel_chat"),
        Index("ix_dialogs_assignee_last_at", "assignee_id", "last_at"),
        Index("ix_dialogs_department_last_at", "department_id", "last_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    external_chat_id: Mapped[str] = mapped_column(String(64), index=True)
    contact_external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_name: Mapped[str] = mapped_column(String(255), default="Клиент")
    contact_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    contact_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contact_avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Canonical CRM contact (phone card); optional until backfilled.
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    last_message: Mapped[str] = mapped_column(Text, default="")
    last_direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    unread: Mapped[int] = mapped_column(Integer, default=0)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # When True, AI must not draft/auto-reply until a new dialog is created.
    ai_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    current_appeal_id: Mapped[int | None] = mapped_column(
        ForeignKey("appeals.id", ondelete="SET NULL", use_alter=True, name="fk_dialogs_current_appeal"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    channel: Mapped[Channel] = relationship(back_populates="dialogs")
    department: Mapped["Department | None"] = relationship()
    assignee: Mapped[User | None] = relationship(back_populates="assigned_dialogs")
    messages: Mapped[list["ChatMessage"]] = relationship(back_populates="dialog")
    appeals: Mapped[list["Appeal"]] = relationship(
        back_populates="dialog",
        foreign_keys="Appeal.dialog_id",
        cascade="all, delete-orphan",
    )
    current_appeal: Mapped["Appeal | None"] = relationship(
        foreign_keys=[current_appeal_id],
        post_update=True,
    )


class Appeal(Base):
    __tablename__ = "appeals"
    __table_args__ = (
        UniqueConstraint("dialog_id", "number", name="uq_appeal_dialog_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Nullable: phone-only contact appeals exist before messenger dialog is created.
    dialog_id: Mapped[int | None] = mapped_column(
        ForeignKey("dialogs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    number: Mapped[int] = mapped_column(Integer, default=1)
    # Legacy open/closed lifecycle — kept in sync with status_def.is_terminal.
    status: Mapped[str] = mapped_column(String(16), default=AppealStatus.OPEN.value, index=True)
    status_id: Mapped[int | None] = mapped_column(
        ForeignKey("appeal_statuses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dialog: Mapped[Dialog | None] = relationship(
        back_populates="appeals",
        foreign_keys=[dialog_id],
    )
    contact: Mapped["Contact | None"] = relationship(back_populates="appeals")
    status_def: Mapped[AppealStatusDef | None] = relationship(back_populates="appeals")
    closed_by: Mapped[User | None] = relationship(back_populates="closed_appeals")
    messages: Mapped[list["ChatMessage"]] = relationship(back_populates="appeal")


class ChatMessage(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("channel_id", "external_id", name="uq_message_channel_external"),
        Index(
            "ix_messages_dialog_created_id",
            "dialog_id",
            "created_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dialog_id: Mapped[int] = mapped_column(ForeignKey("dialogs.id", ondelete="CASCADE"), index=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    appeal_id: Mapped[int | None] = mapped_column(
        ForeignKey("appeals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    direction: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default=MessageStatus.SENT.value)
    # Last provider/send failure detail for failed outbound (cleared on success).
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Internal manager note — visible in CRM only, never sent to the client.
    is_internal: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    # Outbound generated / auto-sent by the AI module.
    is_ai: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    operator_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reply_to_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    raw_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    dialog: Mapped[Dialog] = relationship(back_populates="messages")
    appeal: Mapped[Appeal | None] = relationship(back_populates="messages")
    reply_to: Mapped["ChatMessage | None"] = relationship(
        remote_side="ChatMessage.id",
        foreign_keys=[reply_to_message_id],
    )
    attachments: Mapped[list["MessageAttachment"]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
    )


class MessageAttachment(Base):
    __tablename__ = "message_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    file_name: Mapped[str] = mapped_column(String(255), default="file")
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    remote_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    provider_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    message: Mapped[ChatMessage] = relationship(back_populates="attachments")


class FieldDefinition(Base):
    __tablename__ = "field_definitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(16), index=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), nullable=True, index=True
    )
    key: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(255))
    field_type: Mapped[str] = mapped_column(String(16), default=FieldType.TEXT.value)
    options_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    department: Mapped[Department | None] = relationship(back_populates="field_definitions")


class FieldValue(Base):
    __tablename__ = "field_values"
    __table_args__ = (
        UniqueConstraint("scope", "owner_id", "field_key", name="uq_field_value_owner_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(16), index=True)
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    field_key: Mapped[str] = mapped_column(String(64), index=True)
    value_text: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FieldValueHistory(Base):
    """Append-only audit for CRM field changes."""

    __tablename__ = "field_value_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(16), index=True)
    owner_id: Mapped[int] = mapped_column(Integer, index=True)
    field_key: Mapped[str] = mapped_column(String(64), index=True)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source: Mapped[str] = mapped_column(String(32), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class TemplateCategory(Base):
    __tablename__ = "template_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # Lucide icon key from frontend catalog (gift, wallet, …).
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class MessageTemplate(Base):
    __tablename__ = "templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    transport: Mapped[str] = mapped_column(String(32), default="all", index=True)
    kind: Mapped[str] = mapped_column(String(32), default=TemplateKind.GENERAL.value, index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("template_categories.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Legacy single-media columns (kept for migration / first attachment mirror).
    media_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    media_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    media_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    category: Mapped[TemplateCategory | None] = relationship()
    attachments: Mapped[list["TemplateAttachment"]] = relationship(
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="TemplateAttachment.sort_order",
    )


class TemplateAttachment(Base):
    __tablename__ = "template_attachments"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(
        ForeignKey("templates.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), default=AttachmentKind.IMAGE.value)
    file_name: Mapped[str] = mapped_column(String(255), default="image.jpg")
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_path: Mapped[str] = mapped_column(String(512))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    template: Mapped[MessageTemplate] = relationship(back_populates="attachments")


class OutboundWebhook(Base):
    __tablename__ = "outbound_webhooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(1024))
    events_json: Mapped[str] = mapped_column(Text, default="[]")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    outbox: Mapped[list["WebhookOutbox"]] = relationship(
        back_populates="webhook", cascade="all, delete-orphan"
    )


class WebhookOutbox(Base):
    """Durable outbound webhook deliveries (survive restarts / transient HTTP failures)."""

    __tablename__ = "webhook_outbox"
    __table_args__ = (
        Index("ix_webhook_outbox_pending", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_id: Mapped[int] = mapped_column(
        ForeignKey("outbound_webhooks.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    body_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16), default=WebhookOutboxStatus.PENDING.value, index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    webhook: Mapped[OutboundWebhook] = relationship(back_populates="outbox")


class MailingTemplate(Base):
    __tablename__ = "mailing_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, default="")
    media_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    media_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    media_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    campaigns: Mapped[list["MailingCampaign"]] = relationship(back_populates="template")


class MailingCampaign(Base):
    __tablename__ = "mailing_campaigns"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    template_id: Mapped[int] = mapped_column(ForeignKey("mailing_templates.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(16), default=MailingCampaignStatus.DRAFT.value, index=True)
    delay_sec: Mapped[int] = mapped_column(Integer, default=15)
    # 0 = no cap. Per-channel across all campaigns.
    max_per_hour: Mapped[int] = mapped_column(Integer, default=30)
    max_per_day: Mapped[int] = mapped_column(Integer, default=150)
    # Pause campaign when failed/(sent+failed) >= pct after enough samples. 0 = off.
    fail_pause_pct: Mapped[int] = mapped_column(Integer, default=40)
    quiet_start_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quiet_end_hour: Mapped[int | None] = mapped_column(Integer, nullable=True)
    write_to_crm: Mapped[bool] = mapped_column(Boolean, default=True)
    total: Mapped[int] = mapped_column(Integer, default=0)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    template: Mapped[MailingTemplate] = relationship(back_populates="campaigns")
    channels: Mapped[list["MailingCampaignChannel"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )
    recipients: Mapped[list["MailingRecipient"]] = relationship(
        back_populates="campaign", cascade="all, delete-orphan"
    )


class MailingCampaignChannel(Base):
    __tablename__ = "mailing_campaign_channels"
    __table_args__ = (
        UniqueConstraint("campaign_id", "channel_id", name="uq_mailing_campaign_channel"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("mailing_campaigns.id", ondelete="CASCADE"), index=True
    )
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pause_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    campaign: Mapped[MailingCampaign] = relationship(back_populates="channels")
    channel: Mapped[Channel] = relationship()


class MailingRecipient(Base):
    __tablename__ = "mailing_recipients"
    __table_args__ = (
        UniqueConstraint(
            "campaign_id", "kind", "normalized", name="uq_mailing_recipient_campaign_kind_norm"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    campaign_id: Mapped[int] = mapped_column(
        ForeignKey("mailing_campaigns.id", ondelete="CASCADE"), index=True
    )
    raw: Mapped[str] = mapped_column(String(255))
    normalized: Mapped[str] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(16), default=MailingRecipientKind.UNKNOWN.value)
    status: Mapped[str] = mapped_column(
        String(16), default=MailingRecipientStatus.PENDING.value, index=True
    )
    channel_id: Mapped[int | None] = mapped_column(ForeignKey("channels.id"), nullable=True)
    peer_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    peer_contact_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    peer_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    peer_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    campaign: Mapped[MailingCampaign] = relationship(back_populates="recipients")
    channel: Mapped[Channel | None] = relationship()


class PushSubscription(Base):
    """Browser Web Push subscription (one device / browser profile)."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("endpoint", name="uq_push_subscriptions_endpoint"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(Text)
    auth: Mapped[str] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship()


class SystemNews(Base):
    """Company-wide announcement shown in the notification bell."""

    __tablename__ = "system_news"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    reads: Mapped[list["SystemNewsRead"]] = relationship(
        back_populates="news", cascade="all, delete-orphan"
    )


class SystemNewsRead(Base):
    """Per-user read receipt for system news."""

    __tablename__ = "system_news_reads"
    __table_args__ = (
        UniqueConstraint("user_id", "news_id", name="uq_system_news_read_user_news"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    news_id: Mapped[int] = mapped_column(
        ForeignKey("system_news.id", ondelete="CASCADE"), index=True
    )
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship()
    news: Mapped[SystemNews] = relationship(back_populates="reads")


class Contact(Base):
    """Phone-centric CRM contact for outbound calls / messenger start."""

    __tablename__ = "contacts"
    __table_args__ = (Index("ix_contacts_phone", "phone"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default=ContactStatus.NEW.value, index=True)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    last_outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    assignee: Mapped[User | None] = relationship(
        back_populates="assigned_contacts",
        foreign_keys=[assignee_id],
    )
    department: Mapped["Department | None"] = relationship()
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    comments: Mapped[list["ContactComment"]] = relationship(
        back_populates="contact",
        cascade="all, delete-orphan",
        order_by="ContactComment.created_at",
    )
    call_results: Mapped[list["ContactCallResult"]] = relationship(
        back_populates="contact",
        cascade="all, delete-orphan",
        order_by="ContactCallResult.id",
    )
    appeals: Mapped[list["Appeal"]] = relationship(
        back_populates="contact",
        foreign_keys="Appeal.contact_id",
    )


class ContactComment(Base):
    __tablename__ = "contact_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    contact: Mapped[Contact] = relationship(back_populates="comments")
    author: Mapped[User] = relationship()


class ContactCallResult(Base):
    """Outcome of a SIP/phone call attempt on a contact."""

    __tablename__ = "contact_call_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    outcome: Mapped[str] = mapped_column(String(32), index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    contact: Mapped[Contact] = relationship(back_populates="call_results")
    author: Mapped[User] = relationship()


class FleetSyncState(Base):
    """Singleton row for Yandex Fleet integration settings + last sync result."""

    __tablename__ = "fleet_sync_state"

    id: Mapped[int] = mapped_column(primary_key=True)  # always 1
    # Credentials: DB overrides env when set. api_key stored encrypted.
    client_id: Mapped[str] = mapped_column(String(255), default="")
    park_id: Mapped[str] = mapped_column(String(64), default="")
    api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    interval_sec: Mapped[int] = mapped_column(Integer, default=3600)
    work_statuses: Mapped[str] = mapped_column(String(128), default="working,not_working")
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_fetched: Mapped[int] = mapped_column(Integer, default=0)
    last_created: Mapped[int] = mapped_column(Integer, default=0)
    last_updated: Mapped[int] = mapped_column(Integer, default=0)
    last_skipped: Mapped[int] = mapped_column(Integer, default=0)
    last_purged: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DispatcherRuleGroup(Base):
    """Folder for dispatcher automation rules (HelpdeskEddy-style)."""

    __tablename__ = "dispatcher_rule_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    rules: Mapped[list["DispatcherRule"]] = relationship(
        back_populates="group",
        cascade="all, delete-orphan",
        order_by="DispatcherRule.sort_order",
    )


class DispatcherRule(Base):
    """Event → conditions → actions automation rule."""

    __tablename__ = "dispatcher_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(
        ForeignKey("dispatcher_rule_groups.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    # e.g. "appeal.opened"
    trigger: Mapped[str] = mapped_column(String(64), index=True)
    # JSON list of {field, op, value}
    conditions_json: Mapped[str] = mapped_column(Text, default="[]")
    # JSON list of {type, ...} e.g. {type: send_reply, text: "..."}
    actions_json: Mapped[str] = mapped_column(Text, default="[]")
    last_applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    group: Mapped[DispatcherRuleGroup] = relationship(back_populates="rules")
    runs: Mapped[list["DispatcherRuleRun"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan"
    )


class DispatcherRuleRun(Base):
    """Idempotency: one successful application of a rule per appeal (or dialog)."""

    __tablename__ = "dispatcher_rule_runs"
    __table_args__ = (
        UniqueConstraint("rule_id", "appeal_id", name="uq_dispatcher_rule_appeal"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(
        ForeignKey("dispatcher_rules.id", ondelete="CASCADE"), index=True
    )
    appeal_id: Mapped[int] = mapped_column(
        ForeignKey("appeals.id", ondelete="CASCADE"), index=True
    )
    dialog_id: Mapped[int | None] = mapped_column(
        ForeignKey("dialogs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    rule: Mapped[DispatcherRule] = relationship(back_populates="runs")


class AiAgentMode(StrEnum):
    ASSIST = "assist"
    HYBRID = "hybrid"
    AUTO = "auto"


class AiSuggestionStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EDITED = "edited"
    REJECTED = "rejected"
    AUTO_SENT = "auto_sent"


class AiLearningStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class AiGlobalSettings(Base):
    """Singleton (id=1) install-wide AI / GigaChat settings — edited in UI, not .env."""

    __tablename__ = "ai_global_settings"

    id: Mapped[int] = mapped_column(primary_key=True)  # always 1
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    client_id: Mapped[str] = mapped_column(String(255), default="")
    client_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[str] = mapped_column(String(128), default="GIGACHAT_API_PERS")
    auth_url: Mapped[str] = mapped_column(
        String(512), default="https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    )
    api_base: Mapped[str] = mapped_column(
        String(512), default="https://gigachat.devices.sberbank.ru/api/v1"
    )
    default_model: Mapped[str] = mapped_column(String(128), default="GigaChat")
    verify_ssl: Mapped[bool] = mapped_column(Boolean, default=True)
    # Generation params (Sber GigaChat prompt-engineering)
    temperature: Mapped[str] = mapped_column(String(16), default="0.3")  # stored as str for simplicity
    max_tokens: Mapped[int] = mapped_column(Integer, default=512)
    repetition_penalty: Mapped[str] = mapped_column(String(16), default="1.0")
    max_reply_words: Mapped[int] = mapped_column(Integer, default=150)
    require_rag_for_auto: Mapped[bool] = mapped_column(Boolean, default=True)
    use_kb_articles: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AiDepartmentProfile(Base):
    """Per-department AI behaviour (one module, many channels via dialog.department_id)."""

    __tablename__ = "ai_department_profiles"
    __table_args__ = (UniqueConstraint("department_id", name="uq_ai_department_profile"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), index=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mode: Mapped[str] = mapped_column(String(16), default=AiAgentMode.HYBRID.value)
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    auto_confidence_min: Mapped[int] = mapped_column(Integer, default=55)  # 0–100
    max_auto_replies_per_dialog: Mapped[int] = mapped_column(Integer, default=10)
    gigachat_model: Mapped[str] = mapped_column(String(128), default="GigaChat")
    primary_intents: Mapped[str] = mapped_column(
        Text,
        default="faq,status,hours,greeting,thanks,objection",
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    department: Mapped["Department"] = relationship()


class AiSuggestion(Base):
    __tablename__ = "ai_suggestions"
    __table_args__ = (
        Index("ix_ai_suggestions_dialog_status", "dialog_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    dialog_id: Mapped[int] = mapped_column(ForeignKey("dialogs.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default=AiSuggestionStatus.PENDING.value)
    draft_text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[int] = mapped_column(Integer, default=0)  # 0–100
    intent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Категория обращения по ТЗ (car, no_orders, payouts…), NULL у старых записей.
    category: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    needs_human: Mapped[bool] = mapped_column(Boolean, default=True)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    raw_response_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_sent_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    dialog: Mapped["Dialog"] = relationship(foreign_keys=[dialog_id])
    message: Mapped["ChatMessage"] = relationship(foreign_keys=[message_id])


class AiLearningExample(Base):
    __tablename__ = "ai_learning_examples"

    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(
        ForeignKey("departments.id", ondelete="CASCADE"), index=True
    )
    dialog_id: Mapped[int | None] = mapped_column(
        ForeignKey("dialogs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    suggestion_id: Mapped[int | None] = mapped_column(
        ForeignKey("ai_suggestions.id", ondelete="SET NULL"), nullable=True
    )
    user_question: Mapped[str] = mapped_column(Text, default="")
    operator_answer: Mapped[str] = mapped_column(Text, default="")
    # learned — из переписки операторов; manual — вручную в «Базе ответов».
    source: Mapped[str] = mapped_column(String(16), default="learned", index=True)
    quality: Mapped[str] = mapped_column(String(16), default="accepted")  # accepted|edited
    status: Mapped[str] = mapped_column(
        String(16), default=AiLearningStatus.PENDING_REVIEW.value, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    department: Mapped["Department"] = relationship()


class KnowledgeFolder(Base):
    """Nested folder node for the operator knowledge base."""

    __tablename__ = "kb_folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("kb_folders.id", ondelete="CASCADE"), nullable=True, index=True
    )
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(255), default="")
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    parent: Mapped["KnowledgeFolder | None"] = relationship(
        remote_side="KnowledgeFolder.id",
        back_populates="children",
    )
    children: Mapped[list["KnowledgeFolder"]] = relationship(
        back_populates="parent",
        cascade="all, delete-orphan",
    )
    articles: Mapped[list["KnowledgeArticle"]] = relationship(
        back_populates="folder",
        cascade="all, delete-orphan",
    )


class KnowledgeArticle(Base):
    """Article leaf inside a knowledge folder."""

    __tablename__ = "kb_articles"
    __table_args__ = (UniqueConstraint("slug", name="uq_kb_articles_slug"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    folder_id: Mapped[int] = mapped_column(
        ForeignKey("kb_folders.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(255), default="")
    slug: Mapped[str] = mapped_column(String(255), index=True)
    body_html: Mapped[str] = mapped_column(Text, default="")
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    folder: Mapped[KnowledgeFolder] = relationship(back_populates="articles")
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    updated_by: Mapped[User | None] = relationship(foreign_keys=[updated_by_id])
