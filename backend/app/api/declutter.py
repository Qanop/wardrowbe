"""Going through the pieces that may leave the wardrobe. Selling and donating use the archive."""

from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, computed_field

from app.api.style import CurrentUser, StyleItem, _ready_items
from app.database import DbSession
from app.models.user import User
from app.schemas.item import cost_per_wear
from app.services.declutter import DeclutterCandidate, declutter_candidates
from app.services.item_service import ItemService
from app.services.wardrobe_review import DORMANT_DAYS, KEEP_DAYS
from app.utils.errors import CodedHTTPException
from app.utils.signed_urls import sign_optional
from app.utils.timezone import get_user_today

router = APIRouter(prefix="/style/declutter", tags=["Style"])


class DeclutterItem(StyleItem):
    medium_path: str | None
    brand: str | None
    material: str | None
    size: str | None
    purchase_price: float | None
    cost_per_wear: float | None
    added_on: date
    reason: Literal["neverWorn", "dormant", "lookalikes"]
    group_total: int

    @computed_field
    @property
    def medium_url(self) -> str | None:
        return sign_optional(self.medium_path)


class DeclutterResponse(BaseModel):
    keep_days: int
    items: list[DeclutterItem]


def _item_response(candidate: DeclutterCandidate) -> DeclutterItem:
    item = candidate.item
    return DeclutterItem(
        **StyleItem.model_validate(item).model_dump(exclude={"thumbnail_url"}),
        medium_path=item.medium_path,
        brand=item.brand,
        material=item.material,
        size=(item.tags or {}).get("size"),
        purchase_price=item.purchase_price,
        cost_per_wear=cost_per_wear(item.purchase_price, item.wear_count),
        added_on=item.created_at.date(),
        reason=candidate.reason,
        group_total=candidate.group_total,
    )


@router.get("", response_model=DeclutterResponse)
async def get_declutter_list(db: DbSession, current_user: CurrentUser) -> DeclutterResponse:
    """The pieces to decide about. Uses no AI."""
    today = get_user_today(current_user)
    items = await _ready_items(db, current_user)
    worn_days = await ItemService(db).worn_days(
        current_user.id, today - timedelta(days=DORMANT_DAYS)
    )
    return DeclutterResponse(
        keep_days=KEEP_DAYS,
        items=[
            _item_response(candidate)
            for candidate in declutter_candidates(items, today=today, worn_days=worn_days)
        ],
    )


async def _set_kept(db: DbSession, user: User, item_id: UUID, kept_on: date | None) -> None:
    item_service = ItemService(db)
    item = await item_service.get_by_id(item_id, user.id)
    if not item:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found")
    await item_service.set_declutter_kept(item, kept_on)


@router.put("/{item_id}/keep", status_code=status.HTTP_204_NO_CONTENT)
async def keep_item(item_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Leave the item out of the review and the declutter list for KEEP_DAYS."""
    await _set_kept(db, current_user, item_id, get_user_today(current_user))


@router.delete("/{item_id}/keep", status_code=status.HTTP_204_NO_CONTENT)
async def undo_keep_item(item_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    await _set_kept(db, current_user, item_id, None)
