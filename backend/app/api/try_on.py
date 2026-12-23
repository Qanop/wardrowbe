"""Pictures of the user in one of their outfits, made by a ComfyUI of the user or operator."""

import asyncio
import logging
from typing import Annotated, Literal
from uuid import UUID, uuid4

from arq import create_pool
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel

from app.config import get_settings
from app.database import DbSession
from app.models.try_on import TryOnPicture
from app.models.user import User
from app.services.image_service import ImageService
from app.services.try_on_service import TryOnService
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit
from app.workers.queues import TAGGING_QUEUE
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


class MakePictureRequest(BaseModel):
    pose: Literal["photo", "pocket", "hips", "walking", "sitting", "back"] = "photo"


async def _require_try_on(db: DbSession, current_user: CurrentUser) -> None:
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


async def _require_outfit(service: TryOnService, outfit_id: UUID) -> None:
    if not await service.owns_outfit(outfit_id):
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "OUTFIT_NOT_FOUND", "Outfit not found")


@router.get("/photo", response_model=PhotoResponse)
async def get_photo(db: DbSession, current_user: CurrentUser) -> PhotoResponse:
    service = TryOnService(db, current_user.id)
    return PhotoResponse(
        enabled=await service.server() is not None, image_url=_url(await service.photo_path())
    )


@router.post("/photo", response_model=PhotoResponse, dependencies=[Depends(_require_try_on)])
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
    dependencies=[Depends(_require_try_on)],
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
    if await service.photo_path() is None:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "TRY_ON_NEEDS_PHOTO", "Add a photo of yourself first"
        )
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    job_id = f"try-on-{uuid4()}"
    if await service.request(outfit_id, job_id):
        try:
            redis = await create_pool(get_redis_settings())
            try:
                await redis.enqueue_job(
                    "make_try_on_picture",
                    str(current_user.id),
                    str(outfit_id),
                    body.pose if body else "photo",
                    _job_id=job_id,
                    _queue_name=TAGGING_QUEUE,
                )
            finally:
                await redis.aclose()
        except Exception as e:
            logger.error("Could not queue a try-on picture: %s", e)
            await service.fail(outfit_id, job_id, "COMFYUI_FAILED")
            raise CodedHTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "COMFYUI_FAILED",
                "The picture could not be queued",
            ) from e
    return _picture_response(await service.picture(outfit_id))


@router.delete("/outfits/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_picture(outfit_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Delete an outfit's picture, or drop the one being made."""
    path = await TryOnService(db, current_user.id).delete_picture(outfit_id)
    ImageService().delete_images({"image_path": path})
