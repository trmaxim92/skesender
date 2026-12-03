from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import SessionLocal
from app.integrations.credentials_cache import decrypt_cached
from app.integrations.media_jobs import schedule_media_job
from app.integrations.telegram_bot.client import TelegramApiError, get_updates
from app.integrations.telegram_bot.inbox import backfill_telegram_attachments, process_update
from app.models import Channel, ChannelStatus, ChannelTransport, Dialog
from app.realtime.publish import emit_event, message_created_event, message_updated_event
from app.security import decrypt_secret

logger = logging.getLogger(__name__)

# Cap concurrent long-polls so DB pool / event-loop stay responsive (C1).
_POLL_CONCURRENCY = 8


class TelegramBotPoller:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._sem = asyncio.Semaphore(_POLL_CONCURRENCY)

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="telegram-bot-poller")
        logger.info("Telegram bot long-poller started")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Telegram bot long-poller stopped")

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self._poll_all_channels()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Telegram poller loop error")
                await asyncio.sleep(3)

    async def _poll_all_channels(self) -> None:
        async with SessionLocal() as session:
            result = await session.execute(
                select(Channel.id).where(
                    Channel.transport == ChannelTransport.TELEGRAM.value,
                    Channel.status == ChannelStatus.ONLINE.value,
                    Channel.credentials_enc.is_not(None),
                )
            )
            channel_ids = list(result.scalars().all())

        if not channel_ids:
            await asyncio.sleep(5)
            return

        await asyncio.gather(*(self._poll_channel(cid) for cid in channel_ids))

    async def _poll_channel(self, channel_id: int) -> None:
        async with self._sem:
            await self._poll_channel_unlocked(channel_id)

    async def _poll_channel_unlocked(self, channel_id: int) -> None:
        try:
            # C1: load credentials + marker, then release the DB session before long-poll.
            token: str | None = None
            offset: int | None = None
            async with SessionLocal() as session:
                channel = await session.get(Channel, channel_id)
                if channel is None or not channel.credentials_enc:
                    return
                try:
                    token = decrypt_cached(
                        channel_id, channel.credentials_enc, decrypt=decrypt_secret
                    )
                except ValueError as exc:
                    channel.status = ChannelStatus.ERROR.value
                    channel.last_error = str(exc)
                    await session.commit()
                    return
                offset = channel.poll_marker

            assert token is not None
            try:
                updates = await get_updates(
                    token,
                    offset=offset,
                    timeout=25,
                    limit=100,
                    allowed_updates=["message", "edited_message"],
                )
            except TelegramApiError as exc:
                async with SessionLocal() as session:
                    channel = await session.get(Channel, channel_id)
                    if channel is not None:
                        channel.last_error = str(exc)
                        await session.commit()
                logger.warning("Telegram channel %s updates failed: %s", channel_id, exc)
                await asyncio.sleep(2)
                return

            if not updates:
                return

            events = []
            media_ids: list[int] = []
            max_update_id: int | None = None
            async with SessionLocal() as session:
                channel = await session.get(Channel, channel_id)
                if channel is None:
                    return
                for update in updates:
                    update_id = update.get("update_id")
                    if isinstance(update_id, int):
                        max_update_id = (
                            update_id if max_update_id is None else max(max_update_id, update_id)
                        )
                    # Per-update savepoint: one poisoned update must not roll back
                    # the whole batch and stall the channel forever.
                    event = None
                    media_id = None
                    try:
                        async with session.begin_nested():
                            # C2: ingest without blocking on file download.
                            msg = await process_update(
                                session, channel, update, download_media=False
                            )
                            if msg is not None:
                                if any(
                                    not att.storage_path
                                    for att in (msg.attachments or [])
                                    if att.provider_file_id
                                ):
                                    media_id = msg.id
                                result = await session.execute(
                                    select(Dialog)
                                    .options(
                                        selectinload(Dialog.channel),
                                        selectinload(Dialog.current_appeal),
                                    )
                                    .where(Dialog.id == msg.dialog_id)
                                )
                                dialog = result.scalar_one_or_none()
                                await session.refresh(
                                    msg, attribute_names=["attachments"]
                                )
                                if dialog is not None:
                                    if update.get("edited_message"):
                                        event = message_updated_event(
                                            dialog, msg, channel.transport
                                        )
                                    else:
                                        event = message_created_event(
                                            dialog, msg, channel.transport
                                        )
                    except Exception:
                        logger.exception(
                            "Bad Telegram update skipped channel=%s update_id=%s",
                            channel_id,
                            update_id,
                        )
                        continue
                    if media_id is not None:
                        media_ids.append(media_id)
                    if event is not None:
                        events.append(event)

                if max_update_id is not None:
                    channel.poll_marker = max_update_id + 1
                channel.last_error = None
                await session.commit()

            for event in events:
                await emit_event(event)

            for msg_id in media_ids:
                schedule_media_job(
                    backfill_telegram_attachments(channel_id, msg_id, token),
                    name=f"tg-media-{channel_id}-{msg_id}",
                )
        except Exception:
            logger.exception("Telegram channel %s poll failed", channel_id)
            await asyncio.sleep(2)


poller = TelegramBotPoller()
