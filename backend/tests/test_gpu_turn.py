"""Ollama and ComfyUI on one graphics card never work at the same time."""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from app.config import get_settings
from app.services import comfyui
from app.services.ai_service import AIService
from app.utils import gpu_turn as turns
from app.utils.gpu_turn import GPUBusyError, ai_turn, gpu_turn, remember_shared_hosts

LAPTOP = "http://laptop.test:11434/v1"


@pytest.fixture
def shared(monkeypatch):
    settings = get_settings()
    for name, value in {
        "ai_base_url": LAPTOP,
        "ai_vision_model": "eyes",
        "ai_text_model": "words",
        "comfyui_url": "http://laptop.test:8188",
        "comfyui_shares_gpu": True,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(turns, "AI_WAIT_SECONDS", 0.3)
    monkeypatch.setattr(comfyui, "POLL_SECONDS", 0)
    return settings


@pytest_asyncio.fixture(autouse=True)
async def redis(monkeypatch):
    redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    await redis.delete(turns.LOCK, f"{turns.SHARED_HOST}laptop.test")
    monkeypatch.setattr(turns, "get_redis", AsyncMock(return_value=redis))
    yield redis
    await redis.delete(turns.LOCK, f"{turns.SHARED_HOST}laptop.test")
    await redis.aclose()


def _picture_turn():
    return gpu_turn(wait=1, hold=30)


@pytest.mark.asyncio
async def test_the_ai_waits_for_a_picture_and_gives_up_after_a_while(shared):
    async with _picture_turn():
        with pytest.raises(GPUBusyError):
            async with ai_turn(LAPTOP):
                pass
    async with ai_turn(LAPTOP):
        pass


@pytest.mark.asyncio
async def test_a_picture_starts_after_the_running_answer(shared):
    order = []

    async def answer():
        async with ai_turn(LAPTOP):
            order.append("answer starts")
            await asyncio.sleep(0.2)
            order.append("answer ends")

    task = asyncio.create_task(answer())
    await asyncio.sleep(0.05)
    async with _picture_turn():
        order.append("picture")
    await task
    assert order == ["answer starts", "answer ends", "picture"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "setting"),
    [("https://cloud.test/v1", {}), (LAPTOP, {"comfyui_shares_gpu": False})],
)
async def test_an_ai_server_elsewhere_does_not_wait(shared, monkeypatch, url, setting):
    for name, value in setting.items():
        monkeypatch.setattr(shared, name, value)
    async with _picture_turn():
        async with ai_turn(url):
            pass


@pytest.mark.asyncio
async def test_a_card_shared_by_a_users_own_server_counts_for_everybody(shared, monkeypatch):
    monkeypatch.setattr(shared, "comfyui_url", None)
    await remember_shared_hosts(["http://laptop.test:8188", LAPTOP])
    async with _picture_turn():
        with pytest.raises(GPUBusyError):
            async with ai_turn(LAPTOP):
                pass
        async with ai_turn("https://cloud.test/v1"):
            pass


@pytest.mark.asyncio
async def test_without_redis_the_ai_still_answers(shared, monkeypatch):
    monkeypatch.setattr(turns, "get_redis", AsyncMock(side_effect=RedisConnectionError("down")))
    async with ai_turn(LAPTOP):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["text", "photo"])
async def test_a_busy_card_is_not_retried_and_sends_nothing(shared, call):
    ai = AIService()
    with patch.object(httpx.AsyncClient, "post", AsyncMock()) as post:
        async with _picture_turn():
            with pytest.raises(GPUBusyError):
                await (
                    ai.generate_text("Hi")
                    if call == "text"
                    else ai._call_with_fallback([], "photo task")
                )
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_ollama_is_unloaded_and_checked(shared):
    calls, loaded = [], [["words"], ["words"], []]

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": loaded.pop(0)})
        return httpx.Response(200, json={})

    laptop = comfyui.Ollama(LAPTOP, frozenset({"eyes", "words"}))
    await comfyui._unload_ollama(laptop, httpx.MockTransport(answer))
    assert calls == ["/api/generate"] * 2 + ["/api/ps"] * 3


@pytest.mark.asyncio
async def test_a_suggestion_says_that_a_picture_is_being_made(client, auth_headers):
    busy = AsyncMock(side_effect=GPUBusyError("busy"))
    with patch("app.api.outfits.RecommendationService.generate_recommendations", busy):
        response = await client.post(
            "/api/v1/outfits/suggest", json={"occasion": "casual"}, headers=auth_headers
        )
    assert response.status_code == 503
    assert response.json()["error_code"] == "AI_BUSY_WITH_PICTURE"
