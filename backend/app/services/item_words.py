"""What an item looks like, going by its tags and what its description says about them.

The model that tags photos gives a navy hoodie the colour gray, or a plain polo stripes, and then
describes both correctly in a sentence. The tag of a user is always right.
"""

import re

from app.models.item import ClothingItem, TaggedBy
from app.utils.garment_vocabulary import color_from_answer

# Colours that two readings of the same piece often disagree about.
NEAR_COLORS = (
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
_NEAR_IN_WORDS = (*NEAR_COLORS, {"black", "gray"}, {"white", "beige"})
_PATTERN_WORDS = {
    "striped": r"strip",
    "plaid": r"plaid|check|tartan",
    "checkered": r"plaid|check|gingham",
    "floral": r"flor|flower",
    "graphic": r"graphic|print|logo|letter|slogan",
    "geometric": r"geometric|print|pattern",
    "polka-dot": r"dot",
    "camouflage": r"camo",
    "animal-print": r"animal|leopard|zebra|snake|print",
}
# "This navy blue hooded sweatshirt": further on, the colour may be that of the soles or cuffs.
_FIRST_WORDS = 5


def _color_in(words: list[str]) -> str | None:
    return color_from_answer(" ".join(words)) if words else None


def _description_words(item: ClothingItem) -> list[str]:
    return re.sub(r"[^a-z]+", " ", (item.ai_description or "").lower()).split()


def described_color(item: ClothingItem) -> str | None:
    """The first colour the description names."""
    return _color_in(_description_words(item))


def contradicts_description(color: str, item: ClothingItem) -> bool:
    """Whether the description names another colour first. False for a tag the user checked."""
    if item.tagged_by == TaggedBy.manual:
        return False
    described = described_color(item)
    if described is None or described == color:
        return False
    return not any({color, described} <= pair for pair in _NEAR_IN_WORDS)


def seen_colors(item: ClothingItem) -> list[str]:
    """The item's colours, the main one first. Empty when nothing is certain."""
    main = item.primary_color
    if main and contradicts_description(main, item):
        described = _color_in(_description_words(item)[:_FIRST_WORDS])
        return [described] if described else []
    others = [color for color in item.colors or [] if color != main]
    return [color for color in (main, *others) if color]


def seen_pattern(item: ClothingItem) -> str | None:
    """The item's pattern, unless it is plain or its description in English does not mention it."""
    if item.pattern in (None, "solid"):
        return None
    words = " ".join(_description_words(item))
    in_english = re.match(r"(this|these|the|an?) ", words)
    if item.tagged_by == TaggedBy.manual or not in_english:
        return item.pattern
    known = _PATTERN_WORDS.get(item.pattern, item.pattern)
    return item.pattern if re.search(known, words) else None
