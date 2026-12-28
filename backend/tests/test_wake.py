"""The computer with Ollama and ComfyUI is woken, and kept awake while it works."""

import asyncio
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import get_settings
from app.utils import wake
from app.utils.wake import kept_awake, send_wake_signal

LAPTOP = "http://laptop.test:8188"
WAKE = "/api/v1/users/me/preferences/wake"


@pytest.fixture
def settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "wake_url", "http://wake.test/now")
    monkeypatch.setattr(settings, "comfyui_url", LAPTOP)
    monkeypatch.setattr(settings, "ai_base_url", "http://ai.test/v1")
    monkeypatch.setattr(wake, "SIGNAL_SECONDS", 0.02)
    return settings


@pytest.fixture
def signal():
    with patch.object(wake, "send_wake_signal", AsyncMock(return_value=True)) as signal:
        yield signal


@pytest.mark.asyncio
async def test_signals_go_on_until_the_work_is_done(settings, signal):
    async with kept_awake(LAPTOP):
        await asyncio.sleep(0.1)
    sent = signal.await_count
    assert sent >= 2
    await asyncio.sleep(0.06)
    assert signal.await_count == sent


@pytest.mark.asyncio
@pytest.mark.parametrize("url, wake_url", [("http://theirs.test", "http://w.test"), (LAPTOP, None)])
async def test_no_signal(settings, signal, monkeypatch, url, wake_url):
    """A server of the user's own is not the computer WAKE_URL wakes."""
    monkeypatch.setattr(settings, "wake_url", wake_url)
    async with kept_awake(url):
        await asyncio.sleep(0.03)
    signal.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, sent", [(200, True), (502, False), (None, False)])
async def test_a_signal_that_fails_does_not_stop_the_work(settings, answer, sent):
    def respond(request):
        assert (request.method, str(request.url)) == ("POST", "http://wake.test/now")
        if answer is None:
            raise httpx.ConnectError("off")
        return httpx.Response(answer)

    assert await send_wake_signal(httpx.MockTransport(respond)) is sent


@pytest.mark.asyncio
async def test_waking_from_the_settings(client, auth_headers, settings, monkeypatch):
    with patch("app.api.preferences.send_wake_signal", AsyncMock(return_value=True)) as signal:
        assert (await client.post(WAKE, headers=auth_headers)).json() == {"sent": True}
        signal.return_value = False
        response = await client.post(WAKE, headers=auth_headers)
        assert response.status_code == 502 and response.json()["error_code"] == "WAKE_FAILED"
        monkeypatch.setattr(settings, "wake_url", None)
        assert (await client.post(WAKE, headers=auth_headers)).status_code == 404
    assert (await client.post(WAKE)).status_code == 401
