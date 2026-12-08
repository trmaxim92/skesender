from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import inspect as sa_inspect

from app.models import Appeal, ChannelTransport, ChatMessage, Dialog
from app.realtime.hub import hub
from app.realtime.webhooks import dispatch_webhook_event
from app.redisutil import redis_enabled
from app.schemas import DialogOut
from app.serializers import message_to_out

logger = logging.getLogger(__name__)

# Keep strong references to fire-and-forget tasks (avoids GC of pending work).
_bg_tasks: set = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


def _safe_current_appeal(dialog: Dialog) -> Appeal | None:
    """Avoid async lazy-load outside a greenlet (e.g. pymax callbacks)."""
    try:
        insp = sa_inspect(dialog)
        if "current_appeal" in insp.unloaded:
            return None
        return dialog.current_appeal
    except Exception:
        return None


def dialog_to_out(dialog: Dialog, transport: str | ChannelTransport | None = None) -> DialogOut:
    resolved = transport
    if resolved is None:
        try:
            insp = sa_inspect(dialog)
            if "channel" not in insp.unloaded and dialog.channel is not None:
                resolved = dialog.channel.transport
        except Exception:
            resolved = None
    transport_enum = None
    if resolved is not None:
        transport_enum = resolved if isinstance(resolved, ChannelTransport) else ChannelTransport(resolved)
    appeal = _safe_current_appeal(dialog)
    return DialogOut(
        id=dialog.id,
        channel_id=dialog.channel_id,
        contact_name=dialog.contact_name,
        contact_phone=getattr(dialog, "contact_phone", None),
        contact_username=dialog.contact_username,
        contact_avatar_url=dialog.contact_avatar_url,
        last_message=dialog.last_message,
        last_at=dialog.last_at,
        last_direction=dialog.last_direction,  # type: ignore[arg-type]
        last_status=dialog.last_status,  # type: ignore[arg-type]
        unread=dialog.unread,
        assignee_id=dialog.assignee_id,
        transport=transport_enum,
        appeal_id=appeal.id if appeal else dialog.current_appeal_id,
        appeal_number=appeal.number if appeal else None,
        appeal_status=appeal.status if appeal else None,  # type: ignore[arg-type]
        department_id=getattr(dialog, "department_id", None),
    )


def message_created_event(
    dialog: Dialog,
    message: ChatMessage,
    transport: str | ChannelTransport | None = None,
) -> dict[str, Any]:
    return {
        "type": "message.created",
        "message": message_to_out(message).model_dump(mode="json"),
        "dialog": dialog_to_out(dialog, transport).model_dump(mode="json"),
    }


def message_updated_event(
    dialog: Dialog,
    message: ChatMessage,
    transport: str | ChannelTransport | None = None,
) -> dict[str, Any]:
    return {
        "type": "message.updated",
        "message": message_to_out(message).model_dump(mode="json"),
        "dialog": dialog_to_out(dialog, transport).model_dump(mode="json"),
    }


def message_deleted_event(
    dialog: Dialog,
    message: ChatMessage,
    transport: str | ChannelTransport | None = None,
) -> dict[str, Any]:
    return {
        "type": "message.deleted",
        "message": message_to_out(message).model_dump(mode="json"),
        "dialog": dialog_to_out(dialog, transport).model_dump(mode="json"),
    }


def dialog_updated_event(
    dialog: Dialog,
    transport: str | ChannelTransport | None = None,
) -> dict[str, Any]:
    return {
        "type": "dialog.updated",
        "dialog": dialog_to_out(dialog, transport).model_dump(mode="json"),
    }


def dialog_assigned_event(
    dialog: Dialog,
    transport: str | ChannelTransport | None = None,
    *,
    assigned_by_id: int | None = None,
    assigned_by_name: str | None = None,
) -> dict[str, Any]:
    event: dict[str, Any] = {
        "type": "dialog.assigned",
        "dialog": dialog_to_out(dialog, transport).model_dump(mode="json"),
    }
    if assigned_by_id is not None:
        event["assigned_by"] = {
            "id": assigned_by_id,
            "name": (assigned_by_name or "").strip() or None,
        }
    return event


def channel_status_event(channel_payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "channel.status",
        "channel": channel_payload,
    }


async def emit_event(event: dict[str, Any]) -> None:
    """Broadcast to WS clients, webhooks, and Web Push (phone shade)."""
    event_type = event.get("type")
    message = event.get("message")
    is_internal = isinstance(message, dict) and bool(message.get("is_internal"))

    # Start Web Push ASAP — before WS fan-out waits on slow clients.
    if isinstance(event_type, str) and not is_internal:
        _spawn(_fanout_web_push(event_type, event))

    try:
        await hub.broadcast(event)
    except Exception:
        logger.exception("WS broadcast failed for %s", event.get("type"))

    if is_internal:
        # Internal notes stay inside the CRM — do not fan out to webhooks/push.
        return
    if isinstance(event_type, str):
        payload = {k: v for k, v in event.items() if k != "type"}

        async def _fanout() -> None:
            try:
                await dispatch_webhook_event(event_type, payload)
            except Exception:
                logger.exception("Webhook fan-out failed for %s", event_type)

        _spawn(_fanout())

    # AI module: enqueue inbound customer messages (leader worker consumes).
    if event_type == "message.created" and not is_internal:
        try:
            message = event.get("message") or {}
            dialog = event.get("dialog") or {}
            if message.get("direction") == "in" and not message.get("is_ai"):
                dialog_id = dialog.get("id")
                message_id = message.get("id")
                if dialog_id is not None and message_id is not None:
                    _enqueue_ai(int(dialog_id), int(message_id))
        except Exception:
            logger.exception("AI enqueue failed")


def _enqueue_ai(dialog_id: int, message_id: int) -> None:
    """Deliver an inbound message to the AI worker, which runs on the leader only."""
    from app.ai.worker import worker as ai_worker

    if not redis_enabled():
        ai_worker.enqueue(dialog_id, message_id)
        return

    async def _publish() -> None:
        published = await hub.publish_control(
            {
                "type": "control.ai_enqueue",
                "dialog_id": dialog_id,
                "message_id": message_id,
            }
        )
        if not published:
            # Redis hiccup — fall back to the local worker (no-op if not leader).
            ai_worker.enqueue(dialog_id, message_id)

    _spawn(_publish())


async def _fanout_web_push(event_type: str, event: dict[str, Any]) -> None:
    try:
        from app.push import notify_chat_assigned, notify_inbound_message

        if event_type == "message.created":
            message = event.get("message") or {}
            dialog = event.get("dialog") or {}
            if message.get("direction") != "in":
                return
            if message.get("is_internal"):
                return
            dialog_id = dialog.get("id")
            if dialog_id is None:
                return
            assignee_raw = dialog.get("assignee_id")
            message_id_raw = message.get("id")
            await notify_inbound_message(
                dialog_id=int(dialog_id),
                contact_name=str(dialog.get("contact_name") or "Клиент"),
                text=str(message.get("text") or ""),
                assignee_id=int(assignee_raw) if assignee_raw is not None else None,
                message_id=int(message_id_raw) if message_id_raw is not None else None,
            )
            return

        if event_type == "dialog.assigned":
            dialog = event.get("dialog") or {}
            assigned_by = event.get("assigned_by") or {}
            dialog_id = dialog.get("id")
            assignee_id = dialog.get("assignee_id")
            by_id = assigned_by.get("id")
            if dialog_id is None or assignee_id is None or by_id is None:
                return
            if int(assignee_id) == int(by_id):
                return
            await notify_chat_assigned(
                dialog_id=int(dialog_id),
                assignee_id=int(assignee_id),
                contact_name=str(dialog.get("contact_name") or "Клиент"),
                from_name=assigned_by.get("name"),
            )
    except Exception:
        logger.exception("Web Push fan-out failed for %s", event_type)


async def publish_message_created(
    dialog: Dialog,
    message: ChatMessage,
    transport: str | ChannelTransport | None = None,
) -> None:
    await emit_event(message_created_event(dialog, message, transport))


async def publish_dialog_updated(
    dialog: Dialog,
    transport: str | ChannelTransport | None = None,
) -> None:
    await emit_event(dialog_updated_event(dialog, transport))

