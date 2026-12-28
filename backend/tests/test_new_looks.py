"""New styles in clothes the user does not own: the choice, the picture, the API and the mornings."""

import json
import random
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select, text

from app.models import ClothingItem, InspoLook, NewLook, UserPreference
from app.models.item import ItemStatus
from app.services import comfyui
from app.services.color_season import NEAR_FACE_ROLES, SEASONS
from app.services.comfyui import BUILT_IN_WORKFLOW, ComfyUIError, make_picture, without_garments
from app.services.new_look_service import KEEP_DAYS, NewLookService
from app.services.new_looks import (
    NEW_LOOK_POSES,
    OCCASION_STYLES,
    STYLES,
    SURPRISE,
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
BOARD = "/api/v1/inspo/looks"


def _many(weather="cold", taste=Taste(), recent=()):
    return [
        look
        for seed in range(150)
        for look in design_looks(weather, taste, recent, random.Random(seed))
    ]


def _worn(look):
    return frozenset((piece.words, piece.color) for piece in look.pieces)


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
            assert len({look.style for look in looks}) == 3 and looks[-1].style == SURPRISE
            assert all(weather in STYLES[look.style].weather for look in looks[:-1])

    @pytest.mark.parametrize("weather", ["cold", "mild", "warm"])
    def test_a_surprise_mixes_styles(self, weather):
        words = {
            name: {
                p.words.format(color=c.replace("-", " ")) for p in style.pieces for c in p.colors
            }
            for name, style in STYLES.items()
            if weather in style.weather and not style.dressy
        }
        surprises = [look for look in _many(weather) if look.style == SURPRISE]
        for look in surprises:
            worn = {piece.words for piece in look.pieces}
            assert worn <= set().union(*words.values())
            assert all(len(worn & style) <= 2 for style in words.values())
            roles = [ITEM_ROLE[piece.type] for piece in look.pieces]
            assert "footwear" in roles and "bottom" in roles
        # Not the same few again and again.
        assert len({frozenset(p.words for p in k.pieces) for k in surprises}) > 100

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
        assert styles == {*oldest[-2:], SURPRISE}
        assert cold[0] in {look.style for look in _many(recent=cold[1:])}

    def test_every_style_is_for_some_occasion(self):
        assert {name for names in OCCASION_STYLES.values() for name in names} == set(STYLES)

    @pytest.mark.parametrize("weather", ["cold", "mild", "warm"])
    @pytest.mark.parametrize("occasion", OCCASION_STYLES)
    def test_three_looks_for_an_occasion(self, weather, occasion):
        usual = {
            name
            for name in OCCASION_STYLES[occasion]
            if weather in STYLES[name].weather and not STYLES[name].dressy
        }
        assert usual
        for seed in range(30):
            looks = design_looks(weather, Taste(), rng=random.Random(seed), occasion=occasion)
            styles = [look.style for look in looks]
            assert len(looks) == 3 and set(styles) <= {*usual, SURPRISE}
            assert len(set(styles)) >= min(3, len(usual))
            assert len({_worn(look) for look in looks}) == 3

    @pytest.mark.parametrize("style", STYLES)
    def test_a_style_asked_for_by_name(self, style):
        # Even with colours that leave nothing of it, and in any weather.
        for taste in (Taste(), Taste(avoid=frozenset(COLORS))):
            looks = design_looks("warm", taste, rng=random.Random(1), style=style)
            assert [look.style for look in looks] == [style] * 3
            assert len({_worn(look) for look in looks}) == 3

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
        before = await _get(client, auth_headers)
        assert (before["daily"], before["today"], before["liked"]) == (False, [], [])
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
    async def test_more_come_on_top(self, client, auth_headers, queue, session_maker):
        await _add_photo(client, auth_headers)
        await client.post(LOOKS, headers=auth_headers)
        await _run_jobs(queue, session_maker)
        first = (await _get(client, auth_headers))["today"]
        url = f"{LOOKS}/{first[0]['id']}"
        assert (
            await client.patch(url, json={"liked": True}, headers=auth_headers)
        ).status_code == 204
        today = (await client.post(LOOKS, headers=auth_headers)).json()["today"]
        assert len(today) == 6
        assert [look["id"] for look in today[3:]] == [look["id"] for look in first]
        shown = {look["style"] for look in first if look["style"] != SURPRISE}
        assert not shown & {look["style"] for look in today[:3]}
        assert all(_file(look["image_url"]).exists() for look in first)
        assert [k["id"] for k in (await _get(client, auth_headers))["liked"]] == [first[0]["id"]]

    @pytest.mark.asyncio
    async def test_what_to_look_for(self, client, auth_headers, queue, session_maker):
        await _add_photo(client, auth_headers)
        choices = (await _get(client, auth_headers))["choices"]
        assert set(choices) == set(OCCASION_STYLES)
        assert "eveningSuit" in choices["formal"] and "eveningDress" not in choices["formal"]
        wanted = {"occasion": "office"}
        response = await client.post(LOOKS, json=wanted, headers=auth_headers)
        styles = {look["style"] for look in response.json()["today"]}
        assert styles <= {*choices["office"], SURPRISE}
        await _run_jobs(queue, session_maker)
        # Asked for by name, so it comes although it is too cold for it.
        response = await client.post(LOOKS, json={"style": "resort"}, headers=auth_headers)
        assert [look["style"] for look in response.json()["today"][:3]] == ["resort"] * 3
        for wrong in ({"style": "pirate"}, {"style": SURPRISE}, {"occasion": "heist"}):
            response = await client.post(LOOKS, json=wrong, headers=auth_headers)
            assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_one_can_be_put_on_the_board(
        self,
        client,
        auth_headers,
        queue,
        session_maker,
        family_member,  # noqa: F811
    ):
        await _add_photo(client, auth_headers)
        look = (await client.post(LOOKS, headers=auth_headers)).json()["today"][0]
        url = f"{LOOKS}/{look['id']}/board"
        # There is no picture yet.
        assert (await client.post(url, headers=auth_headers)).status_code == 404
        await _run_jobs(queue, session_maker)
        assert (await client.post(url, headers=family_member)).status_code == 404
        for _ in range(2):
            assert (await client.post(url, headers=auth_headers)).status_code == 204
        today = (await _get(client, auth_headers))["today"]
        assert [look["on_board"] for look in today] == [True, False, False]
        board = (await client.get(BOARD, headers=auth_headers)).json()["looks"]
        assert [k["style"] for k in board] == [look["style"]]
        assert board[0]["garment_count"] == len(look["pieces"])
        assert board[0]["image_url"].split("?")[0] != today[0]["image_url"].split("?")[0]
        # Once it is taken off the board, it can be put there again.
        await client.delete(f"{BOARD}/{board[0]['id']}", headers=auth_headers)
        assert not (await _get(client, auth_headers))["today"][0]["on_board"]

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
    async def test_they_become_inspirations(self, client, auth_headers, queue, session_maker):
        await _add_photo(client, auth_headers)
        await client.put(f"{LOOKS}/daily", json={"enabled": True}, headers=auth_headers)
        await self._morning(session_maker, queue)
        await _run_jobs(queue, session_maker)
        today = (await _get(client, auth_headers))["today"]
        board = (await client.get("/api/v1/inspo/looks", headers=auth_headers)).json()["looks"]
        assert {look["style"] for look in board} == {look["style"] for look in today}
        # The pieces are known, so nothing has to be read before they can be wished for.
        assert all(look["garment_count"] >= 3 for look in board)
        assert all(look["on_board"] for look in today)
        # Copies, so the ones on the board outlive the ones of the day.
        async with session_maker() as db:
            await db.execute(text("DELETE FROM new_looks"))
            await db.commit()
        again = await client.get("/api/v1/inspo/looks", headers=auth_headers)
        assert len(again.json()["looks"]) == 3
        # Looks asked for by hand stay off the board until they are put there.
        await client.post(LOOKS, headers=auth_headers)
        await _run_jobs(queue, session_maker)
        again = await client.get("/api/v1/inspo/looks", headers=auth_headers)
        assert len(again.json()["looks"]) == 3

        await client.delete("/api/v1/try-on/photo", headers=auth_headers)
        after = await client.get("/api/v1/inspo/looks", headers=auth_headers)
        assert after.json()["looks"] == []
        assert not any(_file(look["image_url"]).exists() for look in board)

    @pytest.mark.asyncio
    async def test_a_sleeping_computer_is_asked_again_until_noon(
        self, client, auth_headers, queue, session_maker
    ):
        await _add_photo(client, auth_headers)
        await client.put(f"{LOOKS}/daily", json={"enabled": True}, headers=auth_headers)
        await self._morning(session_maker, queue)
        await _run_jobs(queue, session_maker, ComfyUIError("off", code="COMFYUI_UNREACHABLE"))
        await self._morning(session_maker, queue, hour=12)
        assert queue.enqueue_job.await_count == 0
        await self._morning(session_maker, queue, hour=9)
        assert queue.enqueue_job.await_count == 3
        await _run_jobs(queue, session_maker, ComfyUIError("no model", code="COMFYUI_FAILED"))
        await self._morning(session_maker, queue, hour=9)
        assert queue.enqueue_job.await_count == 0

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


@pytest.mark.asyncio
async def test_going_back_leaves_no_picture_of_the_user_on_the_board(db_session, test_user):
    for style in (None, "rock"):
        db_session.add(InspoLook(user_id=test_user.id, image_path="x.jpg", style=style))
    await db_session.commit()
    count = text("SELECT count(*) FROM inspo_looks WHERE user_id = :user")
    async with migration_downgrade(db_session, "d2e7a9c4f8b3"):
        assert await db_session.scalar(count, {"user": test_user.id}) == 1


@pytest.mark.asyncio
async def test_morning_looks_are_matched_with_their_copies(db_session, test_user):
    today = get_user_today(test_user)
    asked = datetime.now(UTC) - timedelta(hours=1)
    for position, (style, morning) in enumerate((("rock", True), ("preppy", False))):
        db_session.add(
            NewLook(
                id=UUID(int=position + 1),
                user_id=test_user.id,
                day=today,
                position=position,
                style=style,
                pieces=[],
                pose="photo",
                morning=morning,
                image_path="y.jpg",
                requested_at=asked,
            )
        )
        db_session.add(InspoLook(user_id=test_user.id, image_path="x.jpg", style=style))
    await db_session.commit()
    async with migration_downgrade(db_session, "a7c4e1f9b2d8"):
        pass
    linked = await db_session.execute(
        select(InspoLook.style, InspoLook.new_look_id).where(InspoLook.user_id == test_user.id)
    )
    assert dict(linked.tuples().all()) == {"rock": UUID(int=1), "preppy": None}
