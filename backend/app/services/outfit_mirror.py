"""The outfit mirror: what a photographed outfit does well and what could change.

The vision model only lists what is worn. Every verdict is a fixed rule over that list, so a small
local model cannot invent a flaw, a finding always names the garments behind it, and the frontend
can show it in the user's language from its code.
"""

import json
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from statistics import median
from typing import Literal

from app.models.item import ClothingItem
from app.services.color_season import ColorSeason
from app.utils.garment_vocabulary import (
    FITS,
    FORMALITY,
    ITEM_ROLE,
    OCCASION_FORMALITY,
    PATTERNS,
    color_from_answer,
    normalize_color,
    render_tagging_prompt,
)
from app.utils.llm_json import json_values
from app.utils.locale import language_name
from app.utils.prompts import load_prompt

MAX_GARMENTS = 10
MAX_COMMENT_CHARS = 400
MAX_IMPROVEMENTS = 3
MAX_SWAPS = 3

MIRROR_EXAMPLE = {
    "garments": [
        {
            "type": "shirt",
            "color": "blue",
            "pattern": "striped",
            "formality": "smart-casual",
            "fit": "regular",
        }
    ],
    "comment": "...",
}

# Colours that go with anything, so they never count towards "too many colours".
NEUTRAL_COLORS = frozenset(
    {"black", "white", "gray", "navy", "beige", "cream", "tan", "brown", "silver", "gold"}
)
MAX_ACCENT_COLORS = 3
FORMALITY_CLASH_STEPS = 3
LOOSE_FITS = frozenset({"oversized", "relaxed"})

# Socks, belts and bags are too small or too hidden in a photo to judge an outfit by.
JUDGED_ROLES = frozenset(
    {"full_body", "base_top", "mid_layer", "suit", "outer_layer", "bottom", "footwear"}
)
_NEAR_FACE_ROLES = ("base_top", "full_body", "mid_layer", "suit", "outer_layer")

Tone = Literal["works", "improve"]


@dataclass(frozen=True)
class WornGarment:
    type: str
    color: str | None = None
    pattern: str | None = None
    formality: str | None = None
    fit: str | None = None

    @classmethod
    def from_item(cls, item: ClothingItem) -> "WornGarment":
        return cls(
            type=item.type,
            color=normalize_color(item.primary_color) if item.primary_color else None,
            pattern=item.pattern,
            formality=item.formality,
            fit=(item.tags or {}).get("fit"),
        )

    @property
    def role(self) -> str:
        return ITEM_ROLE[self.type]

    @property
    def is_patterned(self) -> bool:
        return self.pattern is not None and self.pattern != "solid"

    @property
    def is_accent(self) -> bool:
        # Blue denim is worn as a neutral.
        if self.color is None or self.type == "jeans":
            return False
        return self.color not in NEUTRAL_COLORS


@dataclass(frozen=True)
class OutfitReading:
    garments: list[WornGarment] = field(default_factory=list)
    comment: str | None = None


@dataclass(frozen=True)
class Finding:
    code: str
    tone: Tone
    garments: list[int] = field(default_factory=list)
    swaps: list[ClothingItem] = field(default_factory=list)


def mirror_prompt(locale: str | None) -> str:
    return (
        render_tagging_prompt(load_prompt("outfit_mirror"))
        .replace("<<EXAMPLE>>", json.dumps(MIRROR_EXAMPLE))
        .replace("<<LANGUAGE>>", language_name(locale))
    )


def _one_of(value: object, allowed: Iterable[str]) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip().lower().replace(" ", "-")
    return name if name in allowed else None


def _garment(entry: object) -> WornGarment | None:
    if not isinstance(entry, dict):
        return None
    garment_type = _one_of(entry.get("type"), ITEM_ROLE)
    if garment_type is None:
        return None
    color = entry.get("color")
    return WornGarment(
        type=garment_type,
        color=color_from_answer(color) if isinstance(color, str) else None,
        pattern=_one_of(entry.get("pattern"), PATTERNS),
        formality=_one_of(entry.get("formality"), FORMALITY),
        fit=_one_of(entry.get("fit"), FITS),
    )


def parse_reading(reply: str, example: dict = MIRROR_EXAMPLE) -> OutfitReading:
    """The outfit in the model's reply. Unknown types are dropped and an echoed example ignored."""
    answers = [
        value
        for value in json_values(reply)
        if isinstance(value, dict) and isinstance(value.get("garments"), list) and value != example
    ]
    if not answers:
        return OutfitReading()
    answer = next((a for a in reversed(answers) if a["garments"]), answers[-1])
    garments = [g for g in map(_garment, answer["garments"]) if g][:MAX_GARMENTS]
    comment = answer.get("comment")
    comment = comment.strip() if isinstance(comment, str) else ""
    if not comment.strip(". "):
        comment = ""
    return OutfitReading(garments, comment[:MAX_COMMENT_CHARS] or None)


def _level(formality: str | None) -> int | None:
    return FORMALITY.index(formality) if formality in FORMALITY else None


class _Wardrobe:
    """Finds pieces the user already owns that could replace a garment in the photo."""

    def __init__(self, items: Iterable[ClothingItem]):
        # Favourites first, then what has gone longest without being worn.
        self._items = sorted(
            items, key=lambda i: (not i.favorite, i.last_worn_at or date.min, str(i.id))
        )

    def swaps(self, garment: WornGarment, fits: Callable[[ClothingItem], bool]) -> list:
        picked = [i for i in self._items if ITEM_ROLE.get(i.type) == garment.role and fits(i)]
        return picked[:MAX_SWAPS]


def _near_formality(item: ClothingItem, garment: WornGarment) -> bool:
    theirs, ours = _level(item.formality), _level(garment.formality)
    return theirs is None or ours is None or abs(theirs - ours) <= 1


def style_problems(outfit: Iterable[ClothingItem], occasion: str | None) -> int:
    """How many things the mirror would change about an outfit made of these pieces."""
    garments = [WornGarment.from_item(item) for item in outfit if item.type in ITEM_ROLE]
    return sum(f.tone == "improve" for f in review_outfit(garments, [], occasion=occasion))


def review_outfit(
    garments: list[WornGarment],
    items: Iterable[ClothingItem],
    *,
    occasion: str | None = None,
    season: ColorSeason | None = None,
) -> list[Finding]:
    """What works, then up to MAX_IMPROVEMENTS things to change, most important first.

    `items` are the pieces that may be offered as swaps, so the caller leaves out anything the
    user cannot wear now.
    """
    wardrobe = _Wardrobe(items)
    judged = [(i, g) for i, g in enumerate(garments) if g.role in JUDGED_ROLES]
    works: list[Finding] = []
    improve: list[Finding] = []

    levels = [(i, g, level) for i, g in judged if (level := _level(g.formality)) is not None]
    band = [FORMALITY.index(f) for f in OCCASION_FORMALITY.get(occasion or "", ())]
    if band and levels:
        off = [(i, g, level) for i, g, level in levels if not min(band) <= level <= max(band)]
        if off:
            _, garment, level = max(off, key=lambda e: max(min(band) - e[2], e[2] - max(band)))
            code = "tooCasual" if level < min(band) else "tooFormal"
            same_side = [i for i, _, other in off if (other < min(band)) == (level < min(band))]
            swaps = wardrobe.swaps(
                garment,
                lambda item: (
                    (at := _level(item.formality)) is not None and min(band) <= at <= max(band)
                ),
            )
            improve.append(Finding(code, "improve", same_side, swaps))
        elif len(levels) >= 2:
            works.append(Finding("fitsOccasion", "works", [i for i, _, _ in levels]))

    if len(levels) >= 2:
        low, high = min(levels, key=lambda e: e[2]), max(levels, key=lambda e: e[2])
        spread = high[2] - low[2]
        if spread >= FORMALITY_CLASH_STEPS:
            middle = median(level for _, _, level in levels)
            _, garment, _ = max((low, high), key=lambda e: abs(e[2] - middle))
            others = [level for _, g, level in levels if g is not garment]
            swaps = wardrobe.swaps(
                garment,
                lambda item: (
                    (at := _level(item.formality)) is not None
                    and all(abs(at - other) < FORMALITY_CLASH_STEPS for other in others)
                ),
            )
            improve.append(Finding("mixedFormality", "improve", [low[0], high[0]], swaps))
        elif spread <= 1 and not band:
            works.append(Finding("evenFormality", "works", [i for i, _, _ in levels]))

    patterned = [(i, g) for i, g in judged if g.is_patterned]
    if len(patterned) >= 2 and (len({g.pattern for _, g in patterned}) > 1 or len(patterned) > 2):
        _, garment = patterned[-1]
        swaps = wardrobe.swaps(
            garment, lambda item: item.pattern == "solid" and _near_formality(item, garment)
        )
        improve.append(Finding("busyPatterns", "improve", [i for i, _ in patterned], swaps))
    elif len(patterned) == 1 and len(judged) >= 2:
        works.append(Finding("onePattern", "works", [patterned[0][0]]))

    accents = [(i, g) for i, g in judged if g.is_accent]
    accent_colors = Counter(g.color for _, g in accents)
    if len(accent_colors) > MAX_ACCENT_COLORS:
        _, garment = accents[-1]
        swaps = wardrobe.swaps(
            garment,
            lambda item: (
                normalize_color(item.primary_color or "") in NEUTRAL_COLORS
                and _near_formality(item, garment)
            ),
        )
        improve.append(Finding("manyColors", "improve", [i for i, _ in accents], swaps))
    elif len(accent_colors) <= 1 and sum(g.color is not None for _, g in judged) >= 2:
        works.append(Finding("calmColors", "works", [i for i, _ in accents]))

    tops = [i for i, g in judged if g.role in ("base_top", "mid_layer") and g.fit == "oversized"]
    bottoms = [i for i, g in judged if g.role == "bottom" and g.fit in LOOSE_FITS]
    if tops and bottoms:
        improve.append(Finding("looseAllOver", "improve", [tops[0], bottoms[0]]))

    near_face = min(
        ((i, g) for i, g in judged if g.role in _NEAR_FACE_ROLES and g.color),
        key=lambda e: _NEAR_FACE_ROLES.index(e[1].role),
        default=None,
    )
    if season and near_face:
        index, garment = near_face
        match = season.match(garment.color)
        if match == "best":
            works.append(Finding("inPalette", "works", [index]))
        elif match == "avoid":
            swaps = wardrobe.swaps(
                garment,
                lambda item: (
                    season.match(item.primary_color) == "best" and _near_formality(item, garment)
                ),
            )
            improve.append(Finding("offPalette", "improve", [index], swaps))

    return works + improve[:MAX_IMPROVEMENTS]
