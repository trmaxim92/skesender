"""Avito Business API client (OAuth + Messenger v1–v3)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.config import get_settings
from app.integrations.base import IntegrationError

logger = logging.getLogger(__name__)


class AvitoApiError(IntegrationError):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


_tokens: dict[int, tuple[str, float]] = {}
_locks: dict[int, asyncio.Lock] = {}


def _base() -> str:
    return get_settings().avito_api_base.rstrip("/")


def _lock(channel_id: int) -> asyncio.Lock:
    lock = _locks.get(channel_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[channel_id] = lock
    return lock


def invalidate_token(channel_id: int) -> None:
    _tokens.pop(channel_id, None)


async def fetch_token(client_id: str, client_secret: str) -> tuple[str, int]:
    """client_credentials OAuth; returns (access_token, expires_in)."""
    body = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(f"{_base()}/token", data=body)
        if response.status_code >= 400:
            # Some tenants expect query params instead of a form body.
            response = await client.post(f"{_base()}/token", params=body)
    if response.status_code >= 400:
        raise AvitoApiError(
            f"Avito OAuth {response.status_code}: {response.text[:300]}",
            status_code=response.status_code,
        )
    data = response.json()
    token = str(data.get("access_token") or "")
    if not token:
        raise AvitoApiError("Avito OAuth: пустой access_token")
    return token, int(data.get("expires_in") or 3600)


async def get_token(channel_id: int, credentials: dict[str, Any]) -> str:
    now = asyncio.get_event_loop().time()
    cached = _tokens.get(channel_id)
    if cached and cached[1] - 60 > now:
        return cached[0]
    async with _lock(channel_id):
        cached = _tokens.get(channel_id)
        now = asyncio.get_event_loop().time()
        if cached and cached[1] - 60 > now:
            return cached[0]
        token, expires_in = await fetch_token(
            str(credentials["client_id"]), str(credentials["client_secret"])
        )
        _tokens[channel_id] = (token, now + max(60, expires_in))
        return token


async def _http(
    method: str,
    path: str,
    *,
    token: str | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.request(
            method,
            f"{_base()}{path}",
            params=params,
            json=json_body,
            data=data,
            files=files,
            headers=headers,
        )
    if response.status_code >= 400:
        detail = response.text[:500] if response.text else ""
        raise AvitoApiError(
            f"Avito API {response.status_code}: {detail}",
            status_code=response.status_code,
        )
    if response.status_code == 204 or not response.content:
        return {}
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {"items": payload}


async def call(
    channel_id: int,
    credentials: dict[str, Any],
    method: str,
    path: str,
    **kwargs: Any,
) -> dict[str, Any]:
    token = await get_token(channel_id, credentials)
    try:
        return await _http(method, path, token=token, **kwargs)
    except AvitoApiError as exc:
        if exc.status_code in {401, 403}:
            invalidate_token(channel_id)
            token = await get_token(channel_id, credentials)
            return await _http(method, path, token=token, **kwargs)
        raise


async def get_self(credentials: dict[str, Any]) -> dict[str, Any]:
    token, _ = await fetch_token(
        str(credentials["client_id"]), str(credentials["client_secret"])
    )
    return await _http("GET", "/core/v1/accounts/self", token=token)


async def list_chats(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    *,
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    payload = await call(
        channel_id,
        credentials,
        "GET",
        f"/messenger/v2/accounts/{user_id}/chats",
        params={"limit": limit, "offset": offset, "unread_only": str(unread_only).lower()},
    )
    chats = payload.get("chats")
    return chats if isinstance(chats, list) else []


async def get_chat(
    channel_id: int, credentials: dict[str, Any], user_id: str, chat_id: str
) -> dict[str, Any]:
    return await call(
        channel_id,
        credentials,
        "GET",
        f"/messenger/v2/accounts/{user_id}/chats/{chat_id}",
    )


async def list_messages(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    chat_id: str,
    *,
    limit: int = 30,
    offset: int = 0,
) -> list[dict[str, Any]]:
    payload = await call(
        channel_id,
        credentials,
        "GET",
        f"/messenger/v3/accounts/{user_id}/chats/{chat_id}/messages/",
        params={"limit": limit, "offset": offset},
    )
    messages = payload.get("messages")
    return messages if isinstance(messages, list) else []


async def send_text(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    chat_id: str,
    text: str,
) -> dict[str, Any]:
    return await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages",
        json_body={"message": {"text": text}, "type": "text"},
    )


async def upload_image(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    *,
    data: bytes,
    filename: str,
    mime_type: str | None,
) -> str:
    payload = await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/uploadImages",
        files={"file": (filename, data, mime_type or "application/octet-stream")},
        timeout=60.0,
    )
    images = payload.get("images") or []
    if not images or not isinstance(images[0], dict) or not images[0].get("id"):
        raise AvitoApiError("Avito: не удалось загрузить изображение")
    return str(images[0]["id"])


async def upload_file(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    *,
    data: bytes,
    filename: str,
    mime_type: str | None,
) -> str:
    payload = await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/uploadFiles",
        files={"file": (filename, data, mime_type or "application/octet-stream")},
        timeout=120.0,
    )
    files = payload.get("files") or []
    if not files or not isinstance(files[0], dict) or not files[0].get("id"):
        raise AvitoApiError("Avito: не удалось загрузить файл")
    return str(files[0]["id"])


async def send_image(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    chat_id: str,
    image_id: str,
) -> dict[str, Any]:
    return await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages",
        json_body={"type": "image", "content": {"image": {"id": image_id}}},
    )


async def send_file(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    chat_id: str,
    file_id: str,
) -> dict[str, Any]:
    return await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/messages",
        json_body={"type": "file", "content": {"file": {"id": file_id}}},
    )


async def mark_read(
    channel_id: int,
    credentials: dict[str, Any],
    user_id: str,
    chat_id: str,
    last_message_id: str,
) -> None:
    await call(
        channel_id,
        credentials,
        "POST",
        f"/messenger/v1/accounts/{user_id}/chats/{chat_id}/read",
        json_body={"last_read_id": str(last_message_id)},
    )


async def subscribe_webhook(
    channel_id: int, credentials: dict[str, Any], url: str
) -> dict[str, Any]:
    return await call(
        channel_id,
        credentials,
        "POST",
        "/messenger/v3/webhook",
        json_body={"url": url},
    )


async def unsubscribe_webhook(
    channel_id: int, credentials: dict[str, Any]
) -> dict[str, Any]:
    return await call(
        channel_id, credentials, "POST", "/messenger/v3/webhook/unsubscribe"
    )
