"""The outfit shuffle: random outfits around the pieces the user locked."""

import random
from uuid import uuid4

import pytest

from app.services.dislikes import Dislikes
from app.services.shuffle import shuffle_outfit
from app.utils.clothing import covered_regions
from tests.test_style import _item, _own

SHUFFLE = "/api/v1/style/shuffle"


def _wardrobe():
    return [
        *(_item("t-shirt", primary_color=c) for c in ("white", "black", "gray")),
        _item("shirt", primary_color="blue"),
        *(_item("jeans", primary_color=c) for c in ("blue", "black")),
        _item("sneakers", primary_color="white"),
        _item("dress", primary_color="black"),
        _item("jacket", primary_color="navy"),
    ]


def _many(wardrobe, locked=(), season="summer", occasion=None, **more):
    return [
        shuffle_outfit(
            wardrobe,
            list(locked),
            occasion=occasion,
            season=season,
            rng=random.Random(seed),
            **more,
        )
        for seed in range(40)
    ]


def _types(outfit) -> set[str]:
    return {item.type for item in outfit}


class TestShuffle:
    def test_every_outfit_dresses_the_whole_body(self):
        outfits = _many(_wardrobe())
        for outfit in outfits:
            types = {item.id: item.type for item in outfit}
            assert covered_regions(list(types), types) == {"upper", "lower", "feet"}
            assert "jacket" not in _types(outfit)
        assert len({frozenset(i.id for i in o) for o in outfits}) > 4

    def test_a_layer_when_it_is_cold(self):
        assert all("jacket" in _types(outfit) for outfit in _many(_wardrobe(), season="winter"))

    def test_locked_pieces_stay_and_fit_the_rest(self):
        wardrobe = _wardrobe()
        shirt = wardrobe[3]
        for outfit in _many(wardrobe, [shirt]):
            assert shirt in outfit and "dress" not in _types(outfit)
            assert "t-shirt" not in _types(outfit)
        # Also a piece that may not be suggested now, such as one that needs a wash.
        dirty = _item("skirt")
        assert all(dirty in outfit for outfit in _many(wardrobe, [dirty]))

    def test_the_outfit_on_screen_does_not_come_again(self):
        wardrobe = _wardrobe()
        shown = [wardrobe[0].id, wardrobe[4].id, wardrobe[6].id]
        assert all({i.id for i in o} != set(shown) for o in _many(wardrobe, shown=shown))
        only = [_item("t-shirt"), _item("jeans")]
        [outfit, *_] = _many(only, shown=[i.id for i in only])
        assert outfit == only

    def test_occasion_and_season_come_before_chance(self):
        dressy = _item("shirt", formality="formal")
        warm = _item("pants", season=["summer"], formality="formal")
        cold = _item("pants", season=["winter"], formality="formal")
        wardrobe = [_item("t-shirt", formality="very-casual"), dressy, warm, cold]
        for outfit in _many(wardrobe, occasion="formal"):
            assert outfit == [dressy, warm]

    def test_what_the_user_dislikes_is_left_out(self):
        wardrobe = _wardrobe()
        tee, jeans = wardrobe[0].id, wardrobe[4].id
        dislikes = Dislikes(
            pieces=frozenset({wardrobe[1].id}), pairs=frozenset({frozenset({tee, jeans})})
        )
        for outfit in _many(wardrobe, dislikes=dislikes):
            ids = {item.id for item in outfit}
            assert wardrobe[1].id not in ids and not {tee, jeans} <= ids

    def test_an_empty_wardrobe(self):
        assert _many([])[0] == []


@pytest.mark.asyncio
async def test_the_route(client, db_session, test_user, auth_headers):
    shirt, jeans, dirty = _item("shirt"), _item("jeans"), _item("pants", needs_wash=True)
    await _own(db_session, test_user, shirt, jeans, dirty)
    response = await client.post(
        SHUFFLE, json={"locked": [str(shirt.id)], "occasion": "casual"}, headers=auth_headers
    )
    assert [i["id"] for i in response.json()["items"]] == [str(shirt.id), str(jeans.id)]
    response = await client.post(SHUFFLE, json={"locked": [str(uuid4())]}, headers=auth_headers)
    assert (response.status_code, response.json()["error_code"]) == (404, "ITEMS_NOT_FOUND")
