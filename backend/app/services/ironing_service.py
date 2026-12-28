"""Smooth, neatly laid out versions of an item's photo, made by the user's ComfyUI."""

import logging
import re
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Literal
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
# "Symmetrical" made a plain T-shirt of a poncho that closes at the side. But this text put buttons
# on a sweater, so only garments that are likely cut unevenly get it.
UNEVEN = (
    "spread out straight in its own shape. Where its left and right side differ in the picture, "
    "they stay different, and a row of buttons stays on its side"
)
UNEVEN_WORDS = re.compile(r"asymmetr|\buneven\b|\bone[- ]shoulder|\bside[- ]button", re.IGNORECASE)
WITH_LEGS = frozenset({"pants", "jeans", "shorts", "leggings", "tights"})


Fix = Literal[
    "no_collar",
    "short_sleeves",
    "long_sleeves",
    "loose",
    "tight",
    "longer",
    "shorter",
    "not_sweatpants",
    "synthetic",
    "wool",
    "flat",
    "side_buttons",
    "no_pocket",
    "pocket",
]
# What the user can tap instead of writing it. As orders, because the model overlooked descriptions:
# a polo that "has no collar" kept it.
FIXES: dict[Fix, str] = {
    "no_collar": "Remove the collar and the button placket. The neckline is a plain round one, as "
    "on a T-shirt.",
    "short_sleeves": "Make both sleeves short, ending above the elbow, with nothing below them.",
    "long_sleeves": "Make both sleeves long, down to the wrist, each one single smooth sleeve.",
    "loose": "Make it loose and wide, with plenty of room.",
    "tight": "Make it slim and narrow, to fit close to the body.",
    "longer": "Make it clearly longer compared with its width.",
    "shorter": "Make it clearly shorter compared with its width.",
    "not_sweatpants": "These are woven trousers and not sweatpants: the legs end in a plain open "
    "hem, without elastic cuffs, and the cloth is no fleece or jersey.",
    "synthetic": "The fabric is a thin, sleek synthetic one.",
    "wool": "The fabric is wool.",
    "flat": "The fabric is woven flat and smooth, not knitted and not fluffy.",
    "side_buttons": "The buttons are on the side and not in the middle.",
    "no_pocket": "Remove all pockets.",
    "pocket": "It has a pocket, where the picture shows it.",
}
SLEEVE_FIXES: dict[Fix, str] = {"short_sleeves": "short sleeves", "long_sleeves": "long sleeves"}


def can_be_ironed(item_type: str) -> bool:
    """Everything made of cloth. Shoes, bags, hats and watches keep their photo."""
    role = ITEM_ROLE.get(item_type)
    return item_type == "scarf" or role not in ("footwear", "accessory")


def _sleeves(item: ClothingItem) -> str | None:
    """A wide short sleeve was described as a long one, and the T-shirt got a second pair below the
    first. So a T-shirt with long sleeves is left to what the photo shows."""
    length = sleeve_length(item.ai_description)
    return None if item.type == "t-shirt" and length == "long sleeves" else length


def _by_type(item: ClothingItem, fixes: Collection[Fix] = ()) -> str:
    kind = "garment" if item.type not in ITEM_ROLE else item.type
    kind = kind if kind == "t-shirt" else kind.replace("-", " ")
    if "no_collar" in fixes and kind in ("shirt", "polo"):
        # Both words mean a garment with a collar.
        kind = "top"
    if "long_sleeves" in fixes and kind == "t-shirt":
        # A T-shirt has short sleeves, so the long ones came out of them as a second pair.
        kind = "top"
    if "not_sweatpants" in fixes:
        kind = "trousers"
    length = next((SLEEVE_FIXES[fix] for fix in fixes if fix in SLEEVE_FIXES), _sleeves(item))
    return f"{kind} with {length}" if length else kind


def _by_tags(item: ClothingItem) -> str:
    named = described(item)
    return named if _sleeves(item) else named.removesuffix(" with long sleeves")


def ironing_prompts(
    item: ClothingItem,
    corrections: str | None = None,
    color: str | None = None,
    fixes: Collection[Fix] = (),
) -> list[str]:
    """One for each version.

    `corrections` is what the user says was wrong with earlier ones, `fixes` is what they tapped,
    and `color` (#rrggbb) what they picked. The model gets near it, match_color does the rest.

    Naming the colours helps the model to keep them: without, a blue top turned gray. But a wrong
    name ends up in the picture, and dark clothes are sometimes tagged wrong. So one version goes by
    the photo alone. With any of the three all do, because the wrong name may be what is corrected.
    """
    known = item.type in ITEM_ROLE
    by_type = _by_type(item, fixes)
    named = _by_tags(item) if known and not (corrections or color or fixes) else by_type
    shape = UNEVEN if "side_buttons" in fixes else _shape(item)
    changes = " ".join(FIXES[fix] for fix in fixes)
    prompts = [
        _prompt(f"Iron the {named}", FLAT, shape, changes),
        _prompt(f"Iron the {by_type}", FLAT, shape, changes),
        _prompt(f"Iron the {named}", FLOATING, shape, changes),
    ]
    if color:
        prompts = [f"{prompt} The colour of the garment is exactly {color}." for prompt in prompts]
    if corrections:
        note = (
            " An earlier picture showed this garment wrong. Its owner knows the real one, and what "
            f"they say comes before everything else: {corrections}"
        )
        prompts = [prompt + note for prompt in prompts]
    return prompts


def photo_to_iron(item: ClothingItem) -> str | None:
    """The photo the user took, also when a version of it is shown by now: whatever that one got
    wrong would stay wrong in all that come after it."""
    return (item.is_ironed and item.original_image_path) or item.image_path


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


def _prompt(task: str, layout: str, shape: str, changes: str = "") -> str:
    """Details such as pockets or logos are not listed: the model adds each one it reads about."""
    same = (
        # "The same cut" and "nothing is missing" would forbid the change.
        f"{changes} Everything else about the garment stays the same: the colours, brightness and "
        "shades, the pattern in its size and direction, and every print. A plain area stays plain. "
        if changes
        else "It stays the same garment with the same colours, brightness and shades, the same "
        "fabric, the same pattern in the same size and direction, the same cut, length and width. "
        "A plain area stays plain. Nothing is added to the garment and nothing is missing. "
    )
    return (
        f"{task} in the picture and show it {layout}, {shape}. "
        "The cloth is smooth, without wrinkles, folds or pressed creases. "
        f"{same}"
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
            # The ones that are deleted next come first.
            .order_by(IronedPhoto.requested_at, IronedPhoto.item_id)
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
