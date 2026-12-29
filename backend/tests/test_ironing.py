"""Smooth versions of an item's photo: the wording, the pictures, the API and the clean-up."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import select, text, update

from app.config import get_settings
from app.models import ClothingItem, IronedPhoto
from app.models.item import ItemStatus
from app.services import comfyui
from app.services.comfyui import (
    BUILT_IN_WORKFLOW,
    ComfyUIError,
    in_detail,
    picture_server,
    picture_session,
)
from app.services.image_service import ImageService
from app.services.ironing_service import (
    KEEP_DAYS,
    IroningService,
    can_be_ironed,
    ironing_prompts,
)
from app.workers import try_on as worker
from tests.migration_helpers import migration_downgrade
from tests.test_inspo import family_member  # noqa: F401
from tests.test_try_on import (  # noqa: F401
    LAPTOP,
    SAVED,
    FakeComfyUI,
    _file,
    _finished,
    _image,
    enabled,
    redis,
)


class TestWording:
    @pytest.mark.parametrize(
        ("item_type", "possible"),
        [("shirt", True), ("scarf", True), ("tie", True), ("unknown", True), ("sneakers", False),
         ("bag", False), ("watch", False)],
    )  # fmt: skip
    def test_only_cloth_is_ironed(self, item_type, possible):
        assert can_be_ironed(item_type) is possible

    def test_one_version_does_not_trust_the_tags(self):
        item = ClothingItem(
            type="shirt",
            primary_color="teal",
            colors=["teal", "white"],
            pattern="striped",
            ai_description="A striped, short-sleeved shirt",
        )
        flat, by_photo, floating = ironing_prompts(item)
        for prompt in (flat, floating):
            assert "Iron the teal and white striped shirt with short sleeves" in prompt
        assert "Iron the shirt with short sleeves" in by_photo and "teal" not in by_photo
        assert "laid flat" in flat and "laid flat" in by_photo and "floating" in floating
        for prompt in (flat, by_photo, floating):
            assert "same colours" in prompt and "no hanger" in prompt

    def test_only_parts_the_garment_has_are_named(self):
        # Trousers grew sleeves and a T-shirt a pocket when the text named them.
        pants, shirt = (ironing_prompts(ClothingItem(type=t))[0] for t in ("pants", "shirt"))
        assert "both legs" in pants and "legs" not in shirt
        for word in ("sleeve", "pocket", "logo", "collar", "button"):
            assert word not in pants and word not in shirt

    @pytest.mark.parametrize(
        ("item", "uneven"),
        [
            (ClothingItem(type="poncho"), True),
            (ClothingItem(type="top", ai_description="A top with an asymmetrical hem"), True),
            (ClothingItem(type="sweater", ai_description="A plain sweater"), False),
            (ClothingItem(type="pants", ai_description="Pants with an asymmetric fly"), False),
        ],
    )
    def test_an_uneven_cut_is_not_made_symmetrical(self, item, uneven):
        for prompt in ironing_prompts(item):
            assert ("they stay different" in prompt) is uneven
            assert not (uneven and "symmetrical" in prompt)

    def test_a_tshirt_described_with_long_sleeves_goes_by_the_photo(self):
        shirt, tee = (
            ClothingItem(type=t, primary_color="red", ai_description="A long-sleeved one")
            for t in ("shirt", "t-shirt")
        )
        assert all("with long sleeves" in prompt for prompt in ironing_prompts(shirt))
        assert not any("sleeve" in prompt for prompt in ironing_prompts(tee))

    def test_tapped_fixes_win_over_the_tags(self):
        item = ClothingItem(
            type="polo", primary_color="teal", ai_description="A long-sleeved polo", colors=[]
        )
        for prompt in ironing_prompts(item, fixes=["no_collar", "short_sleeves", "side_buttons"]):
            assert "Iron the top with short sleeves in" in prompt
            assert "Remove the collar" in prompt and "above the elbow" in prompt
            assert "long sleeves" not in prompt and "polo" not in prompt and "teal" not in prompt
            assert "symmetrical" not in prompt and "nothing is missing" not in prompt
        pants = ClothingItem(type="pants", subtype="sweatpants")
        assert "Iron the trousers in" in ironing_prompts(pants, fixes=["not_sweatpants"])[0]

    def test_a_picked_colour_replaces_the_one_of_the_tags(self):
        item = ClothingItem(type="shirt", primary_color="black", colors=["black"])
        for prompt in ironing_prompts(item, color="#2f4a36"):
            assert "exactly #2f4a36" in prompt and "black" not in prompt

    def test_corrections_come_before_the_tags(self):
        item = ClothingItem(type="sweater", primary_color="black", colors=["black"])
        prompts = ironing_prompts(item, "It is dark green, with a red label")
        assert len(prompts) == 3
        for prompt in prompts:
            assert "black" not in prompt and prompt.endswith("It is dark green, with a red label")

    def test_an_item_without_a_type(self):
        assert all(
            "Iron the garment in" in p for p in ironing_prompts(ClothingItem(type="unknown"))
        )


class TestPictures:
    def test_the_built_in_workflow_gets_more_pixels(self, enabled, monkeypatch):  # noqa: F811
        assert in_detail(picture_server()) == picture_server()
        monkeypatch.setattr(enabled, "comfyui_workflow", None)
        server = in_detail(picture_server())
        assert server.workflow["7"]["inputs"]["megapixels"] == 1.0
        assert picture_server().workflow == json.loads(BUILT_IN_WORKFLOW.read_text())

    @pytest.mark.asyncio
    async def test_the_models_stay_loaded_between_pictures(self, enabled, monkeypatch):  # noqa: F811
        monkeypatch.setattr(enabled, "comfyui_shares_gpu", True)
        monkeypatch.setattr(enabled, "ai_base_url", LAPTOP)
        server = FakeComfyUI(_finished(SAVED))
        pool = Redis.from_url(enabled.redis_url)
        with (
            patch.object(comfyui, "_unload_ollama", AsyncMock()) as unload,
            patch("app.utils.gpu_turn.get_redis", AsyncMock(return_value=pool)),
        ):
            async with picture_session(picture_server(), 3, httpx.MockTransport(server)) as make:
                for _ in range(3):
                    await make("v", b"photo", None, "Iron it")
        await pool.aclose()
        unload.assert_awaited_once()
        assert server.calls.count("POST /prompt") == 3
        assert server.calls.count("POST /free") == 1 and server.calls[-1] == "POST /free"


@pytest.fixture
def queue(redis):  # noqa: F811
    with patch("app.api.ironing.create_pool", AsyncMock(return_value=redis)):
        yield redis


@pytest_asyncio.fixture
async def shirt(db_session, test_user):
    paths = await ImageService().process_and_store(test_user.id, _image("red"), "shirt.jpg")
    item = ClothingItem(
        user_id=test_user.id, type="shirt", primary_color="red", status=ItemStatus.ready, **paths
    )
    db_session.add(item)
    await db_session.commit()
    return item


def _url(item) -> str:
    return f"/api/v1/items/{item.id}/ironing"


async def _versions(client, headers, item) -> list[dict]:
    return (await client.get(_url(item), headers=headers)).json()["versions"]


async def _filtered(client, headers, query: str) -> list[str]:
    response = await client.get(f"/api/v1/items?{query}", headers=headers)
    return [item["id"] for item in response.json()["items"]]


async def _work(
    queue,
    session_maker,
    *results,
    awake: bool = True,
    redis=None,  # noqa: F811
    photos: set | None = None,
) -> dict:
    """Run the queued job. Each result is a picture, or the error instead of one."""
    call = queue.enqueue_job.await_args_list[-1]
    ctx = {"job_id": call.kwargs["_job_id"], "db_session_factory": session_maker, "redis": redis}
    pictures = [_image(c, (600, 1000), "PNG") for c in ("blue", "green", "white")]
    make = AsyncMock(side_effect=results or pictures)

    class Session:
        def __init__(self, *_):
            pass

        async def __aenter__(self):
            return make

        async def __aexit__(self, *_):
            return False

    with (
        patch.object(worker, "picture_session", Session),
        patch.object(worker, "_computer_is_there", AsyncMock(return_value=awake)),
    ):
        result = await getattr(worker, call.args[0])(ctx, *call.args[1:])
    if photos is not None:
        photos.update(call.args[1] for call in make.await_args_list)
    return {**result, "asked": make.await_count}


@pytest.mark.usefixtures("enabled")
class TestApi:
    @pytest.mark.asyncio
    async def test_three_versions_and_three_others(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        assert await _versions(client, auth_headers, shirt) == []
        response = await client.post(_url(shirt), headers=auth_headers)
        assert response.status_code == 202
        assert [v["status"] for v in response.json()["versions"]] == ["working"] * 3
        # Asking again while they are made changes nothing.
        again = await client.post(_url(shirt), headers=auth_headers)
        assert again.json() == response.json() and queue.enqueue_job.await_count == 1

        await _work(queue, session_maker)
        first = await _versions(client, auth_headers, shirt)
        assert [v["status"] for v in first] == ["ready"] * 3
        files = [_file(v["image_url"]) for v in first]
        with Image.open(files[0]) as picture:
            assert picture.size == (600, 1000)

        others = (await client.post(_url(shirt), headers=auth_headers)).json()["versions"]
        assert not {v["id"] for v in first} & {v["id"] for v in others}
        assert not any(file.exists() for file in files)

    @pytest.mark.asyncio
    async def test_taking_one_keeps_the_photo_for_later(
        self, client, auth_headers, queue, session_maker, shirt, db_session
    ):
        before, thumbnail = shirt.image_path, shirt.thumbnail_path
        await client.post(_url(shirt), headers=auth_headers)
        await _work(queue, session_maker)
        versions = await _versions(client, auth_headers, shirt)
        url = f"{_url(shirt)}/{versions[0]['id']}/use"
        response = await client.post(url, headers=auth_headers)
        assert response.status_code == 200
        item = response.json()
        assert item["original_image_path"] == before
        with Image.open(ImageService().get_image_path(item["image_path"])) as photo:
            red, _, blue = photo.convert("RGB").getpixel((50, 50))
            assert photo.size == (600, 1000) and blue > 200 > red
        assert item["thumbnail_path"] != thumbnail
        assert await _versions(client, auth_headers, shirt) == []
        assert not any(_file(v["image_url"]).exists() for v in versions)
        assert (await client.post(url, headers=auth_headers)).status_code == 404
        assert await _filtered(client, auth_headers, "ironing=ironed") == [str(shirt.id)]

        restored = await client.post(
            f"/api/v1/items/{shirt.id}/restore-original", headers=auth_headers
        )
        with Image.open(ImageService().get_image_path(restored.json()["image_path"])) as photo:
            assert photo.convert("RGB").getpixel((50, 50))[0] > 200
        assert await _filtered(client, auth_headers, "ironing=ironed") == []

    @pytest.mark.asyncio
    async def test_items_with_versions_to_choose_from(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        await client.post(_url(shirt), headers=auth_headers)
        assert await _filtered(client, auth_headers, "ironing=choose") == []
        await _work(queue, session_maker)
        assert await _filtered(client, auth_headers, "ironing=choose") == [str(shirt.id)]
        await client.post(f"/api/v1/items/{shirt.id}/rotate", headers=auth_headers)
        assert await _filtered(client, auth_headers, "ironing=choose") == []

    @pytest.mark.asyncio
    async def test_newly_added_items(self, client, auth_headers, shirt, db_session):
        assert await _filtered(client, auth_headers, "recently_added=true") == [str(shirt.id)]
        old = datetime.now(UTC) - timedelta(days=8)
        await db_session.execute(update(ClothingItem).values(created_at=old))
        await db_session.commit()
        assert await _filtered(client, auth_headers, "recently_added=true") == []

    @pytest.mark.asyncio
    async def test_the_first_original_stays_the_original(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        before = shirt.image_path
        for _ in range(2):
            await client.post(_url(shirt), headers=auth_headers)
            photos: set[bytes] = set()
            await _work(queue, session_maker, photos=photos)
            # The second time as well, and not the version that is shown by then.
            assert photos == {ImageService().get_image_path(before).read_bytes()}
            version = (await _versions(client, auth_headers, shirt))[0]
            item = await client.post(f"{_url(shirt)}/{version['id']}/use", headers=auth_headers)
        assert item.json()["original_image_path"] == before
        assert ImageService().get_image_path(before).exists()

        # Without the file of the first photo, the one that is shown has to do.
        ImageService().get_image_path(before).unlink()
        shown = ImageService().get_image_path(item.json()["image_path"]).read_bytes()
        await client.post(_url(shirt), headers=auth_headers)
        photos = set()
        await _work(queue, session_maker, photos=photos)
        assert photos == {shown}

    @pytest.mark.asyncio
    async def test_the_good_ones_stay_when_a_later_one_fails(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        await client.post(_url(shirt), headers=auth_headers)
        off = ComfyUIError("off", code="COMFYUI_UNREACHABLE")
        result = await _work(queue, session_maker, _image(kind="PNG"), off)
        # The third would only wait for a server that is off.
        assert result == {"status": "error", "asked": 2}
        versions = await _versions(client, auth_headers, shirt)
        assert [v["status"] for v in versions] == ["ready", "failed", "failed"]
        assert versions[2]["error_code"] == "COMFYUI_UNREACHABLE"

    @pytest.mark.asyncio
    async def test_keeping_the_photo_stops_the_job(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        await client.post(_url(shirt), headers=auth_headers)

        async def cancel_meanwhile(*_):
            await client.delete(_url(shirt), headers=auth_headers)
            return _image(kind="PNG")

        folder = ImageService().get_image_path(shirt.image_path).parent
        files = set(folder.iterdir())
        call = queue.enqueue_job.await_args_list[-1]
        ctx = {"job_id": call.kwargs["_job_id"], "db_session_factory": session_maker}
        with (
            patch.object(worker, "_computer_is_there", AsyncMock(return_value=True)),
            patch.object(comfyui, "_run", AsyncMock(side_effect=cancel_meanwhile)) as run,
        ):
            assert (await worker.iron_item_photo(ctx, *call.args[1:]))["status"] == "cancelled"
        assert run.await_count == 1 and set(folder.iterdir()) == files

    @pytest.mark.asyncio
    async def test_a_new_photo_makes_the_versions_worthless(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        await client.post(_url(shirt), headers=auth_headers)
        await _work(queue, session_maker)
        version = (await _versions(client, auth_headers, shirt))[0]
        await client.post(f"/api/v1/items/{shirt.id}/rotate", headers=auth_headers)
        assert await _versions(client, auth_headers, shirt) == []
        response = await client.post(f"{_url(shirt)}/{version['id']}/use", headers=auth_headers)
        assert response.json()["error_code"] == "IRONED_PHOTO_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_deleting_the_item_deletes_the_files(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        await client.post(_url(shirt), headers=auth_headers)
        await _work(queue, session_maker)
        versions = await _versions(client, auth_headers, shirt)
        await client.delete(f"/api/v1/items/{shirt.id}", headers=auth_headers)
        assert not any(_file(v["image_url"]).exists() for v in versions)

    @pytest.mark.asyncio
    async def test_what_cannot_be_ironed(self, client, auth_headers, queue, shirt, db_session):
        async def code(**values) -> str:
            await db_session.execute(update(ClothingItem).values(**values))
            await db_session.commit()
            return (await client.post(_url(shirt), headers=auth_headers)).json()["error_code"]

        assert await code(type="boots") == "ITEM_NOT_IRONABLE"
        assert await code(type="shirt", is_archived=True) == "ITEM_ARCHIVED"
        with patch.object(comfyui, "_workflow", return_value=None):
            assert await code(is_archived=False) == "TRY_ON_DISABLED"
        queue.enqueue_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_corrections_reach_the_picture(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        url = _url(shirt)
        too_long = await client.post(url, headers=auth_headers, json={"corrections": "x" * 301})
        assert too_long.status_code == 422
        blank = await client.post(url, headers=auth_headers, json={"corrections": "  "})
        assert blank.status_code == 202 and len(queue.enqueue_job.await_args.args) == 3
        await _work(queue, session_maker)

        await client.post(url, headers=auth_headers, json={"corrections": " It is green "})
        with patch.object(worker, "ironing_prompts", wraps=ironing_prompts) as prompts:
            assert (await _work(queue, session_maker))["status"] == "success"
        assert prompts.call_args.args[1] == "It is green"

    @pytest.mark.asyncio
    async def test_the_picked_colour_reaches_the_picture(
        self, client, auth_headers, queue, session_maker, shirt
    ):
        url = _url(shirt)
        for wrong in ("green", "#12345", "#2f4a36; and a hat"):
            response = await client.post(url, headers=auth_headers, json={"color": wrong})
            assert response.status_code == 422
        response = await client.post(url, headers=auth_headers, json={"fixes": ["a hat"]})
        assert response.status_code == 422
        await client.post(url, headers=auth_headers, json={"color": "#2f4a36"})
        with patch.object(worker, "match_color", side_effect=lambda picture, _: picture) as match:
            assert (await _work(queue, session_maker))["status"] == "success"
        assert [call.args[1] for call in match.call_args_list] == ["#2f4a36"] * 3

    @pytest.mark.asyncio
    async def test_many_at_once(
        self, client, auth_headers, queue, session_maker, shirt, db_session
    ):
        def item(**values) -> ClothingItem:
            return ClothingItem(
                user_id=shirt.user_id,
                status=ItemStatus.ready,
                **{"type": "pants", "image_path": f"{uuid4()}.jpg", **values},
            )

        pants, boots, archived = item(), item(type="boots"), item(is_archived=True)
        db_session.add_all([pants, boots, archived])
        await db_session.commit()
        ids = [str(i.id) for i in (shirt, pants, boots, archived)]

        async def iron(**body) -> dict:
            response = await client.post("/api/v1/ironing/bulk", headers=auth_headers, json=body)
            assert response.status_code == 202
            return response.json()

        async def overview() -> dict:
            return (await client.get("/api/v1/ironing", headers=auth_headers)).json()["items"]

        assert await overview() == {}
        await client.post(_url(shirt), headers=auth_headers)
        await _work(queue, session_maker)
        kept = [v["id"] for v in await _versions(client, auth_headers, shirt)]

        result = await iron(item_ids=[*ids, str(uuid4())])
        counts = {k: result[k] for k in ("queued", "skipped", "unsuitable", "failed")}
        assert counts == {"queued": 1, "skipped": 1, "unsuitable": 2, "failed": 1}
        assert await overview() == {ids[0]: "ready", ids[1]: "working"}
        # Versions the user has yet to choose from are not thrown away.
        assert [v["id"] for v in await _versions(client, auth_headers, shirt)] == kept
        assert queue.enqueue_job.await_args.args[1:] == (str(shirt.user_id), ids[1])

        # Everything in the wardrobe, where nothing is left to start.
        assert (await iron(select_all=True))["queued"] == 0

    @pytest.mark.asyncio
    async def test_many_at_once_are_only_the_users_own(
        self,
        client,
        queue,
        shirt,
        family_member,  # noqa: F811
    ):
        response = await client.post(
            "/api/v1/ironing/bulk", headers=family_member, json={"item_ids": [str(shirt.id)]}
        )
        assert response.json()["failed"] == 1
        queue.enqueue_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_when_nothing_can_be_queued(self, client, auth_headers, shirt):
        with patch("app.api.ironing.create_pool", AsyncMock(side_effect=ConnectionError)):
            response = await client.post(_url(shirt), headers=auth_headers)
        assert {v["status"] for v in response.json()["versions"]} == {"failed"}

    @pytest.mark.asyncio
    async def test_other_users_items_are_not_found(
        self,
        client,
        queue,
        shirt,
        family_member,  # noqa: F811
    ):
        for response in (
            await client.get(_url(shirt), headers=family_member),
            await client.post(_url(shirt), headers=family_member),
            await client.delete(_url(shirt), headers=family_member),
            await client.post(f"{_url(shirt)}/{uuid4()}/use", headers=family_member),
        ):
            assert response.status_code == 404


async def _asked(db_session, item, days: int = 0, **values) -> IronedPhoto:
    version = IronedPhoto(
        item_id=item.id,
        user_id=item.user_id,
        position=0,
        source_path=item.image_path,
        requested_at=datetime.now(UTC) - timedelta(days=days, minutes=5),
        **values,
    )
    db_session.add(version)
    await db_session.commit()
    return version


@pytest.mark.asyncio
async def test_forgotten_versions_go_after_a_week(db_session, session_maker, shirt):
    path = ImageService().store_owner_only(shirt.user_id, _image(), "image/jpeg")
    await _asked(db_session, shirt, KEEP_DAYS + 1, image_path=path)
    recent = await _asked(db_session, shirt, KEEP_DAYS - 1)
    await worker.make_daily_looks({"redis": AsyncMock(), "db_session_factory": session_maker})
    left = await db_session.scalars(select(IronedPhoto.id).where(IronedPhoto.item_id == shirt.id))
    assert left.all() == [recent.id]
    assert not ImageService().get_image_path(path).exists()


@pytest_asyncio.fixture
async def away(monkeypatch):
    """The real Redis, and no note in it that the computer is away."""
    pool = Redis.from_url(get_settings().redis_url)
    note = f"{worker.AWAY}comfyui.test"
    await pool.delete(note)
    monkeypatch.setattr(worker, "get_redis", AsyncMock(return_value=pool))
    pool.enqueue_job = AsyncMock()
    yield pool
    await pool.delete(note)
    await pool.aclose()


@pytest.mark.usefixtures("enabled")
class TestWaiting:
    """The computer that makes the pictures is asleep, off or away."""

    @pytest.mark.asyncio
    async def test_the_job_is_put_off_and_goes_on_later(
        self, client, auth_headers, queue, session_maker, shirt, away
    ):
        body = {"corrections": "It is green", "color": "#2f4a36", "fixes": ["pocket"]}
        await client.post(_url(shirt), json=body, headers=auth_headers)
        result = await _work(queue, session_maker, awake=False, redis=away)
        assert result == {"status": "waiting", "asked": 0}
        versions = await _versions(client, auth_headers, shirt)
        assert {(v["status"], v["error_code"]) for v in versions} == {
            ("working", "COMFYUI_UNREACHABLE")
        }
        first, later = queue.enqueue_job.await_args, away.enqueue_job.await_args
        assert later.args == first.args
        assert later.args[-3:] == ("It is green", "#2f4a36", ["pocket"])
        assert later.kwargs["_job_id"] != first.kwargs["_job_id"]
        assert 290 < later.kwargs["_defer_by"].total_seconds() <= 302

        result = await _work(away, session_maker)
        assert result == {"status": "success", "asked": 3}
        versions = await _versions(client, auth_headers, shirt)
        assert {(v["status"], v["error_code"]) for v in versions} == {("ready", None)}

    @pytest.mark.asyncio
    async def test_the_finished_ones_stay_when_it_falls_asleep_at_work(
        self, client, auth_headers, queue, session_maker, shirt, away
    ):
        await client.post(_url(shirt), headers=auth_headers)
        asleep = ComfyUIError("asleep", code="COMFYUI_UNREACHABLE")
        result = await _work(queue, session_maker, _image(kind="PNG"), asleep, redis=away)
        assert result == {"status": "waiting", "asked": 2}
        versions = await _versions(client, auth_headers, shirt)
        assert [v["status"] for v in versions] == ["ready", "working", "working"]
        assert await _work(away, session_maker) == {"status": "success", "asked": 2}

    @pytest.mark.asyncio
    async def test_the_jobs_behind_it_do_not_ask_again(self, enabled, away):  # noqa: F811
        server = picture_server()
        with patch.object(worker, "is_there", AsyncMock(return_value=False)) as asked:
            assert not await worker._computer_is_there(server)
            await away.set(worker._away_note(server), "1", ex=5)
            assert not await worker._computer_is_there(server)
        asked.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_it_does_not_wait_forever(
        self, client, auth_headers, queue, session_maker, shirt, away, db_session
    ):
        await client.post(_url(shirt), headers=auth_headers)
        await db_session.execute(
            update(IronedPhoto).values(requested_at=datetime.now(UTC) - timedelta(days=3))
        )
        await db_session.commit()
        result = await _work(queue, session_maker, awake=False, redis=away)
        assert result["status"] == "error"
        versions = await _versions(client, auth_headers, shirt)
        assert {v["error_code"] for v in versions} == {"COMFYUI_UNREACHABLE"}
        away.enqueue_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_versions_that_were_deleted_are_not_put_off(
        self, client, auth_headers, queue, session_maker, shirt, away, db_session
    ):
        await client.post(_url(shirt), headers=auth_headers)
        service = IroningService(db_session, shirt.user_id)
        job_id = queue.enqueue_job.await_args.kwargs["_job_id"]
        await client.delete(_url(shirt), headers=auth_headers)
        assert await service.put_off(job_id) is None


@pytest.mark.asyncio
async def test_a_lost_job_is_released(db_session, session_maker, shirt):
    version = await _asked(db_session, shirt, job_id="ironing-lost")
    job = AsyncMock()
    job.status.return_value = worker.JobStatus.not_found
    with patch.object(worker, "Job", return_value=job):
        await worker.recover_lost_try_ons({"redis": object(), "db_session_factory": session_maker})
    await db_session.refresh(version)
    assert version.job_id is None and version.error_code == "COMFYUI_FAILED"


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    table = text("SELECT to_regclass('ironed_photos')")
    async with migration_downgrade(db_session, "b7e3d1a9f5c2"):
        assert await db_session.scalar(table) is None
    assert await db_session.scalar(table) == "ironed_photos"
