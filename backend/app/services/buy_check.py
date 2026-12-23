"""What a piece the user is thinking of buying would add to their wardrobe.

Counts the outfits it completes with pieces they own, by the same fixed rules as the outfit
mirror: an outfit counts when the mirror would change nothing about it.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from itertools import product
from uuid import UUID

from app.models.item import ClothingItem
from app.services.outfit_mirror import JUDGED_ROLES, LOOSE_FITS, WornGarment, review_outfit
from app.utils.clothing import can_wear_together, covered_regions
from app.utils.garment_vocabulary import ITEM_ROLE

MAX_EXAMPLES = 3


@dataclass(frozen=True)
class NewOutfits:
    total: int = 0
    # The owned pieces of a few of those outfits, as different from each other as possible.
    examples: list[list[ClothingItem]] = field(default_factory=list)


def _regions(type_: str) -> frozenset[str]:
    key = UUID(int=0)
    return frozenset(covered_regions([key], {key: type_}))


def _as_judged(garment: WornGarment) -> WornGarment:
    """Only what the rules look at, so that pieces they cannot tell apart are judged once."""
    return replace(
        garment,
        type="pants" if garment.type == "jeans" else garment.type,
        color=garment.color if garment.is_accent else "black",
        pattern=garment.pattern if garment.is_patterned else "solid",
        fit=garment.fit if garment.fit in LOOSE_FITS else None,
    )


def new_outfits(garment: WornGarment, items: Iterable[ClothingItem]) -> NewOutfits | None:
    """Outfits that dress the whole body with the new piece and one owned piece per open region.

    Feet are left open when the user has no shoes on record, since not everyone adds them, and
    for a jacket or cardigan, which counts the clothes it goes over. None for a belt, a hat or
    anything else the rules do not judge.
    """
    if garment.role not in JUDGED_ROLES:
        return None
    owned = [(item, _regions(item.type)) for item in items if item.type in ITEM_ROLE]
    covered = _regions(garment.type)
    needed = frozenset({"upper", "lower"}) - covered
    if covered and "feet" not in covered and any("feet" in regions for _, regions in owned):
        needed |= {"feet"}
    if not needed:
        return NewOutfits()

    # Pieces by the regions they cover, then by how the rules see them.
    kinds: dict[frozenset[str], dict[WornGarment, list[ClothingItem]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for item, regions in owned:
        if regions and regions <= needed and can_wear_together(item.type, garment.type):
            kinds[regions][_as_judged(WornGarment.from_item(item))].append(item)

    # A dress fills upper and lower at once, so the regions can be split up in two ways.
    splits = [[frozenset({region}) for region in sorted(needed)]]
    if {"upper", "lower"} <= needed:
        splits.append([frozenset({"upper", "lower"})] + [frozenset({r}) for r in needed & {"feet"}])

    judged_new = _as_judged(garment)
    total = 0
    good: list[list[list[ClothingItem]]] = []
    for split in splits:
        for combination in product(*(kinds[regions].items() for regions in split)):
            worn = [judged_new, *(kind for kind, _ in combination)]
            if any(finding.tone == "improve" for finding in review_outfit(worn, [])):
                continue
            pieces = [found for _, found in combination]
            count = 1
            for found in pieces:
                count *= len(found)
            total += count
            good.append(pieces)
    return NewOutfits(total, _examples(good))


def _examples(good: list[list[list[ClothingItem]]]) -> list[list[ClothingItem]]:
    used: dict[UUID, int] = defaultdict(int)
    examples: list[list[ClothingItem]] = []
    shown: set[tuple[UUID, ...]] = set()
    for _ in range(MAX_EXAMPLES):
        options = [
            [min(found, key=lambda item: used[item.id]) for found in pieces] for pieces in good
        ]
        options = [o for o in options if tuple(item.id for item in o) not in shown]
        if not options:
            break
        example = min(options, key=lambda option: sum(used[item.id] for item in option))
        shown.add(tuple(item.id for item in example))
        for item in example:
            used[item.id] += 1
        examples.append(example)
    return examples
