from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.avito import client as avito_client
from app.integrations.avito.client import AvitoApiError
from app.integrations.avito.inbox import channel_credentials, webhook_url
from app.integrations.avito.poller import poller
from app.integrations.base import IntegrationError, SendResult
from app.models import Channel, ChannelStatus, ChannelTransport, Dialog, utcnow
from app.security import encrypt_secret

logger = logging.getLogger(__name__)


def _sent_external_id(chat_id: str, payload: dict[str, Any]) -> str | None:
    """Match the `chat_id:message_id` format used by webhook/poller ingest.

    Otherwise the provider echo of our own message is stored as a second row.
    """
    message_id = payload.get("id")
    if message_id is None:
        return None
    return f"{chat_id}:{message_id}"


class AvitoAdapter:
    transport = ChannelTransport.AVITO

    async def validate_credentials(self, credentials: dict[str, Any]) -> dict[str, Any]:
        client_id = str(credentials.get("client_id") or "").strip()
        client_secret = str(credentials.get("client_secret") or "").strip()
        manual_user_id = str(credentials.get("user_id") or "").strip()
        if not client_id or not client_secret:
            raise IntegrationError("Укажите client_id и client_secret приложения Авито")
        creds = {"client_id": client_id, "client_secret": client_secret}
        profile: dict[str, Any] = {}
        try:
            profile = await avito_client.get_self(creds)
        except AvitoApiError as exc:
            if not manual_user_id:
                raise IntegrationError(
                    f"Авито отклонил ключи ({exc}). Проверьте client_id/secret или укажите user_id вручную"
                ) from exc
            logger.warning("Avito /core/v1/accounts/self failed, using manual user_id: %s", exc)
        user_id = str(profile.get("id") or manual_user_id).strip()
        if not user_id:
            raise IntegrationError("Не удалось определить user_id аккаунта Авито")
        return {
            "user_id": user_id,
            "name": str(profile.get("name") or "").strip(),
            "email": profile.get("email"),
        }

    async def connect(
        self,
        session: AsyncSession,
        *,
        credentials: dict[str, Any],
        created_by_id: int | None,
        name: str | None = None,
    ) -> tuple[Channel, dict[str, Any] | None]:
        info = await self.validate_credentials(credentials)
        user_id = info["user_id"]
        encrypted = encrypt_secret(
            json.dumps(
                {
                    "client_id": str(credentials["client_id"]).strip(),
                    "client_secret": str(credentials["client_secret"]).strip(),
                    "user_id": user_id,
                }
            )
        )
        existing = (
            await session.execute(
                select(Channel).where(
                    Channel.transport == ChannelTransport.AVITO.value,
                    Channel.external_id == user_id,
                )
            )
        ).scalar_one_or_none()
        identity = info.get("name") or f"Avito {user_id}"
        if existing is None:
            channel = Channel(
                name=(name or "").strip() or identity,
                transport=ChannelTransport.AVITO.value,
                status=ChannelStatus.ONLINE.value,
                identity=identity,
                external_id=user_id,
                credentials_enc=encrypted,
                connected_at=utcnow(),
                created_by_id=created_by_id,
            )
            session.add(channel)
        else:
            channel = existing
            channel.credentials_enc = encrypted
            channel.identity = identity
            channel.status = ChannelStatus.ONLINE.value
            channel.last_error = None
            if name and name.strip():
                channel.name = name.strip()
        await session.flush()

        # Webhook is the primary transport; polling covers delivery gaps.
        try:
            await avito_client.subscribe_webhook(
                channel.id,
                {
                    "client_id": str(credentials["client_id"]).strip(),
                    "client_secret": str(credentials["client_secret"]).strip(),
                },
                webhook_url(channel.id),
            )
        except IntegrationError as exc:
            logger.warning("Avito webhook subscribe failed channel=%s: %s", channel.id, exc)
        return channel, info

    async def send_text(
        self,
        channel: Channel,
        dialog: Dialog,
        text: str,
        *,
        reply_to_external_id: str | None = None,
    ) -> SendResult:
        creds = channel_credentials(channel)
        chat_id = dialog.external_chat_id
        payload = await avito_client.send_text(
            channel.id,
            creds,
            str(channel.external_id or ""),
            chat_id,
            text,
        )
        return SendResult(external_id=_sent_external_id(chat_id, payload), raw=payload)

    async def send_media(
        self,
        channel: Channel,
        dialog: Dialog,
        *,
        kind: str,
        data: bytes,
        filename: str,
        mime_type: str | None = None,
        caption: str | None = None,
        reply_to_external_id: str | None = None,
    ) -> SendResult:
        creds = channel_credentials(channel)
        user_id = str(channel.external_id or "")
        chat_id = dialog.external_chat_id
        if kind == "image":
            image_id = await avito_client.upload_image(
                channel.id,
                creds,
                user_id,
                data=data,
                filename=filename,
                mime_type=mime_type,
            )
            payload = await avito_client.send_image(
                channel.id, creds, user_id, chat_id, image_id
            )
        else:
            file_id = await avito_client.upload_file(
                channel.id,
                creds,
                user_id,
                data=data,
                filename=filename,
                mime_type=mime_type,
            )
            payload = await avito_client.send_file(
                channel.id, creds, user_id, chat_id, file_id
            )
        if caption:
            # Avito messenger sends caption as a separate text message.
            await avito_client.send_text(channel.id, creds, user_id, chat_id, caption)
        return SendResult(external_id=_sent_external_id(chat_id, payload), raw=payload)

    async def edit_text(
        self,
        channel: Channel,
        dialog: Dialog,
        *,
        external_id: str,
        text: str,
    ) -> None:
        raise IntegrationError("Авито Messenger не поддерживает редактирование сообщений")

    async def delete_message(
        self,
        channel: Channel,
        dialog: Dialog,
        *,
        external_id: str,
    ) -> None:
        raise IntegrationError("Авито Messenger не поддерживает удаление сообщений")

    async def start_worker(self) -> None:
        poller.start()

    async def stop_worker(self) -> None:
        await poller.stop()

    async def on_channel_deleted(self, channel_id: int) -> None:
        avito_client.invalidate_token(channel_id)
