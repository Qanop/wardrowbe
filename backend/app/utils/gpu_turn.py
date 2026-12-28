"""One graphics card for two servers: Ollama and ComfyUI take turns on it.

Only when COMFYUI_SHARES_GPU or a user's own picture server says so. Requests come from the web
app and from the workers, so the turn is a lock in Redis.
"""

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from redis.exceptions import LockNotOwnedError, RedisError

from app.config import get_settings
from app.utils.errors import Coded
from app.utils.redis_lock import get_redis
from app.utils.wake import kept_awake

logger = logging.getLogger(__name__)

LOCK = "gpu-turn"
SHARED_HOST = "gpu-shared-host:"
# A picture says which computers it shares the card with. Later AI requests go by that, whichever
# user they are for, and a setting that was changed since is forgotten after this time.
SHARED_HOST_SECONDS = 24 * 60 * 60
# How long somebody who asked for a suggestion waits for a picture that is being made.
AI_WAIT_SECONDS = 60
# Room around the server's own timeout, after which the turn of a crashed process ends.
MARGIN_SECONDS = 120


class GPUBusyError(Coded, RuntimeError):
    code = "AI_BUSY_WITH_PICTURE"


@asynccontextmanager
async def gpu_turn(*, wait: float, hold: float) -> AsyncIterator[None]:
    """Use the graphics card alone. Raises GPUBusyError when it stays taken for `wait` seconds."""
    lock = None
    try:
        lock = (await get_redis()).lock(LOCK, timeout=hold, sleep=0.25)
        acquired = await lock.acquire(blocking_timeout=wait)
    except RedisError as e:
        # Two models at once may be slow or fail, but refusing every request always fails.
        logger.warning("Could not reserve the graphics card: %s", e)
        lock, acquired = None, True
    if not acquired:
        raise GPUBusyError("The graphics card is busy making a picture")
    try:
        yield
    finally:
        if lock is not None:
            try:
                await lock.release()
            except LockNotOwnedError:
                logger.warning("The graphics card was reserved for too short a time")
            except RedisError as e:
                logger.warning("Could not release the graphics card: %s", e)


async def remember_shared_hosts(urls: Iterable[str]) -> None:
    try:
        redis = await get_redis()
        for host in {urlsplit(url).hostname for url in urls}:
            await redis.set(f"{SHARED_HOST}{host}", "1", ex=SHARED_HOST_SECONDS)
    except RedisError as e:
        logger.warning("Could not note that the graphics card is shared: %s", e)


async def _shares_gpu(url: str) -> bool:
    settings = get_settings()
    host = urlsplit(url).hostname
    if settings.comfyui_shares_gpu and settings.comfyui_url:
        servers = (settings.ai_base_url, settings.comfyui_url)
        if host in {urlsplit(server).hostname for server in servers}:
            return True
    try:
        return bool(await (await get_redis()).exists(f"{SHARED_HOST}{host}"))
    except RedisError as e:
        logger.warning("Could not look up whether the graphics card is shared: %s", e)
        return False


@asynccontextmanager
async def ai_turn(url: str) -> AsyncIterator[None]:
    """A turn for one request to the AI server at `url`, if that server shares the card."""
    if not await _shares_gpu(url):
        async with kept_awake(url):
            yield
        return
    async with (
        gpu_turn(wait=AI_WAIT_SECONDS, hold=get_settings().ai_timeout + MARGIN_SECONDS),
        kept_awake(url),
    ):
        yield
