"""Seasonal colour analysis: three traits of a person's colouring give one of twelve seasons.

The user answers the three questions. No model reads them from a photo: a small vision model called
every face warm and bright, whatever it showed. The same answers always give the same season.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.utils.garment_vocabulary import ITEM_ROLE, normalize_color

_DATA = json.loads((Path(__file__).parent.parent / "data" / "color_seasons.json").read_text())

UNDERTONES = ("cool", "neutral", "warm")
DEPTHS = ("light", "medium", "deep")
CLARITIES = ("soft", "medium", "bright")

# Only a colour near the face changes how someone looks. Most important first.
NEAR_FACE_ROLES = ("base_top", "full_body", "mid_layer", "suit", "outer_layer")

ColorMatch = Literal["best", "avoid", "neutral"]


@dataclass(frozen=True)
class ColorTraits:
    undertone: str
    depth: str
    clarity: str


@dataclass(frozen=True)
class ColorSeason:
    id: str
    best: tuple[str, ...]
    avoid: tuple[str, ...]
    palette: tuple[str, ...]
    position: tuple[float, float, float]

    def match(self, color: str | None) -> ColorMatch | None:
        """How a stored garment colour suits this season; None when the colour is unknown."""
        name = normalize_color(color) if color else None
        if name is None:
            return None
        if name in self.best:
            return "best"
        return "avoid" if name in self.avoid else "neutral"


SEASONS: dict[str, ColorSeason] = {
    season_id: ColorSeason(
        id=season_id,
        best=tuple(entry["best"]),
        avoid=tuple(entry["avoid"]),
        palette=tuple(entry["palette"]),
        position=(entry["undertone"], entry["depth"], entry["clarity"]),
    )
    for season_id, entry in _DATA["seasons"].items()
}


def rank_seasons(traits: ColorTraits) -> list[ColorSeason]:
    """All seasons, closest first. Traits and seasons are points in the same -1..1 cube."""
    point = (
        UNDERTONES.index(traits.undertone) - 1,
        DEPTHS.index(traits.depth) - 1,
        CLARITIES.index(traits.clarity) - 1,
    )

    def distance(season: ColorSeason) -> float:
        return round(sum((a - b) ** 2 for a, b in zip(point, season.position, strict=True)), 6)

    return sorted(SEASONS.values(), key=distance)


def traits_from_stored(stored: object) -> ColorTraits | None:
    """The saved traits, or None when there are none or a value left the vocabulary."""
    if not isinstance(stored, dict):
        return None
    undertone, depth, clarity = (stored.get(k) for k in ("undertone", "depth", "clarity"))
    if undertone not in UNDERTONES or depth not in DEPTHS or clarity not in CLARITIES:
        return None
    return ColorTraits(undertone, depth, clarity)


def season_from_stored(stored: object) -> ColorSeason | None:
    traits = traits_from_stored(stored)
    return rank_seasons(traits)[0] if traits else None


def season_match(item: ClothingItem, preferences: UserPreference | None) -> ColorMatch | None:
    """How a piece suits the user's season; None for a piece the season says nothing about.

    That includes the colours the user picked as favourite or to avoid: their choice counts.
    """
    if preferences is None or ITEM_ROLE.get((item.type or "").lower()) not in NEAR_FACE_ROLES:
        return None
    season = season_from_stored(preferences.color_profile)
    if season is None or not item.primary_color:
        return None
    chosen = [*(preferences.color_favorites or []), *(preferences.color_avoid or [])]
    if normalize_color(item.primary_color) in map(normalize_color, chosen):
        return None
    return season.match(item.primary_color)
