"""Wakes the computer that runs Ollama and ComfyUI, and wakes it again if it dozes off at work.

Only when WAKE_URL is set. A Wake-on-LAN packet has to start in the computer's own network, which a
container is usually not in. So something in that network sends it, and this asks for one.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

SIGNAL_SECONDS = 30
TIMEOUT = httpx.Timeout(10, connect=5)


async def send_wake_signal(transport: httpx.AsyncBaseTransport | None = None) -> bool:
    """Whether a signal went out. That says nothing about the computer being awake."""
    url = get_settings().wake_url
    if not url:
        return False
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, transport=transport) as client:
            (await client.post(url)).raise_for_status()
        return True
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        logger.warning("Could not send the wake-up signal: %s", type(e).__name__)
        return False


def _is_operators(url: str) -> bool:
    """WAKE_URL speaks of the operator's computer, not of a server a user has set up."""
    settings = get_settings()
    host = urlsplit(url).hostname
    return host in {urlsplit(u).hostname for u in (settings.ai_base_url, settings.comfyui_url) if u}


async def _keep_signalling() -> None:
    while True:
        await send_wake_signal()
        await asyncio.sleep(SIGNAL_SECONDS)


@asynccontextmanager
async def kept_awake(url: str) -> AsyncIterator[None]:
    """Send a signal at once and then regularly while the server at `url` is working."""
    if not get_settings().wake_url or not _is_operators(url):
        yield
        return
    signals = asyncio.create_task(_keep_signalling())
    try:
        yield
    finally:
        signals.cancel()
