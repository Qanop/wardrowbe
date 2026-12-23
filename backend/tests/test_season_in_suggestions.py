from types import SimpleNamespace

import pytest

from app.models.item import ClothingItem
from app.services.color_season import season_match
from app.services.item_scorer import _preference_score

# Gives "light summer": pink is among its best colours, black and orange among those to avoid.
LIGHT_SUMMER = {"undertone": "cool", "depth": "light", "clarity": "soft"}


def _prefs(profile=LIGHT_SUMMER, favorites=(), avoid=()):
    return SimpleNamespace(
        color_profile=profile, color_favorites=list(favorites), color_avoid=list(avoid)
    )


def _piece(color, type_="shirt"):
    return ClothingItem(type=type_, primary_color=color, colors=[color] if color else [], style=[])


@pytest.mark.parametrize(
    ("color", "type_", "expected"),
    [
        ("pink", "shirt", "best"),
        ("black", "shirt", "avoid"),
        ("black", "dress", "avoid"),
        ("black", "pants", None),
        ("black", "shoes", None),
        (None, "shirt", None),
        ("plaid-ish", "shirt", None),
    ],
)
def test_only_pieces_near_the_face_are_matched(color, type_, expected):
    assert season_match(_piece(color, type_), _prefs()) == expected


def test_nothing_is_matched_without_a_season():
    assert season_match(_piece("black"), None) is None
    assert season_match(_piece("black"), _prefs(profile=None)) is None


def test_the_users_own_colours_beat_the_season():
    assert season_match(_piece("black"), _prefs(favorites=["Black"])) is None
    assert season_match(_piece("pink"), _prefs(avoid=["pink"])) is None
    assert _preference_score(_piece("black"), _prefs(favorites=["black"]), None) > 1
    assert _preference_score(_piece("pink"), _prefs(avoid=["pink"]), None) == pytest.approx(0.7)


def test_the_season_changes_the_order_but_drops_nothing():
    best, other, avoided = (
        _preference_score(_piece(color), _prefs(), None) for color in ("pink", "green", "black")
    )
    assert best > other > avoided >= 0.9
