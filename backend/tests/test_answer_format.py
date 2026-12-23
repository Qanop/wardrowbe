import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.services.ai_service import AIService
from app.services.comfyui import check_workflow
from app.services.outfit_mirror import MIRROR_EXAMPLE
from app.services.pairing_service import PairingService
from app.utils import answer_format
from app.utils.answer_format import LOOK, MIRROR, OUTFIT, OUTFITS, TAGS, pairings
from app.utils.garment_vocabulary import color_from_answer

ASK = [{"role": "user", "content": "hi"}]
REFUSALS = {
    "openai": (400, "Unsupported parameter: 'response_format' is not supported with this model."),
    "deepseek": (400, "This response_format type is unavailable now"),
    "ollama": (500, "failed to load model vocabulary required for format"),
    "no reason given": (422, "Unprocessable Entity"),
}


def _response(status: int, body: dict) -> httpx.Response:
    return httpx.Response(status, json=body, request=httpx.Request("POST", "http://ai.test/v1"))


def _answer(content: str = "{}") -> httpx.Response:
    message = {"role": "assistant", "content": content}
    return _response(200, {"choices": [{"message": message, "finish_reason": "stop"}]})


def _error(status: int, message: str) -> httpx.Response:
    return _response(status, {"error": {"message": message}})


@pytest.fixture
def service():
    service = AIService()
    service.settings = service.settings.model_copy(
        update={"ai_max_retries": 1, "ai_reasoning_effort": "none", "ai_fixed_answer_format": True}
    )
    return service


async def _ask(service: AIService, way: str, schema: dict | None = OUTFITS) -> None:
    if way == "text":
        await service.generate_text("hi", answer_schema=schema)
        return
    _, error, _ = await service._call_with_fallback(ASK, "tags", answer_schema=schema)
    if error:
        raise error


def _bodies(post) -> list[dict]:
    return [call.kwargs["json"] for call in post.call_args_list]


@pytest.mark.parametrize("way", ["text", "photo"])
async def test_the_schema_is_sent(service, way):
    with patch("httpx.AsyncClient.post", side_effect=[_answer()]) as post:
        await _ask(service, way)

    (body,) = _bodies(post)
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == OUTFITS


@pytest.mark.parametrize("way", ["text", "photo"])
@pytest.mark.parametrize("refusal", REFUSALS.values(), ids=REFUSALS.keys())
async def test_an_endpoint_that_refuses_the_schema_is_asked_without_it(service, way, refusal):
    with patch("httpx.AsyncClient.post", side_effect=[_error(*refusal), _answer()]) as post:
        await _ask(service, way)

    _, second = _bodies(post)
    assert "response_format" not in second
    assert second["reasoning_effort"] == "none"


@pytest.mark.parametrize("way", ["text", "photo"])
async def test_a_refusal_in_a_successful_response_counts_too(service, way):
    refusal = _error(200, "response format json_schema is not supported")
    with patch("httpx.AsyncClient.post", side_effect=[refusal, _answer()]) as post:
        await _ask(service, way)

    assert "response_format" not in _bodies(post)[1]


@pytest.mark.parametrize("way", ["text", "photo"])
async def test_several_refusals_do_not_use_up_the_only_try(service, way):
    replies = [
        _error(400, "Unsupported parameter: 'reasoning_effort'"),
        _error(400, "Unknown name response_format"),
        _answer(),
    ]
    with patch("httpx.AsyncClient.post", side_effect=replies) as post:
        await _ask(service, way)

    _, second, third = _bodies(post)
    assert "response_format" in second and "reasoning_effort" not in second
    assert "response_format" not in third


@pytest.mark.parametrize("way", ["text", "photo"])
async def test_a_server_error_is_not_a_refusal(service, way):
    with patch("httpx.AsyncClient.post", side_effect=[_error(500, "out of memory")]) as post:
        with pytest.raises(httpx.HTTPStatusError):
            await _ask(service, way)

    assert post.call_count == 1


@pytest.mark.parametrize("way", ["text", "photo"])
async def test_it_can_be_switched_off(service, way):
    service.settings = service.settings.model_copy(update={"ai_fixed_answer_format": False})
    with patch("httpx.AsyncClient.post", side_effect=[_answer()]) as post:
        await _ask(service, way)

    assert "response_format" not in _bodies(post)[0]


def _objects(schema: dict):
    if schema.get("type") == "object":
        yield schema
    children = [*schema.get("properties", {}).values(), *schema.get("anyOf", [])]
    if "items" in schema:
        children.append(schema["items"])
    for child in children:
        yield from _objects(child)


@pytest.mark.parametrize("schema", [OUTFIT, OUTFITS, TAGS, LOOK, MIRROR, pairings(3)])
def test_every_object_is_complete_and_closed(schema):
    assert schema["type"] == "object"
    for part in _objects(schema):
        assert part["additionalProperties"] is False
        assert part["required"] == list(part["properties"])


def test_types_and_colours_stay_open():
    garment = MIRROR["properties"]["garments"]["items"]["properties"]
    assert garment["type"] == {"type": "string"}
    assert "enum" not in garment["color"]["anyOf"][0]
    assert TAGS["properties"]["type"] == TAGS["properties"]["primary_color"] == {"type": "string"}


def test_only_the_optional_tags_may_be_null():
    """A model that may answer null does so, even where the prompt says "required"."""
    optional = {name for name, part in TAGS["properties"].items() if "anyOf" in part}
    assert optional == {"subtype", "material", "fit"}


def test_a_garment_in_a_photo_may_leave_out_what_cannot_be_seen():
    for schema in (LOOK, MIRROR):
        garment = schema["properties"]["garments"]["items"]["properties"]
        assert [name for name, part in garment.items() if "anyOf" not in part] == ["type"]
    assert "anyOf" in MIRROR["properties"]["comment"]


def test_the_schemas_ask_for_what_the_prompts_show():
    prompt = (Path(answer_format.__file__).parents[1] / "prompts/clothing_analysis.txt").read_text()
    shown = json.loads(prompt[prompt.rindex('{"type"') :])
    assert list(TAGS["properties"]) == list(shown)
    assert list(MIRROR["properties"]) == list(MIRROR_EXAMPLE)
    garment = MIRROR["properties"]["garments"]["items"]["properties"]
    assert list(garment) == list(MIRROR_EXAMPLE["garments"][0])


@pytest.mark.parametrize(
    "reply",
    [
        '{"pairings": [{"items": [1, 2]}, {"items": [1, 3]}]}',
        '[{"items": [1, 2]}, {"items": [1, 3]}]',
        '```json\n{"pairings": [{"items": [1, 2]}, {"items": [1, 3]}]}\n```',
        '```json\n[{"items": [1, 2]}, // first\n {"items": [1, 3]}]\n```',
        'Here you go: {"pairings": [{"items": [1, 2]}, {"items": [1, 3]}]} Enjoy!',
    ],
)
def test_pairings_are_read_with_and_without_the_format(reply):
    found = PairingService(None)._parse_ai_response(reply)
    assert [pairing["items"] for pairing in found] == [[1, 2], [1, 3]]


def test_the_ready_made_workflow_can_be_used():
    path = Path(__file__).resolve().parents[2] / "docs/comfyui-flux2-klein.json"
    if not path.exists():
        pytest.skip("docs are not available in this environment")
    workflow = check_workflow(json.loads(path.read_text()))
    links = [v for n in workflow.values() for v in n["inputs"].values() if isinstance(v, list)]
    assert all(node in workflow for node, _ in links)


@pytest.mark.parametrize(
    ("answer", "color"),
    [
        ("pale-pink", "pink"),
        ("Navy Blue", "navy"),
        ("dark denim blue", "blue"),
        ("light blue", "light-blue"),
        ("multicolor", None),
        ("", None),
    ],
)
def test_shades_the_vocabulary_does_not_list_are_still_read(answer, color):
    assert color_from_answer(answer) == color
    tags = AIService()._parse_tags_from_response(
        json.dumps({"type": "shirt", "primary_color": answer})
    )
    assert tags.primary_color == color
