"""Bugs found by reading the code: photos, search, weather, the daily outfit and learning."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from PIL import Image
from sqlalchemy import delete, select, text

from app.config import get_settings
from app.models import ClothingItem, Outfit, UserFeedback
from app.models.item import ItemImage, ItemStatus
from app.models.learning import UserLearningProfile
from app.models.outfit import OutfitSource, OutfitStatus
from app.models.schedule import Schedule
from app.services.image_service import ImageService
from app.services.item_service import ItemService
from app.services.weather_service import WeatherService
from app.workers import notifications
from tests.migration_helpers import migration_downgrade

RED, GREEN, BLUE = (220, 30, 20), (10, 200, 30), (0, 0, 255)


def _jpeg(color, size=(300, 300)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG")
    return out.getvalue()


async def _photo(user, color) -> dict[str, str]:
    paths = await ImageService().process_and_store(user.id, _jpeg(color), "photo.jpg")
    del paths["image_hash"]
    return paths


async def _item(db_session, user, **fields) -> ClothingItem:
    values = {"type": "shirt", "image_path": "x.jpg", "status": ItemStatus.ready, **fields}
    item = ClothingItem(user_id=user.id, **values)
    db_session.add(item)
    await db_session.commit()
    return item


def _color(path: str) -> tuple:
    pixel = Image.open(ImageService().get_image_path(path)).convert("RGB").getpixel((5, 5))
    return min(
        (RED, GREEN, BLUE), key=lambda c: sum(abs(a - b) for a, b in zip(c, pixel, strict=True))
    )


def _exists(path: str) -> bool:
    return ImageService().get_image_path(path).exists()


class TestPhotos:
    @pytest.mark.asyncio
    async def test_restoring_after_a_swap_keeps_both_photos(
        self, client, db_session, test_user, auth_headers
    ):
        """GREEN lost its background (BLUE); RED then becomes the main photo."""
        original = (await _photo(test_user, GREEN))["image_path"]
        item = await _item(
            db_session, test_user, **await _photo(test_user, BLUE), original_image_path=original
        )
        extra = ItemImage(item_id=item.id, **await _photo(test_user, RED))
        db_session.add(extra)
        await db_session.commit()
        url = f"/api/v1/items/{item.id}"
        swap = f"{url}/images/{extra.id}/set-primary"

        response = await client.post(swap, headers=auth_headers)
        assert response.status_code == 200, response.text
        assert _color(item.image_path) == RED
        response = await client.post(f"{url}/restore-original", headers=auth_headers)
        assert response.json()["error_code"] == "NO_ORIGINAL_IMAGE"
        assert _color(item.image_path) == RED

        await client.post(swap, headers=auth_headers)
        assert _color(item.image_path) == BLUE
        response = await client.post(f"{url}/restore-original", headers=auth_headers)
        assert response.status_code == 200
        await db_session.refresh(item)
        await db_session.refresh(extra)
        assert (_color(item.image_path), _color(extra.image_path)) == (GREEN, RED)

    @pytest.mark.asyncio
    async def test_no_swap_while_a_job_rewrites_the_photo(
        self, client, db_session, test_user, auth_headers
    ):
        item = await _item(
            db_session,
            test_user,
            status=ItemStatus.processing,
            processing_kind="background_removal",
        )
        extra = ItemImage(item_id=item.id, image_path="y.jpg")
        db_session.add(extra)
        await db_session.commit()
        response = await client.post(
            f"/api/v1/items/{item.id}/images/{extra.id}/set-primary", headers=auth_headers
        )
        assert response.status_code == 409

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bulk", [False, True])
    async def test_deleting_an_item_deletes_every_file(
        self, client, db_session, test_user, auth_headers, bulk
    ):
        main, extra = await _photo(test_user, GREEN), await _photo(test_user, RED)
        backup = (await _photo(test_user, BLUE))["image_path"]
        item = await _item(db_session, test_user, **main)
        db_session.add(ItemImage(item_id=item.id, **extra, original_image_path=backup))
        await db_session.commit()
        if bulk:
            response = await client.post(
                "/api/v1/items/bulk/delete",
                json={"item_ids": [str(item.id)]},
                headers=auth_headers,
            )
            assert response.json()["deleted"] == 1
        else:
            await client.delete(f"/api/v1/items/{item.id}", headers=auth_headers)
        assert not any(_exists(path) for path in [*main.values(), *extra.values(), backup])

    @pytest.mark.asyncio
    async def test_a_failed_delete_keeps_the_files(
        self, client, db_session, test_user, auth_headers
    ):
        main = await _photo(test_user, GREEN)
        item = await _item(db_session, test_user, **main)
        with patch.object(ItemService, "delete", AsyncMock(side_effect=RuntimeError("db"))):
            response = await client.post(
                "/api/v1/items/bulk/delete",
                json={"item_ids": [str(item.id)]},
                headers=auth_headers,
            )
        assert response.json()["failed"] == 1
        assert all(_exists(path) for path in main.values())

    def test_the_size_limit_is_the_configured_one(self, monkeypatch):
        photo = _jpeg(RED) + b"\0" * (21 * 1024 * 1024)
        assert ImageService().validate_image(photo, "image/jpeg")
        monkeypatch.setattr(get_settings(), "max_upload_size_mb", 20)
        assert not ImageService().validate_image(photo, "image/jpeg")

    def test_a_transparent_grey_picture_gets_a_white_background(self):
        out = BytesIO()
        Image.new("LA", (50, 50), (0, 0)).save(out, "PNG")
        jpeg = ImageService().upright_jpeg(out.getvalue(), "image/png")
        assert Image.open(BytesIO(jpeg)).getpixel((25, 25)) == (255, 255, 255)

    @pytest.mark.asyncio
    async def test_two_items_with_one_hash_are_still_a_duplicate(self, db_session, test_user):
        first = await _item(db_session, test_user, image_hash="aa" * 8)
        await _item(db_session, test_user, image_hash="aa" * 8)
        found = await ItemService(db_session).find_duplicate_by_hash(test_user.id, "aa" * 8)
        assert found.id == first.id

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bulk", [False, True])
    async def test_an_upload_without_a_queue_can_be_retried(
        self, client, db_session, test_user, auth_headers, bulk
    ):
        with patch("app.api.items.create_pool", AsyncMock(side_effect=OSError("redis is down"))):
            response = await client.post(
                f"/api/v1/items{'/bulk' if bulk else ''}",
                files={"images" if bulk else "image": ("a.jpg", _jpeg(RED), "image/jpeg")},
                headers=auth_headers,
            )
        assert response.status_code == 201, response.text
        item = await db_session.scalar(
            select(ClothingItem).where(ClothingItem.user_id == test_user.id)
        )
        assert item.status == ItemStatus.error
        assert item.ai_raw_response["error_code"] == "JOB_QUEUE_UNAVAILABLE"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("search", "found"),
    [
        ("black jeans", {"a"}),
        ("CHINO", {"b"}),
        ("cotton", {"b"}),
        ("blue", {"a"}),
        ("50%", {"c"}),
        ("_", set()),
        ("  ", {"a", "b", "c"}),
    ],
)
async def test_search(client, db_session, test_user, auth_headers, search, found):
    await _item(
        db_session,
        test_user,
        name="a",
        type="jeans",
        primary_color="black",
        colors=["black", "blue"],
    )
    await _item(
        db_session,
        test_user,
        name="b",
        type="pants",
        subtype="chinos",
        ai_description="Soft cotton",
    )
    await _item(db_session, test_user, name="c", notes="bought 50% off")
    response = await client.get("/api/v1/items", params={"search": search}, headers=auth_headers)
    assert {item["name"] for item in response.json()["items"]} == found


@pytest.mark.parametrize(
    ("current", "chances", "expected"),
    [
        ("2026-06-01T17:15", [0, 10, 80, 5, 5, 95], 80),  # 95 comes after the wearing day
        ("2026-06-01T17:15", [None, 20], 20),
        (None, [30, 90], 30),
        ("2026-06-01T17:15", [], 0),
    ],
)
def test_rain_later_today_counts(current, chances, expected):
    times = [f"2026-06-01T{hour}:00" for hour in range(17, 23)]
    hourly = {"time": times, "precipitation_probability": chances}
    assert WeatherService._rain_chance({"time": current}, hourly) == expected


@contextmanager
def _worker_db(db_session):
    with (
        patch("app.workers.notifications.get_db_session", return_value=db_session),
        patch.object(db_session, "close", AsyncMock()),
    ):
        yield


class TestDailyOutfit:
    NOW = datetime(2026, 6, 3, 9, 0, tzinfo=UTC)  # a Wednesday

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("at", "changed", "last", "sent"),
        [
            (time(8, 15), None, None, 1),
            (time(8, 15), None, time(8, 16), 0),
            (time(8, 15), time(8, 30), None, 0),
            (time(6, 59), None, None, 0),
            (time(9, 2), None, None, 0),
        ],
    )
    async def test_a_late_check_catches_up_once(
        self, db_session, test_user, monkeypatch, at, changed, last, sent
    ):
        await db_session.execute(delete(Schedule))
        test_user.timezone = "UTC"
        today = self.NOW.date()
        db_session.add(
            Schedule(
                user_id=test_user.id,
                day_of_week=2,
                notification_time=at,
                last_triggered_at=datetime.combine(today, last, UTC) if last else None,
                updated_at=datetime.combine(today, changed, UTC)
                if changed
                else self.NOW - timedelta(days=9),
            )
        )
        await db_session.commit()
        clock = MagicMock(wraps=datetime)
        clock.now.return_value = self.NOW
        monkeypatch.setattr(notifications, "datetime", clock)
        with _worker_db(db_session):
            ctx = {"redis": MagicMock(enqueue_job=AsyncMock())}
            assert (await notifications.check_scheduled_notifications(ctx))["enqueued"] == sent
            assert (await notifications.check_scheduled_notifications(ctx))["enqueued"] == 0


class TestLearningJob:
    async def _answered(self, db_session, user, ago: timedelta, **fields) -> Outfit:
        outfit = Outfit(
            user_id=user.id,
            occasion="casual",
            source=OutfitSource.on_demand,
            responded_at=datetime.now(UTC) - ago,
            **{"status": OutfitStatus.accepted, **fields},
        )
        db_session.add(outfit)
        await db_session.commit()
        return outfit

    async def _updated(self, db_session, user) -> bool:
        with (
            _worker_db(db_session),
            patch("app.workers.notifications.LearningService") as learning,
        ):
            recompute = learning.return_value.recompute_learning_profile = AsyncMock()
            learning.return_value.generate_insights = AsyncMock()
            await notifications.update_learning_profiles({})
        return user.id in [call.args[0] for call in recompute.await_args_list]

    async def _computed(self, db_session, user, ago: timedelta) -> None:
        db_session.add(
            UserLearningProfile(user_id=user.id, last_computed_at=datetime.now(UTC) - ago)
        )
        await db_session.commit()

    @pytest.mark.asyncio
    async def test_an_answer_older_than_an_hour_is_not_lost(self, db_session, test_user):
        await self._computed(db_session, test_user, timedelta(hours=9))
        assert not await self._updated(db_session, test_user)
        await self._answered(db_session, test_user, timedelta(hours=5))
        assert await self._updated(db_session, test_user)

    @pytest.mark.asyncio
    async def test_a_known_answer_is_not_computed_again(self, db_session, test_user):
        outfit = await self._answered(db_session, test_user, timedelta(hours=5))
        await self._computed(db_session, test_user, timedelta(hours=2))
        assert not await self._updated(db_session, test_user)
        db_session.add(UserFeedback(outfit_id=outfit.id, rating=2))
        await db_session.commit()
        assert await self._updated(db_session, test_user)


@pytest.mark.asyncio
async def test_ollama_says_which_models_see(client, auth_headers):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            names = ("gemma3:4b", "gemma3:1b", "old-llava", "old-text")
            return httpx.Response(200, json={"models": [{"name": name} for name in names]})
        known = {"gemma3:4b": ["completion", "vision"], "gemma3:1b": ["completion"]}
        model = json.loads(request.content)["model"]
        return httpx.Response(200, json={"capabilities": known[model]} if model in known else {})

    real = httpx.AsyncClient
    with patch(
        "app.api.preferences.httpx.AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    ):
        response = await client.post(
            "/api/v1/users/me/preferences/test-ai-endpoint",
            json={"url": "http://ollama.test:11434/v1"},
            headers=auth_headers,
        )
    assert response.status_code == 200, response.text
    assert response.json()["vision_models"] == ["gemma3:4b", "old-llava"]


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    query = text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'item_images' AND column_name = 'original_image_path'"
    )
    async with migration_downgrade(db_session, "f7b2d4e8a1c5"):
        assert await db_session.scalar(query) is None
    assert await db_session.scalar(query) == 1
