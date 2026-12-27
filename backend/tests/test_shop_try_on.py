"""The user in a piece from a shop: the wording, the pictures, the API and the clean-up."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.models import ClothingItem, ShopTryOn
from app.models.item import ItemStatus
from app.services.comfyui import ComfyUIError
from app.services.image_service import ImageService
from app.services.ironing_service import cut_out_prompt
from app.services.shop_try_on_service import KEEP_DAYS
from app.services.try_on_service import TryOnService, shop_prompt
from app.workers import try_on as worker
from tests.migration_helpers import migration_downgrade
from tests.test_inspo import family_member  # noqa: F401
from tests.test_ironing import _work
from tests.test_try_on import _file, _image, enabled, redis  # noqa: F401

URL = "/api/v1/try-on/shop"
JACKET = {"type": "jacket", "color": "olive"}


@pytest.fixture
def queue(redis):  # noqa: F811
    with patch("app.api.shop_try_on.create_pool", AsyncMock(return_value=redis)):
        yield redis


@pytest_asyncio.fixture
async def person(db_session, test_user) -> str:
    path = ImageService().store_owner_only(test_user.id, _image(), "image/jpeg")
    await TryOnService(db_session, test_user.id).set_photo(path)
    return path


@pytest_asyncio.fixture
async def jeans(db_session, test_user) -> ClothingItem:
    paths = await ImageService().process_and_store(test_user.id, _image("blue"), "jeans.jpg")
    item = ClothingItem(
        user_id=test_user.id, type="jeans", primary_color="navy", status=ItemStatus.ready, **paths
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def _ask(client, headers, data=JACKET, content=None):
    files = {"image": ("shop.jpg", content or _image("green"), "image/jpeg")}
    return await client.post(URL, headers=headers, data=data, files=files)


async def _pictures(client, headers) -> list[dict]:
    return (await client.get(URL, headers=headers)).json()["pictures"]


def _files(picture: dict) -> list:
    return [_file(url) for url in (picture["shop_url"], picture["image_url"]) if url]


class TestWording:
    def test_only_the_piece_is_taken_from_the_photo(self):
        prompt = cut_out_prompt(ClothingItem(type="jacket", primary_color="olive"))
        assert prompt.startswith("Take only the jacket in the picture") and "olive" not in prompt
        assert "laid flat" in prompt and "no person" in prompt

    def test_shoes_stay_as_photographed(self):
        assert cut_out_prompt(ClothingItem(type="boots")) is None

    def test_a_piece_alone_leaves_the_other_clothes(self):
        boots, jeans = (ClothingItem(type=t, primary_color="brown") for t in ("boots", "jeans"))
        kept = "keeps wearing the other clothes"
        assert kept in shop_prompt(boots, []) and kept in shop_prompt(jeans, [])
        assert kept not in shop_prompt(boots, [jeans])


@pytest.mark.usefixtures("enabled")
class TestApi:
    @pytest.mark.asyncio
    async def test_the_piece_alone_and_then_on_the_user(
        self, client, auth_headers, queue, session_maker, person, jeans
    ):
        response = await _ask(client, auth_headers, {**JACKET, "item_ids": [str(jeans.id)]})
        assert response.status_code == 202
        picture = response.json()["pictures"][0]
        assert picture["status"] == "working" and picture["image_url"] is None
        assert picture["piece"] == {**JACKET, "pattern": None}
        assert [item["id"] for item in picture["items"]] == [str(jeans.id)]

        with patch.object(worker, "garment_board", wraps=worker.garment_board) as board:
            result = await _work(queue, session_maker)
        assert result == {"status": "success", "asked": 2}
        # The cut-out piece, not the photo from the shop, and the user's own jeans.
        cut_out, own = board.call_args.args[0]
        assert cut_out == _image("blue", (600, 1000), "PNG")
        assert own == ImageService().get_image_path(jeans.image_path).read_bytes()
        done = (await _pictures(client, auth_headers))[0]
        assert done["status"] == "ready" and all(file.exists() for file in _files(done))

    @pytest.mark.asyncio
    async def test_shoes_take_one_picture(self, client, auth_headers, queue, session_maker, person):
        await _ask(client, auth_headers, {"type": "boots", "color": "brown"})
        assert await _work(queue, session_maker) == {"status": "success", "asked": 1}

    @pytest.mark.asyncio
    async def test_the_last_picture_stays_until_another_is_done(
        self, client, auth_headers, queue, session_maker, person
    ):
        await _ask(client, auth_headers)
        await _work(queue, session_maker)
        first = (await _pictures(client, auth_headers))[0]
        again = f"{URL}/{first['id']}/again"
        for _ in range(2):
            assert (await client.post(again, headers=auth_headers)).status_code == 204
        assert queue.enqueue_job.await_count == 2
        off = ComfyUIError("off", code="COMFYUI_UNREACHABLE")
        assert (await _work(queue, session_maker, off))["status"] == "error"
        failed = (await _pictures(client, auth_headers))[0]
        assert failed["status"] == "failed" and failed["error_code"] == "COMFYUI_UNREACHABLE"
        assert _file(failed["image_url"]) == _file(first["image_url"])

        await client.post(again, headers=auth_headers)
        await _work(queue, session_maker)
        second = (await _pictures(client, auth_headers))[0]
        assert _file(second["image_url"]).exists() and not _file(first["image_url"]).exists()

    @pytest.mark.asyncio
    async def test_deleting_one_stops_its_job(
        self, client, auth_headers, queue, session_maker, person
    ):
        picture = (await _ask(client, auth_headers)).json()["pictures"][0]
        url = f"{URL}/{picture['id']}"
        assert (await client.delete(url, headers=auth_headers)).status_code == 204
        assert await _work(queue, session_maker) == {"status": "cancelled", "asked": 0}
        assert not any(file.exists() for file in _files(picture))
        missing = await client.delete(url, headers=auth_headers)
        assert missing.json()["error_code"] == "SHOP_PICTURE_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_deleting_the_own_photo_deletes_everything_made_from_it(
        self, client, auth_headers, queue, session_maker, person
    ):
        await _ask(client, auth_headers)
        await _work(queue, session_maker)
        picture = (await _pictures(client, auth_headers))[0]
        await client.delete("/api/v1/try-on/photo", headers=auth_headers)
        assert await _pictures(client, auth_headers) == []
        assert not any(file.exists() for file in _files(picture))

    @pytest.mark.asyncio
    async def test_what_is_refused(self, client, auth_headers, queue, person):
        assert (await _ask(client, auth_headers, {**JACKET, "type": "sofa"})).status_code == 422
        other = await _ask(client, auth_headers, {**JACKET, "item_ids": [str(uuid4())]})
        assert other.json()["error_code"] == "ITEM_NOT_FOUND"
        broken = await _ask(client, auth_headers, content=b"no picture")
        assert broken.json()["error_code"] == "INVALID_IMAGE"
        queue.enqueue_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_it_needs_a_photo_of_the_user(self, client, auth_headers, queue):
        assert (await _ask(client, auth_headers)).json()["error_code"] == "TRY_ON_NEEDS_PHOTO"

    @pytest.mark.asyncio
    async def test_when_nothing_can_be_queued(self, client, auth_headers, person):
        with patch("app.api.shop_try_on.create_pool", AsyncMock(side_effect=ConnectionError)):
            response = await _ask(client, auth_headers)
        assert response.json()["pictures"][0]["status"] == "failed"

    @pytest.mark.asyncio
    async def test_other_users_see_nothing_of_it(
        self,
        client,
        auth_headers,
        queue,
        person,
        db_session,
        family_member,  # noqa: F811
    ):
        picture = (await _ask(client, auth_headers)).json()["pictures"][0]
        assert await _pictures(client, family_member) == []
        url = f"{URL}/{picture['id']}"
        assert (await client.delete(url, headers=family_member)).status_code == 404
        assert len(await _pictures(client, auth_headers)) == 1


@pytest.mark.asyncio
async def test_without_a_server_it_is_switched_off(client, auth_headers, person):
    assert (await _ask(client, auth_headers)).json()["error_code"] == "TRY_ON_DISABLED"


async def _made(db_session, user, days: int = 0, **values) -> ShopTryOn:
    images = ImageService()
    row = ShopTryOn(
        user_id=user.id,
        piece={**JACKET, "pattern": None},
        item_ids=[],
        shop_path=images.store_owner_only(user.id, _image(), "image/jpeg"),
        requested_at=datetime.now(UTC) - timedelta(days=days, minutes=5),
        **values,
    )
    db_session.add(row)
    await db_session.commit()
    return row


@pytest.mark.asyncio
async def test_pictures_go_after_a_week(db_session, session_maker, test_user):
    old = await _made(db_session, test_user, KEEP_DAYS + 1)
    old_file = ImageService().get_image_path(old.shop_path)
    recent = await _made(db_session, test_user, KEEP_DAYS - 1)
    await worker.make_daily_looks({"redis": AsyncMock(), "db_session_factory": session_maker})
    left = await db_session.scalars(select(ShopTryOn.id).where(ShopTryOn.user_id == test_user.id))
    assert left.all() == [recent.id] and not old_file.exists()


@pytest.mark.asyncio
async def test_a_lost_job_is_released(db_session, session_maker, test_user):
    row = await _made(db_session, test_user, job_id="shop-lost")
    job = AsyncMock()
    job.status.return_value = worker.JobStatus.not_found
    with patch.object(worker, "Job", return_value=job):
        await worker.recover_lost_try_ons({"redis": object(), "db_session_factory": session_maker})
    await db_session.refresh(row)
    assert row.job_id is None and row.error_code == "COMFYUI_FAILED"


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    table = text("SELECT to_regclass('shop_try_ons')")
    async with migration_downgrade(db_session, "c8d4f2b6e1a7"):
        assert await db_session.scalar(table) is None
    assert await db_session.scalar(table) == "shop_try_ons"
