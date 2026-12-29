"""Which of the user's own pieces are close enough to a garment in a photo they like.

Fixed rules: a piece counts only when its colour fits and nothing else known about it contradicts
the garment. Another detail the model could not see, or the user never tagged, rules nothing out.
"""

import re
from collections.abc import Iterable

from app.models.item import ClothingItem, TaggedBy
from app.services.outfit_mirror import WornGarment
from app.utils.garment_vocabulary import FORMALITY, ITEM_ROLE, color_from_answer

MAX_MATCHES = 3
MAX_FORMALITY_STEPS = 1

# Types, colours and patterns that two readings of the same piece often disagree about.
_NEAR_TYPES: tuple[set[str], ...] = (
    {"top", "shirt", "blouse"},
    {"top", "t-shirt"},
    {"top", "tank-top", "camisole"},
    {"sweater", "sweatshirt"},
    {"jacket", "coat"},
    {"pants", "jeans"},
    # A model that only sees footwear answers "shoes", whatever the user filed the pair under.
    *({"shoes", type_} for type_, role in ITEM_ROLE.items() if role == "footwear"),
)
_NEAR_COLORS = (
    {"black", "navy"},
    {"navy", "blue"},
    {"blue", "light-blue"},
    {"red", "burgundy"},
    {"green", "olive"},
    {"brown", "tan"},
    {"tan", "beige"},
    {"beige", "cream"},
    {"cream", "white"},
    {"gray", "silver"},
    {"yellow", "gold"},
)
# Dark cloth is hard to tell apart, so these two do not prove a wrong colour tag.
_NEAR_IN_WORDS = (*_NEAR_COLORS, {"black", "gray"}, {"white", "beige"})
_NEAR_PATTERNS = ({"plaid", "checkered"},)

_SAME, _NEAR, _UNKNOWN = 3, 2, 1


def _closeness(wanted: str | None, owned: str | None, near: tuple[set[str], ...]) -> int | None:
    """None when the two contradict each other."""
    if wanted is None or owned is None:
        return _UNKNOWN
    if wanted == owned:
        return _SAME
    return _NEAR if any({wanted, owned} <= pair for pair in near) else None


def _formality_closeness(wanted: str | None, owned: str | None) -> int | None:
    if wanted not in FORMALITY or owned not in FORMALITY:
        return _UNKNOWN
    steps = abs(FORMALITY.index(wanted) - FORMALITY.index(owned))
    if steps > MAX_FORMALITY_STEPS:
        return None
    return _NEAR if steps else _SAME


def _described_color(item: ClothingItem) -> str | None:
    """The first colour the item's description names, which is that of the garment itself."""
    words = re.sub(r"[^a-z]+", " ", (item.ai_description or "").lower())
    return color_from_answer(words)


def _looks_otherwise(wanted: str, item: ClothingItem) -> bool:
    """Whether the description contradicts a colour tag nobody checked.

    The model tagged a blue sweater "gray" and described it as dark blue, so it passed for a
    gray one. Which of the two is right is not known, and a wrong match is worse than none.
    """
    if item.tagged_by == TaggedBy.manual:
        return False
    return _closeness(wanted, _described_color(item), _NEAR_IN_WORDS) is None


def _rank(garment: WornGarment, item: ClothingItem) -> tuple[int, ...] | None:
    """Type counts most, then colour, pattern and formality. None when it is not a match."""
    if ITEM_ROLE.get(item.type) != garment.role:
        return None
    owned = WornGarment.from_item(item)
    # Without a colour, any shirt would pass for the one in the photo.
    if garment.color is None or owned.color is None:
        return None
    if _looks_otherwise(garment.color, item):
        return None
    parts = (
        _closeness(garment.type, owned.type, _NEAR_TYPES),
        _closeness(garment.color, owned.color, _NEAR_COLORS),
        _closeness(garment.pattern, owned.pattern, _NEAR_PATTERNS),
        _formality_closeness(garment.formality, owned.formality),
    )
    return None if None in parts else parts


def own_matches(garment: WornGarment, items: Iterable[ClothingItem]) -> list[ClothingItem]:
    """The user's pieces that match the garment, best first."""
    ranked = [(rank, item) for item in items if (rank := _rank(garment, item))]
    ranked.sort(key=lambda entry: entry[0], reverse=True)
    return [item for _, item in ranked[:MAX_MATCHES]]
