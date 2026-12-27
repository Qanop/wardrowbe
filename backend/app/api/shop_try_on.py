"""Pictures of the user in a piece from a shop, before they buy it."""

import asyncio
import logging
from typing import Annotated, Literal
from uuid import UUID

from arq import create_pool
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel

from app.api.inspo import GarmentColor, GarmentType, Pattern
from app.api.style import StyleItem
from app.api.try_on import CurrentUser, require_photo, require_try_on
from app.config import get_settings
from app.database import DbSession
from app.models.item import ClothingItem
from app.models.try_on import ShopTryOn
from app.services.image_service import ImageService
from app.services.shop_try_on_service import ShopTryOnService
from app.services.try_on_service import TryOnService
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/try-on/shop", tags=["Try-on"])


class ShopPiece(BaseModel):
    type: str
    color: str
    pattern: str | None


class ShopPicture(BaseModel):
    id: UUID
    piece: ShopPiece
    # The user's own items worn with it.
    items: list[StyleItem]
    shop_url: str
    status: Literal["working", "ready", "failed"]
    # Also set while a new picture is being made or after it failed: the last good one.
    image_url: str | None
    error_code: str | None


class ShopPictures(BaseModel):
    pictures: list[ShopPicture]


def _item_ids(row: ShopTryOn) -> list[UUID]:
    return [UUID(item_id) for item_id in row.item_ids]


def _response(row: ShopTryOn, own: dict[UUID, ClothingItem]) -> ShopPicture:
    if row.job_id:
        state = "working"
    else:
        state = "failed" if row.error_code else "ready"
    return ShopPicture(
        id=row.id,
        piece=ShopPiece.model_validate(row.piece),
        items=[StyleItem.model_validate(own[i]) for i in _item_ids(row) if i in own],
        shop_url=sign_image_url(row.shop_path),
        status=state,
        image_url=sign_image_url(row.image_path) if row.image_path else None,
        error_code=row.error_code,
    )


async def _all(db: DbSession, user_id: UUID) -> ShopPictures:
    rows = await ShopTryOnService(db, user_id).all()
    worn = {item_id for row in rows for item_id in _item_ids(row)}
    own = {item.id: item for item in await TryOnService(db, user_id).own_items(list(worn))}
    return ShopPictures(pictures=[_response(row, own) for row in rows])


async def _queue(service: ShopTryOnService, picture_id: UUID, job_id: str) -> None:
    try:
        redis = await create_pool(get_redis_settings())
        try:
            await redis.enqueue_job(
                "make_shop_picture",
                str(service.user_id),
                str(picture_id),
                _job_id=job_id,
                _queue_name=TAGGING_QUEUE,
            )
        finally:
            await redis.aclose()
    except Exception as e:
        logger.error("Could not queue the picture of a piece from a shop: %s", e)
        await service.fail(picture_id, job_id, "COMFYUI_FAILED")


def _delete_files(paths: list[str]) -> None:
    ImageService().delete_images(dict(enumerate(paths)))


def _require_found(found: bool) -> None:
    if not found:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "SHOP_PICTURE_NOT_FOUND", "This picture no longer exists"
        )


@router.get("", response_model=ShopPictures)
async def get_shop_pictures(db: DbSession, current_user: CurrentUser) -> ShopPictures:
    """The newest first. They are deleted after a week."""
    return await _all(db, current_user.id)


@router.post(
    "",
    response_model=ShopPictures,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def try_on_shop_piece(
    db: DbSession,
    current_user: CurrentUser,
    type: Annotated[GarmentType, Form()],
    color: Annotated[GarmentColor, Form()],
    image: UploadFile = File(...),
    pattern: Annotated[Pattern | None, Form()] = None,
    item_ids: Annotated[list[UUID] | None, Form(max_length=8)] = None,
) -> ShopPictures:
    """Queue a picture of the user in the piece on the photo, with the given items of their own."""
    try_on = TryOnService(db, current_user.id)
    await require_photo(try_on)
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    try:
        content = await read_upload_within_limit(image, settings.max_upload_size_mb)
    except UploadTooLargeError as e:
        raise http_error(status.HTTP_413_CONTENT_TOO_LARGE, e, "IMAGE_TOO_LARGE") from None
    items = await try_on.own_items(item_ids or [])
    if len(items) != len(item_ids or []):
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found")
    try:
        path = await asyncio.to_thread(
            ImageService().store_owner_only, current_user.id, content, image.content_type or ""
        )
    except ValueError as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INVALID_IMAGE") from None
    service = ShopTryOnService(db, current_user.id)
    piece = ShopPiece(type=type, color=color, pattern=pattern).model_dump()
    try:
        row = await service.start(piece, [item.id for item in items], path)
    except Exception:
        _delete_files([path])
        raise
    await _queue(service, row.id, row.job_id)
    return await _all(db, current_user.id)


@router.post(
    "/{picture_id}/again",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_try_on)],
)
async def make_shop_picture_again(
    picture_id: UUID, db: DbSession, current_user: CurrentUser
) -> None:
    """Another try. The last good picture stays until the new one is done."""
    await require_photo(TryOnService(db, current_user.id))
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    service = ShopTryOnService(db, current_user.id)
    _require_found(await service.get(picture_id) is not None)
    if job_id := await service.again(picture_id):
        await _queue(service, picture_id, job_id)


@router.delete("/{picture_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shop_picture(picture_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Also stops one that is still being made."""
    paths = await ShopTryOnService(db, current_user.id).delete(picture_id)
    _require_found(bool(paths))
    _delete_files(paths)
