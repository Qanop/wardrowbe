"""Random ideas for an outfit: what may be added, how it reaches the picture and the API."""

import random
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.config import get_settings
from app.models import ClothingItem
from app.models.item import ItemStatus
from app.services.improve import IDEAS, IMPROVE_POSES, WEARS, improve
from app.services.try_on_service import POSES, _has_long_sleeves, try_on_prompt
from app.utils.garment_vocabulary import COLORS, TYPES
from app.workers import try_on as worker
from tests.migration_helpers import migration_downgrade
from tests.test_try_on import (  # noqa: F401
    OUTFITS,
    _add_photo,
    _file,
    _image,
    enabled,
    outfit,
    redis,
)


def _item(kind: str, color: str = "blue", description: str | None = None) -> ClothingItem:
    return ClothingItem(id=uuid4(), type=kind, primary_color=color, ai_description=description)


def _many(items, wardrobe=(), occasion="casual", temperature=None) -> list:
    return [
        improve(
            list(items),
            list(wardrobe),
            occasion,
            temperature,
            _has_long_sleeves,
            rng=random.Random(seed),
        )
        for seed in range(300)
    ]


def _added(improvements) -> set[str]:
    return {idea.type for i in improvements for idea in i.ideas}


LONG = "A long-sleeve shirt."


class TestIdeas:
    def test_every_idea_can_be_wished_for_and_drawn(self):
        assert set(IDEAS) <= set(TYPES)
        assert set(IMPROVE_POSES) <= set(POSES)
        found = _many([_item("shirt"), _item("blazer"), _item("jeans")])
        assert _added(found) == set(IDEAS)
        assert {idea.color for i in found for idea in i.ideas} <= set(COLORS)

    def test_every_one_changes_something_but_not_too_much(self):
        for i in _many([_item("shirt", description=LONG), _item("jeans")], [_item("watch")]):
            assert [item.type for item in i.owned] == ["watch"]
            assert len(i.ideas) <= 1
            assert i.wear or i.pose != "photo"
        for i in _many([_item("dress")]):
            assert not i.owned and 1 <= len(i.ideas) <= 2

    def test_what_is_worn_already_is_not_added(self):
        belt = _item("belt")
        for i in _many([_item("shirt"), _item("jeans"), belt], [belt, _item("belt")]):
            assert not i.owned and "belt" not in {idea.type for idea in i.ideas}

    @pytest.mark.parametrize(
        ("items", "occasion", "temperature", "never"),
        [
            (["t-shirt", "jeans"], "casual", 25, {"scarf", "tie"}),
            (["shirt", "suit"], "formal", 5, {"hat", "belt"}),
            (["dress"], "casual", 5, {"belt", "tie"}),
        ],
    )
    def test_ideas_suit_the_outfit(self, items, occasion, temperature, never):
        added = _added(_many([_item(kind) for kind in items], (), occasion, temperature))
        assert added and not added & never

    def test_leather_goes_with_the_shoes(self):
        for i in _many([_item("shirt"), _item("jeans"), _item("boots", "brown")]):
            for idea in i.ideas:
                if idea.type in ("belt", "bag"):
                    assert idea.color == "brown"

    @pytest.mark.parametrize(
        ("items", "wears"),
        [
            ([_item("dress")], set()),
            ([_item("shirt", description=LONG), _item("shorts")], {"sleevesRolled"}),
            ([_item("shirt"), _item("skirt")], {"tucked"}),
            ([_item("hoodie"), _item("t-shirt"), _item("shorts")], {"layerOpen"}),
            (
                [_item("shirt"), _item("t-shirt"), _item("jeans")],
                {"shirtOpen", "tucked", "trousersCuffed"},
            ),
            ([_item("sweater"), _item("top"), _item("shorts")], {"sweaterShoulders"}),
        ],
    )
    def test_only_what_the_clothes_allow(self, items, wears):
        assert {i.wear for i in _many(items)} - {None} == wears
        assert wears <= set(WEARS)

    def test_asking_again_gives_another_idea(self):
        items = [_item("dress")]
        first = improve(items, [], "casual", None, _has_long_sleeves, rng=random.Random(1))
        again = improve(
            items, [], "casual", None, _has_long_sleeves, first.stored(), random.Random(1)
        )
        assert again.stored() != first.stored()


def test_the_prompt_asks_for_the_changes():
    items = [_item("shirt", description=LONG), _item("jeans")]
    changes = {
        "owned": [],
        "ideas": [{"type": "belt", "color": "brown"}, {"type": "watch", "color": "silver"}],
        "wear": "sleevesRolled",
        "pose": "walking",
    }
    prompt = try_on_prompt(items, "walking", changes)
    assert "Also add a slim brown leather belt and a silver wristwatch" in prompt
    assert "rolled up to the elbows" in prompt and "Sleeves are not rolled up" not in prompt
    assert "Do not add anything else that is not listed" in prompt
    assert "New pose: walking" in prompt
    assert "Do not add a belt or anything else" in try_on_prompt(items)


class TestApi:
    @pytest.mark.asyncio
    async def test_the_improved_picture_stands_next_to_the_plain_one(
        self,
        client,
        auth_headers,
        db_session,
        enabled,  # noqa: F811
        outfit,  # noqa: F811
        redis,  # noqa: F811
        session_maker,
        test_user,
    ):
        folder = Path(get_settings().storage_path) / str(test_user.id)
        (folder / "watch.jpg").write_bytes(_image("gray"))
        watch = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type="watch",
            primary_color="silver",
            image_path=f"{test_user.id}/watch.jpg",
            status=ItemStatus.ready,
        )
        db_session.add(watch)
        await db_session.commit()
        url = f"{OUTFITS}/{outfit.id}/improved"
        assert (await client.post(url, headers=auth_headers)).status_code == 409
        await _add_photo(client, auth_headers)

        async def run(address: str) -> list:
            response = await client.post(address, headers=auth_headers)
            assert (response.status_code, response.json()["status"]) == (202, "working")
            name, *args = redis.enqueue_job.await_args.args
            job = redis.enqueue_job.await_args.kwargs["_job_id"]
            ctx = {"job_id": job, "db_session_factory": session_maker}
            make = AsyncMock(return_value=_image(kind="PNG"))
            with patch.object(worker, "make_picture", make):
                assert await getattr(worker, name)(ctx, *args) == {"status": "success"}
            return make.await_args.args

        await run(f"{OUTFITS}/{outfit.id}")
        made = await run(url)
        assert "silver watch" in made[4]

        improved = (await client.get(url, headers=auth_headers)).json()
        plain = (await client.get(f"{OUTFITS}/{outfit.id}", headers=auth_headers)).json()
        assert improved["status"] == plain["status"] == "ready"
        assert improved["image_url"] != plain["image_url"]
        assert [item["id"] for item in improved["changes"]["owned"]] == [str(watch.id)]

        # A piece deleted since only disappears from the list.
        await db_session.delete(watch)
        await db_session.commit()
        assert (await client.get(url, headers=auth_headers)).json()["changes"]["owned"] == []

        file = _file(improved["image_url"])
        assert (await client.delete(url, headers=auth_headers)).status_code == 204
        assert not file.exists() and _file(plain["image_url"]).exists()
        assert (await client.get(url, headers=auth_headers)).json()["status"] == "none"


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    column = text(
        "SELECT count(*) FROM information_schema.columns"
        " WHERE table_name = 'try_on_pictures' AND column_name IN ('kind', 'changes')"
    )
    async with migration_downgrade(db_session, "d2f6b8a4c1e7"):
        assert await db_session.scalar(column) == 0
    assert await db_session.scalar(column) == 2
