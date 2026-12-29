"""Outfits of the user's own clothes that wait for them in the morning, and what is planned."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    TimeOfDay,
    UserFeedback,
)
from app.models.try_on import TryOnPicture
from app.models.user import User
from app.services.outfit_service import worn_outfit_clause
from app.services.planner_service import DROPPED_STATUSES, PLAN_DAYS
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today

OUTFITS_PER_OCCASION = 3
# How long a morning outfit nobody chose stays in the history.
KEEP_DAYS = 7
# A plan often changes in its first minutes, and each picture keeps the graphics card busy.
SETTLED_AFTER = timedelta(hours=1)


async def delete_old_outfits(db: AsyncSession) -> list[str]:
    """Remove every user's old morning outfits they did not choose; returns their pictures."""
    old = select(Outfit.id).where(
        Outfit.morning,
        Outfit.status.in_((OutfitStatus.pending, OutfitStatus.skipped, OutfitStatus.expired)),
        Outfit.scheduled_for < datetime.now(UTC).date() - timedelta(days=KEEP_DAYS),
        ~exists().where(UserFeedback.outfit_id == Outfit.id),
        ~exists().where(FamilyOutfitRating.outfit_id == Outfit.id),
    )
    ids = list(await db.scalars(old))
    if not ids:
        return []
    paths = await db.scalars(
        select(TryOnPicture.image_path).where(
            TryOnPicture.outfit_id.in_(ids), TryOnPicture.image_path.is_not(None)
        )
    )
    unused = list(paths)
    await db.execute(delete(Outfit).where(Outfit.id.in_(ids)))
    await db.commit()
    return unused


class MorningOutfits:
    """Everything here is scoped to one user."""

    def __init__(self, db: AsyncSession, user: User):
        self.db = db
        self.user = user
        self.today: date = get_user_today(user)

    async def expire(self) -> None:
        """Those of earlier days that nobody answered are no longer waiting."""
        await self.db.execute(
            update(Outfit)
            .where(
                Outfit.user_id == self.user.id,
                Outfit.morning,
                Outfit.status == OutfitStatus.pending,
                Outfit.scheduled_for < self.today,
            )
            .values(status=OutfitStatus.expired)
            .execution_options(synchronize_session=False)
        )
        await self.db.commit()

    async def made(self) -> set[str]:
        """The occasions that had their outfits today, whatever the user did with them."""
        found = await self.db.scalars(
            select(Outfit.occasion).where(
                Outfit.user_id == self.user.id, Outfit.morning, Outfit.scheduled_for == self.today
            )
        )
        return set(found)

    async def make(self, occasion: str) -> list[UUID]:
        service = RecommendationService(self.db)
        outfits = await service.generate_recommendations(
            user=self.user,
            occasion=occasion,
            weather_override=await service.forecast_for(self.user, self.today),
            source=OutfitSource.scheduled,
            time_of_day=TimeOfDay.full_day,
            count=OUTFITS_PER_OCCASION,
            scheduled_date=self.today,
        )
        for outfit in outfits:
            outfit.morning = True
        await self.db.commit()
        return [outfit.id for outfit in outfits]

    async def waiting(self) -> list[UUID]:
        found = await self.db.scalars(
            select(Outfit.id)
            .where(
                Outfit.user_id == self.user.id,
                Outfit.morning,
                Outfit.status == OutfitStatus.pending,
                Outfit.scheduled_for == self.today,
            )
            .order_by(Outfit.created_at)
        )
        return list(found)

    async def planned(self) -> list[UUID]:
        """The outfit the planner shows for each day from today on, once it has settled."""
        found = await self.db.execute(
            select(Outfit)
            .where(
                Outfit.user_id == self.user.id,
                Outfit.scheduled_for >= self.today,
                Outfit.scheduled_for < self.today + timedelta(days=PLAN_DAYS),
                Outfit.source != OutfitSource.pairing,
                Outfit.status.notin_(DROPPED_STATUSES),
                or_(~Outfit.morning, Outfit.status == OutfitStatus.accepted),
                ~worn_outfit_clause(),
                Outfit.items.any(),
            )
            .order_by(
                Outfit.scheduled_for,
                (Outfit.status == OutfitStatus.accepted).desc(),
                Outfit.created_at.desc(),
            )
        )
        first_of_day: dict[date, Outfit] = {}
        for outfit in found.scalars():
            first_of_day.setdefault(outfit.scheduled_for, outfit)
        settled = datetime.now(UTC) - SETTLED_AFTER
        return [outfit.id for outfit in first_of_day.values() if outfit.created_at <= settled]


async def suggestions_of_today(db: AsyncSession, user: User) -> list[Outfit]:
    """What was suggested for today and still waits for an answer, by occasion, newest first."""
    today = get_user_today(user)
    found = await db.scalars(
        select(Outfit)
        .where(
            and_(
                Outfit.user_id == user.id,
                Outfit.scheduled_for == today,
                Outfit.status == OutfitStatus.pending,
                or_(Outfit.source == OutfitSource.on_demand, Outfit.morning),
                Outfit.items.any(),
                ~worn_outfit_clause(),
            )
        )
        .order_by(Outfit.occasion, Outfit.created_at.desc())
        .options(
            selectinload(Outfit.items).selectinload(OutfitItem.item),
            selectinload(Outfit.feedback),
            selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
        )
    )
    shown: dict[str, list[Outfit]] = {}
    for outfit in found:
        same = shown.setdefault(outfit.occasion, [])
        if len(same) < OUTFITS_PER_OCCASION:
            same.append(outfit)
    # In the order they were made, the best one first.
    return [outfit for same in shown.values() for outfit in reversed(same)]
