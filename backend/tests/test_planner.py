"""Planning outfits for the days ahead."""

import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.services.planner_service import _to_avoid, find_planned_outfit
from app.services.weather_service import DailyForecast
from app.utils.timezone import get_user_today

URL = "/api/v1/outfits/plan-day"
FORECAST = "app.services.weather_service.WeatherService.get_daily_forecast"


def _forecast(today):
    return [
        DailyForecast(
            date=(today + timedelta(days=n)).isoformat(),
            temp_min=n,
            temp_max=n + 10,
            precipitation_chance=20,
            condition="cloudy",
            condition_code=3,
        )
        for n in range(16)
    ]


@pytest.fixture
def today(test_user):
    return get_user_today(test_user)


@pytest.fixture
def add_items(db_session, test_user):
    async def add(*types):
        test_user.location_lat, test_user.location_lon = Decimal("52.5"), Decimal("13.4")
        items = [
            ClothingItem(
                user_id=test_user.id,
                type=item_type,
                name=f"{item_type} {n}",
                image_path=f"test/{n}.jpg",
                status=ItemStatus.ready,
            )
            for n, item_type in enumerate(types)
        ]
        db_session.add_all(items)
        await db_session.commit()
        return items

    return add


@pytest.fixture
def plan(client, auth_headers, today):
    """Plans a day; the AI takes the first top, bottom and footwear the prompt lists."""
    prompts = []

    async def answer(prompt, **_):
        prompts.append(prompt)
        listed = prompt.split("AVAILABLE ITEMS:")[1].split("RULES:")[0]
        picks = [
            int(re.search(rf"^{heading}:\n\[(\d+)\]", listed, re.M)[1])
            for heading in ("TOPS", "BOTTOMS", "FOOTWEAR")
        ]
        return MagicMock(
            content=json.dumps({"items": picks, "headline": "Look"}), model="m", endpoint="e"
        )

    async def call(day, **body):
        ai = MagicMock()
        ai.generate_text = answer
        with (
            patch("app.services.recommendation_service.AIService", return_value=ai),
            patch(FORECAST, new=AsyncMock(return_value=_forecast(today))),
        ):
            return await client.post(
                URL,
                json={"date": day.isoformat(), "occasion": "casual", **body},
                headers=auth_headers,
            )

    call.prompts = prompts
    return call


def _piece(response, *types):
    return next(i["id"] for i in response.json()["items"] if i["type"] in types)


def _top(response):
    return _piece(response, "shirt")


class TestToAvoid:
    """Which pieces are left out, going by the days around."""

    def _avoided(self, types, planned, replaced=(), **change):
        items = [
            ClothingItem(id=UUID(int=n), type=t, **{"wears_since_wash": 0, **change})
            for n, t in enumerate(types)
        ]
        days = [(distance, {UUID(int=n) for n in used}) for distance, used in planned]
        return {i.int for i in _to_avoid(items, days, {UUID(int=n) for n in replaced})}

    @pytest.mark.parametrize("kind", ["shirt", "hoodie", "blazer", "jeans"])
    def test_every_kind_of_clothes_changes(self, kind):
        assert self._avoided(["t-shirt", kind, kind], [(1, {1})]) == {1}

    def test_shoes_and_bags_do_not_have_to(self):
        assert self._avoided(["boots", "boots", "bag"], [(1, {0, 2})]) == set()

    def test_the_only_coat_stays_whatever_the_blazers(self):
        assert self._avoided(["coat", "blazer", "blazer"], [(1, {0, 1})]) == {1}

    def test_the_only_trousers_stay_whatever_the_shorts(self):
        assert self._avoided(["jeans", "shorts"], [(1, {0})]) == set()

    def test_a_clean_piece_comes_before_one_from_farther_away(self):
        # The T-shirt lasts one day, the sweater five.
        assert self._avoided(["t-shirt", "sweater"], [(5, {0}), (1, {1})]) == {0}

    def test_the_wears_before_the_plan_count(self):
        days = [(2, {0}), (1, {1})]
        assert self._avoided(["shirt", "sweater"], days) == {1}
        assert self._avoided(["shirt", "sweater"], days, wears_since_wash=1) == {0}

    def test_the_only_hoodie_is_left_out_once_it_needs_a_wash(self):
        three = [(n, {1}) for n in (1, 2, 3)]
        assert self._avoided(["shirt", "hoodie"], three) == set()
        assert self._avoided(["shirt", "hoodie"], [*three, (4, {1})]) == {1}
        assert self._avoided(["hoodie"], [(n, {0}) for n in (1, 2, 3, 4)]) == set()

    def test_the_replaced_outfit_does_not_come_back(self):
        assert self._avoided(["shirt", "shirt", "hoodie"], [], replaced=(0, 2)) == {0, 2}


@pytest.mark.asyncio
class TestPlanDay:
    async def test_uses_that_days_forecast(self, plan, add_items, today):
        await add_items("shirt", "jeans", "boots")

        response = await plan(today + timedelta(days=5))

        assert response.status_code == 200
        body = response.json()
        assert body["scheduled_for"] == (today + timedelta(days=5)).isoformat()
        assert (body["weather"]["temp_min"], body["weather"]["temp_max"]) == (5, 15)
        assert "10.0°C" in plan.prompts[0]

    async def test_a_top_is_not_planned_twice_in_a_week(self, plan, add_items, today):
        await add_items("shirt", "shirt", "shirt", "jeans", "boots")

        tops = [_top(await plan(today + timedelta(days=n))) for n in range(3)]

        assert len(set(tops)) == 3

    async def test_a_small_wardrobe_repeats_its_top(self, plan, add_items, today):
        await add_items("shirt", "jeans", "boots")

        tops = [_top(await plan(today + timedelta(days=n))) for n in range(2)]

        assert tops[0] == tops[1]

    async def test_a_repeated_top_comes_from_the_farthest_day(self, plan, add_items, today):
        await add_items("shirt", "shirt", "jeans", "boots")

        tops = [_top(await plan(today + timedelta(days=n))) for n in range(4)]

        assert tops[0] == tops[2] != tops[1] == tops[3]

    async def test_trousers_are_not_planned_twice_in_a_week(self, plan, add_items, today):
        await add_items("shirt", "jeans", "pants", "pants", "shorts", "boots")

        worn = [_piece(await plan(today + timedelta(days=n)), "jeans", "pants") for n in range(3)]

        assert len(set(worn)) == 3

    async def test_another_outfit_changes_more_than_the_top(self, plan, add_items, today):
        await add_items("shirt", "shirt", "jeans", "jeans", "boots")
        old = await plan(today)

        new = await plan(today, replaces=old.json()["id"])

        assert _piece(new, "jeans") != _piece(old, "jeans")

    async def test_unanswered_suggestions_do_not_use_up_tops(self, plan, add_items, today):
        await add_items("shirt", "shirt", "jeans", "boots")
        # Two suggestions for one day; only the newest is that day's plan.
        first = await plan(today)
        second = await plan(today)
        assert _top(first) == _top(second)
        third = await plan(today, replaces=second.json()["id"])

        assert _top(await plan(today + timedelta(days=1))) == _top(first) != _top(third)

    async def test_another_outfit_takes_the_place_of_the_old_one(
        self, plan, add_items, today, db_session, test_user
    ):
        await add_items("shirt", "shirt", "jeans", "boots")
        day = today + timedelta(days=1)
        old = await plan(day)

        new = await plan(day, replaces=old.json()["id"])

        assert _top(new) != _top(old)
        rows = await db_session.execute(
            select(Outfit.id, Outfit.status).where(Outfit.user_id == test_user.id)
        )
        assert {str(i): s for i, s in rows} == {
            old.json()["id"]: OutfitStatus.skipped,
            new.json()["id"]: OutfitStatus.pending,
        }

    async def test_a_failed_replacement_keeps_the_old_outfit(
        self, plan, add_items, today, db_session, client, auth_headers
    ):
        await add_items("shirt", "jeans", "boots")
        day = today + timedelta(days=1)
        old = (await plan(day)).json()["id"]

        with patch(FORECAST, new=AsyncMock(return_value=[])):
            response = await client.post(
                URL, json={"date": day.isoformat(), "replaces": old}, headers=auth_headers
            )

        assert (response.status_code, response.json()["error_code"]) == (400, "WEATHER_UNAVAILABLE")
        assert (
            await db_session.scalar(select(Outfit.status).where(Outfit.id == UUID(old)))
            == OutfitStatus.pending
        )

    async def test_an_outfit_of_another_day_cannot_be_replaced(self, plan, add_items, today):
        await add_items("shirt", "jeans", "boots")
        other = (await plan(today)).json()["id"]

        response = await plan(today + timedelta(days=1), replaces=other)

        assert response.status_code == 404

    @pytest.mark.parametrize("days", [-1, 16])
    async def test_days_outside_the_forecast_are_refused(self, plan, today, days):
        response = await plan(today + timedelta(days=days))

        assert response.status_code == 400
        assert response.json()["error_code"] == "PLAN_DATE_OUT_OF_RANGE"

    async def test_needs_a_location(self, client, auth_headers, today, test_user, db_session):
        test_user.location_lat = test_user.location_lon = test_user.location_name = None
        await db_session.commit()
        response = await client.post(URL, json={"date": today.isoformat()}, headers=auth_headers)

        assert response.json()["error_code"] == "LOCATION_NOT_SET"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "found"),
    [
        ({}, True),
        ({"status": OutfitStatus.accepted}, True),
        ({"status": OutfitStatus.skipped}, False),
        ({"occasion": "work"}, False),
        ({"source": OutfitSource.scheduled}, False),
        # Made on the day itself: a suggestion the user asked for, not a plan.
        ({"created_at": datetime.now(UTC) + timedelta(days=2)}, False),
    ],
)
async def test_which_outfit_counts_as_planned(
    db_session, test_user, add_items, today, change, found
):
    [item] = await add_items("shirt")
    day = today + timedelta(days=1)
    outfit = Outfit(
        **{
            "user_id": test_user.id,
            "occasion": "casual",
            "scheduled_for": day,
            "status": OutfitStatus.pending,
            "source": OutfitSource.on_demand,
            "items": [OutfitItem(item_id=item.id, position=0)],
            **change,
        }
    )
    db_session.add(outfit)
    await db_session.commit()

    planned = await find_planned_outfit(db_session, test_user, day, "casual")

    assert (planned is not None) == found
