"""The declutter list: the pieces the wardrobe review would let go, one reason each."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

from app.models.item import ClothingItem
from app.services.wardrobe_review import MIN_ITEMS, retire_groups


@dataclass(frozen=True)
class DeclutterCandidate:
    item: ClothingItem
    reason: str
    # How many pieces share the reason; for lookalikes, how many look the same.
    group_total: int


def declutter_candidates(
    items: list[ClothingItem], *, today: date, worn_days: Collection[date]
) -> list[DeclutterCandidate]:
    """Each piece once, under the first reason that applies to it."""
    if len(items) < MIN_ITEMS:
        return []
    candidates: dict = {}
    for group in retire_groups(items, today=today, worn_days=worn_days):
        # Lookalikes are sorted by wear. The most worn one is the one to stay.
        listed = group.items[:-1] if group.code == "lookalikes" else group.items
        for item in listed:
            candidates.setdefault(item.id, DeclutterCandidate(item, group.code, group.total))
    return list(candidates.values())
