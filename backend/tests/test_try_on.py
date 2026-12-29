"""Try-on pictures: the ComfyUI connection, the worker job and the API around them."""

import json
from io import BytesIO
from pathlib import Path
from typing import get_args
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from httpx import AsyncClient
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.try_on import MakePictureRequest
from app.config import get_settings
from app.models import ClothingItem, Outfit, OutfitItem, User
from app.models.item import ItemStatus
from app.models.outfit import OutfitSource, OutfitStatus
from app.services import comfyui
from app.services.comfyui import (
    BUILT_IN_WORKFLOW,
    ComfyUIError,
    check_server,
    check_workflow,
    fill_workflow,
    make_picture,
    picture_server,
)
from app.services.try_on_service import POSES, TryOnService, garment_board, in_sight, try_on_prompt
from app.workers import try_on as worker
from tests.migration_helpers import migration_downgrade
from tests.test_inspo import family_member  # noqa: F401

PHOTO = "/api/v1/try-on/photo"
OUTFITS = "/api/v1/try-on/outfits"
PREFERENCES = "/api/v1/users/me/preferences"


def _image(color: str = "navy", size: tuple[int, int] = (300, 500), kind: str = "JPEG") -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color).save(output, kind)
    return output.getvalue()


def _node(class_type: str, title: str = "", **inputs) -> dict:
    return {"class_type": class_type, "inputs": inputs, "_meta": {"title": title}}


def _workflow() -> dict:
    return {
        "1": _node("LoadImage", "Wardrowbe person", image="a.png"),
        "2": _node("LoadImage", "wardrowbe garments", image="b.png"),
        "3": _node("CLIPTextEncode", "wardrowbe prompt", text="old", clip=["9", 0]),
        "4": _node("KSampler", "KSampler", seed=1, steps=4),
        "5": _node("SaveImage", "Save", images=["4", 0]),
    }


@pytest.fixture
def enabled(tmp_path, monkeypatch):
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(_workflow()))
    settings = get_settings()
    monkeypatch.setattr(settings, "comfyui_url", "http://comfyui.test")
    monkeypatch.setattr(settings, "comfyui_workflow", str(path))
    monkeypatch.setattr(comfyui, "POLL_SECONDS", 0)
    return settings


class FakeComfyUI:
    """Answers like ComfyUI does, and remembers what it was asked."""

    def __init__(self, entry: dict | None = None, waits: int = 1, queue_status: int = 200):
        self.entry = entry
        self.waits = waits
        self.queue_status = queue_status
        self.calls: list[str] = []
        self.workflow: dict = {}
        self.viewed: dict = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if path == "/upload/image":
            assert b'name="type"\r\n\r\ntemp' in request.content
            name = "person.jpg" if b"-person.jpg" in request.content else "garments.jpg"
            return httpx.Response(200, json={"name": name, "subfolder": "", "type": "temp"})
        if path == "/prompt":
            self.workflow = json.loads(request.content)["prompt"]
            return httpx.Response(self.queue_status, json={"prompt_id": "p1"})
        if path == "/history/p1":
            self.waits -= 1
            return httpx.Response(200, json={} if self.waits >= 0 else {"p1": self.entry})
        if path == "/view":
            self.viewed = dict(request.url.params)
            return httpx.Response(200, content=_image(kind="PNG"))
        return httpx.Response(200)

    async def run(self) -> bytes:
        return await make_picture(
            picture_server(),
            "o1",
            b"person",
            b"garments",
            "Dress them",
            transport=httpx.MockTransport(self),
        )


def _finished(*images: dict, status: str = "success", messages: list | None = None) -> dict:
    return {
        "outputs": {"5": {"images": list(images)}} if images else {},
        "status": {
            "status_str": status,
            "completed": status == "success",
            "messages": messages or [],
        },
    }


SAVED = {"filename": "out.png", "subfolder": "", "type": "output"}
STEP = {"filename": "step.png", "subfolder": "", "type": "temp"}


class TestWorkflow:
    def test_only_the_titled_nodes_and_the_seed_change(self):
        original = _workflow()
        filled = fill_workflow(original, "p [temp]", "g [temp]", "Dress them")

        assert filled["1"]["inputs"] == {"image": "p [temp]"}
        assert filled["2"]["inputs"] == {"image": "g [temp]"}
        assert filled["3"]["inputs"] == {"text": "Dress them", "clip": ["9", 0]}
        assert filled["4"]["inputs"]["steps"] == 4
        assert filled["5"] == original["5"]
        assert original == _workflow()

    def test_two_runs_use_different_seeds(self):
        seeds = {fill_workflow(_workflow(), "", "", "")["4"]["inputs"]["seed"] for _ in range(5)}
        assert len(seeds) > 1

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            (lambda w: {"nodes": [], "links": []}, "API format"),
            (lambda w: [], "API format"),
            (lambda w: {k: v for k, v in w.items() if k != "2"}, "wardrowbe garments"),
            (lambda w: {**w, "1": _node("X", "wardrowbe person", text="")}, "Load Image"),
            (lambda w: {**w, "3": _node("X", "wardrowbe prompt", text=["7", 0])}, "no text"),
        ],
        ids=["editor-format", "list", "missing-node", "wrong-node", "linked-text"],
    )
    def test_an_unusable_workflow_says_what_is_wrong(self, change, message):
        with pytest.raises(ValueError, match=message):
            check_workflow(change(_workflow()))


LAPTOP = "http://laptop.test:11434/v1"
CLOUD = "https://cloud.test/v1"


def _endpoint(url: str, enabled: bool = True) -> dict:
    return {"url": url, "vision_model": "eyes, eyes2", "text_model": "words", "enabled": enabled}


class TestPictureServer:
    def test_without_an_address_there_is_none(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "comfyui_url", None)
        assert picture_server() is None

    def test_an_address_is_enough(self, enabled, monkeypatch):
        monkeypatch.setattr(enabled, "comfyui_workflow", None)
        assert picture_server().workflow == json.loads(BUILT_IN_WORKFLOW.read_text())

    def test_the_users_own_comes_first(self, enabled, monkeypatch):
        monkeypatch.setattr(enabled, "comfyui_shares_gpu", True)
        server = picture_server({"url": "http://mine.test", "shares_gpu": False})
        assert (server.url, server.shares_gpu, server.ollamas) == ("http://mine.test", False, ())

    @pytest.mark.parametrize(
        ("own", "endpoints", "expected"),
        [
            (None, [], [CLOUD]),
            (None, [_endpoint(LAPTOP)], [CLOUD]),
            ("http://laptop.test:8188", [_endpoint(CLOUD), _endpoint(LAPTOP)], [LAPTOP]),
            ("http://192.0.2.7:8188", [_endpoint(LAPTOP)], [LAPTOP]),
            ("http://192.0.2.7:8188", [_endpoint(LAPTOP, enabled=False)], [CLOUD]),
            ("http://192.0.2.7:8188", None, [CLOUD]),
        ],
    )
    def test_which_ai_server_shares_the_card(self, enabled, monkeypatch, own, endpoints, expected):
        monkeypatch.setattr(enabled, "comfyui_shares_gpu", True)
        monkeypatch.setattr(enabled, "ai_base_url", CLOUD)
        server = picture_server({"url": own, "shares_gpu": True} if own else None, endpoints)
        assert [ollama.url for ollama in server.ollamas] == expected
        if expected == [LAPTOP]:
            assert server.ollamas[0].models == {"eyes", "eyes2", "words"}


class TestCheckServer:
    async def _check(self, answer) -> dict:
        return await check_server("http://comfyui.test", httpx.MockTransport(answer))

    @pytest.mark.asyncio
    async def test_it_names_what_the_workflow_needs_and_the_server_lacks(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "comfyui_workflow", None)
        kinds = {n["class_type"]: n for n in json.loads(BUILT_IN_WORKFLOW.read_text()).values()}

        def answer(request: httpx.Request) -> httpx.Response:
            kind = request.url.path.rpartition("/")[2]
            if kind == "system_stats":
                stats = {"system": {"comfyui_version": "0.49.3"}, "devices": [{"name": "GPU"}]}
                return httpx.Response(200, json=stats)
            if kind == "VAEDecode":
                return httpx.Response(200, json={})
            names = {
                name: ["COMBO", {"options": [value]}]
                for name, value in kinds[kind]["inputs"].items()
                if isinstance(value, str) and name != "text"
            }
            if kind == "UNETLoader":
                names["unet_name"] = [["other.safetensors"], {}]
            return httpx.Response(200, json={kind: {"input": {"required": names}}})

        result = await self._check(answer)
        assert result == {
            "status": "connected",
            "version": "0.49.3",
            "devices": ["GPU"],
            "missing": ["VAEDecode", kinds["UNETLoader"]["inputs"]["unet_name"]],
        }

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("answer", "code"),
        [
            (httpx.ConnectError("refused"), "COMFYUI_UNREACHABLE"),
            (httpx.ConnectTimeout("off"), "COMFYUI_UNREACHABLE"),
            (httpx.ReadTimeout("asleep"), "COMFYUI_WAKING"),
            (httpx.Response(504), "COMFYUI_UNREACHABLE"),
            (httpx.Response(404), "COMFYUI_NOT_FOUND"),
            (httpx.Response(200, text="<html>"), "COMFYUI_NOT_FOUND"),
            (httpx.Response(200, json=["a"]), "COMFYUI_NOT_FOUND"),
        ],
    )
    async def test_why_it_cannot_be_used(self, answer, code):
        def reply(request):
            if isinstance(answer, Exception):
                raise answer
            return answer

        assert await self._check(reply) == {"status": "error", "error_code": code}


class TestPreferences:
    @pytest.mark.asyncio
    async def test_the_address_is_kept_until_it_is_cleared(self, client, auth_headers):
        async def save(value) -> httpx.Response:
            return await client.patch(
                PREFERENCES, json={"picture_server": value}, headers=auth_headers
            )

        saved = await save({"url": " http://192.0.2.7:8188/ "})
        assert saved.json()["picture_server"] == {
            "url": "http://192.0.2.7:8188",
            "shares_gpu": False,
        }
        await client.patch(PREFERENCES, json={"variety_level": "high"}, headers=auth_headers)
        kept = await client.get(PREFERENCES, headers=auth_headers)
        assert kept.json()["picture_server"]["url"] == "http://192.0.2.7:8188"
        assert (await save(None)).json()["picture_server"] is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "url", ["", "laptop:8188", "ftp://a", "http://", "http://a:b", "x" * 600]
    )
    async def test_an_address_that_cannot_be_one(self, client, auth_headers, url):
        for response in (
            await client.patch(
                PREFERENCES, json={"picture_server": {"url": url}}, headers=auth_headers
            ),
            await client.post(
                f"{PREFERENCES}/test-picture-server", json={"url": url}, headers=auth_headers
            ),
        ):
            assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_without_an_address_the_servers_own_setting_is_tested(
        self, client, auth_headers, monkeypatch
    ):
        url = f"{PREFERENCES}/test-picture-server"
        monkeypatch.setattr(get_settings(), "comfyui_url", None)
        assert (await client.post(url, headers=auth_headers)).status_code == 400
        monkeypatch.setattr(get_settings(), "comfyui_url", "http://comfyui.test")
        check = AsyncMock(return_value={"status": "connected"})
        with patch("app.api.preferences.check_server", check):
            assert (await client.post(url, headers=auth_headers)).status_code == 200
        check.assert_awaited_once_with("http://comfyui.test")

    @pytest.mark.asyncio
    async def test_the_defaults_show_no_password(self, client, auth_headers, enabled, monkeypatch):
        monkeypatch.setattr(enabled, "ai_base_url", "http://me:secret@laptop.test:11434/v1")
        monkeypatch.setattr(enabled, "ai_vision_model", "eyes")
        monkeypatch.setattr(enabled, "ai_text_model", "words")
        response = await client.get(f"{PREFERENCES}/server-defaults", headers=auth_headers)
        assert response.json() == {
            "ai": {"host": "laptop.test:11434", "vision_model": "eyes", "text_model": "words"},
            "picture_server": "comfyui.test",
            "can_wake": False,
        }


class TestMakePicture:
    @pytest.mark.asyncio
    async def test_the_saved_picture_is_returned_and_the_job_forgotten(self, enabled):
        server = FakeComfyUI(_finished(STEP, SAVED), waits=2)

        picture = await server.run()

        assert Image.open(BytesIO(picture)).format == "PNG"
        assert server.workflow["1"]["inputs"]["image"] == "person.jpg [temp]"
        assert server.workflow["2"]["inputs"]["image"] == "garments.jpg [temp]"
        assert server.viewed == SAVED
        assert server.calls[-1] == "POST /history"
        assert "POST /free" not in server.calls

    @pytest.mark.asyncio
    async def test_a_preview_is_enough(self, enabled):
        server = FakeComfyUI(_finished(STEP))
        await server.run()
        assert server.viewed == STEP

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "server",
        [
            FakeComfyUI(
                _finished(
                    SAVED,
                    status="error",
                    messages=[["execution_error", {"exception_message": "out of memory"}]],
                )
            ),
            FakeComfyUI(_finished()),
            FakeComfyUI(queue_status=400),
            FakeComfyUI(queue_status=500),
        ],
        ids=["failed", "no-picture", "refused", "server-error"],
    )
    async def test_a_run_without_a_picture_is_an_error(self, enabled, server):
        with pytest.raises(ComfyUIError) as error:
            await server.run()
        assert error.value.code == "COMFYUI_FAILED"

    @pytest.mark.asyncio
    async def test_a_run_that_takes_too_long_is_cancelled(self, enabled, monkeypatch):
        monkeypatch.setattr(enabled, "comfyui_timeout", 0.05)
        monkeypatch.setattr(comfyui, "POLL_SECONDS", 0.01)
        server = FakeComfyUI(waits=10_000)

        with pytest.raises(ComfyUIError) as error:
            await server.run()

        assert error.value.code == "COMFYUI_TIMED_OUT"
        assert server.calls[-2:] == ["POST /queue", "POST /interrupt"]

    @pytest.mark.asyncio
    async def test_a_server_that_is_off(self, enabled):
        def refuse(request):
            raise httpx.ConnectError("refused")

        with pytest.raises(ComfyUIError) as error:
            await make_picture(
                picture_server(), "o1", b"", b"", "", transport=httpx.MockTransport(refuse)
            )
        assert error.value.code == "COMFYUI_UNREACHABLE"

    @pytest.mark.asyncio
    async def test_a_computer_that_falls_asleep_at_work(self, enabled):
        """The proxy in front of it says so. Cancelling would only wait for it again."""
        server = FakeComfyUI()
        calls = []

        def answer(request):
            calls.append(request.url.path)
            return httpx.Response(504) if "history" in request.url.path else server(request)

        with pytest.raises(ComfyUIError) as error:
            await make_picture(
                picture_server(), "o1", b"", b"", "", transport=httpx.MockTransport(answer)
            )
        assert error.value.code == "COMFYUI_UNREACHABLE"
        assert calls[-1] == "/history/p1"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status, there", [(200, True), (500, True), (504, False)])
    async def test_whether_it_is_there(self, enabled, status, there):
        transport = httpx.MockTransport(lambda _: httpx.Response(status))
        assert await comfyui.is_there(picture_server(), transport) is there

    @pytest.mark.asyncio
    async def test_a_shared_graphics_card_is_freed_before_and_after(self, enabled, monkeypatch):
        monkeypatch.setattr(enabled, "comfyui_shares_gpu", True)
        monkeypatch.setattr(enabled, "ai_base_url", LAPTOP)
        server = FakeComfyUI(_finished(SAVED))
        # The shared Redis pool belongs to the event loop of the test that used it first.
        redis = Redis.from_url(enabled.redis_url)
        with (
            patch.object(comfyui, "_unload_ollama", AsyncMock()) as unload,
            patch("app.utils.gpu_turn.get_redis", AsyncMock(return_value=redis)),
        ):
            await server.run()
        await redis.aclose()
        unload.assert_awaited_once()
        assert server.calls[-1] == "POST /free"


def _red_share(board: Image.Image) -> float:
    small = board.resize((100, 100))
    pixels = [small.getpixel((x, y)) for x in range(100) for y in range(100)]
    return sum(red > 200 and green < 60 for red, green, _ in pixels) / len(pixels)


@pytest.mark.parametrize(("count", "columns", "rows"), [(1, 1, 1), (2, 2, 1), (5, 3, 2), (9, 3, 3)])
@pytest.mark.parametrize("size", [(300, 500), (500, 300), (40, 60)])
def test_the_board_holds_every_piece(count, columns, rows, size):
    board = Image.open(BytesIO(garment_board([_image("red", size)] * count)))
    assert 1000 <= max(board.size) <= 1024
    for position in range(count):
        row, column = divmod(position, columns)
        x = int((column + 0.5) * board.width / columns)
        y = int((row + 0.5) * board.height / rows)
        red, green, _ = board.getpixel((x, y))
        assert red > 200 and green < 60


def test_the_board_wastes_little_room():
    board = Image.open(BytesIO(garment_board([_image("red")] * 2)))
    assert _red_share(board) > 0.9


def test_pieces_of_different_shapes_do_not_overlap():
    sizes = {"red": (300, 900), "lime": (900, 300), "blue": (400, 400)}
    photos = [_image(color, size) for color, size in sizes.items()]
    board = Image.open(BytesIO(garment_board(photos))).convert("RGB")
    counts = dict.fromkeys(sizes, 0)
    for x in range(0, board.width, 2):
        for y in range(0, board.height, 2):
            red, green, blue = board.getpixel((x, y))
            if max(red, green, blue) - min(red, green, blue) > 200:
                counts[{red: "red", green: "lime", blue: "blue"}[max(red, green, blue)]] += 1
    assert counts["red"] == pytest.approx(counts["lime"], rel=0.1)
    assert counts["blue"] > counts["red"]


@pytest.mark.parametrize(
    ("piece", "words"),
    [
        (
            {"type": "shirt", "subtype": "oxford shirt", "primary_color": "white"},
            "white oxford shirt",
        ),
        ({"type": "shirt", "primary_color": "blue", "pattern": "plaid"}, "blue plaid shirt"),
        ({"type": "skirt", "subtype": "midi", "pattern": "solid"}, "midi skirt"),
        (
            {"type": "jacket", "subtype": "denim-jacket", "primary_color": "light-blue"},
            "light blue denim jacket",
        ),
        ({"type": "t-shirt", "primary_color": "gray"}, "gray t-shirt"),
        ({"type": "jeans"}, "jeans"),
        ({"type": "pants", "subtype": "chinos"}, "chinos"),
        ({"type": "boots", "subtype": "chelsea"}, "chelsea boots"),
        ({"type": "shirt", "subtype": ""}, "shirt"),
    ],
)
def test_the_prompt_describes_the_pieces(piece, words):
    prompt = try_on_prompt([ClothingItem(**piece), ClothingItem(type="sandals")])
    assert f"second picture: {words}; sandals." in prompt
    assert "No price tag" in prompt


def _worn(kind, description=None):
    return ClothingItem(type=kind, ai_description=description)


def test_the_prompt_says_which_piece_goes_over_which():
    tee = _worn("t-shirt", "This t-shirt has short sleeves.")
    prompt = try_on_prompt([_worn("blazer"), _worn("jeans"), tee])
    assert "blazer; jeans; t-shirt. The blazer goes over the t-shirt, worn open" in prompt
    assert "hide the sleeves of the t-shirt completely" in prompt
    assert "short sleeves" not in prompt

    prompt = try_on_prompt([tee, _worn("hoodie"), _worn("coat")])
    assert "The hoodie goes over the t-shirt, and covers its body" in prompt
    assert "The coat goes over the hoodie, worn open" in prompt
    assert "The sweater goes over the shirt" in try_on_prompt([_worn("sweater"), _worn("shirt")])


@pytest.mark.parametrize(
    ("worn", "shown"),
    [
        (["t-shirt", "sweater", "jeans"], ["sweater", "jeans"]),
        (["t-shirt", "sweater", "blazer"], ["sweater", "blazer"]),
        (["t-shirt", "blazer"], ["t-shirt", "blazer"]),
        (["t-shirt", "vest"], ["t-shirt", "vest"]),
        # The collar shows.
        (["shirt", "sweater"], ["shirt", "sweater"]),
    ],
)
def test_a_piece_nobody_can_see_is_not_shown_to_the_model(worn, shown):
    assert [item.type for item in in_sight([_worn(kind) for kind in worn])] == shown


def test_what_shows_depends_on_how_it_is_worn():
    tee = _worn("t-shirt")
    assert tee in in_sight([tee, _worn("sweater", "It is short-sleeved.")])
    assert tee in in_sight([tee, _worn("sweater")], {"wear": "sweaterShoulders"})


def test_a_vest_leaves_the_sleeves_under_it():
    shirt = _worn("shirt", "A shirt with long sleeves, long-sleeved.")
    prompt = try_on_prompt([shirt, _worn("vest")])
    assert "The vest goes over the shirt" in prompt
    assert "shirt with long sleeves;" in prompt and "hide the sleeves" not in prompt


def test_a_single_layer_or_another_way_to_wear_it_has_no_layering():
    assert "goes over" not in try_on_prompt([_worn("t-shirt"), _worn("jeans")])
    changes = {"wear": "sweaterShoulders"}
    assert "goes over" not in try_on_prompt([_worn("sweater"), _worn("shirt")], changes=changes)


def test_every_pose_the_api_offers_can_be_described():
    offered = get_args(MakePictureRequest.model_fields["pose"].annotation)
    assert set(offered) == set(POSES)


def test_the_prompt_asks_for_a_new_pose_or_keeps_the_one_in_the_photo():
    jeans = [ClothingItem(type="jeans")]
    kept = try_on_prompt(jeans)
    assert "New pose" not in kept and "full body shape and size, pose and background" in kept
    posed = try_on_prompt(jeans, "sitting")
    assert "New pose: sitting on a simple wooden chair" in posed
    assert "full body shape and size and background" in posed


def test_the_feet_change_only_when_the_outfit_has_shoes():
    jeans, boots = ClothingItem(type="jeans"), ClothingItem(type="boots")
    assert "The feet stay" in try_on_prompt([jeans], "walking")
    assert "The feet stay" not in try_on_prompt([jeans, boots], "walking")


def test_the_prompt_leaves_out_what_the_description_says_about_the_fit():
    pants = ClothingItem(
        type="pants",
        primary_color="gray",
        ai_description="Dark gray, relaxed-fit trousers with a wide leg and a gathered waist.",
    )
    assert "second picture: gray pants. Match" in try_on_prompt([pants])


def test_the_prompt_names_every_colour_once():
    shirt = ClothingItem(type="shirt", primary_color="light-blue", colors=["gray", "light-blue"])
    assert "second picture: light blue and gray shirt. Match" in try_on_prompt([shirt])


@pytest.mark.parametrize(
    ("description", "sleeves"),
    [
        ("A plaid short-sleeved shirt.", " with short sleeves"),
        ("Ein kariertes Hemd mit kurzen Ärmeln.", " with short sleeves"),
        ("Une chemise à manches longues.", " with long sleeves"),
        ("Una camicia a maniche corte.", " with short sleeves"),
        ("青いチェックの半袖シャツ。", " with short sleeves"),
        ("파란색 긴팔 셔츠.", " with long sleeves"),
        ("蓝色无袖上衣。", " with no sleeves"),
        ("藍色長袖襯衫。", " with long sleeves"),
        ("A short-sleeve shirt over a long-sleeve top.", ""),
        ("A blue shirt.", ""),
        (None, ""),
    ],
)
def test_the_prompt_keeps_the_sleeve_length(description, sleeves):
    shirt = ClothingItem(type="shirt", ai_description=description)
    assert f"second picture: shirt{sleeves}. Match" in try_on_prompt([shirt])


@pytest_asyncio.fixture
async def outfit(db_session: AsyncSession, test_user: User) -> Outfit:
    folder = Path(get_settings().storage_path) / str(test_user.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "shirt.jpg").write_bytes(_image("white"))
    item = ClothingItem(
        id=uuid4(),
        user_id=test_user.id,
        type="shirt",
        primary_color="white",
        image_path=f"{test_user.id}/shirt.jpg",
        status=ItemStatus.ready,
    )
    outfit = Outfit(
        id=uuid4(),
        user_id=test_user.id,
        occasion="casual",
        status=OutfitStatus.accepted,
        source=OutfitSource.manual,
    )
    db_session.add_all([item, outfit])
    await db_session.flush()
    db_session.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=0))
    await db_session.commit()
    return outfit


@pytest.fixture
def redis():
    pool = AsyncMock()
    with patch("app.api.try_on.create_pool", AsyncMock(return_value=pool)):
        yield pool


def _file(url: str) -> Path:
    return Path(get_settings().storage_path) / url.removeprefix("/api/v1/images/").split("?")[0]


async def _add_photo(client: AsyncClient, headers: dict, **data) -> httpx.Response:
    return await client.post(
        PHOTO,
        files={"image": ("me.jpg", _image(), "image/jpeg")},
        data={"own_adult_photo": "true", **data},
        headers=headers,
    )


async def _run_job(session_maker, user: User, outfit: Outfit, redis, result) -> dict:
    job_id = redis.enqueue_job.await_args.kwargs["_job_id"]
    ctx = {"job_id": job_id, "db_session_factory": session_maker}
    with patch.object(worker, "make_picture", AsyncMock(side_effect=result)):
        return await worker.make_try_on_picture(ctx, str(user.id), str(outfit.id))


def _returns(picture: bytes):
    async def make(*args):
        return picture

    return make


class TestApi:
    @pytest.mark.asyncio
    async def test_everything_is_off_without_a_server(self, client, auth_headers, outfit):
        photo = (await client.get(PHOTO, headers=auth_headers)).json()
        assert photo == {"enabled": False, "image_url": None}
        for response in (
            await _add_photo(client, auth_headers),
            await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers),
        ):
            assert response.status_code == 503
            assert response.json()["error_code"] == "TRY_ON_DISABLED"

    @pytest.mark.asyncio
    async def test_the_users_own_server_switches_it_on_for_them_alone(
        self,
        client,
        auth_headers,
        family_member,  # noqa: F811
        outfit,
        redis,
        session_maker,
        test_user,
    ):
        own = {"url": "http://mine.test:8188", "shares_gpu": True}
        await client.patch(PREFERENCES, json={"picture_server": own}, headers=auth_headers)

        assert (await client.get(PHOTO, headers=auth_headers)).json()["enabled"] is True
        assert (await client.get(PHOTO, headers=family_member)).json()["enabled"] is False
        await _add_photo(client, auth_headers)
        await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        used = []

        async def make(server, *args):
            used.append(server)
            return _image()

        await _run_job(session_maker, test_user, outfit, redis, make)
        assert (used[0].url, used[0].shares_gpu) == ("http://mine.test:8188", True)

    @pytest.mark.asyncio
    async def test_a_server_removed_while_the_picture_waits(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user, monkeypatch
    ):
        await _add_photo(client, auth_headers)
        await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        monkeypatch.setattr(enabled, "comfyui_url", None)
        await _run_job(session_maker, test_user, outfit, redis, _returns(_image()))
        picture = (await client.get(f"{OUTFITS}/{outfit.id}", headers=auth_headers)).json()
        assert (picture["status"], picture["error_code"]) == ("failed", "TRY_ON_DISABLED")

    @pytest.mark.asyncio
    async def test_a_photo_needs_the_confirmation(self, client, auth_headers, enabled):
        response = await _add_photo(client, auth_headers, own_adult_photo="false")
        assert response.status_code == 400
        assert response.json()["error_code"] == "TRY_ON_NOT_CONFIRMED"
        photo = await client.get(PHOTO, headers=auth_headers)
        assert photo.json() == {"enabled": True, "image_url": None}

    @pytest.mark.asyncio
    async def test_a_new_photo_replaces_the_old_file(self, client, auth_headers, enabled):
        first = _file((await _add_photo(client, auth_headers)).json()["image_url"])
        assert first.exists()
        second = _file((await _add_photo(client, auth_headers)).json()["image_url"])
        assert second.exists() and not first.exists()

    @pytest.mark.asyncio
    async def test_the_family_cannot_open_the_photo(
        self,
        client,
        auth_headers,
        family_member,  # noqa: F811
        enabled,
    ):
        url = (await _add_photo(client, auth_headers)).json()["image_url"].split("?")[0]
        assert (await client.get(url, headers=auth_headers)).status_code == 200
        assert (await client.get(url, headers=family_member)).status_code == 401

    @pytest.mark.asyncio
    async def test_a_picture_needs_a_photo(self, client, auth_headers, enabled, outfit):
        response = await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        assert response.status_code == 409
        assert response.json()["error_code"] == "TRY_ON_NEEDS_PHOTO"

    @pytest.mark.asyncio
    async def test_other_users_outfits_are_not_found(
        self,
        client,
        family_member,  # noqa: F811
        enabled,
        outfit,
    ):
        for call in (client.get, client.post):
            response = await call(f"{OUTFITS}/{outfit.id}", headers=family_member)
            assert response.status_code == 404

    @pytest.mark.asyncio
    async def test_from_request_to_picture(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user
    ):
        url = f"{OUTFITS}/{outfit.id}"
        assert (await client.get(url, headers=auth_headers)).json()["status"] == "none"
        await _add_photo(client, auth_headers)
        for _ in range(2):
            response = await client.post(url, headers=auth_headers)
            assert response.status_code == 202
            assert response.json()["status"] == "working"
        redis.enqueue_job.assert_awaited_once()

        await _run_job(session_maker, test_user, outfit, redis, _returns(_image(kind="PNG")))
        ready = (await client.get(url, headers=auth_headers)).json()
        assert ready["status"] == "ready"
        first = _file(ready["image_url"])
        assert first.exists()

        # A failed second try keeps the good picture.
        await client.post(url, headers=auth_headers)
        await _run_job(
            session_maker,
            test_user,
            outfit,
            redis,
            ComfyUIError("off", code="COMFYUI_UNREACHABLE"),
        )
        failed = (await client.get(url, headers=auth_headers)).json()
        assert (failed["status"], failed["error_code"]) == ("failed", "COMFYUI_UNREACHABLE")
        assert _file(failed["image_url"]) == first and first.exists()

        # A good one replaces it.
        await client.post(url, headers=auth_headers)
        await _run_job(session_maker, test_user, outfit, redis, _returns(_image("red")))
        again = (await client.get(url, headers=auth_headers)).json()
        assert again["status"] == "ready" and again["error_code"] is None
        assert _file(again["image_url"]).exists() and not first.exists()

        await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)
        assert not _file(again["image_url"]).exists()

    @pytest.mark.asyncio
    async def test_an_unreadable_picture_is_a_failure(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user
    ):
        await _add_photo(client, auth_headers)
        await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        await _run_job(session_maker, test_user, outfit, redis, _returns(b"not a picture"))
        picture = (await client.get(f"{OUTFITS}/{outfit.id}", headers=auth_headers)).json()
        assert (picture["status"], picture["error_code"]) == ("failed", "COMFYUI_FAILED")

    @pytest.mark.asyncio
    async def test_deleting_the_photo_deletes_every_picture(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user, monkeypatch
    ):
        url = f"{OUTFITS}/{outfit.id}"
        photo = _file((await _add_photo(client, auth_headers)).json()["image_url"])
        await client.post(url, headers=auth_headers)
        await _run_job(session_maker, test_user, outfit, redis, _returns(_image()))
        picture = _file((await client.get(url, headers=auth_headers)).json()["image_url"])

        # Also after the operator switched try-on off.
        monkeypatch.setattr(enabled, "comfyui_url", None)
        response = await client.delete(PHOTO, headers=auth_headers)

        assert response.status_code == 204
        assert not photo.exists() and not picture.exists()
        assert (await client.get(url, headers=auth_headers)).json()["status"] == "none"

    @pytest.mark.asyncio
    async def test_a_picture_deleted_while_it_is_made_leaves_no_file(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user
    ):
        url = f"{OUTFITS}/{outfit.id}"
        await _add_photo(client, auth_headers)
        await client.post(url, headers=auth_headers)
        folder = Path(get_settings().storage_path) / str(test_user.id)
        before = set(folder.iterdir())

        async def deleted_meanwhile(*args):
            async with session_maker() as db:
                await TryOnService(db, test_user.id).delete_picture(outfit.id)
            return _image()

        await _run_job(session_maker, test_user, outfit, redis, deleted_meanwhile)

        assert set(folder.iterdir()) == before
        assert (await client.get(url, headers=auth_headers)).json()["status"] == "none"

    @pytest.mark.asyncio
    async def test_the_chosen_pose_reaches_the_prompt(
        self, client, auth_headers, enabled, outfit, redis, session_maker, test_user
    ):
        await _add_photo(client, auth_headers)
        url = f"{OUTFITS}/{outfit.id}"
        refused = await client.post(url, headers=auth_headers, json={"pose": "flying"})
        assert refused.status_code == 422
        response = await client.post(url, headers=auth_headers, json={"pose": "walking"})
        assert response.status_code == 202

        name, *args = redis.enqueue_job.await_args.args
        ctx = {
            "job_id": redis.enqueue_job.await_args.kwargs["_job_id"],
            "db_session_factory": session_maker,
        }
        make = AsyncMock(return_value=_image(kind="PNG"))
        with patch.object(worker, "make_picture", make):
            assert await getattr(worker, name)(ctx, *args) == {"status": "success"}
        assert "New pose: walking" in make.await_args.args[4]

    @pytest.mark.asyncio
    async def test_a_job_that_cannot_be_queued(self, client, auth_headers, enabled, outfit, redis):
        await _add_photo(client, auth_headers)
        redis.enqueue_job.side_effect = ConnectionError
        response = await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        assert response.status_code == 503
        picture = (await client.get(f"{OUTFITS}/{outfit.id}", headers=auth_headers)).json()
        assert picture["status"] == "failed"

    @pytest.mark.asyncio
    async def test_a_lost_job_is_released(
        self, client, auth_headers, enabled, outfit, redis, session_maker, monkeypatch
    ):
        await _add_photo(client, auth_headers)
        await client.post(f"{OUTFITS}/{outfit.id}", headers=auth_headers)
        monkeypatch.setattr(worker, "LOST_AFTER_SECONDS", -5)
        ctx = {"redis": AsyncMock(), "db_session_factory": session_maker}
        for job_status, expected in (("queued", "working"), ("not_found", "failed")):
            with patch.object(worker, "Job") as job:
                job.return_value.status = AsyncMock(return_value=worker.JobStatus(job_status))
                await worker.recover_lost_try_ons(ctx)
            picture = (await client.get(f"{OUTFITS}/{outfit.id}", headers=auth_headers)).json()
            assert picture["status"] == expected


@pytest.mark.asyncio
async def test_a_job_whose_picture_is_gone_does_nothing(session_maker, test_user, outfit):
    ctx = {"job_id": "old", "db_session_factory": session_maker}
    with patch.object(worker, "make_picture", AsyncMock()) as make:
        result = await worker.make_try_on_picture(ctx, str(test_user.id), str(outfit.id))
    assert result == {"status": "cancelled"}
    make.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session: AsyncSession):
    async with migration_downgrade(db_session, "d8b4f1c6a3e9"):
        assert await db_session.scalar(text("SELECT to_regclass('try_on_pictures')")) is None
    assert (
        await db_session.scalar(text("SELECT to_regclass('try_on_pictures')")) == "try_on_pictures"
    )


@pytest.mark.asyncio
async def test_the_migration_of_the_own_server_can_be_undone(db_session: AsyncSession):
    column = text(
        "SELECT count(*) FROM information_schema.columns"
        " WHERE table_name = 'user_preferences' AND column_name = 'picture_server'"
    )
    async with migration_downgrade(db_session, "c4e8a2b6d9f1"):
        assert await db_session.scalar(column) == 0
    assert await db_session.scalar(column) == 1
