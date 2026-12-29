"""The inspo board: saved looks, what the user owns of them, and the wishlist."""

import json
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import create_access_token
from app.config import get_settings
from app.models import Family, User, WishlistItem
from app.models.item import ClothingItem, ItemStatus, TaggedBy
from app.services.ai_service import AIService
from app.services.inspo_match import MAX_MATCHES, own_matches
from app.services.inspo_service import LOOK_EXAMPLE, InspoService, look_prompt
from app.services.outfit_mirror import WornGarment, parse_reading
from tests.identity_helpers import add_users_with_identities
from tests.migration_helpers import migration_downgrade

LOOKS = "/api/v1/inspo/looks"
WISHLIST = "/api/v1/inspo/wishlist"
MISSING_ID = "00000000-0000-0000-0000-000000000000"

SHIRT = {"type": "shirt", "color": "white", "pattern": "solid", "formality": "smart-casual"}
BOOTS = {"type": "boots", "color": "black", "pattern": "solid", "formality": "casual"}
READING = json.dumps({"garments": [SHIRT, BOOTS]})


def _item(type_: str, color: str | None, **fields) -> ClothingItem:
    values = {
        "id": uuid4(),
        "type": type_,
        "primary_color": color,
        "image_path": "x.jpg",
        "status": ItemStatus.ready,
    }
    return ClothingItem(**{**values, **fields})


def _photo(content: bytes | None = None, content_type: str = "image/jpeg") -> dict:
    if content is None:
        output = BytesIO()
        Image.new("RGB", (300, 500), "navy").save(output, "JPEG")
        content = output.getvalue()
    return {"image": ("look.jpg", content, content_type)}


def _model(reply: str = READING, error: Exception | None = None):
    return patch.object(AIService, "read_photo", AsyncMock(return_value=reply, side_effect=error))


def _file(look: dict) -> Path:
    path = look["image_url"].removeprefix("/api/v1/images/").split("?")[0]
    return Path(get_settings().storage_path) / path


async def _save(client: AsyncClient, headers: dict) -> dict:
    response = await client.post(LOOKS, files=_photo(), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


async def _save_and_read(client: AsyncClient, headers: dict) -> dict:
    look = await _save(client, headers)
    with _model():
        response = await client.post(f"{LOOKS}/{look['id']}/read", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _wish(client: AsyncClient, headers: dict, look: dict, garment: int = 1) -> dict:
    response = await client.post(
        WISHLIST, json={"look_id": look["id"], "garment": garment}, headers=headers
    )
    assert response.status_code == 204, response.text
    return (await client.get(WISHLIST, headers=headers)).json()["items"][0]


@pytest_asyncio.fixture
async def family_member(db_session: AsyncSession, test_user: User) -> dict[str, str]:
    """Headers of someone in the same family as the test user."""
    family = Family(name="Household", invite_code=uuid4().hex[:12], created_by=test_user.id)
    db_session.add(family)
    await db_session.flush()
    test_user.family_id = family.id
    member = User(
        id=uuid4(),
        external_id=f"member-{uuid4()}",
        email=f"member-{uuid4()}@example.com",
        display_name="Member",
        is_active=True,
        family_id=family.id,
    )
    (identity,) = await add_users_with_identities(db_session, member)
    await db_session.commit()
    return {"Authorization": f"Bearer {create_access_token(member.id, identity.id)}"}


class TestOwnMatches:
    WANTED = WornGarment("shirt", "white", "solid", "smart-casual")

    def _names(self, *items: ClothingItem, wanted: WornGarment = WANTED) -> list[str | None]:
        return [item.name for item in own_matches(wanted, items)]

    @pytest.mark.parametrize(
        "item",
        [
            _item("shirt", "red", pattern="solid", formality="smart-casual"),
            _item("shirt", "white", pattern="striped", formality="smart-casual"),
            _item("shirt", "white", pattern="solid", formality="very-formal"),
            _item("t-shirt", "white", pattern="solid", formality="smart-casual"),
            _item("pants", "white", pattern="solid", formality="smart-casual"),
            _item("shirt", None, pattern="solid", formality="smart-casual"),
            _item("unknown", "white"),
        ],
        ids=["colour", "pattern", "formality", "type", "role", "no-colour", "untagged"],
    )
    def test_a_piece_that_contradicts_the_garment_is_no_match(self, item):
        assert own_matches(self.WANTED, [item]) == []

    @pytest.mark.parametrize(
        ("seen", "owned"), [("shoes", "sneakers"), ("shoes", "boots"), ("pants", "jeans")]
    )
    def test_a_general_word_matches_the_specific_piece(self, seen, owned):
        item = _item(owned, "white")
        assert own_matches(WornGarment(seen, "white"), [item]) == [item]

    @pytest.mark.parametrize(
        ("color", "description", "matches"),
        [
            ("gray", "This long-sleeved, dark blue sweater has a textured knit.", False),
            ("gray", "This gray, long-sleeved sweater has blue cuffs.", True),
            ("black", "This dark gray crewneck sweater has a relaxed fit.", True),
            ("brown", "This maroon-colored sweater has a round neckline.", False),
            ("gray", "Ein Pullover mit Rundhalsausschnitt.", True),
            ("gray", None, True),
        ],
    )
    def test_a_color_the_description_contradicts(self, color, description, matches):
        item = _item("sweater", color)
        item.ai_description = description
        wanted = WornGarment("sweatshirt", color)
        assert bool(own_matches(wanted, [item])) is matches
        # A tag the user set themself is right.
        item.tagged_by = TaggedBy.manual
        assert own_matches(wanted, [item]) == [item]

    def test_two_specific_kinds_of_shoe_do_not_match(self):
        assert own_matches(WornGarment("boots", "white"), [_item("sneakers", "white")]) == []

    def test_type_ranks_before_colour_before_pattern_before_formality(self):
        same = {"pattern": "solid", "formality": "smart-casual"}
        assert self._names(
            _item("blouse", "white", name="near type", **same),
            _item("shirt", "cream", name="near colour", **same),
            _item("shirt", "white", name="unknown pattern", formality="smart-casual"),
        ) == ["unknown pattern", "near colour", "near type"]
        assert self._names(
            _item("shirt", "white", name="near formality", pattern="solid", formality="casual"),
            _item("shirt", "White", name="exact", **same),
        ) == ["exact", "near formality"]

    def test_details_the_model_did_not_see_rule_nothing_out(self):
        shirt = _item("shirt", "white", pattern="floral", formality="formal")

        assert own_matches(WornGarment("shirt", "white"), [shirt]) == [shirt]
        assert own_matches(WornGarment("shirt"), [shirt]) == []

    def test_only_the_best_few_are_listed(self):
        shirts = [_item("shirt", "white") for _ in range(MAX_MATCHES + 2)]

        assert own_matches(self.WANTED, shirts) == shirts[:MAX_MATCHES]


class TestPrompt:
    def test_is_filled_in_and_its_echoed_example_is_ignored(self):
        assert "<<" not in look_prompt()
        assert parse_reading(json.dumps(LOOK_EXAMPLE), LOOK_EXAMPLE).garments == []


@pytest.mark.asyncio
class TestSavingLooks:
    async def test_saving_needs_no_ai_and_stores_the_photo(self, client, auth_headers, test_user):
        with _model() as model:
            look = await _save(client, auth_headers)

        model.assert_not_awaited()
        assert look["garments"] is None
        assert _file(look).parent.name == str(test_user.id)
        assert (await client.get(look["image_url"])).status_code == 200
        [listed] = (await client.get(LOOKS, headers=auth_headers)).json()["looks"]
        assert (listed["id"], listed["garment_count"]) == (look["id"], None)

    async def test_a_file_that_is_no_photo_is_refused(self, client, auth_headers):
        response = await client.post(LOOKS, files=_photo(b"nope"), headers=auth_headers)

        assert (response.status_code, response.json()["error_code"]) == (400, "INVALID_IMAGE")

    async def test_a_failed_save_leaves_no_file(self, client, auth_headers, test_user):
        with (
            patch.object(InspoService, "add_look", AsyncMock(side_effect=RuntimeError)),
            pytest.raises(RuntimeError),
        ):
            await client.post(LOOKS, files=_photo(), headers=auth_headers)

        folder = Path(get_settings().storage_path) / str(test_user.id)
        assert list(folder.glob("*")) == []

    async def test_deleting_a_look_deletes_its_photo_and_keeps_the_wish(self, client, auth_headers):
        look = await _save_and_read(client, auth_headers)
        await _wish(client, auth_headers, look)
        assert _file(look).exists()

        response = await client.delete(f"{LOOKS}/{look['id']}", headers=auth_headers)

        assert response.status_code == 204
        assert not _file(look).exists()
        assert (await client.get(LOOKS, headers=auth_headers)).json() == {"looks": []}
        [wish] = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]
        assert (wish["type"], wish["look_id"]) == ("boots", None)


@pytest.mark.asyncio
class TestPhotoAccess:
    async def test_the_owner_can_open_it_but_a_family_member_cannot(
        self, client, auth_headers, family_member
    ):
        look = await _save(client, auth_headers)
        url = look["image_url"].split("?")[0]
        folder, name = url.rsplit("/", 1)

        assert (await client.get(url, headers=auth_headers)).status_code == 200
        for guess in (url, f"{folder}/{name.replace('inspo', 'INSPO')}"):
            assert (await client.get(guess, headers=family_member)).status_code == 401
        assert (await client.get(url)).status_code == 401

    async def test_family_members_still_open_item_photos(
        self, client, auth_headers, family_member, test_user
    ):
        folder = Path(get_settings().storage_path) / str(test_user.id)
        folder.mkdir(exist_ok=True)
        (folder / "20260101_shirt.jpg").write_bytes(b"x")

        response = await client.get(
            f"/api/v1/images/{test_user.id}/20260101_shirt.jpg", headers=family_member
        )

        assert response.status_code == 200


@pytest.mark.asyncio
class TestReadingLooks:
    async def test_lists_garments_with_own_matches(
        self, client, auth_headers, db_session, test_user
    ):
        look = await _save_and_read(client, auth_headers)
        assert [(g["type"], g["matches"]) for g in look["garments"]] == [
            ("shirt", []),
            ("boots", []),
        ]

        # Matches follow the wardrobe without another reading.
        db_session.add_all(
            [
                _item("shirt", "white", name="Oxford", user_id=test_user.id),
                _item("boots", "black", user_id=test_user.id, is_archived=True),
            ]
        )
        await db_session.commit()

        look = (await client.get(f"{LOOKS}/{look['id']}", headers=auth_headers)).json()
        assert [[m["name"] for m in g["matches"]] for g in look["garments"]] == [["Oxford"], []]
        [listed] = (await client.get(LOOKS, headers=auth_headers)).json()["looks"]
        assert (listed["garment_count"], listed["owned_count"]) == (2, 1)

    async def test_a_look_is_read_only_once(self, client, auth_headers):
        look = await _save_and_read(client, auth_headers)

        with _model() as model:
            again = await client.post(f"{LOOKS}/{look['id']}/read", headers=auth_headers)

        model.assert_not_awaited()
        assert again.json()["garments"] == look["garments"]

    async def test_with_ai_off_the_photo_stays_and_can_be_read_later(
        self, client, auth_headers, monkeypatch
    ):
        look = await _save(client, auth_headers)
        with monkeypatch.context() as off, _model() as model:
            off.setattr(get_settings(), "ai_vision_enabled", False)
            response = await client.post(f"{LOOKS}/{look['id']}/read", headers=auth_headers)

        assert response.status_code == 503
        assert response.json()["error_code"] == "AI_VISION_DISABLED"
        model.assert_not_awaited()
        assert _file(look).exists()
        with _model():
            later = await client.post(f"{LOOKS}/{look['id']}/read", headers=auth_headers)
        assert len(later.json()["garments"]) == 2

    @pytest.mark.parametrize(
        ("model", "status", "code"),
        [
            ({"error": ConnectionError("down")}, 502, "AI_UNREACHABLE"),
            ({"reply": '{"garments": []}'}, 422, "NO_CLOTHES_FOUND"),
        ],
        ids=["unreachable", "nothing-seen"],
    )
    async def test_after_a_failed_reading_the_photo_can_be_read_again(
        self, client, auth_headers, model, status, code
    ):
        look = await _save(client, auth_headers)
        with _model(**model):
            response = await client.post(f"{LOOKS}/{look['id']}/read", headers=auth_headers)

        assert (response.status_code, response.json()["error_code"]) == (status, code)
        look = (await client.get(f"{LOOKS}/{look['id']}", headers=auth_headers)).json()
        assert look["garments"] is None
        assert _file(look).exists()

    async def test_a_look_deleted_while_it_is_read_is_not_found(
        self, client, auth_headers, db_session
    ):
        look = await _save(client, auth_headers)

        async def delete_meanwhile(*_args):
            await db_session.execute(text("DELETE FROM inspo_looks"))
            return READING

        with patch.object(AIService, "read_photo", AsyncMock(side_effect=delete_meanwhile)):
            response = await client.post(f"{LOOKS}/{look['id']}/read", headers=auth_headers)

        assert (response.status_code, response.json()["error_code"]) == (404, "LOOK_NOT_FOUND")


@pytest.mark.asyncio
class TestWishlist:
    async def test_add_tick_off_and_remove(self, client, auth_headers):
        look = await _save_and_read(client, auth_headers)
        wish = await _wish(client, auth_headers, look)
        await _wish(client, auth_headers, look)

        items = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]
        assert [(i["type"], i["color"], i["done"]) for i in items] == [("boots", "black", False)]
        look = (await client.get(f"{LOOKS}/{look['id']}", headers=auth_headers)).json()
        assert [g["on_wishlist"] for g in look["garments"]] == [False, True]

        for done in (True, False):
            url = f"{WISHLIST}/{wish['id']}"
            await client.patch(url, json={"done": done}, headers=auth_headers)
            [item] = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]
            assert item["done"] is done

        assert (
            await client.delete(f"{WISHLIST}/{wish['id']}", headers=auth_headers)
        ).status_code == 204
        assert (await client.get(WISHLIST, headers=auth_headers)).json() == {"items": []}

    async def test_done_pieces_come_last_and_new_own_pieces_show(
        self, client, auth_headers, db_session, test_user
    ):
        look = await _save_and_read(client, auth_headers)
        boots = await _wish(client, auth_headers, look)
        await _wish(client, auth_headers, look, garment=0)
        await client.patch(f"{WISHLIST}/{boots['id']}", json={"done": True}, headers=auth_headers)
        db_session.add(_item("boots", "black", name="Chelsea", user_id=test_user.id))
        await db_session.commit()

        items = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]

        assert [(i["type"], [m["name"] for m in i["matches"]]) for i in items] == [
            ("shirt", []),
            ("boots", ["Chelsea"]),
        ]

    async def test_a_garment_the_look_does_not_have_is_refused(self, client, auth_headers):
        look = await _save(client, auth_headers)

        response = await client.post(
            WISHLIST, json={"look_id": look["id"], "garment": 0}, headers=auth_headers
        )

        assert (response.status_code, response.json()["error_code"]) == (422, "INVALID_INPUT")


@pytest.mark.asyncio
class TestOtherUsers:
    async def test_nobody_else_sees_or_changes_a_look_or_wish(
        self, client, auth_headers, family_member, db_session
    ):
        look = await _save_and_read(client, auth_headers)
        wish = await _wish(client, auth_headers, look)

        assert (await client.get(LOOKS, headers=family_member)).json() == {"looks": []}
        assert (await client.get(WISHLIST, headers=family_member)).json() == {"items": []}
        for look_id in (look["id"], MISSING_ID):
            for method, url, body in (
                ("GET", f"{LOOKS}/{look_id}", None),
                ("POST", f"{LOOKS}/{look_id}/read", None),
                ("DELETE", f"{LOOKS}/{look_id}", None),
                ("POST", WISHLIST, {"look_id": look_id, "garment": 0}),
            ):
                response = await client.request(method, url, json=body, headers=family_member)
                assert response.status_code == 404, (method, url)
                assert response.json()["error_code"] == "LOOK_NOT_FOUND"
        for method, body in (("PATCH", {"done": True}), ("DELETE", None)):
            response = await client.request(
                method, f"{WISHLIST}/{wish['id']}", json=body, headers=family_member
            )
            assert response.status_code == 404
            assert response.json()["error_code"] == "WISHLIST_ITEM_NOT_FOUND"

        assert _file(look).exists()
        [kept] = await db_session.scalars(
            select(WishlistItem).where(WishlistItem.look_id == look["id"])
        )
        assert kept.done_at is None

    async def test_matches_never_come_from_a_family_members_wardrobe(
        self, client, auth_headers, family_member, db_session, test_user
    ):
        member_id = await db_session.scalar(
            select(User.id).where(User.family_id == test_user.family_id, User.id != test_user.id)
        )
        db_session.add(_item("shirt", "white", user_id=member_id))
        await db_session.commit()

        look = await _save_and_read(client, auth_headers)

        assert look["garments"][0]["matches"] == []

    async def test_signing_in_is_required(self, client):
        for url in (LOOKS, WISHLIST):
            assert (await client.get(url)).status_code == 401


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session: AsyncSession):
    async with migration_downgrade(db_session, "d2f7b4c9e1a6"):
        assert await db_session.scalar(text("SELECT to_regclass('inspo_looks')")) is None

    assert await db_session.scalar(text("SELECT to_regclass('inspo_looks')")) == "inspo_looks"
