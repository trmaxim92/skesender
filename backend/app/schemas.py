from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models import (
    AppealStatus,
    AttachmentKind,
    ChannelStatus,
    ChannelTransport,
    MessageDirection,
    MessageStatus,
    Role,
    TemplateKind,
)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    email: str = Field(min_length=3)
    password: str


class MeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    presence_status_id: int | None = None
    send_mode: Literal["ctrl_enter", "enter", "button"] | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=255)
    new_password: str = Field(min_length=6, max_length=255)


class PresenceStatusOut(BaseModel):
    id: int
    name: str
    slug: str
    color: str
    sort_order: int
    is_system: bool
    is_active: bool
    participates_in_routing: bool
    can_write_chats: bool
    on_duty: bool

    model_config = {"from_attributes": True}


class PresenceStatusCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    color: str = Field(default="#9ca3af", min_length=4, max_length=16)
    sort_order: int = 0
    participates_in_routing: bool = False
    can_write_chats: bool = True
    on_duty: bool = True
    is_active: bool = True


class PresenceStatusUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    color: str | None = Field(default=None, min_length=4, max_length=16)
    sort_order: int | None = None
    participates_in_routing: bool | None = None
    can_write_chats: bool | None = None
    on_duty: bool | None = None
    is_active: bool | None = None


class AppealStatusDefOut(BaseModel):
    id: int
    name: str
    slug: str
    color: str
    sort_order: int
    is_system: bool
    is_active: bool
    is_terminal: bool
    needs_callback: bool
    counts_as_open: bool

    model_config = {"from_attributes": True}


class AppealStatusDefCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    color: str = Field(default="#9ca3af", min_length=4, max_length=16)
    sort_order: int = 0
    is_terminal: bool = False
    needs_callback: bool = False
    counts_as_open: bool = True
    is_active: bool = True


class AppealStatusDefUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    color: str | None = Field(default=None, min_length=4, max_length=16)
    sort_order: int | None = None
    is_terminal: bool | None = None
    needs_callback: bool | None = None
    counts_as_open: bool | None = None
    is_active: bool | None = None


class PresenceEmployeeOut(BaseModel):
    id: int
    name: str
    email: str
    role_name: str | None = None
    department_ids: list[int] = []
    is_active: bool = True
    presence_status: PresenceStatusOut | None = None


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    is_active: bool = True
    access_role_id: int | None = None
    role_name: str | None = None
    permissions: list[str] = []
    all_departments: bool = False
    department_ids: list[int] = []
    presence_status_id: int | None = None
    presence_status: PresenceStatusOut | None = None
    can_write_chats: bool = True
    send_mode: Literal["ctrl_enter", "enter", "button"] = "ctrl_enter"

    model_config = {"from_attributes": True}


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=3)
    name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=4, max_length=128)
    role: Role | None = None
    access_role_id: int | None = None


class UserUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    role: Role | None = None
    access_role_id: int | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=4, max_length=128)


class AccessRoleOut(BaseModel):
    id: int
    name: str
    slug: str
    is_system: bool
    all_departments: bool
    own_only: bool = False
    permissions: list[str] = []
    department_ids: list[int] = []
    users_count: int = 0
    created_at: datetime

    model_config = {"from_attributes": True}


class AccessRoleCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    permissions: list[str] = []
    all_departments: bool = True
    own_only: bool = False
    department_ids: list[int] = []


class AccessRoleUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    permissions: list[str] | None = None
    all_departments: bool | None = None
    own_only: bool | None = None
    department_ids: list[int] | None = None


class PermissionCatalogItem(BaseModel):
    code: str
    label: str
    group: str = "section"


class ChannelOut(BaseModel):
    id: int
    name: str
    transport: ChannelTransport
    status: ChannelStatus
    identity: str
    external_id: str | None = None
    connected_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    has_credentials: bool = False
    department_id: int | None = None
    department_name: str | None = None
    public_key: str | None = None

    model_config = {"from_attributes": True}


class ChannelEventOut(BaseModel):
    id: int
    channel_id: int
    channel_name: str | None = None
    transport: ChannelTransport | None = None
    level: str
    kind: str
    message: str
    detail: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ChannelUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    department_id: int | None = None
    status: ChannelStatus | None = None


class MaxBotConnectRequest(BaseModel):
    token: str = Field(min_length=10)
    name: str | None = None
    department_id: int | None = None


class TelegramConnectRequest(BaseModel):
    token: str = Field(min_length=10)
    name: str | None = None
    department_id: int | None = None


class AvitoConnectRequest(BaseModel):
    """Avito Business API application keys (one pair per Avito account)."""

    client_id: str = Field(min_length=3, max_length=200)
    client_secret: str = Field(min_length=3, max_length=200)
    # Optional: skip /core/v1/accounts/self when the scope is unavailable.
    user_id: str | None = Field(default=None, max_length=64)
    name: str | None = None
    department_id: int | None = None


class WebchatConnectRequest(BaseModel):
    name: str | None = None
    department_id: int | None = None
    allowed_origins: list[str] = Field(default_factory=list)


class ChannelConnectResult(BaseModel):
    channel: ChannelOut
    bot: dict | None = None


class ChannelTestRequest(BaseModel):
    """Optional: clear Max webhook subscriptions that block long-poll."""

    clear_webhooks: bool = True


class ChannelTestResult(BaseModel):
    ok: bool
    transport: str
    identity: str | None = None
    bot: dict | None = None
    poller_running: bool = False
    poll_marker: int | None = None
    updates_pending: int = 0
    update_types: list[str] = []
    webhook_subscriptions: list[str] = []
    webhooks_cleared: list[str] = []
    hint: str | None = None
    error: str | None = None
    last_error: str | None = None


class MaxQrStartRequest(BaseModel):
    name: str | None = None
    department_id: int | None = None
    # Optional SOCKS/HTTP proxy for Telegram · аккаунт (ignored by MAX QR).
    proxy: str | None = None


class MaxQrStartResponse(BaseModel):
    channel: ChannelOut
    qr_url: str
    status: str


class MaxQrStatusResponse(BaseModel):
    channel_id: int
    status: str
    qr_url: str | None = None
    identity: str | None = None
    hint: str | None = None
    error: str | None = None
    channel: ChannelOut | None = None


class MaxQr2FARequest(BaseModel):
    password: str = Field(min_length=1)


class DialogOut(BaseModel):
    id: int
    channel_id: int
    contact_name: str
    contact_phone: str | None = None
    contact_username: str | None = None
    contact_avatar_url: str | None = None
    last_message: str
    last_at: datetime
    last_direction: MessageDirection | None = None
    last_status: MessageStatus | None = None
    unread: int
    assignee_id: int | None = None
    transport: ChannelTransport | None = None
    appeal_id: int | None = None
    appeal_number: int | None = None
    appeal_status: AppealStatus | None = None
    department_id: int | None = None

    model_config = {"from_attributes": True}


class DialogsPageOut(BaseModel):
    items: list[DialogOut]
    has_more: bool
    limit: int
    offset: int


class DialogCloseBatchRequest(BaseModel):
    dialog_ids: list[int] = Field(min_length=1, max_length=200)
    with_reply: bool = False


class DialogCloseBatchSkipped(BaseModel):
    id: int
    reason: str


class DialogCloseBatchResult(BaseModel):
    closed: int = 0
    skipped: list[DialogCloseBatchSkipped] = []


class UnreadSummaryOut(BaseModel):
    new: int = 0
    mine: int = 0
    others: int = 0


class AppealOut(BaseModel):
    id: int
    dialog_id: int | None = None
    contact_id: int | None = None
    number: int
    status: AppealStatus
    status_id: int | None = None
    status_def: AppealStatusDefOut | None = None
    opened_at: datetime
    closed_at: datetime | None = None
    closed_by_id: int | None = None
    closed_by_name: str | None = None

    model_config = {"from_attributes": True}


class AppealListItemOut(BaseModel):
    id: int
    dialog_id: int
    number: int
    status: AppealStatus
    opened_at: datetime
    closed_at: datetime | None = None
    closed_by_id: int | None = None
    closed_by_name: str | None = None
    contact_name: str
    contact_username: str | None = None
    contact_external_id: str | None = None
    contact_avatar_url: str | None = None
    channel_id: int
    channel_name: str | None = None
    transport: ChannelTransport | None = None
    assignee_id: int | None = None
    assignee_name: str | None = None
    last_message: str = ""
    last_at: datetime


class AppealListOut(BaseModel):
    items: list[AppealListItemOut]
    total: int
    limit: int
    offset: int


class AppealBatchRequest(BaseModel):
    appeal_ids: list[int] = Field(min_length=1, max_length=200)


class AppealBatchSkipped(BaseModel):
    id: int
    reason: str


class AppealBatchResult(BaseModel):
    processed: int = 0
    skipped: list[AppealBatchSkipped] = []


class AppealDetailOut(AppealListItemOut):
    """Single appeal for the dedicated history screen."""

    current_appeal_id: int | None = None
    current_appeal_status: AppealStatus | None = None
    can_open_in_chats: bool = False


class ClientCardOut(BaseModel):
    contact_name: str
    contact_username: str | None = None
    contact_avatar_url: str | None = None
    contact_external_id: str | None = None
    contact_phone: str | None = None
    channel_id: int
    transport: ChannelTransport | None = None
    channel_name: str | None = None
    dialog_created_at: datetime
    appeals_count: int
    assignee_id: int | None = None
    assignee_name: str | None = None
    department_id: int | None = None


class FieldDefinitionOut(BaseModel):
    id: int
    scope: str
    department_id: int | None = None
    key: str
    label: str
    field_type: str
    options: list[str] = []
    required: bool = False
    sort_order: int = 0
    is_system: bool = False
    is_active: bool = True

    model_config = {"from_attributes": True}


class FieldDefinitionCreateRequest(BaseModel):
    scope: str = Field(pattern="^(client|appeal)$")
    department_id: int | None = None
    key: str | None = Field(default=None, max_length=64)
    label: str = Field(min_length=1, max_length=255)
    field_type: str = Field(
        default="text",
        pattern="^(text|textarea|number|phone|select|date|bool|link)$",
    )
    options: list[str] = []
    required: bool = False
    sort_order: int = 0


class FieldDefinitionUpdateRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=255)
    field_type: str | None = Field(
        default=None,
        pattern="^(text|textarea|number|phone|select|date|bool|link)$",
    )
    options: list[str] | None = None
    required: bool | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class FieldValueItem(BaseModel):
    key: str
    value: str = ""


class ClientFieldsUpdateRequest(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    external_id: str | None = None
    values: list[FieldValueItem] = []


class AppealFieldsUpdateRequest(BaseModel):
    values: list[FieldValueItem] = []


class DialogSidebarOut(BaseModel):
    client: ClientCardOut
    current_appeal: AppealOut | None = None
    appeals: list[AppealOut] = []
    client_fields: list[FieldDefinitionOut] = []
    appeal_fields: list[FieldDefinitionOut] = []
    client_values: dict[str, str] = {}
    appeal_values: dict[str, str] = {}


class DepartmentOut(BaseModel):
    id: int
    name: str
    slug: str
    is_active: bool
    member_ids: list[int] = []
    channel_count: int = 0
    created_at: datetime

    model_config = {"from_attributes": True}


class DepartmentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    member_ids: list[int] = []


class DepartmentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    is_active: bool | None = None
    member_ids: list[int] | None = None


class AssignDialogRequest(BaseModel):
    assignee_id: int | None = None


class AttachmentOut(BaseModel):
    id: int
    kind: AttachmentKind
    file_name: str
    mime_type: str | None = None
    size_bytes: int | None = None
    url: str

    model_config = {"from_attributes": True}


class ReplyPreview(BaseModel):
    id: int
    text: str
    direction: MessageDirection
    operator_name: str | None = None


class MessageOut(BaseModel):
    id: int
    dialog_id: int
    direction: MessageDirection
    text: str
    status: MessageStatus
    delivery_error: str | None = None
    operator_name: str | None = None
    created_at: datetime
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    is_internal: bool = False
    is_ai: bool = False
    appeal_id: int | None = None
    attachments: list[AttachmentOut] = []
    reply_to: ReplyPreview | None = None

    model_config = {"from_attributes": True}


class MessagesPageOut(BaseModel):
    items: list[MessageOut]
    has_more: bool


class EditMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class CreateNoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    appeal_id: int | None = None


class SendMessageRequest(BaseModel):
    text: str = Field(default="", max_length=4000)


class StartChatRequest(BaseModel):
    channel_id: int
    recipient: str = Field(min_length=1, max_length=256)
    text: str = Field(min_length=1, max_length=4000)


class StartChatOut(BaseModel):
    dialog: DialogOut
    message: MessageOut


WEBHOOK_EVENT_TYPES = (
    "message.created",
    "dialog.updated",
    "dialog.assigned",
    "channel.status",
)


class TemplateCategoryOut(BaseModel):
    id: int
    name: str
    icon: str | None = None
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TemplateCategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int = 0


class TemplateCategoryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int | None = None


class TemplateAttachmentOut(BaseModel):
    id: int
    file_name: str
    mime_type: str | None = None
    sort_order: int = 0


class TemplateOut(BaseModel):
    id: int
    name: str
    body: str
    transport: str
    kind: TemplateKind = TemplateKind.GENERAL
    category_id: int | None = None
    category_name: str | None = None
    media_kind: str | None = None
    media_name: str | None = None
    mime_type: str | None = None
    has_media: bool = False
    media_count: int = 0
    attachments: list[TemplateAttachmentOut] = []
    created_by_id: int | None = None
    is_mine: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TemplateCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    body: str = Field(default="", max_length=8000)
    transport: str = "all"
    kind: TemplateKind = TemplateKind.GENERAL
    category_id: int | None = None


class TemplateUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    body: str | None = Field(default=None, max_length=8000)
    transport: str | None = None
    kind: TemplateKind | None = None
    category_id: int | None = None


class WebhookOut(BaseModel):
    id: int
    url: str
    events: list[str]
    active: bool
    has_secret: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


class WebhookCreateRequest(BaseModel):
    url: str = Field(min_length=8, max_length=1024)
    events: list[str] = Field(min_length=1)
    secret: str | None = Field(default=None, max_length=255)


class WebhookUpdateRequest(BaseModel):
    url: str | None = Field(default=None, min_length=8, max_length=1024)
    events: list[str] | None = None
    active: bool | None = None
    secret: str | None = Field(default=None, max_length=255)


class MailingTemplateOut(BaseModel):
    id: int
    name: str
    body: str
    media_kind: str | None = None
    media_name: str | None = None
    mime_type: str | None = None
    has_media: bool = False
    created_at: datetime
    updated_at: datetime


class MailingCampaignChannelOut(BaseModel):
    channel_id: int
    channel_name: str | None = None
    transport: str | None = None
    identity: str | None = None
    paused_until: datetime | None = None
    pause_reason: str | None = None


class MailingRecipientOut(BaseModel):
    id: int
    raw: str
    normalized: str
    kind: str
    status: str
    channel_id: int | None = None
    error: str | None = None
    sent_at: datetime | None = None


class MailingCampaignOut(BaseModel):
    id: int
    name: str
    template_id: int
    template_name: str | None = None
    status: str
    delay_sec: int
    max_per_hour: int = 30
    max_per_day: int = 150
    fail_pause_pct: int = 40
    quiet_start_hour: int | None = None
    quiet_end_hour: int | None = None
    write_to_crm: bool = True
    total: int
    sent: int
    failed: int
    channels: list[MailingCampaignChannelOut] = []
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class MailingCampaignDetailOut(MailingCampaignOut):
    recipients: list[MailingRecipientOut] = []
    recipients_total: int = 0


class MailingCampaignCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    template_id: int
    channel_ids: list[int] = Field(min_length=1)
    delay_sec: int = Field(default=15, ge=1, le=300)
    max_per_hour: int = Field(default=30, ge=0, le=500)
    max_per_day: int = Field(default=150, ge=0, le=5000)
    fail_pause_pct: int = Field(default=40, ge=0, le=100)
    quiet_start_hour: int | None = Field(default=None, ge=0, le=23)
    quiet_end_hour: int | None = Field(default=None, ge=0, le=23)
    write_to_crm: bool = True
    # "manual" — список из recipients_text; "dialogs" — все существующие диалоги
    # выбранных каналов (кто уже писал; для Авито это единственный способ).
    recipients_mode: Literal["manual", "dialogs"] = "manual"
    recipients_text: str = Field(default="", max_length=2_000_000)



class WidgetSessionRequest(BaseModel):
    public_key: str = Field(min_length=8, max_length=128)
    visitor_id: str | None = Field(default=None, max_length=64)
    # Server-issued proof of ownership for visitor_id (prevents session hijack).
    visitor_secret: str | None = Field(default=None, max_length=128)
    contact_name: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=64)


class WidgetSessionOut(BaseModel):
    visitor_token: str
    visitor_id: str
    visitor_secret: str
    dialog_id: int
    channel_name: str
    channel_online: bool


class WidgetMessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class WidgetMessageOut(BaseModel):
    id: int
    external_id: str | None = None
    direction: MessageDirection
    text: str
    created_at: datetime


class ContactCommentOut(BaseModel):
    id: int
    text: str
    author_id: int
    author_name: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ContactCallResultOut(BaseModel):
    id: int
    outcome: str
    note: str = ""
    author_id: int
    author_name: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ContactOut(BaseModel):
    id: int
    name: str
    phone: str
    status: str
    assignee_id: int | None = None
    assignee_name: str | None = None
    department_id: int | None = None
    created_by_id: int | None = None
    last_outcome: str | None = None
    last_outcome_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    comments: list[ContactCommentOut] = []
    call_results: list[ContactCallResultOut] = []
    # Same catalogs as chat sidebar (settings → client / appeal fields).
    client_fields: list[FieldDefinitionOut] = []
    client_values: dict[str, str] = {}
    appeal_fields: list[FieldDefinitionOut] = []
    appeal_values: dict[str, str] = {}
    current_appeal: AppealOut | None = None
    appeal_statuses: list[AppealStatusDefOut] = []

    model_config = {"from_attributes": True}


class ContactsPageOut(BaseModel):
    items: list[ContactOut]
    total: int
    limit: int
    offset: int


class ContactsSummaryOut(BaseModel):
    all: int = 0
    mine: int = 0
    callback: int = 0


class ContactCreateRequest(BaseModel):
    name: str = Field(default="", max_length=255)
    phone: str = Field(min_length=3, max_length=64)


class ContactUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, min_length=3, max_length=64)
    status: str | None = None


class ContactFieldsUpdateRequest(BaseModel):
    """Mirrors chat sidebar: client system fields + custom client/appeal values."""

    full_name: str | None = None
    phone: str | None = None
    external_id: str | None = None
    values: list[FieldValueItem] = []
    appeal_values: list[FieldValueItem] = []
    department_id: int | None = None


class ContactCommentCreateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ContactOutcomeRequest(BaseModel):
    outcome: str = Field(pattern="^(answered|no_answer|rejected|agreed|callback)$")
    note: str = Field(default="", max_length=2000)


class ContactAppealStatusRequest(BaseModel):
    status_id: int = Field(ge=1)


class ContactMessageRequest(BaseModel):
    channel_id: int
    text: str = Field(min_length=1, max_length=4000)


class ContactImportResult(BaseModel):
    created: int
    skipped: int
    errors: list[str] = []


class ContactFleetSyncResult(BaseModel):
    fetched: int
    created: int
    updated: int
    skipped: int
    purged: int = 0
    errors: list[str] = []


class FleetSyncResultOut(BaseModel):
    fetched: int
    created: int
    updated: int
    skipped: int
    purged: int = 0
    errors: list[str] = []


class FleetSettingsUpdateRequest(BaseModel):
    sync_enabled: bool | None = None
    interval_sec: int | None = Field(default=None, ge=60, le=86400 * 7)
    work_statuses: str | None = Field(default=None, max_length=128)
    client_id: str | None = Field(default=None, max_length=255)
    park_id: str | None = Field(default=None, max_length=64)
    api_key: str | None = Field(default=None, max_length=512)


class FleetStatusOut(BaseModel):
    configured: bool
    client_id: str = ""
    park_id: str = ""
    api_key_masked: str = ""
    has_api_key: bool = False
    credentials_source: str = "none"
    sync_enabled: bool = True
    interval_sec: int = 3600
    work_statuses: str = "working,not_working"
    last_started_at: datetime | None = None
    last_finished_at: datetime | None = None
    last_ok: bool | None = None
    last_fetched: int = 0
    last_created: int = 0
    last_updated: int = 0
    last_skipped: int = 0
    last_purged: int = 0
    last_error: str = ""



class ContactClaimBatchRequest(BaseModel):
    contact_ids: list[int] = Field(min_length=1, max_length=200)


class ContactClaimSkipped(BaseModel):
    id: int
    reason: str


class ContactClaimBatchResult(BaseModel):
    claimed: list[ContactOut] = []
    skipped: list[ContactClaimSkipped] = []


# --- In-app notification bell (system news + future kinds) ---


class NotificationOut(BaseModel):
    """Unified bell item. id is stable string e.g. news:12 for future mixed kinds."""

    id: str
    kind: Literal["system_news"] = "system_news"
    title: str
    body: str
    created_at: datetime
    read: bool = False
    link: str | None = None


class NotificationsPageOut(BaseModel):
    items: list[NotificationOut]
    unread_count: int


class NotificationsReadRequest(BaseModel):
    """Mark specific ids, or all when ids is null/empty."""

    ids: list[str] | None = None


class SystemNewsCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=8000)
    send_push: bool = True


class SystemNewsOut(BaseModel):
    id: int
    title: str
    body: str
    created_at: datetime
    published_at: datetime
    created_by_id: int | None = None
    created_by_name: str | None = None
    read_count: int = 0


# --- Dispatcher ---


class DispatcherConditionIn(BaseModel):
    field: Literal["channel_id", "department_id", "transport"]
    op: Literal["eq", "in", "neq"] = "eq"
    value: Any


class DispatcherActionIn(BaseModel):
    type: Literal["send_reply"]
    text: str = Field(default="", max_length=8000)


class DispatcherRuleGroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    active: bool = True
    sort_order: int = 0


class DispatcherRuleGroupOut(BaseModel):
    id: int
    name: str
    active: bool
    sort_order: int
    rules_count: int = 0
    created_at: datetime
    updated_at: datetime


class DispatcherRuleIn(BaseModel):
    group_id: int
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)
    active: bool = True
    sort_order: int = 0
    trigger: Literal["appeal.opened"] = "appeal.opened"
    conditions: list[DispatcherConditionIn] = Field(default_factory=list)
    actions: list[DispatcherActionIn] = Field(default_factory=list)


class DispatcherRuleOut(BaseModel):
    id: int
    group_id: int
    name: str
    description: str
    active: bool
    sort_order: int
    trigger: str
    conditions: list[DispatcherConditionIn]
    actions: list[DispatcherActionIn]
    last_applied_at: datetime | None = None
    created_at: datetime
    updated_at: datetime

# --- Knowledge base ---


class KbArticleSummaryOut(BaseModel):
    id: int
    folder_id: int
    title: str
    slug: str
    is_published: bool = True
    updated_at: datetime


class KbFolderNodeOut(BaseModel):
    id: int
    parent_id: int | None = None
    department_id: int | None = None
    title: str
    icon: str | None = None
    sort_order: int = 0
    articles: list[KbArticleSummaryOut] = []
    children: list["KbFolderNodeOut"] = []


class KbTreeOut(BaseModel):
    folders: list[KbFolderNodeOut]


class KbArticleOut(BaseModel):
    id: int
    folder_id: int
    title: str
    slug: str
    body_html: str
    is_published: bool = True
    created_by_id: int | None = None
    created_by_name: str | None = None
    updated_by_id: int | None = None
    updated_by_name: str | None = None
    created_at: datetime
    updated_at: datetime


class KbFolderCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    parent_id: int | None = None
    department_id: int | None = None
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int = 0


class KbFolderUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: int | None = None
    department_id: int | None = None
    icon: str | None = Field(default=None, max_length=64)
    sort_order: int | None = None


class KbFolderReorderItem(BaseModel):
    id: int
    parent_id: int | None = None
    sort_order: int = 0


class KbFolderReorderRequest(BaseModel):
    items: list[KbFolderReorderItem] = Field(min_length=1)


class KbArticleCreateRequest(BaseModel):
    folder_id: int
    title: str = Field(min_length=1, max_length=255)
    body_html: str = ""
    is_published: bool = True


class KbArticleUpdateRequest(BaseModel):
    folder_id: int | None = None
    title: str | None = Field(default=None, min_length=1, max_length=255)
    body_html: str | None = None
    is_published: bool | None = None


class KbSearchHitOut(BaseModel):
    id: int
    folder_id: int
    title: str
    snippet: str = ""
    is_published: bool = True
    updated_at: datetime


class KbSearchOut(BaseModel):
    items: list[KbSearchHitOut] = []


class KbImageOut(BaseModel):
    url: str
    file_name: str


# --- AI module ---


class AiProfileOut(BaseModel):
    id: int | None = None
    department_id: int
    enabled: bool = False
    mode: str = "hybrid"
    system_prompt: str = ""
    auto_confidence_min: int = 75
    max_auto_replies_per_dialog: int = 10
    gigachat_model: str = "GigaChat"
    primary_intents: str = "faq,status,hours,greeting,thanks,objection"

    model_config = {"from_attributes": True}


class AiProfileUpdateRequest(BaseModel):
    enabled: bool | None = None
    mode: str | None = None
    system_prompt: str | None = None
    auto_confidence_min: int | None = Field(default=None, ge=0, le=100)
    max_auto_replies_per_dialog: int | None = Field(default=None, ge=0, le=50)
    gigachat_model: str | None = None
    primary_intents: str | None = None


class AiSuggestionOut(BaseModel):
    id: int
    dialog_id: int
    message_id: int
    department_id: int | None = None
    status: str
    draft_text: str
    confidence: int = 0
    intent: str | None = None
    category: str | None = None
    needs_human: bool = True
    sources_json: str = "[]"
    auto_sent_message_id: int | None = None
    created_at: datetime
    resolved_at: datetime | None = None

    model_config = {"from_attributes": True}


class AiSuggestionActionRequest(BaseModel):
    edited_text: str | None = Field(default=None, max_length=4000)


class AiLearningExampleOut(BaseModel):
    id: int
    department_id: int
    dialog_id: int | None = None
    suggestion_id: int | None = None
    user_question: str
    operator_answer: str
    source: str = "learned"
    quality: str
    status: str
    created_at: datetime
    reviewed_at: datetime | None = None

    model_config = {"from_attributes": True}


class AiLearningReviewRequest(BaseModel):
    status: str = Field(description="approved | rejected")


class AiAnswerCreateRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    answer: str = Field(min_length=5, max_length=4000)


class AiAnswerUpdateRequest(BaseModel):
    question: str | None = Field(default=None, min_length=3, max_length=2000)
    answer: str | None = Field(default=None, min_length=5, max_length=4000)


class AiAnswersListOut(BaseModel):
    total: int
    items: list[AiLearningExampleOut]


class AiStatusOut(BaseModel):
    ai_enabled: bool
    gigachat_configured: bool
    gigachat_ping: dict | None = None


class AiGlobalSettingsOut(BaseModel):
    enabled: bool = False
    client_id: str = ""
    client_secret_set: bool = False
    scope: str = "GIGACHAT_API_PERS"
    auth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    api_base: str = "https://gigachat.devices.sberbank.ru/api/v1"
    default_model: str = "GigaChat"
    verify_ssl: bool = True
    temperature: float = 0.3
    max_tokens: int = 512
    repetition_penalty: float = 1.0
    max_reply_words: int = 150
    require_rag_for_auto: bool = True
    use_kb_articles: bool = True
    updated_at: datetime | None = None


class AiGlobalSettingsUpdateRequest(BaseModel):
    enabled: bool | None = None
    client_id: str | None = None
    client_secret: str | None = Field(
        default=None,
        description="Leave empty to keep existing secret; set clear_secret to remove",
    )
    clear_secret: bool = False
    scope: str | None = None
    auth_url: str | None = None
    api_base: str | None = None
    default_model: str | None = None
    verify_ssl: bool | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=16, le=4096)
    repetition_penalty: float | None = Field(default=None, ge=0.1, le=2)
    max_reply_words: int | None = Field(default=None, ge=20, le=300)
    require_rag_for_auto: bool | None = None
    use_kb_articles: bool | None = None


class AiMetricsOut(BaseModel):
    department_id: int
    suggestions_total: int = 0
    pending: int = 0
    accepted: int = 0
    edited: int = 0
    rejected: int = 0
    auto_sent: int = 0
    learning_pending: int = 0
    learning_approved: int = 0

