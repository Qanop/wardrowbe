"""Pictures of the user in one of their outfits, made by a ComfyUI of the user or operator."""

import asyncio
import logging
from contextlib import suppress
from typing import Annotated, Literal
from uuid import UUID

from arq import create_pool
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel

from app.api.style import StyleItem, wearable_items
from app.config import get_settings
from app.database import DbSession
from app.models.try_on import TryOnPicture
from app.models.user import User
from app.services.image_service import ImageService
from app.services.improve import owned_ids
from app.services.preference_service import PreferenceService
from app.services.try_on_service import TryOnService
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)
settings = get_settings()

CurrentUser = Annotated[User, Depends(get_current_user)]


class PhotoResponse(BaseModel):
    enabled: bool
    image_url: str | None


class PictureResponse(BaseModel):
    status: Literal["none", "working", "ready", "failed"]
    # Also set while a new picture is being made or after it failed: the last good one.
    image_url: str | None = None
    error_code: str | None = None


class AccessoryIdea(BaseModel):
    type: str
    color: str


class Changes(BaseModel):
    """What the improved picture adds to the outfit."""

    owned: list[StyleItem]
    # Accessories the user could buy.
    ideas: list[AccessoryIdea]
    wear: str | None
    pose: str


class ImprovedResponse(PictureResponse):
    changes: Changes | None = None


class MakePictureRequest(BaseModel):
    pose: Literal["photo", "pocket", "hips", "walking", "sitting", "back"] = "photo"


async def require_try_on(db: DbSession, current_user: CurrentUser) -> None:
    if await TryOnService(db, current_user.id).server() is None:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "TRY_ON_DISABLED", "Try-on is not set up"
        )


router = APIRouter(prefix="/try-on", tags=["Try-on"])


def _url(path: str | None) -> str | None:
    return sign_image_url(path) if path else None


def _picture_response(picture: TryOnPicture | None) -> PictureResponse:
    if picture is None:
        return PictureResponse(status="none")
    if picture.job_id:
        state = "working"
    else:
        state = "failed" if picture.error_code else "ready"
    return PictureResponse(
        status=state, image_url=_url(picture.image_path), error_code=picture.error_code
    )


async def _queue(
    service: TryOnService, outfit_id: UUID, kind: str, pose: str, changes: dict | None = None
) -> None:
    """Have the worker make the picture, unless it is already at it."""
    try:
        redis = await create_pool(get_redis_settings())
        try:
            queued = await service.queue(redis, outfit_id, kind, pose, changes)
        finally:
            await redis.aclose()
    except Exception as e:
        logger.error("Could not reach Redis for a try-on picture: %s", e)
        queued = False
    if not queued:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "COMFYUI_FAILED",
            "The picture could not be queued",
        )


async def remake_picture(db: DbSession, user_id: UUID, outfit_id: UUID) -> None:
    """After the outfit changed: its pictures show the old clothes. Another is made if there was
    one, and the change stands whether or not that works."""
    service = TryOnService(db, user_id)
    had_one = await service.picture(outfit_id) is not None
    paths = [await service.delete_picture(outfit_id, kind) for kind in ("plain", "improved")]
    ImageService().delete_images(dict(enumerate(path for path in paths if path)))
    if had_one and await service.server() and await service.photo_path():
        with suppress(CodedHTTPException):
            await _queue(service, outfit_id, "plain", "photo")


async def _improved_response(service: TryOnService, outfit_id: UUID) -> ImprovedResponse:
    picture = await service.picture(outfit_id, "improved")
    changes = picture.changes if picture else None
    return ImprovedResponse(
        **_picture_response(picture).model_dump(),
        changes=Changes(
            owned=[
                StyleItem.model_validate(item)
                for item in await service.own_items(owned_ids(changes))
            ],
            ideas=changes["ideas"],
            wear=changes["wear"],
            pose=changes["pose"],
        )
        if changes
        else None,
    )


async def require_photo(service: TryOnService) -> None:
    if await service.photo_path() is None:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "TRY_ON_NEEDS_PHOTO", "Add a photo of yourself first"
        )


async def _require_outfit(service: TryOnService, outfit_id: UUID) -> None:
    if not await service.owns_outfit(outfit_id):
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found")


@router.get("/photo", response_model=PhotoResponse)
async def get_photo(db: DbSession, current_user: CurrentUser) -> PhotoResponse:
    service = TryOnService(db, current_user.id)
    return PhotoResponse(
        enabled=await service.server() is not None, image_url=_url(await service.photo_path())
    )


@router.post("/photo", response_model=PhotoResponse, dependencies=[Depends(require_try_on)])
async def set_photo(
    db: DbSession,
    current_user: CurrentUser,
    image: UploadFile = File(...),
    own_adult_photo: bool = Form(False),
) -> PhotoResponse:
    """Keep a photo of the user. They must confirm that it shows them and that they are an adult."""
    if not own_adult_photo:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "TRY_ON_NOT_CONFIRMED",
            "Confirm that the photo shows you and that you are an adult",
        )
    await rate_limit_by_user(current_user.id, "try-on-photo", max_requests=10, window_seconds=60)
    try:
        content = await read_upload_within_limit(image, settings.max_upload_size_mb)
    except UploadTooLargeError as e:
        raise http_error(status.HTTP_413_CONTENT_TOO_LARGE, e, "IMAGE_TOO_LARGE") from None
    images = ImageService()
    try:
        path = await asyncio.to_thread(
            images.store_owner_only, current_user.id, content, image.content_type or ""
        )
    except ValueError as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INVALID_IMAGE") from None
    try:
        old = await TryOnService(db, current_user.id).set_photo(path)
    except Exception:
        images.delete_images({"image_path": path})
        raise
    images.delete_images({"image_path": old})
    return PhotoResponse(enabled=True, image_url=_url(path))


@router.delete("/photo", status_code=status.HTTP_204_NO_CONTENT)
async def delete_photo(db: DbSession, current_user: CurrentUser) -> None:
    """Delete the photo and all pictures made from it. Works when try-on is switched off too."""
    paths = await TryOnService(db, current_user.id).forget()
    ImageService().delete_images(dict(enumerate(paths)))


@router.get("/outfits/{outfit_id}", response_model=PictureResponse)
async def get_picture(outfit_id: UUID, db: DbSession, current_user: CurrentUser) -> PictureResponse:
    service = TryOnService(db, current_user.id)
    await _require_outfit(service, outfit_id)
    return _picture_response(await service.picture(outfit_id))


@router.post(
    "/outfits/{outfit_id}",
    response_model=PictureResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def make_picture(
    outfit_id: UUID,
    db: DbSession,
    current_user: CurrentUser,
    body: MakePictureRequest | None = None,
) -> PictureResponse:
    """Queue a picture of the user in this outfit. Asking again while it is made changes nothing."""
    service = TryOnService(db, current_user.id)
    await _require_outfit(service, outfit_id)
    await require_photo(service)
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    await _queue(service, outfit_id, "plain", body.pose if body else "photo")
    return _picture_response(await service.picture(outfit_id))


@router.delete("/outfits/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_picture(outfit_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Delete an outfit's picture, or drop the one being made."""
    path = await TryOnService(db, current_user.id).delete_picture(outfit_id)
    ImageService().delete_images({"image_path": path})


@router.get("/outfits/{outfit_id}/improved", response_model=ImprovedResponse)
async def get_improved(
    outfit_id: UUID, db: DbSession, current_user: CurrentUser
) -> ImprovedResponse:
    service = TryOnService(db, current_user.id)
    await _require_outfit(service, outfit_id)
    return await _improved_response(service, outfit_id)


@router.post(
    "/outfits/{outfit_id}/improved",
    response_model=ImprovedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def improve_outfit(
    outfit_id: UUID, db: DbSession, current_user: CurrentUser
) -> ImprovedResponse:
    """Queue a picture of this outfit with a random idea: accessories, another way to wear it or
    another pose. Asking again gives another idea. The outfit itself does not change."""
    service = TryOnService(db, current_user.id)
    await _require_outfit(service, outfit_id)
    await require_photo(service)
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    preferences = await PreferenceService(db).get_preferences(current_user.id)
    wardrobe = await wearable_items(db, current_user, preferences)
    changes = await service.improvement(outfit_id, wardrobe)
    await _queue(service, outfit_id, "improved", changes["pose"], changes)
    return await _improved_response(service, outfit_id)


@router.delete("/outfits/{outfit_id}/improved", status_code=status.HTTP_204_NO_CONTENT)
async def delete_improved(outfit_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    path = await TryOnService(db, current_user.id).delete_picture(outfit_id, "improved")
    ImageService().delete_images({"image_path": path})
