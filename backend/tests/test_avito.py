"""Regression tests for Avito webhook parsing (no network)."""

from __future__ import annotations

import os

from app.integrations.avito.inbox import (
    _chat_contact,
    _content_attachment,
    _find_phone,
    _message_text,
    webhook_signature,
)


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
