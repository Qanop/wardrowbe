"""Smooth versions of an item's photo. The user takes one, asks for others or keeps the photo."""

import logging
from typing import Annotated, Literal
from uuid import UUID

from arq import create_pool
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, StringConstraints

from app.api.items import _resolve_bulk_item_ids, refuse_archived, rewrite_item_image
from app.api.try_on import CurrentUser, require_try_on
from app.database import DbSession
from app.models.ironing import IronedPhoto
from app.models.item import ClothingItem
from app.schemas.item import BulkBatchResponse, BulkSelectionRequest, ItemResponse
from app.services.image_service import ImageService
from app.services.ironing_service import FIXES, Fix, IroningService, can_be_ironed
from app.services.item_service import ItemService
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.workers.queues import TAGGING_QUEUE
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)

MAX_CORRECTIONS_LENGTH = 300

router = APIRouter(prefix="/items/{item_id}/ironing", tags=["Ironing"])
overview_router = APIRouter(prefix="/ironing", tags=["Ironing"])


class IronedVersion(BaseModel):
    id: UUID
    status: Literal["working", "ready", "failed"]
    image_url: str | None
    error_code: str | None


class IronedVersions(BaseModel):
    versions: list[IronedVersion]


class IroningRequest(BaseModel):
    # What was wrong with the last versions, in the user's own words.
    corrections: Annotated[
        str | None, StringConstraints(strip_whitespace=True, max_length=MAX_CORRECTIONS_LENGTH)
    ] = None
    # The colour of the garment, picked from the photo.
    color: Annotated[str | None, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")] = None
    fixes: Annotated[list[Fix], Field(max_length=len(FIXES))] = []


class IroningOverview(BaseModel):
    items: dict[UUID, Literal["working", "ready", "failed"]]


class BulkIronResponse(BulkBatchResponse):
    queued: int = 0
    # Being ironed already, or with versions the user has yet to choose from.
    skipped: int = 0
    # Shoes, bags and other things that are not made of cloth, and items without a photo.
    unsuitable: int = 0
    failed: int = 0
    errors: list[str] = Field(default_factory=list)


async def _own_item(item_id: UUID, db: DbSession, current_user: CurrentUser) -> ClothingItem:
    item = await ItemService(db).get_by_id(item_id, current_user.id)
    if not item:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "ITEM_NOT_FOUND", "Item not found")
    return item


OwnItem = Annotated[ClothingItem, Depends(_own_item)]


def _response(version: IronedPhoto) -> IronedVersion:
    if version.job_id:
        state = "working"
    else:
        state = "ready" if version.image_path else "failed"
    return IronedVersion(
        id=version.id,
        status=state,
        image_url=sign_image_url(version.image_path) if version.image_path else None,
        error_code=version.error_code,
    )


async def _all(service: IroningService, item: ClothingItem) -> IronedVersions:
    return IronedVersions(versions=[_response(v) for v in await service.versions(item)])


def _delete_files(paths: list[str]) -> None:
    ImageService().delete_images(dict(enumerate(paths)))


async def _queue(
    service: IroningService, item_id: UUID, job_id: str, request: IroningRequest | None = None
) -> bool:
    wishes = [request.corrections or None, request.color, request.fixes] if request else []
    try:
        redis = await create_pool(get_redis_settings())
        try:
            await redis.enqueue_job(
                "iron_item_photo",
                str(service.user_id),
                str(item_id),
                *(wishes if any(wishes) else []),
                _job_id=job_id,
                _queue_name=TAGGING_QUEUE,
            )
        finally:
            await redis.aclose()
        return True
    except Exception as e:
        logger.error("Could not queue the ironing of a photo: %s", e)
        await service.fail(job_id, "COMFYUI_FAILED")
        return False


@overview_router.get("", response_model=IroningOverview)
async def get_ironing_overview(db: DbSession, current_user: CurrentUser) -> IroningOverview:
    """Which items are being ironed or have versions to choose from."""
    return IroningOverview(items=await IroningService(db, current_user.id).overview())


@overview_router.post(
    "/bulk",
    response_model=BulkIronResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def bulk_iron_items(
    request: BulkSelectionRequest, db: DbSession, current_user: CurrentUser
) -> BulkIronResponse:
    """Make versions of many photos, one item after another. Nothing is replaced: the user still
    chooses for each item. Versions that wait for that choice are kept."""
    item_service = ItemService(db)
    item_ids, next_cursor, has_more = await _resolve_bulk_item_ids(
        item_service, current_user.id, request, "iron"
    )
    service = IroningService(db, current_user.id)
    undecided = {k for k, state in (await service.overview()).items() if state != "failed"}
    result = BulkIronResponse(next_cursor=next_cursor, has_more=has_more)
    for item_id in dict.fromkeys(item_ids):
        item = await item_service.get_by_id(item_id, current_user.id)
        if item is None:
            result.failed += 1
            result.errors.append(f"Item {item_id} not found or not owned by user")
        elif item.is_archived or not item.image_path or not can_be_ironed(item.type):
            result.unsuitable += 1
        elif item_id in undecided:
            result.skipped += 1
        else:
            job_id, unused = await service.start(item)
            _delete_files(unused)
            if job_id is None:
                result.skipped += 1
            elif await _queue(service, item_id, job_id):
                result.queued += 1
            else:
                result.failed += 1
                result.errors.append(f"Failed to queue item {item_id}")
    return result


@router.get("", response_model=IronedVersions)
async def get_ironed_versions(
    item: OwnItem, db: DbSession, current_user: CurrentUser
) -> IronedVersions:
    return await _all(IroningService(db, current_user.id), item)


@router.post(
    "",
    response_model=IronedVersions,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def iron_item(
    item: OwnItem,
    db: DbSession,
    current_user: CurrentUser,
    request: IroningRequest | None = None,
) -> IronedVersions:
    """Make three new versions of the photo, in place of the last ones. Asking again while they
    are being made changes nothing."""
    refuse_archived(item)
    if not item.image_path:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "ITEM_HAS_NO_IMAGE", "Item has no image"
        )
    if not can_be_ironed(item.type):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST, "ITEM_NOT_IRONABLE", "Only clothes can be ironed"
        )
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    service = IroningService(db, current_user.id)
    job_id, unused = await service.start(item)
    _delete_files(unused)
    if job_id:
        await _queue(service, item.id, job_id, request)
    return await _all(service, item)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ironed_versions(item: OwnItem, db: DbSession, current_user: CurrentUser) -> None:
    """Keep the photo as it is. Also stops versions that are still being made."""
    _delete_files(await IroningService(db, current_user.id).delete(item.id))


@router.post("/{version_id}/use", response_model=ItemResponse)
async def use_ironed_version(
    version_id: UUID, item: OwnItem, db: DbSession, current_user: CurrentUser
) -> ItemResponse:
    """Show this version as the item's photo. The photo it replaces can be restored."""
    refuse_archived(item)
    service = IroningService(db, current_user.id)
    gone = CodedHTTPException(
        status.HTTP_404_NOT_FOUND, "IRONED_PHOTO_NOT_FOUND", "This version no longer exists"
    )
    version = next((v for v in await service.versions(item) if v.id == version_id), None)
    if version is None or not version.image_path:
        raise gone
    source, picture = version.source_path, version.image_path

    def use(paths: dict[str, str | None]) -> dict[str, str | bool | None]:
        if paths["image_path"] != source:
            raise gone
        photo = ImageService().use_picture(picture, source, paths["original_image_path"])
        return {**photo, "is_ironed": True}

    try:
        await rewrite_item_image(db, item, use)
    except ValueError as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "IMAGE_FILE_MISSING") from None
    # The response comes first: deleting expires nothing the client needs to see.
    response = ItemResponse.model_validate(item)
    _delete_files(await service.delete(item.id))
    return response
