"""What the wardrobe cost, and what each piece has cost per wear."""

from collections.abc import Sequence
from datetime import date
from uuid import UUID

from pydantic import BaseModel, computed_field

from app.models.item import ClothingItem
from app.schemas.item import cost_per_wear
from app.utils.signed_urls import sign_optional

VALUE_LIST_LENGTH = 5


class ItemValue(BaseModel):
    id: UUID
    name: str | None
    type: str
    primary_color: str | None
    thumbnail_path: str | None
    wear_count: int
    last_worn_at: date | None
    purchase_price: float
    cost_per_wear: float

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return sign_optional(self.thumbnail_path)


class WardrobeValue(BaseModel):
    priced_items: int
    total_spent: float
    best: list[ItemValue]
    worst: list[ItemValue]


def wardrobe_value(items: Sequence[ClothingItem]) -> WardrobeValue:
    """Total spent, and the pieces that cost least and most for each time they were worn."""
    priced = [item for item in items if item.purchase_price is not None]
    rated = sorted(
        (
            ItemValue(
                id=item.id,
                name=item.name,
                type=item.type,
                primary_color=item.primary_color,
                thumbnail_path=item.thumbnail_path,
                wear_count=item.wear_count,
                last_worn_at=item.last_worn_at,
                purchase_price=float(item.purchase_price),
                cost_per_wear=cost_per_wear(item.purchase_price, item.wear_count),
            )
            for item in priced
            # Gifts entered with a price of 0 would otherwise fill the whole "best" list.
            if item.purchase_price > 0
        ),
        key=lambda item: item.cost_per_wear,
    )
    # Half each at most, so that no piece is among the best and the worst.
    length = min(VALUE_LIST_LENGTH, len(rated) // 2)
    return WardrobeValue(
        priced_items=len(priced),
        total_spent=float(sum(item.purchase_price for item in priced)),
        best=[item for item in rated[: len(rated) - length] if item.wear_count][:length],
        worst=rated[len(rated) - length :][::-1],
    )
