"""What a piece the user might buy adds: similar ones they own and the outfits it completes."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.config import get_settings
from app.services.ai_service import AIService
from app.services.buy_check import MAX_EXAMPLES, new_outfits
from app.services.outfit_mirror import WornGarment
from tests.test_inspo import WISHLIST, _item, _photo

CHECK = "/api/v1/inspo/buy-check"
CASUAL = {"pattern": "solid", "formality": "casual"}


def _names(outfits) -> list[set[str]]:
    return [{item.name for item in outfit} for outfit in outfits.examples]


class TestNewOutfits:
    JEANS = _item("jeans", "blue", name="jeans", **CASUAL)
    CHINOS = _item("pants", "beige", name="chinos", **CASUAL)
    SNEAKERS = _item("sneakers", "white", name="sneakers", **CASUAL)
    TEE = _item("t-shirt", "white", name="tee", **CASUAL)
    DRESS = _item("dress", "black", name="dress", **CASUAL)
    SHIRT = WornGarment("shirt", "white", "solid", "casual")

    def test_a_top_is_combined_with_every_bottom_and_shoe(self):
        outfits = new_outfits(self.SHIRT, [self.JEANS, self.CHINOS, self.SNEAKERS, self.TEE])

        assert outfits.total == 2
        assert sorted(map(sorted, _names(outfits))) == [
            ["chinos", "sneakers"],
            ["jeans", "sneakers"],
        ]

    def test_outfits_the_mirror_would_change_do_not_count(self):
        formal = _item("pants", "black", pattern="solid", formality="very-formal")
        striped = _item("pants", "black", pattern="striped", formality="casual")
        plaid = WornGarment("shirt", "white", "plaid", "casual")

        assert new_outfits(self.SHIRT, [formal]).total == 0
        assert new_outfits(self.SHIRT, [striped]).total == 1
        assert new_outfits(plaid, [striped]).total == 0

    def test_shoes_go_with_separates_and_with_a_dress(self):
        boots = WornGarment("boots", "black", "solid", "casual")

        outfits = new_outfits(boots, [self.TEE, self.JEANS, self.DRESS, self.SNEAKERS])

        assert outfits.total == 2
        assert {"dress"} in _names(outfits)
        assert {"tee", "jeans"} in _names(outfits)

    def test_a_jacket_counts_the_clothes_it_goes_over(self):
        jacket = WornGarment("jacket", "navy", "solid", "casual")

        assert new_outfits(jacket, [self.TEE, self.JEANS, self.SNEAKERS]).total == 1

    def test_shoes_are_not_required_of_someone_who_has_none_on_record(self):
        assert new_outfits(self.SHIRT, [self.JEANS]).total == 1

    def test_nothing_to_wear_it_with(self):
        assert new_outfits(self.SHIRT, [self.TEE, self.SNEAKERS]).total == 0

    def test_a_belt_is_not_judged(self):
        assert new_outfits(WornGarment("belt", "brown"), [self.TEE, self.JEANS]) is None

    def test_pieces_the_rules_cannot_tell_apart_are_each_counted_and_shown(self):
        jeans = [_item("jeans", "blue", name=f"jeans {n}", **CASUAL) for n in range(5)]

        outfits = new_outfits(self.SHIRT, jeans)

        assert outfits.total == 5
        shown = [name for outfit in _names(outfits) for name in outfit]
        assert len(shown) == len(set(shown)) == MAX_EXAMPLES


@pytest.mark.asyncio
class TestBuyCheckEndpoints:
    async def _wardrobe(self, db_session, user) -> None:
        db_session.add_all(
            [
                _item("shirt", "white", name="Oxford", user_id=user.id, **CASUAL),
                _item("jeans", "blue", name="Jeans", user_id=user.id, **CASUAL),
                _item("pants", "black", user_id=user.id, is_archived=True, **CASUAL),
            ]
        )
        await db_session.commit()

    async def test_lists_similar_pieces_and_new_outfits(
        self, client, auth_headers, db_session, test_user
    ):
        await self._wardrobe(db_session, test_user)

        response = await client.post(
            CHECK, json={"type": "shirt", "color": "cream"}, headers=auth_headers
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert [item["name"] for item in body["matches"]] == ["Oxford"]
        assert body["outfit_total"] == 1
        assert [[item["name"] for item in outfit] for outfit in body["outfits"]] == [["Jeans"]]
        assert body["palette"] is None

    async def test_says_when_the_colour_is_in_the_palette(self, client, auth_headers):
        traits = {"undertone": "cool", "depth": "deep", "clarity": "bright"}
        saved = await client.put("/api/v1/style/colors", json=traits, headers=auth_headers)
        profile = saved.json()["profile"]

        for match in ("best", "avoid"):
            piece = {"type": "shirt", "color": profile[match][0]}
            response = await client.post(CHECK, json=piece, headers=auth_headers)
            assert response.json()["palette"] == match

    @pytest.mark.parametrize(
        "piece",
        [
            {"type": "spacesuit", "color": "white"},
            {"type": "shirt", "color": "nope"},
            {"type": "shirt"},
            {"type": "shirt", "color": "white", "pattern": "nope"},
        ],
    )
    async def test_refuses_words_outside_the_vocabulary(self, client, auth_headers, piece):
        for url in (CHECK, f"{WISHLIST}/pieces"):
            assert (await client.post(url, json=piece, headers=auth_headers)).status_code == 422

    async def test_the_piece_can_go_on_the_wishlist(
        self, client, auth_headers, db_session, test_user
    ):
        await self._wardrobe(db_session, test_user)
        for color in ("cream", "red"):
            added = await client.post(
                f"{WISHLIST}/pieces", json={"type": "shirt", "color": color}, headers=auth_headers
            )
            assert added.status_code == 204

        wishes = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]
        assert {w["color"]: (w["look_id"], w["outfit_total"]) for w in wishes} == {
            "cream": (None, 1),
            "red": (None, 1),
        }

        await client.patch(
            f"{WISHLIST}/{wishes[0]['id']}", json={"done": True}, headers=auth_headers
        )
        wishes = (await client.get(WISHLIST, headers=auth_headers)).json()["items"]
        assert [w["outfit_total"] for w in wishes] == [1, None]

    async def test_a_photo_only_fills_in_the_form(self, client, auth_headers):
        seen = {"type": "shirt", "color": "blue", "pattern": "solid", "formality": "casual"}
        reply = AsyncMock(return_value=json.dumps({"garments": [seen]}))
        with patch.object(AIService, "read_photo", reply):
            response = await client.post(f"{CHECK}/photo", files=_photo(), headers=auth_headers)
        assert response.json()["garments"] == [{**seen, "fit": None}]

        with patch.object(AIService, "read_photo", AsyncMock(return_value='{"garments": []}')):
            response = await client.post(f"{CHECK}/photo", files=_photo(), headers=auth_headers)
        assert (response.status_code, response.json()["error_code"]) == (422, "NO_CLOTHES_FOUND")

    async def test_the_check_works_with_ai_off(self, client, auth_headers, monkeypatch):
        monkeypatch.setattr(get_settings(), "ai_vision_enabled", False)

        photo = await client.post(f"{CHECK}/photo", files=_photo(), headers=auth_headers)
        by_hand = await client.post(
            CHECK, json={"type": "shirt", "color": "white"}, headers=auth_headers
        )

        assert photo.status_code == 503
        assert by_hand.status_code == 200
