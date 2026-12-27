"""Pictures of the user in a piece they think of buying, from a photo of it."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.try_on import ShopTryOn

KEEP_DAYS = 7


def shop_item(piece: dict) -> ClothingItem:
    """The piece in the form the prompts are made from. Never stored."""
    return ClothingItem(
        type=piece["type"],
        primary_color=piece["color"],
        colors=[piece["color"]],
        pattern=piece["pattern"],
    )


def files_of(rows: list[ShopTryOn]) -> list[str]:
    return [path for row in rows for path in (row.shop_path, row.image_path) if path]


async def delete_old_shop_pictures(db: AsyncSession) -> list[str]:
    """Remove everybody's pictures after a week; returns the paths of their files."""
    before = datetime.now(UTC) - timedelta(days=KEEP_DAYS)
    rows = await db.scalars(
        delete(ShopTryOn).where(ShopTryOn.requested_at < before).returning(ShopTryOn)
    )
    paths = files_of(list(rows))
    await db.commit()
    return paths


class ShopTryOnService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def all(self) -> list[ShopTryOn]:
        found = await self.db.scalars(
            select(ShopTryOn)
            .where(ShopTryOn.user_id == self.user_id)
            .order_by(ShopTryOn.created_at.desc())
            .execution_options(populate_existing=True)
        )
        return list(found)

    async def get(self, picture_id: UUID) -> ShopTryOn | None:
        return await self.db.scalar(
            select(ShopTryOn)
            .where(ShopTryOn.id == picture_id, ShopTryOn.user_id == self.user_id)
            .execution_options(populate_existing=True)
        )

    async def start(self, piece: dict, item_ids: list[UUID], shop_path: str) -> ShopTryOn:
        row = ShopTryOn(
            id=uuid4(),
            user_id=self.user_id,
            piece=piece,
            item_ids=[str(item_id) for item_id in item_ids],
            shop_path=shop_path,
            job_id=f"shop-try-on-{uuid4()}",
        )
        self.db.add(row)
        await self.db.commit()
        return await self.get(row.id)

    async def again(self, picture_id: UUID) -> str | None:
        """Mark the picture as being made once more. No job id when it already is."""
        job_id = await self.db.scalar(
            update(ShopTryOn)
            .where(
                ShopTryOn.id == picture_id,
                ShopTryOn.user_id == self.user_id,
                ShopTryOn.job_id.is_(None),
            )
            .values(
                job_id=f"shop-try-on-{uuid4()}", error_code=None, requested_at=datetime.now(UTC)
            )
            .returning(ShopTryOn.job_id)
        )
        await self.db.commit()
        return job_id

    async def finish(self, picture_id: UUID, job_id: str, image_path: str) -> str | None:
        """Store a finished picture; returns the path of the file nobody needs any more.

        That is the picture it replaces, or this one when the user deleted it meanwhile.
        """
        old = await self.db.scalar(
            select(ShopTryOn.image_path)
            .where(ShopTryOn.id == picture_id, ShopTryOn.job_id == job_id)
            .with_for_update()
        )
        written = await self.db.execute(
            update(ShopTryOn)
            .where(ShopTryOn.id == picture_id, ShopTryOn.job_id == job_id)
            .values(job_id=None, error_code=None, image_path=image_path)
        )
        await self.db.commit()
        return old if written.rowcount else image_path

    async def fail(self, picture_id: UUID, job_id: str, error_code: str) -> None:
        await self.db.execute(
            update(ShopTryOn)
            .where(ShopTryOn.id == picture_id, ShopTryOn.job_id == job_id)
            .values(job_id=None, error_code=error_code)
        )
        await self.db.commit()

    async def delete(self, picture_id: UUID) -> list[str]:
        """Delete one picture; returns the paths of its files, none when it is not there."""
        rows = await self.db.scalars(
            delete(ShopTryOn)
            .where(ShopTryOn.id == picture_id, ShopTryOn.user_id == self.user_id)
            .returning(ShopTryOn)
        )
        paths = files_of(list(rows))
        await self.db.commit()
        return paths
