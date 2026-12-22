"""The wardrobe review: what is missing, and what has stopped earning its place.

Works only from the user's own items, so it needs no AI and answers the same way every time.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from app.models.item import ClothingItem
from app.services.color_season import ColorSeason
from app.utils.clothing import REGION_SLOTS, covered_regions
from app.utils.garment_vocabulary import ITEM_ROLE, OCCASION_FORMALITY, normalize_color

MIN_ITEMS = 5
REVIEWED_OCCASIONS = ("casual", "office", "formal", "date", "sporty")
REVIEWED_SEASONS = ("spring", "summer", "fall", "winter")
# One pair of shoes is a gap only once the rest of the wardrobe has outgrown it.
THIN_REGION_WARDROBE = 12
NEVER_WORN_DAYS = 90
DORMANT_DAYS = 365
LOOKALIKE_COUNT = 4
MAX_ITEMS_LISTED = 12

Severity = Literal["high", "medium", "low"]


@dataclass(frozen=True)
class Gap:
    code: str
    severity: Severity
    regions: list[str] = field(default_factory=list)
    occasion: str | None = None
    season: str | None = None


@dataclass(frozen=True)
class RetireGroup:
    code: str
    total: int
    items: list[ClothingItem]


@dataclass(frozen=True)
class WardrobeReview:
    item_count: int
    enough_items: bool
    gaps: list[Gap] = field(default_factory=list)
    retire: list[RetireGroup] = field(default_factory=list)
    missing_colors: list[str] = field(default_factory=list)


def _regions(items: Iterable[ClothingItem]) -> set[str]:
    types: dict[UUID, str] = {item.id: item.type for item in items}
    return covered_regions(list(types), types)


def _suits_occasion(item: ClothingItem, occasion: str) -> bool:
    # An untagged item is given the benefit of the doubt rather than reported as a gap.
    return not item.formality or item.formality in OCCASION_FORMALITY[occasion]


def _suits_season(item: ClothingItem, season: str) -> bool:
    return not item.season or season in item.season or "all-season" in item.season


def _gaps(items: list[ClothingItem]) -> list[Gap]:
    order = list(REGION_SLOTS)
    owned = _regions(items)
    gaps = [Gap("missing", "high", [region]) for region in order if region not in owned]

    def lacking(subset: Iterable[ClothingItem]) -> list[str]:
        covered = _regions(subset)
        return [region for region in order if region in owned and region not in covered]

    for occasion in REVIEWED_OCCASIONS:
        if regions := lacking(i for i in items if _suits_occasion(i, occasion)):
            gaps.append(Gap("occasion", "medium", regions, occasion=occasion))
    for season in REVIEWED_SEASONS:
        if regions := lacking(i for i in items if _suits_season(i, season)):
            gaps.append(Gap("season", "medium", regions, season=season))

    outer = [i for i in items if ITEM_ROLE.get(i.type) == "outer_layer"]
    if not outer:
        gaps.append(Gap("noOuterLayer", "medium"))
    elif not any(_suits_season(i, "winter") for i in outer):
        gaps.append(Gap("noWinterLayer", "medium", season="winter"))

    if len(items) >= THIN_REGION_WARDROBE:
        for region in order:
            if sum(region in _regions([item]) for item in items) == 1:
                gaps.append(Gap("onlyOne", "low", [region]))
    return sorted(gaps, key=lambda gap: ("high", "medium", "low").index(gap.severity))


def _group(code: str, items: list[ClothingItem]) -> list[RetireGroup]:
    return [RetireGroup(code, len(items), items[:MAX_ITEMS_LISTED])] if items else []


def _retire(items: list[ClothingItem], today: date) -> list[RetireGroup]:
    candidates = [item for item in items if not item.favorite]
    never = [
        item
        for item in candidates
        if not item.wear_count
        and not item.last_worn_at
        and item.created_at.date() <= today - timedelta(days=NEVER_WORN_DAYS)
    ]
    dormant = [
        item
        for item in candidates
        if item.last_worn_at and item.last_worn_at <= today - timedelta(days=DORMANT_DAYS)
    ]
    never.sort(key=lambda item: item.created_at)
    dormant.sort(key=lambda item: item.last_worn_at or date.min)

    lookalikes: dict[tuple, list[ClothingItem]] = defaultdict(list)
    for item in candidates:
        if item.primary_color:
            lookalikes[(item.type, item.primary_color, item.pattern)].append(item)
    groups = _group("neverWorn", never) + _group("dormant", dormant)
    for same in lookalikes.values():
        if len(same) >= LOOKALIKE_COUNT:
            same.sort(key=lambda item: (item.wear_count or 0, item.created_at))
            groups += _group("lookalikes", same)
    return groups


def review_wardrobe(
    items: list[ClothingItem], *, today: date, season: ColorSeason | None = None
) -> WardrobeReview:
    """Review ready, unarchived items. Below MIN_ITEMS everything would be a gap, so none are."""
    if len(items) < MIN_ITEMS:
        return WardrobeReview(item_count=len(items), enough_items=False)
    owned_colors = {
        normalize_color(name)
        for item in items
        for name in (item.primary_color, *(item.colors or []))
        if name
    }
    return WardrobeReview(
        item_count=len(items),
        enough_items=True,
        gaps=_gaps(items),
        retire=_retire(items, today),
        missing_colors=[c for c in season.best if c not in owned_colors] if season else [],
    )
