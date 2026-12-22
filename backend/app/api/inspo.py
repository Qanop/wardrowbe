"""The inspo board: photos of looks the user likes, what they own of them, and the wishlist.

Saving a photo never needs AI. Reading it is a separate step that can be repeated until it works.
"""

import asyncio
import logging
from dataclasses import asdict
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile, status
from pydantic import BaseModel, Field

from app.api.style import MirrorGarment, StyleItem
from app.config import get_settings
from app.database import DbSession
from app.models.inspo import InspoLook, WishlistItem
from app.models.item import ClothingItem
from app.models.user import User
from app.services.ai_service import AIDisabledError, AIService, require_internal_ai
from app.services.image_service import ImageService
from app.services.inspo_match import own_matches
from app.services.inspo_service import LOOK_EXAMPLE, InspoService, garments_of, look_prompt
from app.services.outfit_mirror import WornGarment, parse_reading
from app.services.preference_service import PreferenceService
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/inspo", tags=["Inspo"])

CurrentUser = Annotated[User, Depends(get_current_user)]


class LookSummary(BaseModel):
    id: UUID
    image_url: str
    created_at: datetime
    # None until the photo has been read.
    garment_count: int | None
    owned_count: int


class LooksResponse(BaseModel):
    looks: list[LookSummary]


class LookGarment(MirrorGarment):
    matches: list[StyleItem]
    on_wishlist: bool


class LookResponse(BaseModel):
    id: UUID
    image_url: str
    created_at: datetime
    # None until the photo has been read.
    garments: list[LookGarment] | None


class WishRequest(BaseModel):
    look_id: UUID
    # Position in the look's garments.
    garment: int = Field(ge=0)


class WishUpdate(BaseModel):
    done: bool


class WishResponse(MirrorGarment):
    id: UUID
    look_id: UUID | None
    done: bool
    matches: list[StyleItem]


class WishlistResponse(BaseModel):
    items: list[WishResponse]


def _matches(garment: WornGarment, items: list[ClothingItem]) -> list[StyleItem]:
    return [StyleItem.model_validate(item) for item in own_matches(garment, items)]


async def _look_or_404(service: InspoService, look_id: UUID) -> InspoLook:
    look = await service.look(look_id)
    if look is None:
        raise _look_not_found()
    return look


def _look_not_found() -> CodedHTTPException:
    return CodedHTTPException(status.HTTP_404_NOT_FOUND, "LOOK_NOT_FOUND", "Look not found")


async def _wish_or_404(service: InspoService, wish_id: UUID) -> WishlistItem:
    wish = await service.wish(wish_id)
    if wish is None:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "WISHLIST_ITEM_NOT_FOUND", "Wishlist item not found"
        )
    return wish


async def _look_response(service: InspoService, look: InspoLook) -> LookResponse:
    garments = None
    if look.garments is not None:
        items = await service.own_items()
        wished = await service.wished_garments(look.id)
        garments = [
            LookGarment(
                **asdict(garment), matches=_matches(garment, items), on_wishlist=position in wished
            )
            for position, garment in enumerate(garments_of(look))
        ]
    return LookResponse(
        id=look.id,
        image_url=sign_image_url(look.image_path),
        created_at=look.created_at,
        garments=garments,
    )


@router.get("/looks", response_model=LooksResponse)
async def list_looks(db: DbSession, current_user: CurrentUser) -> LooksResponse:
    service = InspoService(db, current_user.id)
    looks = await service.looks()
    items = await service.own_items() if looks else []
    return LooksResponse(
        looks=[
            LookSummary(
                id=look.id,
                image_url=sign_image_url(look.image_path),
                created_at=look.created_at,
                garment_count=None if look.garments is None else len(look.garments),
                owned_count=sum(bool(own_matches(g, items)) for g in garments_of(look)),
            )
            for look in looks
        ]
    )


@router.post("/looks", response_model=LookResponse, status_code=status.HTTP_201_CREATED)
async def add_look(
    db: DbSession, current_user: CurrentUser, image: UploadFile = File(...)
) -> LookResponse:
    """Save a photo of a look. Uses no AI."""
    await rate_limit_by_user(current_user.id, "inspo-photo", max_requests=30, window_seconds=60)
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
    service = InspoService(db, current_user.id)
    try:
        look = await service.add_look(path)
    except Exception:
        images.delete_images({"image_path": path})
        raise
    return await _look_response(service, look)


@router.get("/looks/{look_id}", response_model=LookResponse)
async def get_look(look_id: UUID, db: DbSession, current_user: CurrentUser) -> LookResponse:
    """A look with its garments, matched against the wardrobe as it is now."""
    service = InspoService(db, current_user.id)
    return await _look_response(service, await _look_or_404(service, look_id))


@router.post("/looks/{look_id}/read", response_model=LookResponse)
async def read_look(look_id: UUID, db: DbSession, current_user: CurrentUser) -> LookResponse:
    """Let the vision model list the garments. A look that was read already is left as it is."""
    service = InspoService(db, current_user.id)
    look = await _look_or_404(service, look_id)
    if look.garments is not None:
        return await _look_response(service, look)
    try:
        require_internal_ai("vision")
    except AIDisabledError as e:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "AI_VISION_DISABLED", "AI vision is disabled"
        ) from e
    # The same allowance as the outfit mirror, since both ask the vision model.
    await rate_limit_by_user(current_user.id, "style-photo", max_requests=10, window_seconds=60)
    try:
        photo = await asyncio.to_thread(ImageService().get_image_path(look.image_path).read_bytes)
    except FileNotFoundError as e:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found"
        ) from e

    preferences = await PreferenceService(db).get_preferences(current_user.id)
    ai = AIService(endpoints=preferences.ai_endpoints if preferences else None)
    try:
        reply = await ai.read_photo(photo, look_prompt(), "inspo look")
    except Exception as e:
        logger.error(f"AI inspo look failed: {e}")
        raise CodedHTTPException(
            status.HTTP_502_BAD_GATEWAY, "AI_UNREACHABLE", "The AI service could not be reached"
        ) from e

    garments = parse_reading(reply, LOOK_EXAMPLE).garments
    if not garments:
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "NO_CLOTHES_FOUND", "No clothes in the photo"
        )
    look = await service.save_reading(look_id, [asdict(garment) for garment in garments])
    if look is None:
        raise _look_not_found()
    return await _look_response(service, look)


@router.delete("/looks/{look_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_look(look_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Delete a look and its photo. Pieces it put on the wishlist stay there."""
    service = InspoService(db, current_user.id)
    look = await _look_or_404(service, look_id)
    await service.delete_look(look)
    ImageService().delete_images({"image_path": look.image_path})


def _wish_response(wish: WishlistItem, items: list[ClothingItem]) -> WishResponse:
    garment = WornGarment(wish.type, wish.color, wish.pattern, wish.formality, wish.fit)
    return WishResponse(
        **asdict(garment),
        id=wish.id,
        look_id=wish.look_id,
        done=wish.done_at is not None,
        matches=_matches(garment, items),
    )


@router.get("/wishlist", response_model=WishlistResponse)
async def get_wishlist(db: DbSession, current_user: CurrentUser) -> WishlistResponse:
    service = InspoService(db, current_user.id)
    wishes = await service.wishlist()
    items = await service.own_items() if wishes else []
    return WishlistResponse(items=[_wish_response(wish, items) for wish in wishes])


@router.post("/wishlist", status_code=status.HTTP_204_NO_CONTENT)
async def add_to_wishlist(body: WishRequest, db: DbSession, current_user: CurrentUser) -> None:
    service = InspoService(db, current_user.id)
    garments = garments_of(await _look_or_404(service, body.look_id))
    if body.garment >= len(garments):
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_INPUT", "The look has no such garment"
        )
    await service.wish_for(body.look_id, body.garment, garments[body.garment])


@router.patch("/wishlist/{wish_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_wish(
    wish_id: UUID, body: WishUpdate, db: DbSession, current_user: CurrentUser
) -> None:
    service = InspoService(db, current_user.id)
    await service.set_done(await _wish_or_404(service, wish_id), body.done)


@router.delete("/wishlist/{wish_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_wish(wish_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    service = InspoService(db, current_user.id)
    await service.remove_wish(await _wish_or_404(service, wish_id))
