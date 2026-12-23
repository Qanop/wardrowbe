"""A random outfit from the user's own clothes, around the pieces they want to keep. Uses no AI."""

import random
from collections.abc import Collection
from uuid import UUID

from app.models.item import ClothingItem
from app.services.dislikes import Dislikes
from app.services.item_scorer import season_fit
from app.services.outfit_mirror import style_problems
from app.utils.clothing import canonical_item_order, dress_missing_regions
from app.utils.garment_vocabulary import ITEM_ROLE, OCCASION_FORMALITY

TRIES = 40
COLD_SEASONS = ("fall", "winter")


def shuffle_outfit(
    wardrobe: list[ClothingItem],
    locked: list[ClothingItem],
    *,
    occasion: str | None,
    season: str,
    dislikes: Dislikes | None = None,
    shown: Collection[UUID] = (),
    rng: random.Random | None = None,
) -> list[ClothingItem]:
    """The locked pieces and what is missing to be dressed. The best of a few random outfits.

    `shown` is the outfit the user wants to get away from. It only comes back when their clothes
    allow no other one.
    """
    rng = rng or random.Random()
    dislikes = dislikes or Dislikes()
    keep = [item.id for item in locked]
    items = {item.id: item for item in [*wardrobe, *locked] if item.type in ITEM_ROLE}
    types = {item_id: item.type for item_id, item in items.items()}
    formality = OCCASION_FORMALITY.get(occasion or "", ())
    free = [item for item in wardrobe if item.id in items and item.id not in keep]

    def fit(item: ClothingItem) -> tuple[bool, float]:
        suits = not formality or item.formality is None or item.formality in formality
        return suits, season_fit(item, season)

    def attempt() -> list[UUID]:
        # Chance only decides between pieces that suit the occasion and the season equally.
        ranked = sorted(free, key=lambda item: (*(-value for value in fit(item)), rng.random()))
        worn = [*keep, *dress_missing_regions(keep, [item.id for item in ranked], types)]
        if season in COLD_SEASONS and not any(_is_outer(types.get(i)) for i in worn):
            layers = [item.id for item in ranked if _is_outer(item.type) and all(fit(item))]
            worn += layers[:1]
        return canonical_item_order(worn, types)

    def faults(outfit: list[UUID]) -> tuple[bool, int, int]:
        return (
            set(outfit) == set(shown),
            dislikes.named_in(outfit, keep),
            style_problems([items[i] for i in outfit if i in items], occasion)
            + dislikes.weak_in(outfit),
        )

    best = min((attempt() for _ in range(TRIES)), key=faults)
    by_id = {item.id: item for item in [*wardrobe, *locked]}
    return [by_id[item_id] for item_id in best]


def _is_outer(type_: str | None) -> bool:
    return ITEM_ROLE.get(type_ or "") == "outer_layer"
