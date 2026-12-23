"""Ideas for an outfit the user already has: one or two accessories, worn or posed differently.

Picked at random from what suits the outfit, so asking again gives another idea. No AI is asked;
the picture shows whether the idea works.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.models.item import ClothingItem
from app.utils.garment_vocabulary import ITEM_ROLE, OCCASION_FORMALITY

COLD_BELOW = 12
RETRIES = 10
LEATHER = ("black", "brown", "tan")
# From behind, most accessories would be hidden.
IMPROVE_POSES = ("pocket", "hips", "walking", "sitting")
TROUSERS = {"pants", "jeans"}
SHIRTS = {"shirt", "blouse"}
SMOOTH_TOPS = {"t-shirt", "tank-top", "camisole", "bodysuit"}
TUCKABLE = {*SHIRTS, "t-shirt", "polo", "tank-top", "camisole", "top"}
OPEN_LAYERS = {"jacket", "coat", "blazer", "cardigan", "hoodie"}


@dataclass(frozen=True)
class Idea:
    """An accessory the user may not own. Type and colour are words of the garment vocabulary."""

    type: str
    color: str


@dataclass(frozen=True)
class Improvement:
    owned: list[ClothingItem] = field(default_factory=list)
    ideas: list[Idea] = field(default_factory=list)
    wear: str | None = None
    pose: str = "photo"

    def stored(self) -> dict:
        return {
            "owned": [str(item.id) for item in self.owned],
            "ideas": [{"type": idea.type, "color": idea.color} for idea in self.ideas],
            "wear": self.wear,
            "pose": self.pose,
        }


def owned_ids(changes: dict) -> list[UUID]:
    return [UUID(item_id) for item_id in changes.get("owned", [])]


class _Outfit:
    def __init__(self, items: list[ClothingItem], occasion: str, temperature: float | None):
        self.items = items
        self.types = {item.type for item in items}
        self.formality = set(OCCASION_FORMALITY.get(occasion, ()))
        self.cold = temperature is not None and temperature < COLD_BELOW
        self.warm = temperature is not None and not self.cold

    @property
    def relaxed(self) -> bool:
        return not self.formality or bool(self.formality & {"very-casual", "casual"})

    def suits(self, accessory: str) -> bool:
        if accessory in self.types:
            return False
        if accessory == "belt":
            return bool(self.types & (TROUSERS | {"shorts"}))
        if accessory == "scarf":
            return not self.warm
        if accessory == "hat":
            return self.relaxed
        if accessory == "tie":
            # A tie on a casual shirt looks like a mistake.
            return bool(self.types & SHIRTS) and bool(self.types & {"blazer", "suit"})
        return True

    def leather(self) -> tuple[str, ...]:
        """Belt and bag go with the shoes when those are leather coloured."""
        shoes = [i.primary_color for i in self.items if ITEM_ROLE.get(i.type) == "footwear"]
        matching = tuple(color for color in shoes if color in LEATHER)
        return matching or LEATHER


# What each kind can be, and how the picture is asked for it.
IDEAS: dict[str, tuple[Callable[[_Outfit], tuple[str, ...]], str]] = {
    "belt": (_Outfit.leather, "a slim {color} leather belt"),
    "watch": (lambda _: ("silver", "gold", "black"), "a {color} wristwatch on the left wrist"),
    "scarf": (
        lambda _: ("gray", "navy", "burgundy", "beige"),
        "a {color} scarf worn loosely around the neck",
    ),
    "hat": (lambda _: ("black", "navy", "gray", "beige"), "a plain {color} hat"),
    "bag": (_Outfit.leather, "a {color} leather bag carried on one shoulder"),
    "tie": (lambda _: ("navy", "burgundy"), "a plain {color} tie"),
}

# How a garment is worn, in words for the picture.
WEARS = {
    "sleevesRolled": "the shirt sleeves are neatly rolled up to the elbows",
    "tucked": "the top is tucked into the waistband",
    "layerOpen": "the outer layer is worn open, so that the top under it shows",
    "shirtOpen": "the shirt is worn open over the top under it",
    "sweaterShoulders": "the sweater is laid over the shoulders with its sleeves tied loosely in front",
    "trousersCuffed": "the trouser legs are cuffed once, just above the ankle",
}


def _wears(outfit: _Outfit, long_sleeves: Callable[[ClothingItem], bool]) -> list[str]:
    types = outfit.types
    tops = [item for item in outfit.items if ITEM_ROLE.get(item.type) == "base_top"]
    fits = {
        "sleevesRolled": any(i.type in SHIRTS and long_sleeves(i) for i in tops)
        and not types & OPEN_LAYERS,
        "tucked": bool(types & TUCKABLE) and bool(types & (TROUSERS | {"skirt"})),
        "layerOpen": bool(types & OPEN_LAYERS) and bool(tops),
        "shirtOpen": "shirt" in types and bool(types & SMOOTH_TOPS),
        "sweaterShoulders": "sweater" in types and len(tops) > 1,
        "trousersCuffed": bool(types & TROUSERS) and outfit.relaxed,
    }
    return [wear for wear, fit in fits.items() if fit]


def improve(
    items: list[ClothingItem],
    wardrobe: list[ClothingItem],
    occasion: str,
    temperature: float | None,
    long_sleeves: Callable[[ClothingItem], bool],
    previous: dict | None = None,
    rng: random.Random | None = None,
) -> Improvement:
    """`wardrobe` is what may be suggested now. `previous` is the last idea, to give another one."""
    rng = rng or random.Random()
    outfit = _Outfit(items, occasion, temperature)
    worn = {item.id for item in items}
    own = [
        item
        for item in wardrobe
        if item.id not in worn
        and ITEM_ROLE.get(item.type) in ("accessory", "neckwear")
        and outfit.suits(item.type)
    ]
    kinds = [kind for kind in IDEAS if outfit.suits(kind)]
    wears = _wears(outfit, long_sleeves)

    def pick() -> Improvement:
        owned = [rng.choice(own)] if own else []
        free = [kind for kind in kinds if kind not in {item.type for item in owned}]
        # One piece they have and one they could buy, or two they could buy.
        count = rng.randint(0 if owned else 1, 1 if owned else 2)
        ideas = [
            Idea(kind, rng.choice(IDEAS[kind][0](outfit)))
            for kind in rng.sample(free, min(count, len(free)))
        ]
        # Too many changes at once and the picture model drops some of them.
        change = rng.choice(["wear", "pose", "both"]) if wears else "pose"
        return Improvement(
            owned,
            ideas,
            wear=rng.choice(wears) if change != "pose" else None,
            pose=rng.choice(IMPROVE_POSES) if change != "wear" else "photo",
        )

    for _ in range(RETRIES):
        improvement = pick()
        if improvement.stored() != previous:
            break
    return improvement


def idea_words(changes: dict) -> list[str]:
    return [
        IDEAS[idea["type"]][1].format(color=idea["color"].replace("-", " "))
        for idea in changes.get("ideas", [])
    ]
