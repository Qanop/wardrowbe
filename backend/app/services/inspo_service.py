import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inspo import InspoLook, WishlistItem
from app.models.item import ClothingItem, ItemStatus
from app.services.outfit_mirror import MIRROR_EXAMPLE, WornGarment
from app.utils.garment_vocabulary import render_tagging_prompt
from app.utils.prompts import load_prompt

LOOK_EXAMPLE = {"garments": MIRROR_EXAMPLE["garments"]}


def look_prompt() -> str:
    return render_tagging_prompt(load_prompt("inspo_look")).replace(
        "<<EXAMPLE>>", json.dumps(LOOK_EXAMPLE)
    )


def garments_of(look: InspoLook) -> list[WornGarment]:
    return [WornGarment(**garment) for garment in look.garments or []]


class InspoService:
    """Everything here is scoped to one user, so another user's rows are simply not found."""

    def __init__(self, db: AsyncSession, user_id: UUID):
        self.db = db
        self.user_id = user_id

    async def looks(self) -> list[InspoLook]:
        result = await self.db.execute(
            select(InspoLook)
            .where(InspoLook.user_id == self.user_id)
            .order_by(InspoLook.created_at.desc(), InspoLook.id)
        )
        return list(result.scalars())

    async def look(self, look_id: UUID) -> InspoLook | None:
        return await self.db.scalar(
            select(InspoLook)
            .where(InspoLook.id == look_id, InspoLook.user_id == self.user_id)
            .execution_options(populate_existing=True)
        )

    async def add_look(
        self,
        image_path: str,
        style: str | None = None,
        garments: list[dict] | None = None,
        new_look_id: UUID | None = None,
    ) -> InspoLook:
        """Garments that are known already need no reading. The rest is set for a new look."""
        look = InspoLook(
            user_id=self.user_id,
            image_path=image_path,
            style=style,
            garments=garments,
            new_look_id=new_look_id,
        )
        self.db.add(look)
        await self.db.commit()
        await self.db.refresh(look)
        return look

    async def save_reading(self, look_id: UUID, garments: list[dict]) -> InspoLook | None:
        """The look after a reading. None when it was deleted while the model was busy.

        Only the first reading counts, because wishlist entries point at its garments.
        """
        await self.db.execute(
            update(InspoLook)
            .where(
                InspoLook.id == look_id,
                InspoLook.user_id == self.user_id,
                InspoLook.garments.is_(None),
            )
            .values(garments=garments)
            .execution_options(synchronize_session=False)
        )
        return await self.look(look_id)

    async def delete_look(self, look: InspoLook) -> None:
        await self.db.delete(look)
        await self.db.commit()

    async def own_items(self) -> list[ClothingItem]:
        """Favourites first, so that they come first among equally good matches."""
        result = await self.db.execute(
            select(ClothingItem)
            .where(
                ClothingItem.user_id == self.user_id,
                ClothingItem.status == ItemStatus.ready,
                ClothingItem.is_archived.is_(False),
            )
            .order_by(ClothingItem.favorite.desc(), ClothingItem.created_at, ClothingItem.id)
        )
        return list(result.scalars())

    async def wishlist(self) -> list[WishlistItem]:
        """Still wanted first, then newest first."""
        result = await self.db.execute(
            select(WishlistItem)
            .where(WishlistItem.user_id == self.user_id)
            .order_by(
                WishlistItem.done_at.is_not(None), WishlistItem.created_at.desc(), WishlistItem.id
            )
        )
        return list(result.scalars())

    async def wished_garments(self, look_id: UUID) -> set[int]:
        result = await self.db.scalars(
            select(WishlistItem.garment).where(
                WishlistItem.look_id == look_id, WishlistItem.user_id == self.user_id
            )
        )
        return set(result)

    async def wish_for_piece(self, garment: WornGarment) -> None:
        """Put a piece on the wishlist that is in none of the looks."""
        self.db.add(
            WishlistItem(
                user_id=self.user_id,
                garment=0,
                type=garment.type,
                color=garment.color,
                pattern=garment.pattern,
                formality=garment.formality,
                fit=garment.fit,
            )
        )
        await self.db.flush()

    async def wish_for(self, look_id: UUID, position: int, garment: WornGarment) -> None:
        """Put a look's garment on the wishlist. Doing it twice changes nothing."""
        await self.db.execute(
            insert(WishlistItem)
            .values(
                user_id=self.user_id,
                look_id=look_id,
                garment=position,
                type=garment.type,
                color=garment.color,
                pattern=garment.pattern,
                formality=garment.formality,
                fit=garment.fit,
            )
            .on_conflict_do_nothing(constraint="uq_wishlist_look_garment")
        )

    async def wish(self, wish_id: UUID) -> WishlistItem | None:
        return await self.db.scalar(
            select(WishlistItem).where(
                WishlistItem.id == wish_id, WishlistItem.user_id == self.user_id
            )
        )

    async def set_done(self, wish: WishlistItem, done: bool) -> None:
        wish.done_at = datetime.now(UTC) if done else None
        await self.db.flush()

    async def remove_wish(self, wish: WishlistItem) -> None:
        await self.db.delete(wish)
        await self.db.flush()
