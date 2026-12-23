"""New styles in clothes the user does not own: the choice, the picture, the API and the mornings."""

import json
import random
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select, text

from app.models import ClothingItem, NewLook, UserPreference
from app.models.item import ItemStatus
from app.services import comfyui
from app.services.color_season import NEAR_FACE_ROLES, SEASONS
from app.services.comfyui import BUILT_IN_WORKFLOW, make_picture, without_garments
from app.services.new_look_service import KEEP_DAYS, NewLookService
from app.services.new_looks import (
    NEW_LOOK_POSES,
    STYLES,
    Taste,
    design_looks,
    new_look_prompt,
    weather_for,
)
from app.services.try_on_service import POSES
from app.utils.garment_vocabulary import COLORS, ITEM_ROLE, PATTERNS, SUBTYPES
from app.utils.timezone import get_user_today
from app.workers import try_on as worker
from tests.migration_helpers import migration_downgrade
from tests.test_inspo import family_member  # noqa: F401
from tests.test_try_on import (  # noqa: F401
    PHOTO,
    SAVED,
    FakeComfyUI,
    _add_photo,
    _file,
    _finished,
    _image,
    enabled,
    redis,
)

LOOKS = "/api/v1/new-looks"


def _many(weather="cold", taste=Taste(), recent=()):
    return [
        look
        for seed in range(150)
        for look in design_looks(weather, taste, recent, random.Random(seed))
    ]


class TestDesign:
    def test_every_piece_can_be_wished_for(self):
        for style in STYLES.values():
            for piece in style.pieces:
                assert set(piece.colors) <= set(COLORS)
                assert piece.pattern in PATTERNS
                assert piece.subtype is None or piece.subtype in SUBTYPES[piece.type]
                assert "{color}" in piece.words
        assert set(NEW_LOOK_POSES) <= set(POSES)

    @pytest.mark.parametrize("weather", ["cold", "mild", "warm"])
    def test_three_different_styles_for_the_weather(self, weather):
        for seed in range(50):
            looks = design_looks(weather, Taste(), rng=random.Random(seed))
            assert len({look.style for look in looks}) == 3
            assert all(weather in STYLES[look.style].weather for look in looks)

    def test_dresses_are_for_those_who_wear_them(self):
        dressy = {name for name, style in STYLES.items() if style.dressy}
        assert not dressy & {look.style for look in _many("warm")}
        taste = Taste.of([ClothingItem(type="skirt", primary_color="black")])
        assert "summerDress" in {look.style for look in _many("warm", taste)}

    def test_clothes_they_own_are_not_new(self):
        owned = [ClothingItem(type="coat", primary_color=c) for c in ("Gray", "beige")]
        coats = {
            p.color
            for look in _many(taste=Taste.of(owned))
            if look.style == "scandinavian"
            for p in look.pieces
            if p.type == "coat"
        }
        assert coats == {"navy"}

    def test_colors_that_do_not_suit_them_are_left_out(self):
        season = next(s for s in SEASONS.values() if "black" in s.avoid)
        for look in _many(taste=Taste.of([], avoid=["gray"], season=season)):
            for piece in look.pieces:
                assert piece.color != "gray"
                assert piece.color != "black" or ITEM_ROLE[piece.type] not in NEAR_FACE_ROLES

    def test_favorite_colors_come_up_more_often(self):
        def navy(looks):
            return sum(p.color == "navy" for look in looks for p in look.pieces)

        assert navy(_many(taste=Taste.of([], favorites=["navy"]))) > navy(_many())

    def test_styles_shown_lately_wait_for_their_turn(self):
        cold = [n for n, s in STYLES.items() if "cold" in s.weather and not s.dressy]
        newest, oldest = cold[:3], cold[3:]
        styles = {look.style for look in _many(recent=[*newest, *oldest])}
        assert styles == set(oldest[-3:])
        assert cold[0] in {look.style for look in _many(recent=cold[1:])}

    def test_weather(self):
        assert [weather_for(t, "summer") for t in (3, 15, 25, None)] == [
            "cold", "mild", "warm", "warm",
        ]  # fmt: skip

    def test_the_prompt_names_the_clothes(self):
        look = next(k for k in _many() if k.style == "scandinavian")
        prompt = new_look_prompt([p.stored() for p in look.pieces], POSES["walking"])
        assert "They now wear: an oversized" in prompt and "a pair of wide" in prompt
        assert "{" not in prompt and "New pose: walking" in prompt
        assert all(piece.words in prompt for piece in look.pieces)


class TestPicture:
    def test_the_built_in_workflow_looks_at_the_person_only(self):
        workflow = json.loads(BUILT_IN_WORKFLOW.read_text())
        changed = without_garments(workflow)
        used = comfyui._made_from(changed, "24")
        assert "1" in used and not {"2", "8", "10"} & used
        assert "2" in comfyui._made_from(workflow, "24")

    @pytest.mark.asyncio
    async def test_other_workflows_get_an_empty_picture(self, enabled):  # noqa: F811
        server = FakeComfyUI(_finished(SAVED))
        await make_picture(
            comfyui.picture_server(),
            "l1",
            _image(),
            None,
            "New clothes",
            transport=httpx.MockTransport(server),
        )
        assert server.calls.count("POST /upload/image") == 2
        assert server.workflow["3"]["inputs"]["text"] == "New clothes"


@pytest.fixture
def cold():
    with patch.object(NewLookService, "_temperature", AsyncMock(return_value=3.0)):
        yield


async def _get(client, headers) -> dict:
    return (await client.get(LOOKS, headers=headers)).json()


async def _run_jobs(redis, session_maker, result=None) -> list[str]:  # noqa: F811
    prompts = []

    async def make(server, name, person, garments, prompt):
        assert garments is None
        prompts.append(prompt)
        if result:
            raise result
        return _image(kind="PNG")

    for call in redis.enqueue_job.await_args_list:
        name, *args = call.args
        ctx = {"job_id": call.kwargs["_job_id"], "db_session_factory": session_maker}
        with patch.object(worker, "make_picture", make):
            await getattr(worker, name)(ctx, *args)
    redis.enqueue_job.reset_mock()
    return prompts


@pytest.fixture
def queue(redis):  # noqa: F811
    with patch("app.api.new_looks.create_pool", AsyncMock(return_value=redis)):
        yield redis


@pytest.mark.usefixtures("enabled", "cold")
class TestApi:
    @pytest.mark.asyncio
    async def test_three_looks_with_pictures(self, client, auth_headers, queue, session_maker):
        await _add_photo(client, auth_headers)
        assert await _get(client, auth_headers) == {"daily": False, "today": [], "liked": []}
        response = await client.post(LOOKS, headers=auth_headers)
        assert response.status_code == 202
        assert [look["status"] for look in response.json()["today"]] == ["working"] * 3
        # Asking again while they are made changes nothing.
        again = await client.post(LOOKS, headers=auth_headers)
        assert again.json() == response.json() and queue.enqueue_job.await_count == 3

        prompts = await _run_jobs(queue, session_maker)
        looks = (await _get(client, auth_headers))["today"]
        assert len(prompts) == 3
        for look in looks:
            assert look["status"] == "ready" and _file(look["image_url"]).exists()
            assert "words" not in look["pieces"][0]

    @pytest.mark.asyncio
    async def test_new_ones_replace_all_but_the_liked(
        self, client, auth_headers, queue, session_maker
    ):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        await _run_jobs(queue, session_maker)
        first, *others = (await _get(client, auth_headers))["today"]
        url = f"{LOOKS}/{first['id']}"
        assert (
            await client.patch(url, json={"liked": True}, headers=auth_headers)
        ).status_code == 204
        today = (await client.post(LOOKS, headers=auth_headers)).json()["today"]
        assert len(today) == 4 and today[0]["id"] == first["id"]
        assert not {look["style"] for look in others} & {look["style"] for look in today}
        assert _file(first["image_url"]).exists()
        assert not any(_file(look["image_url"]).exists() for look in others)
        assert [k["id"] for k in (await _get(client, auth_headers))["liked"]] == [first["id"]]

    @pytest.mark.asyncio
    async def test_a_failed_one_can_be_tried_again(
        self, client, auth_headers, queue, session_maker
    ):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        asleep = comfyui.ComfyUIError("asleep", code="COMFYUI_UNREACHABLE")
        await _run_jobs(queue, session_maker, asleep)
        look = (await _get(client, auth_headers))["today"][0]
        assert (look["status"], look["error_code"]) == ("failed", "COMFYUI_UNREACHABLE")
        url = f"{LOOKS}/{look['id']}/retry"
        for _ in range(2):
            assert (await client.post(url, headers=auth_headers)).status_code == 204
        assert queue.enqueue_job.await_count == 1
        await _run_jobs(queue, session_maker)
        assert (await _get(client, auth_headers))["today"][0]["status"] == "ready"

    @pytest.mark.asyncio
    async def test_a_photo_is_needed(self, client, auth_headers, queue):
        for response in (
            await client.post(LOOKS, headers=auth_headers),
            await client.put(f"{LOOKS}/daily", json={"enabled": True}, headers=auth_headers),
        ):
            assert response.status_code == 409
            assert response.json()["error_code"] == "TRY_ON_NEEDS_PHOTO"

    @pytest.mark.asyncio
    async def test_when_nothing_can_be_queued(self, client, auth_headers, queue):
        await _add_photo(client, auth_headers)
        with patch("app.api.new_looks.create_pool", AsyncMock(side_effect=ConnectionError)):
            looks = (await client.post(LOOKS, headers=auth_headers)).json()["today"]
        assert {look["status"] for look in looks} == {"failed"}

    @pytest.mark.asyncio
    async def test_other_users_looks_are_not_found(
        self,
        client,
        auth_headers,
        queue,
        family_member,  # noqa: F811
    ):
        for headers in (auth_headers, family_member):
            await _add_photo(client, headers)
        look = (await client.post(LOOKS, headers=auth_headers)).json()["today"][0]
        url = f"{LOOKS}/{look['id']}"
        for response in (
            await client.patch(url, json={"liked": True}, headers=family_member),
            await client.post(f"{url}/retry", headers=family_member),
        ):
            assert response.status_code == 404
        assert (await _get(client, family_member))["today"] == []

    @pytest.mark.asyncio
    async def test_deleting_the_photo_deletes_the_looks(
        self, client, auth_headers, queue, session_maker
    ):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        await _run_jobs(queue, session_maker)
        looks = (await _get(client, auth_headers))["today"]
        await client.delete(PHOTO, headers=auth_headers)
        assert (await _get(client, auth_headers))["today"] == []
        assert not any(_file(look["image_url"]).exists() for look in looks)

    @pytest.mark.asyncio
    async def test_a_look_replaced_meanwhile_leaves_no_file(
        self, client, auth_headers, queue, session_maker, db_session
    ):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        kept = []

        async def make(*args):
            await db_session.execute(text("DELETE FROM new_looks"))
            await db_session.commit()
            return _image(kind="PNG")

        call = queue.enqueue_job.await_args_list[0]
        ctx = {"job_id": call.kwargs["_job_id"], "db_session_factory": session_maker}
        delete = worker.ImageService.delete_images
        with (
            patch.object(worker, "make_picture", make),
            patch.object(
                worker.ImageService,
                "delete_images",
                lambda self, paths: (kept.append(paths["image_path"]), delete(self, paths)),
            ),
        ):
            await worker.make_new_look_picture(ctx, *call.args[1:])
        assert kept[0] is not None


@pytest.mark.usefixtures("enabled", "cold")
class TestMornings:
    async def _morning(self, session_maker, pool, hour: int = 8) -> None:
        now = datetime.now(UTC).replace(hour=hour)
        ctx = {"redis": pool, "db_session_factory": session_maker}
        with patch.object(worker, "get_user_now", return_value=now):
            await worker.make_daily_looks(ctx)

    @pytest.mark.asyncio
    async def test_once_a_day_for_those_who_asked(self, client, auth_headers, queue, session_maker):
        await _add_photo(client, auth_headers)
        await self._morning(session_maker, queue)
        assert queue.enqueue_job.await_count == 0
        url = f"{LOOKS}/daily"
        await client.put(url, json={"enabled": True}, headers=auth_headers)
        assert (await _get(client, auth_headers))["daily"] is True
        await self._morning(session_maker, queue, hour=5)
        assert queue.enqueue_job.await_count == 0
        for _ in range(2):
            await self._morning(session_maker, queue)
            assert queue.enqueue_job.await_count == 3
        assert len((await _get(client, auth_headers))["today"]) == 3
        await client.put(url, json={"enabled": False}, headers=auth_headers)
        assert (await _get(client, auth_headers))["daily"] is False

    @pytest.mark.asyncio
    async def test_old_looks_go_unless_liked(
        self, client, auth_headers, queue, session_maker, db_session, test_user
    ):
        await _add_photo(client, auth_headers)
        today = get_user_today(test_user)
        for age, liked in ((1, False), (KEEP_DAYS + 1, False), (KEEP_DAYS + 1, True)):
            db_session.add(
                NewLook(
                    id=UUID(int=age * 2 + liked),
                    user_id=test_user.id,
                    day=today - timedelta(days=age),
                    position=0,
                    style="rock",
                    pieces=[],
                    pose="photo",
                    liked=liked,
                )
            )
        await db_session.commit()
        await client.put(f"{LOOKS}/daily", json={"enabled": True}, headers=auth_headers)
        await self._morning(session_maker, queue)
        old = await db_session.scalars(select(NewLook.id).where(NewLook.day < today))
        assert {id_.int for id_ in old} == {2, KEEP_DAYS * 2 + 3}

    @pytest.mark.asyncio
    async def test_a_lost_job_is_released(
        self, client, auth_headers, queue, session_maker, monkeypatch
    ):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        monkeypatch.setattr(worker, "LOST_AFTER_SECONDS", -5)
        with patch.object(worker, "Job") as job:
            job.return_value.status = AsyncMock(return_value=worker.JobStatus.not_found)
            await worker.recover_lost_try_ons(
                {"redis": AsyncMock(), "db_session_factory": session_maker}
            )
        looks = (await _get(client, auth_headers))["today"]
        assert {look["status"] for look in looks} == {"failed"}


@pytest.mark.asyncio
async def test_the_taste_comes_from_the_account(db_session, test_user):
    db_session.add_all(
        [
            ClothingItem(
                id=uuid4(),
                user_id=test_user.id,
                type="dress",
                primary_color="red",
                image_path="x.jpg",
                status=ItemStatus.ready,
            ),
            UserPreference(user_id=test_user.id, color_avoid=["pink"], color_favorites=["navy"]),
        ]
    )
    await db_session.commit()
    taste = await NewLookService(db_session, test_user.id)._taste()
    assert taste.dressy and ("dress", "red") in taste.owned
    assert (taste.avoid, taste.favorites) == ({"pink"}, {"navy"})


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    table = text("SELECT to_regclass('new_looks')")
    async with migration_downgrade(db_session, "f4a9c2e7b8d3"):
        assert await db_session.scalar(table) is None
    assert await db_session.scalar(table) == "new_looks"
