import logging
import math
from collections.abc import Collection
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID

from PIL import Image, ImageOps
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.try_on import TryOnPhoto, TryOnPicture

logger = logging.getLogger(__name__)

BOARD_PIXELS = 1024
BOARD_GAP = 16


def try_on_prompt(items: list[ClothingItem]) -> str:
    pieces = ", ".join(
        " ".join(word for word in (item.primary_color, item.subtype or item.type) if word)
        for item in items
    )
    return (
        "Dress the person in the first picture in the clothes shown in the second picture: "
        f"{pieces}. Keep the face, hair, skin, body shape, pose and background exactly as they "
        "are. Keep the colours, patterns and cut of the clothes. Realistic photo."
    )


def garment_board(photos: list[bytes]) -> bytes:
    """All pieces of an outfit side by side in one picture, so one workflow fits any outfit."""
    columns = math.ceil(math.sqrt(len(photos)))
    rows = math.ceil(len(photos) / columns)
    cell = BOARD_PIXELS // columns
    board = Image.new("RGB", (cell * columns, cell * rows), "white")
    for position, photo in enumerate(photos):
        with Image.open(BytesIO(photo)) as opened:
            opened.draft("RGB", (cell, cell))
            piece = ImageOps.contain(opened.convert("RGB"), (cell - BOARD_GAP, cell - BOARD_GAP))
        row, column = divmod(position, columns)
        board.paste(
            piece,
            (
                column * cell + (cell - piece.width) // 2,
                row * cell + (cell - piece.height) // 2,
            ),
        )
    output = BytesIO()
    board.save(output, "JPEG", quality=92)
    return output.getvalue()


async def outfit_picture_paths(
    db: AsyncSession, user_id: UUID, outfit_ids: Collection[UUID]
) -> list[str]:
    """The files that lose their row when these outfits are deleted."""
    result = await db.scalars(
        select(TryOnPicture.image_path).where(
            TryOnPicture.user_id == user_id,
            TryOnPicture.outfit_id.in_(outfit_ids),
            TryOnPicture.image_path.is_not(None),
        )
    )
    return list(result)


class TryOnService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def photo_path(self) -> str | None:
        return await self.db.scalar(
            select(TryOnPhoto.image_path).where(TryOnPhoto.user_id == self.user_id)
        )

    async def set_photo(self, image_path: str) -> str | None:
        """Keep this photo; returns the path of the one it replaces."""
        old = await self.photo_path()
        values = {"image_path": image_path, "created_at": datetime.now(UTC)}
        await self.db.execute(
            insert(TryOnPhoto)
            .values(user_id=self.user_id, **values)
            .on_conflict_do_update(index_elements=["user_id"], set_=values)
        )
        await self.db.commit()
        return old

    async def forget(self) -> list[str]:
        """Remove the photo and every picture made from it; returns the paths of their files."""
        photos = await self.db.scalars(
            delete(TryOnPhoto)
            .where(TryOnPhoto.user_id == self.user_id)
            .returning(TryOnPhoto.image_path)
        )
        pictures = await self.db.scalars(
            delete(TryOnPicture)
            .where(TryOnPicture.user_id == self.user_id)
            .returning(TryOnPicture.image_path)
        )
        paths = [path for path in [*photos, *pictures] if path]
        await self.db.commit()
        return paths

    async def owns_outfit(self, outfit_id: UUID) -> bool:
        return (
            await self.db.scalar(
                select(Outfit.id).where(Outfit.id == outfit_id, Outfit.user_id == self.user_id)
            )
            is not None
        )

    async def outfit_items(self, outfit_id: UUID) -> list[ClothingItem]:
        result = await self.db.scalars(
            select(ClothingItem)
            .join(OutfitItem, OutfitItem.item_id == ClothingItem.id)
            .where(OutfitItem.outfit_id == outfit_id, ClothingItem.user_id == self.user_id)
            .order_by(OutfitItem.position)
        )
        return list(result)

    async def picture(self, outfit_id: UUID) -> TryOnPicture | None:
        return await self.db.scalar(
            select(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.user_id == self.user_id)
            .execution_options(populate_existing=True)
        )

    async def request(self, outfit_id: UUID, job_id: str) -> bool:
        """Mark the outfit's picture as being made. False when it already is."""
        values = {"job_id": job_id, "error_code": None, "requested_at": datetime.now(UTC)}
        started = await self.db.scalar(
            insert(TryOnPicture)
            .values(outfit_id=outfit_id, user_id=self.user_id, **values)
            .on_conflict_do_update(
                index_elements=["outfit_id"], set_=values, where=TryOnPicture.job_id.is_(None)
            )
            .returning(TryOnPicture.outfit_id)
        )
        await self.db.commit()
        return started is not None

    async def is_wanted(self, outfit_id: UUID, job_id: str) -> bool:
        picture = await self.picture(outfit_id)
        return picture is not None and picture.job_id == job_id

    async def finish(self, outfit_id: UUID, job_id: str, image_path: str) -> str | None:
        """Store a finished picture; returns the path of the file nobody needs any more.

        That is the picture it replaces, or this one when the user deleted it meanwhile.
        """
        old = await self.db.scalar(
            select(TryOnPicture.image_path)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .with_for_update()
        )
        written = await self.db.execute(
            update(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .values(job_id=None, error_code=None, image_path=image_path)
        )
        await self.db.commit()
        return old if written.rowcount else image_path

    async def fail(self, outfit_id: UUID, job_id: str, error_code: str) -> None:
        await self.db.execute(
            update(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.job_id == job_id)
            .values(job_id=None, error_code=error_code)
        )
        await self.db.commit()

    async def delete_picture(self, outfit_id: UUID) -> str | None:
        path = await self.db.scalar(
            delete(TryOnPicture)
            .where(TryOnPicture.outfit_id == outfit_id, TryOnPicture.user_id == self.user_id)
            .returning(TryOnPicture.image_path)
        )
        await self.db.commit()
        return path
