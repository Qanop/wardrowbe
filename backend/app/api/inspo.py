"""The inspo board: photos of looks the user likes, what they own of them, and the wishlist.

Saving a photo never needs AI. Reading it is a separate step that can be repeated until it works.
"""

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile, status
from pydantic import AfterValidator, BaseModel, Field

from app.api.style import MirrorGarment, StyleItem, _read_photo
from app.config import get_settings
from app.database import DbSession
from app.models.inspo import InspoLook, WishlistItem
from app.models.item import ClothingItem
from app.models.user import User
from app.services.ai_service import AIDisabledError, AIService, require_internal_ai
from app.services.buy_check import new_outfits
from app.services.color_season import season_from_stored
from app.services.image_service import ImageService
from app.services.inspo_match import own_matches
from app.services.inspo_service import LOOK_EXAMPLE, InspoService, garments_of, look_prompt
from app.services.outfit_mirror import WornGarment, parse_reading
from app.services.preference_service import PreferenceService
from app.utils.answer_format import LOOK
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.garment_vocabulary import COLORS, FORMALITY, ITEM_ROLE, PATTERNS
from app.utils.gpu_turn import GPUBusyError
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/inspo", tags=["Inspo"])

CurrentUser = Annotated[User, Depends(get_current_user)]


def _word_in(vocabulary: Iterable[str]) -> AfterValidator:
    words = frozenset(vocabulary)

    def check(value: str) -> str:
        if value not in words:
            raise ValueError("Not in the garment vocabulary")
        return value

    return AfterValidator(check)


GarmentType = Annotated[str, _word_in(ITEM_ROLE)]
GarmentColor = Annotated[str, _word_in(COLORS)]
Pattern = Annotated[str, _word_in(PATTERNS)]
Formality = Annotated[str, _word_in(FORMALITY)]


class LookSummary(BaseModel):
    id: UUID
    image_url: str
    created_at: datetime
    # Set for a picture of the user in a new look, see services/new_looks.py.
    style: str | None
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
    # Set for a picture of the user in a new look, see services/new_looks.py.
    style: str | None
    # None until the photo has been read.
    garments: list[LookGarment] | None


class Piece(BaseModel):
    """A piece described by hand, in the words of the garment vocabulary."""

    type: GarmentType
    color: GarmentColor
    pattern: Pattern | None = None
    formality: Formality | None = None

    def garment(self) -> WornGarment:
        return WornGarment(self.type, self.color, self.pattern, self.formality)


class WishRequest(BaseModel):
    look_id: UUID
    # Position in the look's garments.
    garment: int = Field(ge=0)


class BuyCheckResponse(BaseModel):
    matches: list[StyleItem]
    # None for a kind of piece the outfit rules do not judge, such as a belt.
    outfit_total: int | None
    # The owned pieces of a few of those outfits.
    outfits: list[list[StyleItem]]
    palette: Literal["best", "avoid"] | None


class PhotoGarments(BaseModel):
    garments: list[MirrorGarment]


class WishUpdate(BaseModel):
    done: bool


class WishResponse(MirrorGarment):
    id: UUID
    look_id: UUID | None
    done: bool
    matches: list[StyleItem]
    # Only worked out for pieces still wanted.
    outfit_total: int | None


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
        style=look.style,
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
                style=look.style,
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
        reply = await ai.read_photo(photo, look_prompt(), "inspo look", LOOK)
    except GPUBusyError:
        raise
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
    outfits = None if wish.done_at else new_outfits(garment, items)
    return WishResponse(
        **asdict(garment),
        id=wish.id,
        look_id=wish.look_id,
        done=wish.done_at is not None,
        matches=_matches(garment, items),
        outfit_total=outfits.total if outfits else None,
    )


@router.get("/wishlist", response_model=WishlistResponse)
async def get_wishlist(db: DbSession, current_user: CurrentUser) -> WishlistResponse:
    service = InspoService(db, current_user.id)
    wishes = await service.wishlist()
    items = await service.own_items() if wishes else []
    return WishlistResponse(
        items=await asyncio.to_thread(lambda: [_wish_response(wish, items) for wish in wishes])
    )


@router.post("/wishlist", status_code=status.HTTP_204_NO_CONTENT)
async def add_to_wishlist(body: WishRequest, db: DbSession, current_user: CurrentUser) -> None:
    service = InspoService(db, current_user.id)
    garments = garments_of(await _look_or_404(service, body.look_id))
    if body.garment >= len(garments):
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_INPUT", "The look has no such garment"
        )
    await service.wish_for(body.look_id, body.garment, garments[body.garment])


@router.post("/wishlist/pieces", status_code=status.HTTP_204_NO_CONTENT)
async def add_piece_to_wishlist(body: Piece, db: DbSession, current_user: CurrentUser) -> None:
    await InspoService(db, current_user.id).wish_for_piece(body.garment())


@router.post("/buy-check", response_model=BuyCheckResponse)
async def buy_check(body: Piece, db: DbSession, current_user: CurrentUser) -> BuyCheckResponse:
    """What a piece the user might buy adds: similar ones they own and new outfits. Uses no AI."""
    garment = body.garment()
    items = await InspoService(db, current_user.id).own_items()
    preferences = await PreferenceService(db).get_preferences(current_user.id)
    season = season_from_stored(preferences.color_profile) if preferences else None
    match = season.match(garment.color) if season else None
    outfits = await asyncio.to_thread(new_outfits, garment, items)
    return BuyCheckResponse(
        matches=_matches(garment, items),
        outfit_total=outfits.total if outfits else None,
        outfits=[
            [StyleItem.model_validate(item) for item in outfit]
            for outfit in (outfits.examples if outfits else [])
        ],
        palette=match if match in ("best", "avoid") else None,
    )


@router.post("/buy-check/photo", response_model=PhotoGarments)
async def read_piece_photo(
    db: DbSession, current_user: CurrentUser, image: UploadFile = File(...)
) -> PhotoGarments:
    """What the vision model sees in a photo from the shop, to fill in the form. Not stored."""
    preferences = await PreferenceService(db).get_preferences(current_user.id)
    reply = await _read_photo(
        image,
        current_user,
        preferences.ai_endpoints if preferences else None,
        look_prompt(),
        "buy check photo",
        LOOK,
    )
    garments = parse_reading(reply, LOOK_EXAMPLE).garments
    if not garments:
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "NO_CLOTHES_FOUND", "No clothes in the photo"
        )
    return PhotoGarments(garments=[MirrorGarment(**asdict(garment)) for garment in garments])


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
