"""Outfits for the days ahead, picked for each day's forecast."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, TimeOfDay
from app.models.user import User
from app.services.ai_service import require_internal_ai
from app.services.outfit_service import worn_outfit_clause
from app.services.recommendation_service import RecommendationService
from app.utils.garment_vocabulary import ITEM_ROLE
from app.utils.timezone import get_user_timezone, get_user_today

# As far as the forecast reaches, today included.
PLAN_DAYS = 16
# A top is not planned twice within this many days.
TOP_REPEAT_DAYS = 6
DROPPED_STATUSES = (OutfitStatus.rejected, OutfitStatus.skipped, OutfitStatus.expired)


def _is_top(item_type: str | None) -> bool:
    return ITEM_ROLE.get((item_type or "").lower()) in ("base_top", "full_body")


class PlannerService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.recommendations = RecommendationService(db)

    async def plan_day(
        self, user: User, day: date, occasion: str, replaces: UUID | None = None
    ) -> Outfit:
        """An outfit for the day. `replaces` is the one it takes the place of, so that its top
        does not come back; setting that outfit's status is up to the caller."""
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
        tops = {item.id for item in wardrobe if _is_top(item.type)}
        replaced = await self._tops_of(replaces) if replaces else set()
        planned = await self._planned_tops(user, day)
        # A small wardrobe repeats a top rather than leave a day without one, but as far
        # from its other day as it can.
        avoid = set()
        for reach in range(TOP_REPEAT_DAYS, -1, -1):
            near = {top for distance, used in planned for top in used if distance <= reach}
            if tops - near - replaced:
                avoid = near | replaced
                break

        return await self.recommendations.generate_recommendation(
            user=user,
            occasion=occasion,
            weather_override=weather,
            exclude_items=list(avoid),
            time_of_day=TimeOfDay.full_day,
            single_outfit=True,
            scheduled_date=day,
        )

    async def _planned_tops(self, user: User, day: date) -> list[tuple[int, set[UUID]]]:
        """The tops of the days around `day`, each with how many days away it is."""
        rows = await self.db.execute(
            select(Outfit.id, Outfit.scheduled_for)
            .where(
                Outfit.user_id == user.id,
                Outfit.scheduled_for
                >= max(get_user_today(user), day - timedelta(days=TOP_REPEAT_DAYS)),
                Outfit.scheduled_for <= day + timedelta(days=TOP_REPEAT_DAYS),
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
            (abs((planned_day - day).days), await self._tops_of(outfit_id))
            for outfit_id, planned_day in rows.all()
        ]

    async def _tops_of(self, outfit_id: UUID) -> set[UUID]:
        rows = await self.db.execute(
            select(ClothingItem.id, ClothingItem.type)
            .join(OutfitItem, OutfitItem.item_id == ClothingItem.id)
            .where(OutfitItem.outfit_id == outfit_id)
        )
        return {item_id for item_id, item_type in rows if _is_top(item_type)}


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
