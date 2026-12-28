"""Smooth, neatly laid out versions of an item's photo, made by the user's ComfyUI."""

import logging
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ironing import IronedPhoto
from app.models.item import ClothingItem
from app.services.try_on_service import described, sleeve_length
from app.utils.garment_vocabulary import ITEM_ROLE

logger = logging.getLogger(__name__)

VERSIONS = 3
# How long versions stay that the user neither took nor deleted.
KEEP_DAYS = 7

FLAT = "laid flat on a plain white surface and seen straight from above"
FLOATING = "seen straight from the front, floating in front of a plain white background"
# The model makes whatever is named: "sleeves or legs" for every garment gave trousers sleeves. So
# only trousers hear about legs, and nobody about sleeves that are not known to be there.
LEGS = "with the waistband at the top and both legs straight next to each other"
EVEN = "straight and symmetrical"
# "Symmetrical" made a plain T-shirt of a poncho that closes at the side. But this text put buttons on
# a sweater, so only garments that are likely cut unevenly get it.
UNEVEN = (
    "spread out straight in its own shape. Where its left and right side differ in the picture, "
    "they stay different, and a row of buttons stays on its side"
)
UNEVEN_WORDS = re.compile(r"asymmetr|\buneven\b|\bone[- ]shoulder|\bside[- ]button", re.IGNORECASE)
WITH_LEGS = frozenset({"pants", "jeans", "shorts", "leggings", "tights"})


def can_be_ironed(item_type: str) -> bool:
    """Everything made of cloth. Shoes, bags, hats and watches keep their photo."""
    role = ITEM_ROLE.get(item_type)
    return item_type == "scarf" or role not in ("footwear", "accessory")


def _by_type(item: ClothingItem) -> str:
    kind = "garment" if item.type not in ITEM_ROLE else item.type
    kind = kind if kind == "t-shirt" else kind.replace("-", " ")
    length = sleeve_length(item.ai_description)
    return f"{kind} with {length}" if length else kind


def ironing_prompts(item: ClothingItem, corrections: str | None = None) -> list[str]:
    """One for each version. `corrections` is what the user says was wrong with earlier ones.

    Naming the colours helps the model to keep them: without, a blue top turned gray. But a wrong name
    ends up in the picture, and dark clothes are sometimes tagged wrong. So one version goes by the
    photo alone. With corrections all do, because the wrong name may be what is corrected.
    """
    known = item.type in ITEM_ROLE
    named = described(item) if known and not corrections else _by_type(item)
    shape = _shape(item)
    prompts = [
        _prompt(f"Iron the {named}", FLAT, shape),
        _prompt(f"Iron the {_by_type(item)}", FLAT, shape),
        _prompt(f"Iron the {named}", FLOATING, shape),
    ]
    if corrections:
        note = (
            " An earlier picture showed this garment wrong. Its owner knows the real one, and what "
            f"they say comes before everything else: {corrections}"
        )
        prompts = [prompt + note for prompt in prompts]
    return prompts


def cut_out_prompt(item: ClothingItem) -> str | None:
    """Only this garment out of a photo from a shop, where somebody may be wearing it.

    Without this step, the shirt and trousers of the model came along with a jacket. None for shoes
    and accessories: short boots became tall ones with the model's trousers as their shaft.
    """
    if not can_be_ironed(item.type):
        return None
    return _prompt(f"Take only the {_by_type(item)}", FLAT, _shape(item))


def _shape(item: ClothingItem) -> str:
    if item.type in WITH_LEGS:
        return LEGS
    words = f"{item.subtype or ''} {item.ai_description or ''}"
    return UNEVEN if item.type == "poncho" or UNEVEN_WORDS.search(words) else EVEN


def _prompt(task: str, layout: str, shape: str) -> str:
    """Details such as pockets or logos are not listed: the model adds each one it reads about."""
    return (
        f"{task} in the picture and show it {layout}, {shape}. "
        "The cloth is smooth, without wrinkles, folds or pressed creases. "
        "It stays the same garment with the same colours, brightness and shades, the same fabric, "
        "the same pattern in the same size and direction, the same cut, length and width. A plain "
        "area stays plain. Nothing is added to the garment and nothing is missing. "
        "It is complete, centered and fills most of the picture. Soft even light. Nothing else is "
        "in the picture, no hanger and no person. Realistic catalogue photo."
    )


async def ironed_picture_paths(db: AsyncSession, item_id: UUID) -> dict[str, str | None]:
    """The files that lose their row when this item is deleted."""
    paths = await db.scalars(select(IronedPhoto.image_path).where(IronedPhoto.item_id == item_id))
    return {f"ironed_{n}": path for n, path in enumerate(paths)}


async def delete_old_versions(db: AsyncSession) -> list[str]:
    """Remove everybody's versions that nobody decided about; returns the paths of their files."""
    before = datetime.now(UTC) - timedelta(days=KEEP_DAYS)
    paths = await db.scalars(
        delete(IronedPhoto)
        .where(IronedPhoto.requested_at < before)
        .returning(IronedPhoto.image_path)
    )
    unused = [path for path in paths if path]
    await db.commit()
    return unused


class IroningService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def versions(self, item: ClothingItem) -> list[IronedPhoto]:
        """The versions of the photo the item shows now."""
        found = await self.db.scalars(
            select(IronedPhoto)
            .where(
                IronedPhoto.item_id == item.id,
                IronedPhoto.user_id == self.user_id,
                IronedPhoto.source_path == item.image_path,
            )
            .order_by(IronedPhoto.position)
            .execution_options(populate_existing=True)
        )
        return list(found)

    async def overview(self) -> dict[UUID, str]:
        """The state of every item with versions the user has not decided about."""
        found = await self.db.execute(
            select(IronedPhoto.item_id, IronedPhoto.job_id, IronedPhoto.image_path)
            .join(ClothingItem, ClothingItem.id == IronedPhoto.item_id)
            .where(
                IronedPhoto.user_id == self.user_id,
                IronedPhoto.source_path == ClothingItem.image_path,
                ClothingItem.is_archived.is_(False),
            )
        )
        states: dict[UUID, set[str]] = {}
        for item_id, job_id, image_path in found:
            state = "working" if job_id else "ready" if image_path else "failed"
            states.setdefault(item_id, set()).add(state)
        return {
            item_id: next(s for s in ("working", "ready", "failed") if s in seen)
            for item_id, seen in states.items()
        }

    async def start(self, item: ClothingItem) -> tuple[str | None, list[str]]:
        """Replace the versions with new ones that wait for their picture.

        Returns the id of the job to queue, and the files nobody needs now. No job when one is
        already at it.
        """
        # Two requests at once must not both start.
        source = await self.db.scalar(
            select(ClothingItem.image_path).where(ClothingItem.id == item.id).with_for_update()
        )
        busy = await self.db.scalar(
            select(IronedPhoto.id)
            .where(
                IronedPhoto.item_id == item.id,
                IronedPhoto.source_path == source,
                IronedPhoto.job_id.is_not(None),
            )
            .limit(1)
        )
        if busy:
            await self.db.commit()
            return None, []
        paths = await self._delete(item.id)
        job_id = f"ironing-{uuid4()}"
        self.db.add_all(
            IronedPhoto(
                item_id=item.id,
                user_id=self.user_id,
                position=position,
                source_path=source,
                job_id=job_id,
                requested_at=datetime.now(UTC),
            )
            for position in range(VERSIONS)
        )
        await self.db.commit()
        return job_id, paths

    async def _delete(self, item_id: UUID) -> list[str]:
        paths = await self.db.scalars(
            delete(IronedPhoto)
            .where(IronedPhoto.item_id == item_id, IronedPhoto.user_id == self.user_id)
            .returning(IronedPhoto.image_path)
        )
        return [path for path in paths if path]

    async def delete(self, item_id: UUID) -> list[str]:
        """Forget the versions of an item; returns the paths of their files."""
        paths = await self._delete(item_id)
        await self.db.commit()
        return paths

    async def waiting(self, job_id: str) -> list[IronedPhoto]:
        """The versions this job still has to make, in their order."""
        found = await self.db.scalars(
            select(IronedPhoto)
            .where(IronedPhoto.job_id == job_id, IronedPhoto.user_id == self.user_id)
            .order_by(IronedPhoto.position)
        )
        return list(found)

    async def put_off(self, job_id: str) -> str | None:
        """Hand what the job has not made yet to a new job, and note that the computer is away.

        Returns the id of the new job, or None when the user no longer wants the versions.
        """
        later = f"ironing-{uuid4()}"
        moved = await self.db.execute(
            update(IronedPhoto)
            .where(IronedPhoto.job_id == job_id, IronedPhoto.user_id == self.user_id)
            .values(job_id=later, error_code="COMFYUI_UNREACHABLE")
        )
        await self.db.commit()
        return later if moved.rowcount else None

    async def resume(self, job_id: str) -> None:
        """The computer is back."""
        await self.db.execute(
            update(IronedPhoto).where(IronedPhoto.job_id == job_id).values(error_code=None)
        )
        await self.db.commit()

    async def is_waiting(self, version_id: UUID, job_id: str) -> bool:
        found = await self.db.scalar(
            select(IronedPhoto.id).where(IronedPhoto.id == version_id, IronedPhoto.job_id == job_id)
        )
        await self.db.commit()
        return found is not None

    async def finish(self, version_id: UUID, job_id: str, image_path: str) -> str | None:
        """Store the picture. Returns its path when the version was deleted meanwhile."""
        written = await self.db.execute(
            update(IronedPhoto)
            .where(IronedPhoto.id == version_id, IronedPhoto.job_id == job_id)
            .values(job_id=None, error_code=None, image_path=image_path)
        )
        await self.db.commit()
        return None if written.rowcount else image_path

    async def fail(self, job_id: str, error_code: str) -> None:
        """Mark all versions the job has not made yet as failed."""
        await self.db.execute(
            update(IronedPhoto)
            .where(IronedPhoto.job_id == job_id, IronedPhoto.user_id == self.user_id)
            .values(job_id=None, error_code=error_code)
        )
        await self.db.commit()
