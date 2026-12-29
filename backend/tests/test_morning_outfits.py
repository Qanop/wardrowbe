"""Outfits that wait in the morning, pictures of what is planned, and what is still to answer."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.preference import UserPreference
from app.models.try_on import TryOnPicture
from app.services.ai_service import AIDisabledError
from app.services.morning_outfits import KEEP_DAYS, MorningOutfits
from app.utils.timezone import get_user_today
from app.workers import try_on as worker
from tests.test_planner import FORECAST, _forecast, add_items, today  # noqa: F401
from tests.test_try_on import _add_photo, _image, enabled, redis  # noqa: F401

TODAY = "/api/v1/outfits/suggestions/today"
PREFERENCES = "/api/v1/users/me/preferences"
KINDS = ("shirt", "shirt", "shirt", "jeans", "boots")


async def _answer(prompt, **_):
    """Three outfits with another shirt each."""
    outfits = [{"items": [n, 4, 5], "headline": f"Look {n}"} for n in (1, 2, 3)]
    return MagicMock(content=json.dumps({"outfits": outfits}), model="m", endpoint="e")


@pytest.fixture(autouse=True)
def only_this_user(test_user):
    """The other tests leave their users behind."""
    with patch.object(
        worker, "_users_with_preferences", AsyncMock(return_value=[test_user.id])
    ) as users:
        yield users


@pytest.fixture
def photos_of_items():
    folder = Path(get_settings().storage_path) / "test"
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(len(KINDS)):
        (folder / f"{n}.jpg").write_bytes(_image("white"))


@pytest.fixture
def morning(session_maker, redis, today):  # noqa: F811
    """What the worker does at this hour: the cron job, then the jobs it queued."""

    async def run(hour=8, answer=_answer, picture=None):
        ctx = {"redis": redis, "db_session_factory": session_maker}
        now = datetime.now(UTC).replace(hour=hour)
        ai = MagicMock()
        ai.generate_text = answer
        redis.enqueue_job.reset_mock()
        with (
            patch.object(worker, "get_user_now", return_value=now),
            patch("app.services.recommendation_service.AIService", return_value=ai),
            patch(FORECAST, new=AsyncMock(return_value=_forecast(today))),
            patch.object(worker, "make_picture", AsyncMock(side_effect=picture)),
        ):
            await worker.prepare_mornings(ctx)
            jobs = []
            while len(jobs) < redis.enqueue_job.await_count:
                call = redis.enqueue_job.await_args_list[len(jobs)]
                name, *args = call.args
                jobs.append(name)
                await getattr(worker, name)({**ctx, "job_id": call.kwargs["_job_id"]}, *args)
        return jobs

    return run


async def _waiting(client, headers) -> list[dict]:
    return (await client.get(TODAY, headers=headers)).json()


async def _want(client, headers, *occasions):
    body = {"morning_outfits": list(occasions)}
    return await client.patch(PREFERENCES, json=body, headers=headers)


@pytest.mark.asyncio
@pytest.mark.usefixtures("enabled", "photos_of_items")
class TestMornings:
    async def test_three_outfits_with_pictures_for_each_occasion(
        self,
        client,
        auth_headers,
        add_items,  # noqa: F811
        morning,
    ):
        await add_items(*KINDS)
        await _add_photo(client, auth_headers)
        # On for casual and office unless the user says otherwise.
        settings = (await client.get(PREFERENCES, headers=auth_headers)).json()
        assert settings["morning_outfits"] == ["casual", "office"]

        jobs = await morning(picture=lambda *_: _image(kind="PNG"))

        assert jobs.count("make_morning_outfits") == 2
        assert jobs.count("make_try_on_picture") == 6
        found = await _waiting(client, auth_headers)
        assert [o["occasion"] for o in found] == ["casual"] * 3 + ["office"] * 3
        assert all(o["morning"] for o in found)
        for outfit in found:
            url = f"/api/v1/try-on/outfits/{outfit['id']}"
            assert (await client.get(url, headers=auth_headers)).json()["status"] == "ready"
        # Once a day, whatever the user does with them.
        await client.post(f"/api/v1/outfits/{found[0]['id']}/accept", headers=auth_headers)
        assert await morning() == []

    async def test_only_what_is_wanted_and_only_in_the_morning(
        self,
        client,
        auth_headers,
        add_items,  # noqa: F811
        morning,
    ):
        await add_items(*KINDS)
        await _want(client, auth_headers, "date", "date")
        assert await morning(hour=6) == [] == await morning(hour=12)
        # Without a photo of the user there are outfits, but no pictures.
        assert await morning() == ["make_morning_outfits"]
        assert {o["occasion"] for o in await _waiting(client, auth_headers)} == {"date"}
        await _want(client, auth_headers)
        assert await morning() == []

    async def test_what_failed_is_tried_again(
        self,
        client,
        auth_headers,
        add_items,  # noqa: F811
        morning,
    ):
        await add_items(*KINDS)
        await _add_photo(client, auth_headers)
        await _want(client, auth_headers, "casual")
        asleep = AsyncMock(side_effect=ConnectionError)
        for _ in range(2):
            assert await morning(answer=asleep) == ["make_morning_outfits"]
        off = worker.ComfyUIError("off", code="COMFYUI_UNREACHABLE")
        assert (await morning(picture=off)).count("make_try_on_picture") == 3
        broken = worker.ComfyUIError("no model", code="COMFYUI_FAILED")
        assert await morning(picture=broken) == ["make_try_on_picture"] * 3
        assert await morning() == []

    async def test_nothing_without_ai(self, client, auth_headers, add_items, morning):  # noqa: F811
        await add_items(*KINDS)
        await _want(client, auth_headers, "casual")
        with patch.object(MorningOutfits, "make", AsyncMock(side_effect=AIDisabledError("text"))):
            assert await morning() == ["make_morning_outfits"]

    async def test_a_user_that_fails_does_not_stop_the_next(
        self,
        client,
        auth_headers,
        add_items,  # noqa: F811
        morning,
        only_this_user,
        test_user,
    ):
        await add_items(*KINDS)
        await _want(client, auth_headers, "casual")
        only_this_user.return_value = [uuid4(), test_user.id]
        assert await morning() == ["make_morning_outfits"]

    async def test_unanswered_ones_expire_and_are_deleted_later(
        self,
        client,
        auth_headers,
        morning,
        db_session,
        make_outfit,
        today,  # noqa: F811
        test_user,
    ):
        await _want(client, auth_headers)
        old = today - timedelta(days=KEEP_DAYS + 2)
        yesterday = await make_outfit(today - timedelta(days=1), morning=True)
        await make_outfit(old, morning=True)
        chosen = await make_outfit(old, morning=True, status=OutfitStatus.accepted)
        asked_for = await make_outfit(old)
        await morning()
        left = await db_session.execute(
            select(Outfit.id, Outfit.status).where(Outfit.user_id == test_user.id)
        )
        assert dict(left.tuples().all()) == {
            yesterday: OutfitStatus.expired,
            chosen: OutfitStatus.accepted,
            asked_for: OutfitStatus.pending,
        }


@pytest.fixture
def make_outfit(db_session, test_user, add_items):  # noqa: F811
    async def make(day: date, age=timedelta(hours=2), **change):
        change = {
            "occasion": "casual",
            "status": OutfitStatus.pending,
            "source": OutfitSource.on_demand,
            **change,
        }
        items = await add_items("shirt", "jeans")
        outfit = Outfit(
            id=uuid4(),
            user_id=test_user.id,
            scheduled_for=day,
            created_at=datetime.now(UTC) - age,
            **change,
        )
        db_session.add(outfit)
        await db_session.flush()
        db_session.add_all(
            OutfitItem(outfit_id=outfit.id, item_id=item.id, position=n)
            for n, item in enumerate(items)
        )
        await db_session.commit()
        return outfit.id

    return make


@pytest.mark.asyncio
@pytest.mark.usefixtures("enabled")
class TestPlannedPictures:
    async def _run(self, session_maker, redis, hour) -> set:  # noqa: F811
        redis.enqueue_job.reset_mock()
        now = datetime.now(UTC).replace(hour=hour)
        with patch.object(worker, "get_user_now", return_value=now):
            await worker.picture_planned_outfits(
                {"redis": redis, "db_session_factory": session_maker}
            )
        return {call.args[2] for call in redis.enqueue_job.await_args_list}

    async def test_what_the_planner_shows_once_it_has_settled(
        self,
        client,
        auth_headers,
        session_maker,
        redis,  # noqa: F811
        make_outfit,
        today,  # noqa: F811
        db_session,
        test_user,
    ):
        db_session.add(UserPreference(user_id=test_user.id))
        await db_session.commit()
        tomorrow = today + timedelta(days=1)
        await make_outfit(tomorrow, age=timedelta(hours=5))
        accepted = await make_outfit(tomorrow, age=timedelta(hours=9), status=OutfitStatus.accepted)
        await make_outfit(tomorrow, morning=True)
        later = await make_outfit(today + timedelta(days=3))
        await make_outfit(today + timedelta(days=4), age=timedelta(minutes=30))
        await make_outfit(today + timedelta(days=5), status=OutfitStatus.skipped)
        await make_outfit(today - timedelta(days=1))

        assert await self._run(session_maker, redis, 12) == set()
        await _add_photo(client, auth_headers)
        assert await self._run(session_maker, redis, 13) == set()
        wanted = {str(accepted), str(later)}
        assert await self._run(session_maker, redis, 12) == wanted
        # They are being made now.
        assert await self._run(session_maker, redis, 16) == set()
        pictures = await db_session.scalars(
            select(TryOnPicture.outfit_id).where(TryOnPicture.user_id == test_user.id)
        )
        assert {str(i) for i in pictures} == wanted


@pytest.mark.asyncio
class TestWaitingToday:
    async def test_the_newest_three_of_each_occasion(
        self,
        client,
        auth_headers,
        make_outfit,
        today,  # noqa: F811
    ):
        made = [await make_outfit(today, age=timedelta(minutes=9 - n)) for n in range(4)]
        office = await make_outfit(today, occasion="office", morning=True)
        await make_outfit(today, status=OutfitStatus.skipped)
        await make_outfit(today, source=OutfitSource.scheduled)
        await make_outfit(today + timedelta(days=1))
        found = [o["id"] for o in await _waiting(client, auth_headers)]
        assert found == [str(i) for i in [*made[1:], office]]

    async def test_an_answer_takes_it_away(
        self,
        client,
        auth_headers,
        make_outfit,
        today,  # noqa: F811
    ):
        outfit = await make_outfit(today)
        await client.post(f"/api/v1/outfits/{outfit}/accept", headers=auth_headers)
        assert await _waiting(client, auth_headers) == []

    async def test_other_occasions_are_refused(self, client, auth_headers):
        for wrong in (["heist"], None):
            response = await client.patch(
                PREFERENCES, json={"morning_outfits": wrong}, headers=auth_headers
            )
            assert response.status_code == 422


def test_today_follows_the_users_clock(test_user):
    assert MorningOutfits(None, test_user).today == get_user_today(test_user)
