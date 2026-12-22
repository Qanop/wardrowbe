"""The wardrobe review: what is missing, and what has stopped earning its place.

Works only from the user's own items, so it needs no AI and answers the same way every time.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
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
# "Not worn" only means something once wears are being logged: this many different days with a
# logged wear, within the last DORMANT_DAYS and since the piece was added or last worn.
MIN_LOGGED_DAYS = 14
# A full round of seasons, so that a kept winter coat is not asked about again in summer.
KEEP_DAYS = 365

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
    enough_wear_logged: bool = False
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


def _group(code: str, items: list[ClothingItem], total: int | None = None) -> list[RetireGroup]:
    return [RetireGroup(code, total or len(items), items)] if items else []


def _is_kept(item: ClothingItem, today: date) -> bool:
    kept_on = item.declutter_kept_on
    return kept_on is not None and kept_on > today - timedelta(days=KEEP_DAYS)


def enough_wear_logged(worn_days: Collection[date], since: date) -> bool:
    return sum(day >= since for day in worn_days) >= MIN_LOGGED_DAYS


def retire_groups(
    items: list[ClothingItem], *, today: date, worn_days: Collection[date]
) -> list[RetireGroup]:
    """Pieces to consider letting go. `worn_days` are the days of the last DORMANT_DAYS on which
    any wear was logged."""
    not_loved = [item for item in items if not item.favorite]
    candidates = [item for item in not_loved if not _is_kept(item, today)]
    never = [
        item
        for item in candidates
        if not item.wear_count
        and not item.last_worn_at
        and item.created_at.date() <= today - timedelta(days=NEVER_WORN_DAYS)
        and enough_wear_logged(worn_days, item.created_at.date())
    ]
    dormant = [
        item
        for item in candidates
        if item.last_worn_at
        and item.last_worn_at <= today - timedelta(days=DORMANT_DAYS)
        and enough_wear_logged(worn_days, item.last_worn_at)
    ]
    never.sort(key=lambda item: item.created_at)
    dormant.sort(key=lambda item: item.last_worn_at or date.min)

    lookalikes: dict[tuple, list[ClothingItem]] = defaultdict(list)
    for item in not_loved:
        if item.primary_color:
            lookalikes[(item.type, item.primary_color, item.pattern)].append(item)
    groups = _group("neverWorn", never) + _group("dormant", dormant)
    for same in lookalikes.values():
        if len(same) >= LOOKALIKE_COUNT:
            same.sort(key=lambda item: (item.wear_count or 0, item.created_at))
            # Kept pieces still count as lookalikes; they are just not offered again.
            offered = [item for item in same if not _is_kept(item, today)]
            groups += _group("lookalikes", offered, total=len(same))
    return groups


def review_wardrobe(
    items: list[ClothingItem],
    *,
    today: date,
    worn_days: Collection[date] = (),
    season: ColorSeason | None = None,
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
        enough_wear_logged=enough_wear_logged(worn_days, today - timedelta(days=DORMANT_DAYS)),
        gaps=_gaps(items),
        retire=[
            replace(group, items=group.items[:MAX_ITEMS_LISTED])
            for group in retire_groups(items, today=today, worn_days=worn_days)
        ],
        missing_colors=[c for c in season.best if c not in owned_colors] if season else [],
    )
