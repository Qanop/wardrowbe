"""Swapping or taking out one piece of a planned outfit."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.api.auth import create_access_token
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.try_on import TryOnPhoto, TryOnPicture
from app.models.user import User
from app.services.piece_options import replaceable_by
from app.services.weather_service import WeatherData
from app.utils.timezone import get_user_today
from tests.identity_helpers import add_users_with_identities

URL = "/api/v1/outfits"


def _cold():
    return WeatherData(7, 8, 50, 10, 0, 5, "cloudy", 3, True, 1, datetime.now(UTC)).to_dict()


@pytest.fixture
def add(db_session, test_user):
    async def make(*types):
        items = [
            ClothingItem(
                id=uuid4(),
                user_id=test_user.id,
                type=t,
                name=t,
                image_path=f"x/{t}.jpg",
                season=["all-season"],
                status=ItemStatus.ready,
            )
            for t in types
        ]
        db_session.add_all(items)
        await db_session.commit()
        return items

    return make


@pytest.fixture
def plan(db_session, test_user):
    async def make(items, days=1, **change):
        outfit = Outfit(
            **{
                "user_id": test_user.id,
                "occasion": "casual",
                "scheduled_for": get_user_today(test_user) + timedelta(days=days),
                "status": OutfitStatus.pending,
                "source": OutfitSource.on_demand,
                "weather_data": _cold(),
                "items": [OutfitItem(item_id=i.id, position=n) for n, i in enumerate(items)],
                **change,
            }
        )
        db_session.add(outfit)
        await db_session.commit()
        return outfit.id

    return make


@pytest_asyncio.fixture
async def look(add, plan):
    """The outfit from the week plan with shorts in December."""
    items = await add("t-shirt", "sweater", "blazer", "shorts")
    return await plan(items), dict(zip(("tee", "sweater", "blazer", "shorts"), items, strict=True))


def _item(kind):
    return ClothingItem(id=uuid4(), type=kind)


@pytest.mark.parametrize(
    ("piece", "rest", "other", "fits"),
    [
        ("shorts", ["t-shirt"], "jeans", True),
        ("shorts", ["t-shirt"], "boots", False),
        ("sweater", ["t-shirt", "jeans"], "hoodie", True),
        ("sweater", ["t-shirt", "jeans"], "shirt", False),
        ("t-shirt", ["sweater", "jeans"], "shirt", True),
        ("t-shirt", ["jeans"], "sweater", True),
        ("t-shirt", ["jeans"], "vest", False),
        ("t-shirt", ["jeans"], "dress", False),
        ("blazer", ["shirt", "jeans"], "suit", False),
        ("belt", ["shirt"], "hat", False),
    ],
)
def test_what_can_take_the_place_of_a_piece(piece, rest, other, fits):
    assert replaceable_by(_item(piece), [_item(kind) for kind in rest], _item(other)) is fits


@pytest.mark.asyncio
class TestChangePiece:
    async def test_free_long_trousers_come_first_and_no_shorts_in_the_cold(
        self, client, auth_headers, look, add, plan
    ):
        outfit_id, worn = look
        _, planned, free = await add("shorts", "jeans", "pants")
        await plan([planned], days=2)

        response = await client.get(
            f"{URL}/{outfit_id}/items/{worn['shorts'].id}/options", headers=auth_headers
        )

        assert [(o["id"], o["planned"]) for o in response.json()] == [
            (str(free.id), False),
            (str(planned.id), True),
        ]

    async def test_an_outfit_without_weather(self, client, auth_headers, add, plan):
        shirt, jeans, pants = await add("shirt", "jeans", "pants")
        outfit_id = await plan([shirt, jeans], weather_data=None)
        response = await client.get(
            f"{URL}/{outfit_id}/items/{jeans.id}/options", headers=auth_headers
        )
        assert [o["id"] for o in response.json()] == [str(pants.id)]

    async def test_one_piece_changes_and_the_rest_stays(self, client, auth_headers, look, add):
        outfit_id, worn = look
        [pants] = await add("pants")
        response = await client.put(
            f"{URL}/{outfit_id}/items/{worn['shorts'].id}",
            json={"replace_with": str(pants.id)},
            headers=auth_headers,
        )
        assert response.status_code == 200
        changed = response.json()
        assert {i["type"] for i in changed["items"]} == {"t-shirt", "sweater", "blazer", "pants"}
        assert (changed["id"], changed["status"]) == (str(outfit_id), "pending")

    async def test_a_piece_is_taken_out_but_not_the_last(self, client, auth_headers, add, plan):
        shirt, jeans = await add("shirt", "jeans")
        outfit_id = await plan([shirt, jeans])
        url = f"{URL}/{outfit_id}/items"
        response = await client.put(f"{url}/{shirt.id}", json={}, headers=auth_headers)
        assert [i["type"] for i in response.json()["items"]] == ["jeans"]
        response = await client.put(f"{url}/{jeans.id}", json={}, headers=auth_headers)
        assert (response.status_code, response.json()["error_code"]) == (400, "ITEMS_REQUIRED")
        # Gone already, for example from another tab.
        response = await client.put(f"{url}/{shirt.id}", json={}, headers=auth_headers)
        assert response.status_code == 404

    async def test_only_the_users_own_outfits_and_pieces(
        self, client, auth_headers, look, db_session
    ):
        outfit_id, worn = look
        url = f"{URL}/{outfit_id}/items/{worn['shorts'].id}"
        other = User(
            id=uuid4(),
            external_id=f"other-{uuid4()}",
            email=f"other-{uuid4()}@example.com",
            display_name="Other",
            is_active=True,
        )
        [identity] = await add_users_with_identities(db_session, other)
        await db_session.commit()
        other_headers = {"Authorization": f"Bearer {create_access_token(other.id, identity.id)}"}
        assert (await client.put(url, json={}, headers=other_headers)).status_code == 404
        assert (await client.get(f"{url}/options", headers=other_headers)).status_code == 404
        stranger = {"replace_with": str(uuid4())}
        assert (await client.put(url, json=stranger, headers=auth_headers)).status_code == 404

    async def test_an_outfit_made_by_hand_is_left_alone(self, client, auth_headers, add, plan):
        shirt, jeans = await add("shirt", "jeans")
        outfit_id = await plan([shirt, jeans], source=OutfitSource.manual)
        response = await client.put(
            f"{URL}/{outfit_id}/items/{jeans.id}", json={}, headers=auth_headers
        )
        assert response.status_code == 409

    @pytest.mark.parametrize("queue_works", [True, False])
    async def test_the_picture_of_the_old_clothes_is_made_again(
        self, client, auth_headers, look, db_session, test_user, monkeypatch, queue_works
    ):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "comfyui_url", "http://comfyui.test")
        outfit_id, worn = look
        user_id = test_user.id
        db_session.add(TryOnPhoto(user_id=user_id, image_path="x/me.jpg"))
        for kind in ("plain", "improved"):
            db_session.add(
                TryOnPicture(
                    outfit_id=outfit_id, kind=kind, user_id=user_id, image_path=f"x/{kind}.png"
                )
            )
        await db_session.commit()
        pool = AsyncMock()
        if not queue_works:
            pool.enqueue_job.side_effect = ConnectionError
        with patch("app.api.try_on.create_pool", AsyncMock(return_value=pool)):
            response = await client.put(
                f"{URL}/{outfit_id}/items/{worn['blazer'].id}", json={}, headers=auth_headers
            )
        assert response.status_code == 200
        pool.enqueue_job.assert_awaited_once()
        left = await db_session.execute(
            select(TryOnPicture.kind, TryOnPicture.image_path).where(
                TryOnPicture.outfit_id == outfit_id
            )
        )
        assert [tuple(row) for row in left] == [("plain", None)]
