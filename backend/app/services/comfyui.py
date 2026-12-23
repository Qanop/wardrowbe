"""Pictures made by a ComfyUI server that the operator runs, usually on another machine.

The workflow is a file exported from ComfyUI with "Export (API)". wardrowbe finds the nodes it
has to fill by their titles, so any image editing model works and the file needs no other change.
"""

import asyncio
import copy
import json
import logging
import random
from functools import lru_cache
from pathlib import Path

import httpx

from app.config import get_settings
from app.utils.errors import Coded
from app.utils.gpu_turn import MARGIN_SECONDS, GPUBusyError, gpu_turn

logger = logging.getLogger(__name__)

PERSON = "wardrowbe person"
GARMENTS = "wardrowbe garments"
PROMPT = "wardrowbe prompt"
# The text input is called differently by the encoder nodes of different models.
TEXT_INPUTS = ("text", "prompt")
SEED_INPUTS = ("seed", "noise_seed")
MAX_SEED = 2**32 - 1

POLL_SECONDS = 2.0
REQUEST_TIMEOUT = httpx.Timeout(60, connect=10)
# A proxy may have to wake the computer first.
UNLOAD_TIMEOUT = httpx.Timeout(150, connect=10)
UNLOAD_CHECKS = 20

Workflow = dict[str, dict]


class ComfyUIError(Coded, Exception):
    """The picture could not be made; `code` says why in a way the user can be shown."""

    code = "COMFYUI_FAILED"


def _nodes_titled(workflow: Workflow, title: str) -> list[dict]:
    return [
        node
        for node in workflow.values()
        if str((node.get("_meta") or {}).get("title", "")).strip().lower() == title
    ]


def _text_input(node: dict) -> str | None:
    return next((name for name in TEXT_INPUTS if isinstance(node["inputs"].get(name), str)), None)


def check_workflow(workflow: object) -> Workflow:
    """The workflow, or a ValueError that tells the operator what to change in it."""
    if not isinstance(workflow, dict) or not all(
        isinstance(node, dict) and "class_type" in node and isinstance(node.get("inputs"), dict)
        for node in workflow.values()
    ):
        raise ValueError('not in API format: export it from ComfyUI with "Export (API)"')
    for title in (PERSON, GARMENTS):
        nodes = _nodes_titled(workflow, title)
        if not nodes:
            raise ValueError(f'no node is titled "{title}"')
        if any("image" not in node["inputs"] for node in nodes):
            raise ValueError(f'the node titled "{title}" must be a Load Image node')
    if any(_text_input(node) is None for node in _nodes_titled(workflow, PROMPT)):
        raise ValueError(f'the node titled "{PROMPT}" has no text to fill')
    return workflow


@lru_cache(maxsize=1)
def _load_workflow(path: str) -> Workflow | None:
    try:
        return check_workflow(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        logger.error("The ComfyUI workflow cannot be used: %s", e)
        return None


def configured_workflow() -> Workflow | None:
    """The workflow to run, or None when pictures are switched off or set up wrongly."""
    settings = get_settings()
    if not settings.comfyui_url or not settings.comfyui_workflow:
        return None
    return _load_workflow(settings.comfyui_workflow)


def fill_workflow(workflow: Workflow, person: str, garments: str, prompt: str) -> Workflow:
    filled = copy.deepcopy(workflow)
    for title, image in ((PERSON, person), (GARMENTS, garments)):
        for node in _nodes_titled(filled, title):
            node["inputs"]["image"] = image
    for node in _nodes_titled(filled, PROMPT):
        node["inputs"][_text_input(node)] = prompt
    # ComfyUI answers an unchanged workflow from its cache, without making a new picture.
    seed = random.randint(0, MAX_SEED)
    for node in filled.values():
        for name in SEED_INPUTS:
            if isinstance(node["inputs"].get(name), int):
                node["inputs"][name] = seed
    return filled


def _picture_of(entry: dict) -> dict:
    status = entry.get("status") or {}
    if status.get("status_str") == "error":
        logger.error("ComfyUI could not finish the workflow: %s", _reason(status))
        raise ComfyUIError("ComfyUI could not finish the workflow")
    images = [
        image
        for output in (entry.get("outputs") or {}).values()
        for image in output.get("images") or []
    ]
    if not images:
        raise ComfyUIError("The workflow made no picture")
    # A workflow may also show steps on the way in preview nodes.
    return next((image for image in images if image.get("type") == "output"), images[-1])


def _reason(status: dict) -> str:
    for message in status.get("messages") or []:
        if isinstance(message, list | tuple) and message[0] == "execution_error":
            return str(message[1].get("exception_message", ""))[:500]
    return "no reason given"


class ComfyUI:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def _upload(self, name: str, image: bytes) -> str:
        """Upload into the folder ComfyUI empties by itself; returns the name for a Load Image node."""
        response = await self.client.post(
            "/upload/image",
            files={"image": (name, image, "image/jpeg")},
            data={"type": "temp", "overwrite": "true"},
        )
        response.raise_for_status()
        return f"{response.json()['name']} [temp]"

    async def _queue(self, workflow: Workflow) -> str:
        response = await self.client.post("/prompt", json={"prompt": workflow})
        if response.status_code == 400:
            logger.error("ComfyUI refused the workflow: %s", response.text[:1000])
            raise ComfyUIError("ComfyUI refused the workflow")
        response.raise_for_status()
        return response.json()["prompt_id"]

    async def _finished(self, prompt_id: str) -> dict:
        while True:
            response = await self.client.get(f"/history/{prompt_id}")
            response.raise_for_status()
            if entry := response.json().get(prompt_id):
                return entry
            await asyncio.sleep(POLL_SECONDS)

    async def _give_up(self, prompt_id: str) -> None:
        try:
            await self.client.post("/queue", json={"delete": [prompt_id]})
            await self.client.post("/interrupt", json={"prompt_id": prompt_id})
        except httpx.HTTPError as e:
            logger.warning("Could not cancel a ComfyUI job: %s", e)

    async def _forget(self, prompt_id: str) -> None:
        try:
            await self.client.post("/history", json={"delete": [prompt_id]})
        except httpx.HTTPError as e:
            logger.warning("Could not remove a ComfyUI job from its history: %s", e)

    async def dress(
        self, workflow: Workflow, name: str, person: bytes, garments: bytes, prompt: str
    ) -> bytes:
        filled = fill_workflow(
            workflow,
            await self._upload(f"wardrowbe-{name}-person.jpg", person),
            await self._upload(f"wardrowbe-{name}-garments.jpg", garments),
            prompt,
        )
        prompt_id = await self._queue(filled)
        try:
            entry = await self._finished(prompt_id)
        except BaseException:
            await self._give_up(prompt_id)
            raise
        try:
            picture = _picture_of(entry)
            response = await self.client.get(
                "/view",
                params={key: picture.get(key, "") for key in ("filename", "subfolder", "type")},
            )
            response.raise_for_status()
            return response.content
        finally:
            await self._forget(prompt_id)

    async def free_memory(self) -> None:
        try:
            await self.client.post("/free", json={"unload_models": True, "free_memory": True})
        except httpx.HTTPError as e:
            logger.warning("ComfyUI kept its models loaded: %s", e)


async def _unload_ollama(transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Free the graphics memory Ollama holds. Harmless when the AI server is not an Ollama."""
    settings = get_settings()
    if not settings.ai_base_url:
        return
    base_url = settings.ai_base_url.rstrip("/").removesuffix("/v1")
    models = {
        model.strip()
        for names in (settings.ai_vision_model, settings.ai_text_model)
        for model in names.split(",")
        if model.strip()
    }
    try:
        async with httpx.AsyncClient(
            base_url=base_url, timeout=UNLOAD_TIMEOUT, transport=transport
        ) as client:
            for model in sorted(models):
                await client.post("/api/generate", json={"model": model, "keep_alive": 0})
            # Ollama answers before the memory is free.
            for _ in range(UNLOAD_CHECKS):
                response = await client.get("/api/ps")
                if not response.is_success or not response.json().get("models"):
                    return
                await asyncio.sleep(POLL_SECONDS / 4)
            logger.warning("Ollama still has a model loaded")
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        logger.warning("Could not ask the AI server to free its memory: %s", e)


async def make_picture(
    name: str,
    person: bytes,
    garments: bytes,
    prompt: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    """A picture of the person in the garments. Raises ComfyUIError when there is none."""
    settings = get_settings()
    workflow = configured_workflow()
    if workflow is None:
        raise ComfyUIError("Pictures are not set up", code="TRY_ON_DISABLED")
    if not settings.comfyui_shares_gpu:
        return await _run(workflow, name, person, garments, prompt, transport)
    try:
        # A turn may have to wait for one answer of the AI model.
        async with gpu_turn(
            wait=settings.ai_timeout, hold=settings.comfyui_timeout + MARGIN_SECONDS
        ):
            await _unload_ollama()
            return await _run(workflow, name, person, garments, prompt, transport)
    except GPUBusyError as e:
        raise ComfyUIError("The AI model kept the card busy", code="COMFYUI_TIMED_OUT") from e


async def _run(
    workflow: Workflow,
    name: str,
    person: bytes,
    garments: bytes,
    prompt: str,
    transport: httpx.AsyncBaseTransport | None,
) -> bytes:
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.comfyui_url, timeout=REQUEST_TIMEOUT, transport=transport
    ) as client:
        comfyui = ComfyUI(client)
        try:
            async with asyncio.timeout(settings.comfyui_timeout):
                return await comfyui.dress(workflow, name, person, garments, prompt)
        except TimeoutError as e:
            raise ComfyUIError("The picture took too long", code="COMFYUI_TIMED_OUT") from e
        except httpx.HTTPStatusError as e:
            logger.error("ComfyUI answered with an error: %s", e.response.status_code)
            raise ComfyUIError("ComfyUI answered with an error") from e
        except httpx.HTTPError as e:
            logger.error("ComfyUI could not be reached: %s", type(e).__name__)
            raise ComfyUIError("ComfyUI could not be reached", code="COMFYUI_UNREACHABLE") from e
        except (KeyError, ValueError) as e:
            logger.error("ComfyUI sent an answer that cannot be read: %r", e)
            raise ComfyUIError("ComfyUI sent an answer that cannot be read") from e
        finally:
            if settings.comfyui_shares_gpu:
                await comfyui.free_memory()
