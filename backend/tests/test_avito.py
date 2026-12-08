"""Regression tests for Avito webhook parsing (no network)."""

from __future__ import annotations

import os

from app.integrations.avito.adapter import _sent_external_id
from app.integrations.avito.inbox import (
    _chat_contact,
    _content_attachment,
    _find_phone,
    _message_text,
    webhook_signature,
)


def test_sent_external_id_matches_ingest_format() -> None:
    # Webhook/poller store `chat_id:message_id`; outbound rows must match it,
    # otherwise the provider echo creates a duplicate row in the CRM.
    assert _sent_external_id("chat-1", {"id": "m1"}) == "chat-1:m1"
    assert _sent_external_id("chat-1", {"id": 42}) == "chat-1:42"
    assert _sent_external_id("chat-1", {}) is None


def test_webhook_signature_is_stable_and_channel_bound(monkeypatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-tests-1234567890")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/db")
    from app.config import get_settings

    get_settings.cache_clear()
    first = webhook_signature(7)
    assert first == webhook_signature(7)
    assert first != webhook_signature(8)
    assert len(first) == 40


def test_chat_contact_skips_self_and_takes_item_title() -> None:
    chat = {
        "id": "c1",
        "users": [
            {"id": 999, "name": "Парк"},
            {"id": 42, "name": "Иван Петров", "avatar": {"url": "https://x/a.png"}},
        ],
        "context": {"type": "item", "value": {"id": 1, "title": "Грузоперевозки"}},
    }
    info = _chat_contact(chat, "999")
    assert info["name"] == "Иван Петров"
    assert info["avatar"] == "https://x/a.png"
    assert info["item_title"] == "Грузоперевозки"


def test_phone_extraction_from_nested_payload() -> None:
    payload = {"content": {"text": "Звоните +7 (912) 345-67-89"}}
    assert _find_phone(payload) == "+79123456789"
    assert _find_phone({"phone": "89123456789"}) == "+79123456789"
    assert _find_phone({"text": "нет номера"}) is None


def test_image_attachment_prefers_sizes_when_url_missing() -> None:
    content = {"image": {"sizes": {"640x480": "https://cdn/avito/1.jpg"}}}
    url, kind, name, _mime = _content_attachment("image", content)
    assert url == "https://cdn/avito/1.jpg"
    assert kind == "image"
    assert name.endswith(".jpg")


def test_message_text_falls_back_to_type_preview() -> None:
    assert _message_text("text", {"text": " Привет "}) == "Привет"
    assert _message_text("image", {}) == "📷 Фото"
    assert _message_text("unknown", {}) == ""


def test_avito_upload_image_uses_uploadfile_field(monkeypatch) -> None:
    import asyncio

    import app.integrations.avito.client as client

    captured: dict = {}

    async def fake_call(channel_id, credentials, method, path, **kwargs):
        captured.update(path=path, files=kwargs.get("files"))
        return {"12345.abc": {"1280x960": "https://example/img.png"}}

    monkeypatch.setattr(client, "call", fake_call)
    image_id = asyncio.run(
        client.upload_image(
            1, {}, "9", data=b"img", filename="a.jpg", mime_type="image/jpeg"
        )
    )
    assert image_id == "12345.abc"
    assert "uploadfile[]" in captured["files"]
    assert captured["path"].endswith("/uploadImages")


def test_avito_send_image_uses_dedicated_endpoint(monkeypatch) -> None:
    import asyncio

    import app.integrations.avito.client as client

    captured: dict = {}

    async def fake_call(channel_id, credentials, method, path, **kwargs):
        captured.update(path=path, json_body=kwargs.get("json_body"))
        return {"id": "m1"}

    monkeypatch.setattr(client, "call", fake_call)
    payload = asyncio.run(client.send_image(1, {}, "9", "chat-1", "img-1"))
    assert payload == {"id": "m1"}
    assert captured["path"].endswith("/chats/chat-1/messages/image")
    assert captured["json_body"] == {"image_id": "img-1"}


def test_outbound_avito_echo_never_opens_new_appeal(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    import app.integrations.avito.inbox as inbox

    calls: list[str] = []

    async def fake_ensure(session, dialog):
        calls.append("ensure")
        return SimpleNamespace(id=1)

    async def fake_current(session, dialog):
        calls.append("current")
        return SimpleNamespace(id=7)

    monkeypatch.setattr(inbox, "ensure_open_appeal", fake_ensure)
    monkeypatch.setattr(inbox, "get_current_appeal", fake_current)

    # Our own sent message echoed back must stay in the (closed) current appeal.
    assert asyncio.run(inbox._appeal_id_for_message(None, None, "out")) == 7
    assert calls == ["current"]

    # Inbound still opens/reuses an appeal.
    assert asyncio.run(inbox._appeal_id_for_message(None, None, "in")) == 1
    assert calls == ["current", "ensure"]


def test_dialog_recipient_prefers_phone_then_username_then_chat() -> None:
    from app.api.mailing import _dialog_recipient
    from app.models import Dialog

    with_phone = Dialog(
        contact_phone="+7 (912) 345-67-89",
        contact_username="ivan",
        external_chat_id="chat-1",
    )
    assert _dialog_recipient(with_phone) == ("+79123456789", "phone")

    with_username = Dialog(contact_username="ivan", external_chat_id="chat-1")
    assert _dialog_recipient(with_username) == ("ivan", "username")

    chat_only = Dialog(external_chat_id="u2i-xyz")
    assert _dialog_recipient(chat_only) == ("u2i-xyz", "unknown")


def test_avito_mailing_sender_reuses_chat_and_ingest_external_id(monkeypatch) -> None:
    import asyncio
    from types import SimpleNamespace

    import app.mailing.senders.avito as avito_sender
    from app.mailing.senders.avito import AvitoMailingSender
    from app.outbound_start import ResolvedPeer

    sent: dict[str, str] = {}

    async def fake_send_text(channel_id, creds, user_id, chat_id, text):
        sent.update(channel_id=str(channel_id), user_id=user_id, chat_id=chat_id, text=text)
        return {"id": 77}

    monkeypatch.setattr(avito_sender, "channel_credentials", lambda channel: {"client_id": "x"})
    monkeypatch.setattr(avito_sender.avito_client, "send_text", fake_send_text)

    channel = SimpleNamespace(id=4, credentials_enc="enc", external_id="999")
    template = SimpleNamespace(body=" Привет ", media_kind=None, media_name=None, mime_type=None)
    result = asyncio.run(
        AvitoMailingSender().send(
            channel,
            peer=ResolvedPeer(
                external_chat_id="chat-1",
                contact_external_id="42",
                contact_name="Иван",
                contact_username=None,
            ),
            template=template,
            media_bytes=None,
        )
    )

    assert result.ok is True
    assert result.external_id == "chat-1:77"
    assert sent == {"channel_id": "4", "user_id": "999", "chat_id": "chat-1", "text": "Привет"}
