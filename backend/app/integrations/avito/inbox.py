"""Ingest Avito Messenger webhook events into dialogs/messages."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.appeals import ensure_open_appeal, get_current_appeal
from app.config import get_settings
from app.dialogs import (
    bump_unread,
    clear_unread,
    format_contact_phone,
    get_or_create_dialog,
    try_insert_message,
)
from app.integrations.avito import client as avito_client
from app.integrations.avito.client import AvitoApiError
from app.integrations.base import IntegrationError
from app.integrations.credentials_cache import decrypt_cached
from app.models import (
    AttachmentKind,
    Channel,
    ChatMessage,
    Dialog,
    MessageAttachment,
    MessageDirection,
    MessageStatus,
    utcnow,
)
from app.realtime.publish import message_created_event
from app.security import decrypt_secret
from app.serializers import message_preview_text

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"(?:\+7|\b8)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}")
_TYPE_PREVIEW = {
    "image": "📷 Фото",
    "video": "🎬 Видео",
    "voice": "🎵 Голосовое",
    "file": "📎 Файл",
    "location": "📍 Геопозиция",
    "call": "📞 Звонок",
    "link": "🔗 Ссылка",
}


def channel_credentials(channel: Channel) -> dict[str, Any]:
    if not channel.credentials_enc:
        raise IntegrationError("У канала Avito нет сохранённых ключей")
    raw = decrypt_cached(channel.id, channel.credentials_enc, decrypt=decrypt_secret)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise IntegrationError("Ключи канала Avito повреждены") from exc
    if not isinstance(data, dict) or not data.get("client_id"):
        raise IntegrationError("Ключи канала Avito неполные")
    return data


def webhook_signature(channel_id: int) -> str:
    """Stable per-channel secret in the webhook URL (Avito has no HMAC)."""
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"avito-webhook:{channel_id}".encode(), hashlib.sha256).hexdigest()[:40]


def webhook_url(channel_id: int) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}/api/avito/webhook/{channel_id}/{webhook_signature(channel_id)}"


def _to_dt(value: Any) -> datetime:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str) and value.isdigit():
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    return utcnow()


def _find_phone(node: Any, depth: int = 0) -> str | None:
    if depth > 4:
        return None
    if isinstance(node, str):
        match = _PHONE_RE.search(node)
        return format_contact_phone(match.group(0)) if match else None
    if isinstance(node, dict):
        for key in ("phone", "phone_number", "phoneNumber"):
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                return format_contact_phone(value)
        for value in node.values():
            found = _find_phone(value, depth + 1)
            if found:
                return found
    if isinstance(node, list):
        for value in node:
            found = _find_phone(value, depth + 1)
            if found:
                return found
    return None


def _chat_contact(chat: dict[str, Any], self_id: str) -> dict[str, Any]:
    users = chat.get("users") if isinstance(chat.get("users"), list) else []
    client_user = None
    for user in users:
        if isinstance(user, dict) and str(user.get("id")) != str(self_id):
            client_user = user
            break
    name = ""
    avatar = None
    if isinstance(client_user, dict):
        name = str(client_user.get("name") or "").strip()
        raw_avatar = client_user.get("avatar")
        if isinstance(raw_avatar, dict):
            avatar = raw_avatar.get("url")
        elif isinstance(raw_avatar, str):
            avatar = raw_avatar
    context = chat.get("context") if isinstance(chat.get("context"), dict) else {}
    item = context.get("value") if isinstance(context.get("value"), dict) else {}
    item_title = str(item.get("title") or "").strip()
    if not name:
        name = item_title or f"Avito {chat.get('id')}"
    phone = _find_phone(chat)
    return {
        "name": name,
        "avatar": avatar,
        "phone": phone,
        "item_title": item_title,
        "item_id": item.get("id"),
    }


def _message_kind(value: dict[str, Any]) -> str:
    return str(value.get("type") or "text")


def _message_text(kind: str, content: dict[str, Any]) -> str:
    text = content.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    if kind in _TYPE_PREVIEW:
        return _TYPE_PREVIEW[kind]
    return ""


def _content_attachment(
    kind: str, content: dict[str, Any]
) -> tuple[str | None, str, str | None, str | None]:
    """Return (remote_url, attachment kind, file name, mime)."""
    node = content.get(kind) if isinstance(content.get(kind), dict) else {}
    url = node.get("url") if isinstance(node, dict) else None
    if not url and isinstance(node, dict) and isinstance(node.get("sizes"), dict):
        for candidate in node["sizes"].values():
            if isinstance(candidate, str) and candidate.startswith("http"):
                url = candidate
                break
    file_name = str(node.get("name") or "").strip() or None
    mime = node.get("mime_type") or node.get("mime")
    if kind == "image":
        return url, AttachmentKind.IMAGE.value, file_name or "photo.jpg", mime
    if kind == "video":
        return url, AttachmentKind.VIDEO.value, file_name or "video.mp4", mime
    if kind == "voice":
        return url, AttachmentKind.AUDIO.value, file_name or "voice.ogg", mime
    if kind == "file":
        return url, AttachmentKind.FILE.value, file_name or "file", mime
    return None, AttachmentKind.FILE.value, file_name, mime


async def _fetch_chat_meta(channel: Channel, chat_id: str) -> dict[str, Any]:
    try:
        creds = channel_credentials(channel)
        chat = await avito_client.get_chat(
            channel.id, creds, str(channel.external_id or ""), chat_id
        )
        return _chat_contact(chat, str(channel.external_id or ""))
    except (AvitoApiError, IntegrationError) as exc:
        logger.warning("Avito chat meta failed channel=%s chat=%s: %s", channel.id, chat_id, exc)
    return {"name": f"Avito {chat_id}", "avatar": None, "phone": None}


async def _appeal_id_for_message(
    session: AsyncSession,
    dialog: Dialog,
    direction: str,
) -> int | None:
    """Only inbound messages may open/reopen an appeal.

    Avito echoes our own outbound messages back through webhook/poller. Calling
    ``ensure_open_appeal`` on such an echo right after closing the appeal would
    open a new one and re-fire ``appeal.opened`` (duplicate greeting).
    """
    if direction == MessageDirection.IN.value:
        return (await ensure_open_appeal(session, dialog)).id
    current = await get_current_appeal(session, dialog)
    return current.id if current is not None else None


async def ingest_message(
    session: AsyncSession,
    channel: Channel,
    value: dict[str, Any],
    *,
    fetch_chat: bool = False,
) -> ChatMessage | None:
    chat_id = str(value.get("chat_id") or value.get("chatId") or "").strip()
    provider_message_id = value.get("id")
    if not chat_id or provider_message_id is None:
        return None
    external_id = f"{chat_id}:{provider_message_id}"

    author_id = value.get("author_id") or value.get("authorId")
    self_id = str(channel.external_id or "")
    direction = (
        MessageDirection.OUT.value
        if author_id is not None and str(author_id) == self_id
        else MessageDirection.IN.value
    )

    result = await session.execute(
        select(Dialog).where(
            Dialog.channel_id == channel.id,
            Dialog.external_chat_id == chat_id,
        )
    )
    dialog = result.scalar_one_or_none()
    if dialog is None:
        meta = (
            await _fetch_chat_meta(channel, chat_id)
            if fetch_chat
            else {"name": f"Avito {chat_id}", "avatar": None, "phone": None}
        )
        dialog = await get_or_create_dialog(
            session,
            channel=channel,
            external_chat_id=chat_id,
            contact_external_id=str(author_id) if author_id is not None else chat_id,
            contact_name=meta.get("name") or f"Avito {chat_id}",
            contact_username=None,
            contact_avatar_url=meta.get("avatar"),
            contact_phone=meta.get("phone"),
        )
    else:
        phone = _find_phone(value)
        if phone and not dialog.contact_phone:
            dialog.contact_phone = phone

    kind = _message_kind(value)
    content = value.get("content") if isinstance(value.get("content"), dict) else {}
    text = _message_text(kind, content)
    remote_url, att_kind, file_name, mime = _content_attachment(kind, content)

    appeal_id = await _appeal_id_for_message(session, dialog, direction)
    created_at = _to_dt(value.get("created") or value.get("created_at"))

    msg = ChatMessage(
        dialog_id=dialog.id,
        channel_id=channel.id,
        appeal_id=appeal_id,
        external_id=external_id,
        direction=direction,
        text=text,
        status=MessageStatus.DELIVERED.value,
        raw_json=json.dumps(value, ensure_ascii=False),
        created_at=created_at,
    )
    if await try_insert_message(session, msg) is None:
        return None

    attachments: list[MessageAttachment] = []
    if remote_url:
        attachment = MessageAttachment(
            message_id=msg.id,
            kind=att_kind,
            file_name=(file_name or "file")[:255],
            mime_type=mime,
            remote_url=remote_url,
        )
        session.add(attachment)
        attachments.append(attachment)
        await session.flush()

    if not msg.text:
        msg.text = message_preview_text("", attachments) or "[медиа]"

    if dialog.last_at is None or created_at >= dialog.last_at:
        dialog.last_message = message_preview_text(msg.text, attachments)
        dialog.last_direction = direction
        dialog.last_status = msg.status
        dialog.last_at = created_at
    if direction == MessageDirection.IN.value:
        await bump_unread(session, dialog)
    else:
        await clear_unread(session, dialog)

    await session.refresh(msg, attribute_names=["attachments"])
    return msg


async def process_webhook_event(
    session: AsyncSession, channel: Channel, body: dict[str, Any]
) -> ChatMessage | None:
    event = body.get("payload") if isinstance(body.get("payload"), dict) else body
    event_type = str(event.get("type") or "")
    value = event.get("value") if isinstance(event.get("value"), dict) else {}
    if isinstance(value.get("message"), dict):
        value = value["message"]

    if event_type == "message":
        return await ingest_message(session, channel, value, fetch_chat=True)
    if event_type in {"chat.read", "message.read"}:
        return None
    logger.debug("Avito webhook: skip type=%s channel=%s", event_type, channel.id)
    return None


async def build_event(
    session: AsyncSession, channel: Channel, message: ChatMessage
) -> dict[str, Any] | None:
    result = await session.execute(
        select(Dialog)
        .options(selectinload(Dialog.channel), selectinload(Dialog.current_appeal))
        .where(Dialog.id == message.dialog_id)
    )
    dialog = result.scalar_one_or_none()
    if dialog is None:
        return None
    await session.refresh(message, attribute_names=["attachments"])
    return message_created_event(dialog, message, channel.transport)


async def sync_chat(
    session: AsyncSession,
    channel: Channel,
    chat_id: str,
    *,
    limit: int = 30,
    mark_read: bool = True,
    emit: bool = True,
) -> list[dict[str, Any]]:
    """Pull the newest messages of one chat (polling fallback)."""
    creds = channel_credentials(channel)
    user_id = str(channel.external_id or "")
    messages = await avito_client.list_messages(
        channel.id, creds, user_id, chat_id, limit=limit
    )
    events: list[dict[str, Any]] = []
    last_message_id: str | None = None
    for value in reversed(messages):
        if not isinstance(value, dict):
            continue
        msg = await ingest_message(session, channel, value, fetch_chat=True)
        if msg is not None and emit:
            event = await build_event(session, channel, msg)
            if event is not None:
                events.append(event)
        if value.get("id") is not None:
            last_message_id = str(value["id"])
    if mark_read and last_message_id:
        try:
            await avito_client.mark_read(channel.id, creds, user_id, chat_id, last_message_id)
        except AvitoApiError as exc:
            logger.debug("Avito mark_read failed chat=%s: %s", chat_id, exc)
    return events
