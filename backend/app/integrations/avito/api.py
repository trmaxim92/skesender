"""Public Avito webhook receiver (no cabinet auth; URL carries per-channel secret)."""

from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.integrations.avito.inbox import (
    build_event,
    process_webhook_event,
    webhook_signature,
)
from app.models import Channel, ChannelTransport
from app.realtime.publish import emit_event

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/avito", tags=["avito"])


@router.post("/webhook/{channel_id}/{signature}")
async def avito_webhook(
    channel_id: int,
    signature: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    if not hmac.compare_digest(signature, webhook_signature(channel_id)):
        # Unknown channel/secret — pretend nothing is here.
        logger.warning("Avito webhook: bad signature channel=%s", channel_id)
        return {"ok": False}
    channel = await db.get(Channel, channel_id)
    if channel is None or channel.transport != ChannelTransport.AVITO.value:
        return {"ok": False}
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    try:
        message = await process_webhook_event(db, channel, body)
    except Exception:
        logger.exception("Avito webhook ingest failed channel=%s", channel_id)
        await db.rollback()
        return {"ok": False}
    if message is None:
        await db.commit()
        return {"ok": True}
    event = await build_event(db, channel, message)
    await db.commit()
    if event is not None:
        await emit_event(event)
    return {"ok": True}
