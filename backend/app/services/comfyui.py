"""Pictures made by a ComfyUI server that the operator runs, usually on another machine.

The workflow is a file exported from ComfyUI with "Export (API)". wardrowbe finds the nodes it
has to fill by their titles, so any image editing model works and the file needs no other change.
"""

import asyncio
import copy
import json
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image

from app.config import get_settings
from app.utils.errors import Coded
from app.utils.gpu_turn import MARGIN_SECONDS, GPUBusyError, gpu_turn, remember_shared_hosts
from app.utils.wake import kept_awake

logger = logging.getLogger(__name__)

PERSON = "wardrowbe person"
GARMENTS = "wardrowbe garments"
PROMPT = "wardrowbe prompt"
# The text input is called differently by the encoder nodes of different models.
TEXT_INPUTS = ("text", "prompt")
SEED_INPUTS = ("seed", "noise_seed")
MAX_SEED = 2**32 - 1

POLL_SECONDS = 2.0
# A proxy may have to wake the computer first.
REQUEST_TIMEOUT = httpx.Timeout(150, connect=10)
UNLOAD_CHECKS = 20
# Cleaning up is not worth waking a computer that fell asleep.
CLEANUP_TIMEOUT = httpx.Timeout(10)
# How long a sleeping computer gets to wake up before the work is put off.
WAKE_TIMEOUT = httpx.Timeout(60, connect=10)
# How a proxy says that nobody answers behind it.
NOBODY_THERE = (502, 503, 504)
# Shorter than the time a reverse proxy in front of wardrowbe waits for an answer.
TEST_TIMEOUT = httpx.Timeout(20, connect=5)

# The built-in workflow is quick enough to try on ten outfits. A photo that has to keep every line of
# a pattern gets more pixels.
DETAILED_MEGAPIXELS = 1.0

BUILT_IN_WORKFLOW = Path(__file__).resolve().parents[1] / "workflows/flux2-klein.json"

Workflow = dict[str, dict]


class ComfyUIError(Coded, Exception):
    """The picture could not be made; `code` says why in a way the user can be shown."""

    code = "COMFYUI_FAILED"


def _is_away(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in NOBODY_THERE
    return isinstance(error, httpx.TransportError)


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


@lru_cache(maxsize=4)
def _load_workflow(path: str | Path) -> Workflow | None:
    try:
        return check_workflow(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        logger.error("The ComfyUI workflow cannot be used: %s", e)
        return None


@dataclass(frozen=True)
class Ollama:
    url: str
    models: frozenset[str]


@dataclass(frozen=True)
class PictureServer:
    """One ComfyUI and, when they share a graphics card, the Ollama servers next to it."""

    url: str
    workflow: Workflow
    shares_gpu: bool = False
    ollamas: tuple[Ollama, ...] = ()


def _workflow() -> Workflow | None:
    return _load_workflow(get_settings().comfyui_workflow or BUILT_IN_WORKFLOW)


def in_detail(server: PictureServer) -> PictureServer:
    """The same server with larger pictures. A workflow of the operator stays as it is."""
    if get_settings().comfyui_workflow:
        return server
    workflow = copy.deepcopy(server.workflow)
    for node in workflow.values():
        if node["class_type"] == "ImageScaleToTotalPixels":
            node["inputs"]["megapixels"] = DETAILED_MEGAPIXELS
    return replace(server, workflow=workflow)


def _models(*names: str | None) -> frozenset[str]:
    """Each name may be a list with commas, which rotates between models."""
    return frozenset(m.strip() for name in names if name for m in name.split(",") if m.strip())


def picture_server(
    own: dict | None = None, ai_endpoints: list[dict] | None = None
) -> PictureServer | None:
    """The user's `own` server, else the operator's; None when there is none that can be used."""
    settings = get_settings()
    url = own["url"] if own else settings.comfyui_url
    workflow = _workflow() if url else None
    if workflow is None:
        return None
    if not (own.get("shares_gpu") if own else settings.comfyui_shares_gpu):
        return PictureServer(url, workflow)

    mine = [
        Ollama(e["url"], _models(e.get("vision_model"), e.get("text_model")))
        for e in ai_endpoints or []
        if e.get("enabled", True) and e.get("url")
    ]
    default = [
        Ollama(settings.ai_base_url, _models(settings.ai_vision_model, settings.ai_text_model))
    ]
    if not settings.ai_base_url:
        default = []
    host = urlsplit(url).hostname
    here = [ollama for ollama in mine + default if urlsplit(ollama.url).hostname == host]
    # The two can be known by different names. Then it is the AI server used first: the
    # operator's setting speaks of the operator's AI server, a user's of their own.
    return PictureServer(
        url, workflow, True, tuple(here or (mine + default if own else default)[:1])
    )


def _made_from(workflow: Workflow, node_id: str) -> set[str]:
    """The node and everything it is made from."""
    found: set[str] = set()
    waiting = [node_id]
    while waiting:
        current = waiting.pop()
        if current in found or current not in workflow:
            continue
        found.add(current)
        waiting += [
            str(value[0])
            for value in workflow[current]["inputs"].values()
            if isinstance(value, list) and value
        ]
    return found


def without_garments(workflow: Workflow) -> Workflow:
    """The workflow with the clothes picture taken out of what the model looks at.

    Works for models that take pictures through ReferenceLatent nodes, like the built-in one. Any
    other workflow stays as it is and gets an empty picture.
    """
    changed = copy.deepcopy(workflow)
    garments = {id_ for id_, node in changed.items() if node in _nodes_titled(changed, GARMENTS)}
    skipped = {
        id_: node["inputs"].get("conditioning")
        for id_, node in changed.items()
        if node["class_type"] == "ReferenceLatent"
        and isinstance(node["inputs"].get("latent"), list)
        and garments & _made_from(changed, str(node["inputs"]["latent"][0]))
    }
    for node in changed.values():
        for name, value in node["inputs"].items():
            while isinstance(value, list) and value and str(value[0]) in skipped:
                value = skipped[str(value[0])]
            node["inputs"][name] = value
    return changed


def _empty_picture() -> bytes:
    output = BytesIO()
    Image.new("RGB", (512, 512), "white").save(output, "JPEG")
    return output.getvalue()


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
            for path, body in (
                ("/queue", {"delete": [prompt_id]}),
                ("/interrupt", {"prompt_id": prompt_id}),
            ):
                await self.client.post(path, json=body, timeout=CLEANUP_TIMEOUT)
        except httpx.HTTPError as e:
            logger.warning("Could not cancel a ComfyUI job: %s", e)

    async def _forget(self, prompt_id: str) -> None:
        try:
            await self.client.post(
                "/history", json={"delete": [prompt_id]}, timeout=CLEANUP_TIMEOUT
            )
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
        except BaseException as e:
            if not _is_away(e):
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
            await self.client.post(
                "/free",
                json={"unload_models": True, "free_memory": True},
                timeout=CLEANUP_TIMEOUT,
            )
        except httpx.HTTPError as e:
            logger.warning("ComfyUI kept its models loaded: %s", e)


async def _unload_ollama(ollama: Ollama, transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Free the graphics memory Ollama holds. Harmless when the AI server is not an Ollama."""
    base_url = ollama.url.rstrip("/").removesuffix("/v1")
    try:
        async with httpx.AsyncClient(
            base_url=base_url, timeout=REQUEST_TIMEOUT, transport=transport
        ) as client:
            for model in sorted(ollama.models):
                await client.post("/api/generate", json={"model": model, "keep_alive": 0})
            # Ollama answers before the memory is free.
            for _ in range(UNLOAD_CHECKS):
                response = await client.get("/api/ps")
                if not response.is_success or not response.json().get("models"):
                    return
                await asyncio.sleep(POLL_SECONDS / 4)
            logger.warning("Ollama still has a model loaded")
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError) as e:
        logger.warning("Could not ask the AI server to free its memory: %s", e)


MakePicture = Callable[[str, bytes, bytes | None, str], Awaitable[bytes]]


@asynccontextmanager
async def picture_session(
    server: PictureServer,
    pictures: int = 1,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[MakePicture]:
    """Make up to `pictures` pictures in a row, with ComfyUI's models loaded only once.

    Gives a function with the arguments of make_picture after the server.
    """

    async def make(name: str, person: bytes, garments: bytes | None, prompt: str) -> bytes:
        used = server
        if garments is None:
            used = replace(server, workflow=without_garments(server.workflow))
            garments = _empty_picture()
        return await _run(used, name, person, garments, prompt, transport)

    if not server.shares_gpu:
        async with kept_awake(server.url):
            yield make
        return
    settings = get_settings()
    await remember_shared_hosts([server.url, *(ollama.url for ollama in server.ollamas)])
    try:
        # A turn may have to wait for one answer of the AI model.
        async with (
            gpu_turn(
                wait=settings.ai_timeout, hold=pictures * settings.comfyui_timeout + MARGIN_SECONDS
            ),
            kept_awake(server.url),
        ):
            await asyncio.gather(*(_unload_ollama(ollama) for ollama in server.ollamas))
            try:
                yield make
            finally:
                async with httpx.AsyncClient(
                    base_url=server.url, timeout=REQUEST_TIMEOUT, transport=transport
                ) as client:
                    await ComfyUI(client).free_memory()
    except GPUBusyError as e:
        raise ComfyUIError("The AI model kept the card busy", code="COMFYUI_TIMED_OUT") from e


async def make_picture(
    server: PictureServer,
    name: str,
    person: bytes,
    garments: bytes | None,
    prompt: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    """A picture of the person in the garments, or in what the prompt says when there are none.

    Raises ComfyUIError when no picture could be made.
    """
    async with picture_session(server, transport=transport) as make:
        return await make(name, person, garments, prompt)


async def _run(
    server: PictureServer,
    name: str,
    person: bytes,
    garments: bytes,
    prompt: str,
    transport: httpx.AsyncBaseTransport | None,
) -> bytes:
    async with httpx.AsyncClient(
        base_url=server.url, timeout=REQUEST_TIMEOUT, transport=transport
    ) as client:
        comfyui = ComfyUI(client)
        try:
            async with asyncio.timeout(get_settings().comfyui_timeout):
                return await comfyui.dress(server.workflow, name, person, garments, prompt)
        except TimeoutError as e:
            raise ComfyUIError("The picture took too long", code="COMFYUI_TIMED_OUT") from e
        except httpx.HTTPStatusError as e:
            logger.error("ComfyUI answered with an error: %s", e.response.status_code)
            if _is_away(e):
                raise ComfyUIError("Nobody answers there", code="COMFYUI_UNREACHABLE") from e
            raise ComfyUIError("ComfyUI answered with an error") from e
        except httpx.HTTPError as e:
            logger.error("ComfyUI could not be reached: %s", type(e).__name__)
            raise ComfyUIError("ComfyUI could not be reached", code="COMFYUI_UNREACHABLE") from e
        except (KeyError, ValueError) as e:
            logger.error("ComfyUI sent an answer that cannot be read: %r", e)
            raise ComfyUIError("ComfyUI sent an answer that cannot be read") from e


def _choices(definition: object) -> list | None:
    """What ComfyUI offers for one input, in its older or its newer notation."""
    if not isinstance(definition, list) or not definition:
        return None
    if isinstance(definition[0], list):
        return definition[0]
    details = definition[1] if len(definition) > 1 else None
    options = details.get("options") if isinstance(details, dict) else None
    return options if isinstance(options, list) else None


async def _missing(client: httpx.AsyncClient, workflow: Workflow) -> list[str]:
    """The nodes and model files the workflow needs and this ComfyUI does not have."""
    filled = [node for title in (PERSON, GARMENTS) for node in _nodes_titled(workflow, title)]
    nodes = [node for node in workflow.values() if node not in filled]
    kinds: Collection[str] = sorted({node["class_type"] for node in nodes})
    answers = await asyncio.gather(*(client.get(f"/object_info/{kind}") for kind in kinds))
    known = {
        kind: answer.json().get(kind) if answer.is_success else None
        for kind, answer in zip(kinds, answers, strict=True)
    }
    missing = {kind for kind in kinds if not known[kind]}
    for node in nodes:
        inputs = (known[node["class_type"]] or {}).get("input") or {}
        offered = {**(inputs.get("required") or {}), **(inputs.get("optional") or {})}
        for name, value in node["inputs"].items():
            choices = _choices(offered.get(name))
            if isinstance(value, str) and choices is not None and value not in choices:
                missing.add(value)
    return sorted(missing)


async def is_there(
    server: PictureServer, transport: httpx.AsyncBaseTransport | None = None
) -> bool:
    """Whether ComfyUI answers. Wakes its computer first when that is set up, for up to a minute."""
    try:
        async with (
            kept_awake(server.url),
            httpx.AsyncClient(
                base_url=server.url, timeout=WAKE_TIMEOUT, transport=transport
            ) as client,
        ):
            (await client.get("/system_stats")).raise_for_status()
        return True
    except (httpx.HTTPError, httpx.InvalidURL) as e:
        # Any other trouble is found, and named better, when the picture is made.
        return not _is_away(e)


async def check_server(url: str, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Whether a ComfyUI answers at this address and has what the workflow needs."""
    code = "COMFYUI_UNREACHABLE"
    try:
        async with httpx.AsyncClient(
            base_url=url, timeout=TEST_TIMEOUT, transport=transport
        ) as client:
            response = await client.get("/system_stats")
            if response.status_code not in NOBODY_THERE:
                code = "COMFYUI_NOT_FOUND"
                response.raise_for_status()
                stats = response.json()
                version = stats["system"].get("comfyui_version")
                devices = [str(d.get("name")) for d in stats.get("devices") or []]
                workflow = _workflow()
                return {
                    "status": "connected",
                    "version": version,
                    "devices": devices,
                    "missing": await _missing(client, workflow) if workflow else [],
                }
    except httpx.ReadTimeout:
        code = "COMFYUI_WAKING"
    except httpx.TransportError:
        code = "COMFYUI_UNREACHABLE"
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, AttributeError):
        pass
    return {"status": "error", "error_code": code}
