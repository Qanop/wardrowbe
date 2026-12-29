"""Outfits for the days ahead, picked for each day's forecast."""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, TimeOfDay
from app.models.user import User
from app.services.ai_service import require_internal_ai
from app.services.item_scorer import without_bare_legs
from app.services.outfit_service import worn_outfit_clause
from app.services.recommendation_service import RecommendationService
from app.utils.garment_vocabulary import DEFAULT_WASH_INTERVALS, ITEM_ROLE
from app.utils.timezone import get_user_timezone, get_user_today

# As far as the forecast reaches, today included.
PLAN_DAYS = 16
# Nothing is planned twice within this many days, as long as there is something else to wear.
REPEAT_DAYS = 6
DROPPED_STATUSES = (OutfitStatus.rejected, OutfitStatus.skipped, OutfitStatus.expired)


TOPS, LAYERS = "tops", "layers"


def _group(item: ClothingItem) -> str | None:
    """The pieces an item can be swapped for. None when it can be worn day after day."""
    item_type = (item.type or "").lower()
    match ITEM_ROLE.get(item_type):
        case "base_top" | "full_body":
            return TOPS
        case "mid_layer":
            return LAYERS
        case "bottom":
            # Trousers are not repeated for the sake of shorts in winter, nor left out for them.
            return "shorts" if item_type == "shorts" else "bottoms"
        case "outer_layer" | "suit":
            # A blazer does not stand in for a coat.
            return item_type
    return None


def _wears_left(item: ClothingItem) -> int:
    interval = item.wash_interval
    if interval is None:
        interval = DEFAULT_WASH_INTERVALS.get(item.type, 3)
    return interval - item.wears_since_wash


def _to_avoid(
    wardrobe: list[ClothingItem], planned: list[tuple[int, set[UUID]]], replaced: set[UUID]
) -> set[UUID]:
    """The pieces to leave out, going by the days around, each with how many days away it is.

    A small wardrobe repeats a piece rather than leave a day without one, but one that is still
    clean if it can, and as far from its other day as it can."""
    wears = Counter(item_id for _, used in planned for item_id in used)
    worn_out = {
        item.id for item in wardrobe if wears[item.id] and wears[item.id] >= _wears_left(item)
    }
    groups = defaultdict(set)
    for item in wardrobe:
        if group := _group(item):
            groups[group].add(item.id)

    avoid = set()
    for group, pieces in groups.items():
        tries = [
            {item_id for distance, used in planned for item_id in used if distance <= reach} | dirty
            for dirty in (worn_out, set())
            for reach in range(REPEAT_DAYS, -1, -1)
        ]
        # A day can do without a hoodie, but not without a top.
        optional = group == LAYERS and TOPS in groups
        if optional:
            tries = tries[: REPEAT_DAYS + 1]
        avoid |= next(
            (pieces & (left_out | replaced) for left_out in tries if pieces - left_out - replaced),
            pieces if optional else set(),
        )
    return avoid


class PlannerService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.recommendations = RecommendationService(db)

    async def plan_day(
        self, user: User, day: date, occasion: str, replaces: UUID | None = None
    ) -> Outfit:
        """An outfit for the day. `replaces` is the one it takes the place of, so that its
        pieces do not come back; setting that outfit's status is up to the caller."""
        require_internal_ai("text")
        weather = await self.recommendations.forecast_for(user, day)
        wardrobe = await self.recommendations.get_candidate_items(
            user=user,
            weather=weather,
            occasion=occasion,
            preferences=user.preferences,
            exclude_items=[],
            day=day,
        )
        # Or a pair of shorts would count as the trousers left to wear.
        wardrobe = without_bare_legs(wardrobe, weather, occasion, user.preferences)
        avoid = _to_avoid(
            wardrobe,
            await self.planned_items(user, day),
            await self._items_of(replaces) if replaces else set(),
        )

        return await self.recommendations.generate_recommendation(
            user=user,
            occasion=occasion,
            weather_override=weather,
            exclude_items=list(avoid),
            time_of_day=TimeOfDay.full_day,
            single_outfit=True,
            scheduled_date=day,
        )

    async def planned_items(self, user: User, day: date) -> list[tuple[int, set[UUID]]]:
        """The pieces of the days around `day`, each with how many days away it is."""
        rows = await self.db.execute(
            select(Outfit.id, Outfit.scheduled_for)
            .where(
                Outfit.user_id == user.id,
                Outfit.scheduled_for
                >= max(get_user_today(user), day - timedelta(days=REPEAT_DAYS)),
                Outfit.scheduled_for <= day + timedelta(days=REPEAT_DAYS),
                Outfit.scheduled_for != day,
                or_(Outfit.status.notin_(DROPPED_STATUSES), worn_outfit_clause()),
                # Pairings carry the day they were made, not a day to wear them.
                Outfit.source != OutfitSource.pairing,
                # Those of the morning wait for a choice, they are not planned.
                or_(~Outfit.morning, Outfit.status != OutfitStatus.pending),
            )
            # The one the week page shows for a day; the others are suggestions left unanswered.
            .distinct(Outfit.scheduled_for)
            .order_by(
                Outfit.scheduled_for,
                worn_outfit_clause().desc(),
                (Outfit.status == OutfitStatus.accepted).desc(),
                Outfit.created_at.desc(),
            )
        )
        return [
            (abs((planned_day - day).days), await self._items_of(outfit_id))
            for outfit_id, planned_day in rows.all()
        ]

    async def _items_of(self, outfit_id: UUID) -> set[UUID]:
        return set(
            await self.db.scalars(
                select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit_id)
            )
        )


async def find_planned_outfit(
    db: AsyncSession, user: User, day: date, occasion: str
) -> Outfit | None:
    """The outfit the user planned for the day. A suggestion made on the day itself is not a plan."""
    day_start = datetime.combine(day, time.min, tzinfo=get_user_timezone(user))
    result = await db.execute(
        select(Outfit)
        .where(
            Outfit.user_id == user.id,
            Outfit.source == OutfitSource.on_demand,
            Outfit.scheduled_for == day,
            Outfit.occasion == occasion,
            Outfit.created_at < day_start,
            Outfit.status.notin_(DROPPED_STATUSES),
            Outfit.items.any(),
        )
        .order_by((Outfit.status == OutfitStatus.accepted).desc(), Outfit.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()
