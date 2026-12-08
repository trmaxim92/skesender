from __future__ import annotations

from app.integrations.avito import client as avito_client
from app.integrations.avito.inbox import channel_credentials
from app.mailing.types import MailingSendResult
from app.models import AttachmentKind, Channel, MailingTemplate
from app.outbound_start import ResolvedPeer


class AvitoMailingSender:
    """Avito Messenger allows writing only inside existing chats."""

    transport = "avito"

    async def send(
        self,
        channel: Channel,
        *,
        peer: ResolvedPeer,
        template: MailingTemplate,
        media_bytes: bytes | None,
    ) -> MailingSendResult:
        chat_id = (peer.external_chat_id or "").strip()
        if not chat_id:
            return MailingSendResult(ok=False, error="Авито: не найден chat_id диалога")
        if not channel.credentials_enc:
            return MailingSendResult(ok=False, error="Нет credentials у канала")

        user_id = str(channel.external_id or "")
        body = (template.body or "").strip()
        try:
            creds = channel_credentials(channel)
            payload: dict | None = None
            if media_bytes and template.media_kind == AttachmentKind.IMAGE.value:
                image_id = await avito_client.upload_image(
                    channel.id,
                    creds,
                    user_id,
                    data=media_bytes,
                    filename=template.media_name or "image.jpg",
                    mime_type=template.mime_type,
                )
                payload = await avito_client.send_image(
                    channel.id, creds, user_id, chat_id, image_id
                )
            elif media_bytes:
                file_id = await avito_client.upload_file(
                    channel.id,
                    creds,
                    user_id,
                    data=media_bytes,
                    filename=template.media_name or "file",
                    mime_type=template.mime_type,
                )
                payload = await avito_client.send_file(
                    channel.id, creds, user_id, chat_id, file_id
                )
            if body:
                text_payload = await avito_client.send_text(
                    channel.id, creds, user_id, chat_id, body
                )
                payload = payload or text_payload
            if payload is None:
                return MailingSendResult(ok=False, error="Пустой шаблон")

            message_id = payload.get("id")
            return MailingSendResult(
                ok=True,
                external_id=f"{chat_id}:{message_id}" if message_id is not None else None,
            )
        except Exception as exc:
            return MailingSendResult(ok=False, error=str(exc))
