"""Avito polling fallback — pulls unread chats when webhooks are unavailable."""

from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.integrations.avito import client as avito_client
from app.integrations.avito.client import AvitoApiError
from app.integrations.avito.inbox import channel_credentials, sync_chat
from app.integrations.base import IntegrationError
from app.models import Channel, ChannelTransport
from app.realtime.publish import emit_event

logger = logging.getLogger(__name__)

_MAX_CONCURRENCY = 3


class AvitoPoller:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._backoff_until: dict[int, float] = {}

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="avito-poller")
        logger.info("Avito poller started")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("Avito poller stopped")

    async def _run(self) -> None:
        interval = max(20, int(get_settings().avito_poll_interval_sec or 60))
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Avito poller tick failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass

    async def tick(self) -> None:
        async with SessionLocal() as session:
            rows = (
                await session.execute(
                    select(Channel.id).where(
                        Channel.transport == ChannelTransport.AVITO.value
                    )
                )
            ).scalars().all()
        if not rows:
            return
        sem = asyncio.Semaphore(_MAX_CONCURRENCY)

        async def _guarded(channel_id: int) -> None:
            async with sem:
                await self._sync_channel(channel_id)

        await asyncio.gather(*(_guarded(cid) for cid in rows))

    async def _sync_channel(self, channel_id: int) -> None:
        now = time.monotonic()
        if self._backoff_until.get(channel_id, 0) > now:
            return
        try:
            async with SessionLocal() as session:
                channel = await session.get(Channel, channel_id)
                if channel is None or channel.transport != ChannelTransport.AVITO.value:
                    return
                creds = channel_credentials(channel)
                chats = await avito_client.list_chats(
                    channel.id, creds, str(channel.external_id or ""), unread_only=True
                )
                for chat in chats:
                    if not isinstance(chat, dict):
                        continue
                    chat_id = str(chat.get("id") or "").strip()
                    if not chat_id:
                        continue
                    events = await sync_chat(session, channel, chat_id, emit=True)
                    await session.commit()
                    for event in events:
                        await emit_event(event)
                self._backoff_until.pop(channel_id, None)
        except AvitoApiError as exc:
            if exc.status_code == 429:
                self._backoff_until[channel_id] = now + 300
            else:
                self._backoff_until[channel_id] = now + 60
            logger.warning("Avito poll failed channel=%s: %s", channel_id, exc)
        except IntegrationError as exc:
            self._backoff_until[channel_id] = now + 60
            logger.warning("Avito poll skipped channel=%s: %s", channel_id, exc)
        except Exception:
            self._backoff_until[channel_id] = now + 60
            logger.exception("Avito poll crashed channel=%s", channel_id)


poller = AvitoPoller()
