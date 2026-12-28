import asyncio
import logging
import random
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from arq import ArqRedis
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inspo import InspoLook
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.try_on import NewLook, TryOnPhoto
from app.models.user import User
from app.services.color_season import season_from_stored
from app.services.image_service import ImageService
from app.services.inspo_service import InspoService
from app.services.item_scorer import season_for_user
from app.services.new_looks import (
    Occasion,
    Taste,
    design_looks,
    styles_to_choose,
    weather_for,
)
from app.services.outfit_mirror import WornGarment
from app.services.recommendation_service import RecommendationService
from app.utils.errors import CodedValueError
from app.workers.queues import TAGGING_QUEUE

logger = logging.getLogger(__name__)

# How long a look that was not liked stays, and how long its style is not shown again.
KEEP_DAYS = 7


async def delete_old_looks(db: AsyncSession) -> list[str]:
    """Remove every user's old looks they did not like; returns the paths of their files."""
    before = datetime.now(UTC).date() - timedelta(days=KEEP_DAYS)
    paths = await db.scalars(
        delete(NewLook)
        .where(NewLook.liked.is_(False), NewLook.day < before)
        .returning(NewLook.image_path)
    )
    unused = [path for path in paths if path]
    await db.commit()
    return unused


class NewLookService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def looks(self, day: date) -> list[NewLook]:
        """Newest first."""
        found = await self.db.scalars(
            select(NewLook)
            .where(NewLook.user_id == self.user_id, NewLook.day == day)
            .order_by(NewLook.position.desc())
            .execution_options(populate_existing=True)
        )
        return list(found)

    async def liked(self) -> list[NewLook]:
        found = await self.db.scalars(
            select(NewLook)
            .where(NewLook.user_id == self.user_id, NewLook.liked, NewLook.image_path.is_not(None))
            .order_by(NewLook.day.desc(), NewLook.position)
        )
        return list(found)

    async def look(self, look_id: UUID) -> NewLook | None:
        return await self.db.scalar(
            select(NewLook)
            .where(NewLook.id == look_id, NewLook.user_id == self.user_id)
            .execution_options(populate_existing=True)
        )

    async def is_daily(self) -> bool:
        return bool(
            await self.db.scalar(
                select(UserPreference.daily_looks).where(UserPreference.user_id == self.user_id)
            )
        )

    async def choices(self) -> dict[Occasion, list[str]]:
        """The styles the user can ask for, by occasion."""
        return styles_to_choose(await self._taste())

    async def on_board(self) -> set[UUID]:
        """The looks with a copy on the inspo board."""
        found = await self.db.scalars(
            select(InspoLook.new_look_id).where(
                InspoLook.user_id == self.user_id, InspoLook.new_look_id.is_not(None)
            )
        )
        return set(found)

    async def put_on_board(self, look_id: UUID) -> bool:
        """Keep a copy among the inspirations, with its pieces, so that no AI has to read them.

        Doing it twice changes nothing. False when there is no such look with a picture.
        """
        # The lock makes a second request wait until the first one's copy can be seen.
        look = await self.db.scalar(
            select(NewLook)
            .where(
                NewLook.id == look_id,
                NewLook.user_id == self.user_id,
                NewLook.image_path.is_not(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if look is None or look_id in await self.on_board():
            await self.db.commit()
            return look is not None
        garments = [asdict(WornGarment(p["type"], p["color"], p["pattern"])) for p in look.pieces]
        images = ImageService()
        content = await asyncio.to_thread(images.get_image_path(look.image_path).read_bytes)
        copy = await asyncio.to_thread(images.store_owner_only, self.user_id, content, "image/jpeg")
        try:
            await InspoService(self.db, self.user_id).add_look(copy, look.style, garments, look_id)
        except Exception:
            images.delete_images({"image_path": copy})
            raise
        return True

    async def _taste(self) -> Taste:
        items = await self.db.scalars(
            select(ClothingItem).where(
                ClothingItem.user_id == self.user_id,
                ClothingItem.status == ItemStatus.ready,
                ClothingItem.is_archived.is_(False),
            )
        )
        preferences = await self.db.get(UserPreference, self.user_id)
        if preferences is None:
            return Taste.of(list(items))
        return Taste.of(
            list(items),
            preferences.color_avoid or (),
            preferences.color_favorites or (),
            season_from_stored(preferences.color_profile),
        )

    async def _temperature(self, user: User, day: date) -> float | None:
        try:
            return (await RecommendationService(self.db).forecast_for(user, day)).temperature
        except CodedValueError as e:
            # Without a location or a forecast, the season says enough.
            logger.info("New looks go by the season: %s", e.code)
            return None

    async def design(
        self,
        user: User,
        day: date,
        *,
        morning: bool = False,
        occasion: Occasion | None = None,
        style: str | None = None,
        rng: random.Random | None = None,
    ) -> list[NewLook]:
        """Three more looks for this day, waiting for their pictures.

        None when there is nothing to do: pictures are still being made or, in the morning, the
        day has its looks.
        """
        weather = weather_for(await self._temperature(user, day), season_for_user(user, day))
        taste = await self._taste()
        # Two requests at once, or one and the morning run, must not both make looks.
        await self.db.execute(
            select(TryOnPhoto.user_id).where(TryOnPhoto.user_id == self.user_id).with_for_update()
        )
        today = await self.looks(day)
        if any(look.job_id for look in today) or (today and morning):
            await self.db.commit()
            return []
        recent = await self.db.scalars(
            select(NewLook.style)
            .where(NewLook.user_id == self.user_id)
            .order_by(NewLook.day.desc(), NewLook.requested_at.desc())
        )
        designs = design_looks(weather, taste, list(recent), rng, occasion=occasion, style=style)
        first = max((look.position for look in today), default=-1) + 1
        looks = [
            NewLook(
                id=uuid4(),
                user_id=self.user_id,
                day=day,
                position=position,
                style=design.style,
                pieces=[piece.stored() for piece in design.pieces],
                pose=design.pose,
                morning=morning,
                job_id=f"new-look-{uuid4()}",
                requested_at=datetime.now(UTC),
            )
            for position, design in enumerate(designs, first)
        ]
        self.db.add_all(looks)
        await self.db.commit()
        return looks

    async def retry(self, look_id: UUID) -> NewLook | None:
        """Mark a look without a picture as being made. None when it is not one of those."""
        look_id = await self.db.scalar(
            update(NewLook)
            .where(
                NewLook.id == look_id,
                NewLook.user_id == self.user_id,
                NewLook.job_id.is_(None),
                NewLook.image_path.is_(None),
            )
            .values(job_id=f"new-look-{uuid4()}", error_code=None, requested_at=datetime.now(UTC))
            .returning(NewLook.id)
        )
        await self.db.commit()
        return await self.look(look_id) if look_id else None

    async def not_reached(self, day: date) -> list[UUID]:
        """The looks of this morning that failed because the computer was off or asleep."""
        found = await self.db.scalars(
            select(NewLook.id).where(
                NewLook.user_id == self.user_id,
                NewLook.day == day,
                NewLook.morning,
                NewLook.job_id.is_(None),
                NewLook.image_path.is_(None),
                NewLook.error_code == "COMFYUI_UNREACHABLE",
            )
        )
        return list(found)

    async def queue(self, redis: ArqRedis, looks: list[NewLook]) -> None:
        """Have the worker make the pictures. One that cannot be queued is marked as failed."""
        for look_id, job_id in [(look.id, look.job_id) for look in looks]:
            try:
                await redis.enqueue_job(
                    "make_new_look_picture",
                    str(self.user_id),
                    str(look_id),
                    _job_id=job_id,
                    _queue_name=TAGGING_QUEUE,
                )
            except Exception as e:
                logger.error("Could not queue the picture of a new look: %s", e)
                await self.fail(look_id, job_id, "COMFYUI_FAILED")

    async def finish(self, look_id: UUID, job_id: str, image_path: str) -> str | None:
        """Store the picture. Returns its path when the look was deleted meanwhile."""
        written = await self.db.execute(
            update(NewLook)
            .where(NewLook.id == look_id, NewLook.job_id == job_id)
            .values(job_id=None, error_code=None, image_path=image_path)
        )
        await self.db.commit()
        return None if written.rowcount else image_path

    async def fail(self, look_id: UUID, job_id: str, error_code: str) -> None:
        await self.db.execute(
            update(NewLook)
            .where(NewLook.id == look_id, NewLook.job_id == job_id)
            .values(job_id=None, error_code=error_code)
        )
        await self.db.commit()

    async def like(self, look_id: UUID, liked: bool) -> bool:
        written = await self.db.execute(
            update(NewLook)
            .where(NewLook.id == look_id, NewLook.user_id == self.user_id)
            .values(liked=liked)
        )
        await self.db.commit()
        return bool(written.rowcount)
