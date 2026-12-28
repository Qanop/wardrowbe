"""Pictures of the user in new styles, made of clothes they do not own yet."""

import logging
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from arq import create_pool
from fastapi import APIRouter, Depends, status
from pydantic import AfterValidator, BaseModel

from app.api.try_on import CurrentUser, require_photo, require_try_on
from app.database import DbSession
from app.models.try_on import NewLook
from app.services.new_look_service import NewLookService
from app.services.new_looks import STYLES, Occasion
from app.services.preference_service import PreferenceService
from app.services.try_on_service import TryOnService
from app.utils.errors import CodedHTTPException
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_image_url
from app.utils.timezone import get_user_today
from app.workers.settings import get_redis_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/new-looks", tags=["New looks"])


def _known_style(value: str) -> str:
    if value not in STYLES:
        raise ValueError("Not one of the styles")
    return value


class NewLookPiece(BaseModel):
    type: str
    subtype: str | None
    color: str
    pattern: str


class LooksRequest(BaseModel):
    """What the user is looking for. Without anything, all styles for the weather may come."""

    occasion: Occasion | None = None
    style: Annotated[str, AfterValidator(_known_style)] | None = None


class NewLookResponse(BaseModel):
    id: UUID
    day: date
    style: str
    pieces: list[NewLookPiece]
    liked: bool
    # Whether a copy of the picture is on the inspo board.
    on_board: bool
    status: Literal["working", "ready", "failed"]
    image_url: str | None
    error_code: str | None


class NewLooksResponse(BaseModel):
    # Whether three looks are made every morning.
    daily: bool
    # The styles that can be asked for, by occasion.
    choices: dict[Occasion, list[str]]
    # Newest first.
    today: list[NewLookResponse]
    liked: list[NewLookResponse]


class DailyRequest(BaseModel):
    enabled: bool


class LikeRequest(BaseModel):
    liked: bool


def _response(look: NewLook, on_board: set[UUID]) -> NewLookResponse:
    if look.job_id:
        state = "working"
    else:
        state = "ready" if look.image_path else "failed"
    return NewLookResponse(
        id=look.id,
        day=look.day,
        style=look.style,
        pieces=[NewLookPiece.model_validate(piece) for piece in look.pieces],
        liked=look.liked,
        on_board=look.id in on_board,
        status=state,
        image_url=sign_image_url(look.image_path) if look.image_path else None,
        error_code=look.error_code,
    )


async def _all(service: NewLookService, day: date) -> NewLooksResponse:
    on_board = await service.on_board()
    return NewLooksResponse(
        daily=await service.is_daily(),
        choices=await service.choices(),
        today=[_response(look, on_board) for look in await service.looks(day)],
        liked=[_response(look, on_board) for look in await service.liked()],
    )


async def _queue(service: NewLookService, looks: list[NewLook]) -> None:
    if not looks:
        return
    jobs = [(look.id, look.job_id) for look in looks]
    try:
        redis = await create_pool(get_redis_settings())
    except Exception as e:
        logger.error("Could not reach Redis for new looks: %s", e)
        for look_id, job_id in jobs:
            await service.fail(look_id, job_id, "COMFYUI_FAILED")
        return
    try:
        await service.queue(redis, looks)
    finally:
        await redis.aclose()


def _require_found(found: bool) -> None:
    if not found:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "LOOK_NOT_FOUND", "Look not found")


@router.get("", response_model=NewLooksResponse)
async def get_new_looks(db: DbSession, current_user: CurrentUser) -> NewLooksResponse:
    return await _all(NewLookService(db, current_user.id), get_user_today(current_user))


@router.post(
    "",
    response_model=NewLooksResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_try_on)],
)
async def make_new_looks(
    db: DbSession, current_user: CurrentUser, body: LooksRequest | None = None
) -> NewLooksResponse:
    """Design three more looks and queue their pictures. Asking again while pictures are being
    made changes nothing."""
    await require_photo(TryOnService(db, current_user.id))
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    service = NewLookService(db, current_user.id)
    today = get_user_today(current_user)
    wanted = body or LooksRequest()
    looks = await service.design(current_user, today, occasion=wanted.occasion, style=wanted.style)
    await _queue(service, looks)
    return await _all(service, today)


@router.put("/daily", status_code=status.HTTP_204_NO_CONTENT)
async def set_daily(body: DailyRequest, db: DbSession, current_user: CurrentUser) -> None:
    """Switch the looks of every morning on or off."""
    if body.enabled:
        await require_try_on(db, current_user)
        await require_photo(TryOnService(db, current_user.id))
    preferences = await PreferenceService(db).get_or_create_preferences(current_user.id)
    preferences.daily_looks = body.enabled
    await db.commit()


@router.post(
    "/{look_id}/retry",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_try_on)],
)
async def retry_new_look(look_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Make the picture that failed once more."""
    await require_photo(TryOnService(db, current_user.id))
    await rate_limit_by_user(current_user.id, "try-on", max_requests=10, window_seconds=60)
    service = NewLookService(db, current_user.id)
    _require_found(await service.look(look_id) is not None)
    look = await service.retry(look_id)
    await _queue(service, [look] if look else [])


@router.post("/{look_id}/board", status_code=status.HTTP_204_NO_CONTENT)
async def put_new_look_on_board(look_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    """Save a copy of the picture on the inspo board, where it stays until it is deleted."""
    await rate_limit_by_user(current_user.id, "inspo-photo", max_requests=30, window_seconds=60)
    try:
        found = await NewLookService(db, current_user.id).put_on_board(look_id)
    except FileNotFoundError as e:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "IMAGE_NOT_FOUND", "Image not found"
        ) from e
    _require_found(found)


@router.patch("/{look_id}", status_code=status.HTTP_204_NO_CONTENT)
async def like_new_look(
    look_id: UUID, body: LikeRequest, db: DbSession, current_user: CurrentUser
) -> None:
    """Liked looks are kept, the others are deleted after a week."""
    _require_found(await NewLookService(db, current_user.id).like(look_id, body.liked))
