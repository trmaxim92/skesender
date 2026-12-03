"""HTTP fetch for provider CDN URLs (MAX okcdn, oneme, etc.)."""

from __future__ import annotations

import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

# okcdn / MAX video CDN returns 400 without a browser-like User-Agent.
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}


async def fetch_url_bytes(
    url: str,
    *,
    timeout: float = 120.0,
    verify: bool | str = True,
    max_bytes: int | None = None,
) -> bytes:
    """Download a remote file, streaming it and enforcing a size cap.

    Reading ``response.content`` buffered the whole file in RAM, so a single
    large video could OOM the worker.
    """
    limit = int(max_bytes or get_settings().attachment_max_bytes)
    async with httpx.AsyncClient(
        timeout=timeout,
        verify=verify,
        follow_redirects=True,
        headers=BROWSER_HEADERS,
    ) as client:
        async with client.stream("GET", url) as response:
            if response.status_code >= 400:
                raise RuntimeError(f"download failed: {response.status_code}")
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > limit:
                raise RuntimeError(
                    f"download too large: {declared} bytes (limit {limit})"
                )
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    raise RuntimeError(f"download too large (limit {limit} bytes)")
                chunks.append(chunk)
    return b"".join(chunks)
