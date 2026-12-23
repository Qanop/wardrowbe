"""Style advice: the outfit mirror, seasonal colours and the wardrobe review.

The mirror's photo is read once by the vision model and never stored.
"""

import asyncio
import logging
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy import select

from app.config import get_settings
from app.database import DbSession
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.user import User
from app.schemas.outfit import Occasion
from app.services.ai_service import AIDisabledError, AIService, require_internal_ai
from app.services.color_season import (
    ColorSeason,
    rank_seasons,
    season_from_stored,
    traits_from_stored,
)
from app.services.dislikes import DislikeService
from app.services.image_service import ImageService
from app.services.item_scorer import season_for_user
from app.services.item_service import ItemService
from app.services.outfit_mirror import (
    Finding,
    WornGarment,
    mirror_prompt,
    parse_reading,
    review_outfit,
)
from app.services.preference_service import PreferenceService
from app.services.shuffle import shuffle_outfit
from app.services.wardrobe_review import DORMANT_DAYS, review_wardrobe
from app.utils.answer_format import MIRROR
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException, http_error
from app.utils.garment_vocabulary import ITEM_ROLE
from app.utils.gpu_turn import GPUBusyError
from app.utils.rate_limit import rate_limit_by_user
from app.utils.signed_urls import sign_optional
from app.utils.timezone import get_user_today
from app.utils.uploads import UploadTooLargeError, read_upload_within_limit

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/style", tags=["Style"])

MAX_MATCHES_LISTED = 12

CurrentUser = Annotated[User, Depends(get_current_user)]


class StyleItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str | None
    type: str
    primary_color: str | None
    wear_count: int
    last_worn_at: date | None
    thumbnail_path: str | None

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return sign_optional(self.thumbnail_path)


class ColorTraitsBody(BaseModel):
    undertone: Literal["cool", "neutral", "warm"]
    depth: Literal["light", "medium", "deep"]
    clarity: Literal["soft", "medium", "bright"]


class ColorProfileResponse(BaseModel):
    traits: ColorTraitsBody
    season: str
    # The next closest season, since people between two seasons are common.
    runner_up: str
    palette: list[str]
    best: list[str]
    avoid: list[str]


class ColorMatchGroup(BaseModel):
    total: int
    items: list[StyleItem]


class ColorsResponse(BaseModel):
    profile: ColorProfileResponse | None
    best_items: ColorMatchGroup
    avoid_items: ColorMatchGroup
    neutral_total: int


class MirrorGarment(BaseModel):
    type: str
    color: str | None
    pattern: str | None
    formality: str | None
    fit: str | None


class MirrorFinding(BaseModel):
    code: str
    tone: Literal["works", "improve"]
    # Positions in `garments`.
    garments: list[int]
    swaps: list[StyleItem]


class StyleCheckRequest(BaseModel):
    items: list[UUID] = Field(min_length=2, max_length=20)
    occasion: Occasion | None = None


class StyleCheckResponse(BaseModel):
    # `garments` in a finding are positions in the request's `items`.
    findings: list[MirrorFinding]


class ShuffleRequest(BaseModel):
    # Pieces that stay.
    locked: list[UUID] = Field(default_factory=list, max_length=20)
    # The outfit on screen, which should not come again.
    shown: list[UUID] = Field(default_factory=list, max_length=20)
    occasion: Occasion | None = None


class ShuffleResponse(BaseModel):
    items: list[StyleItem]


class MirrorResponse(BaseModel):
    garments: list[MirrorGarment]
    findings: list[MirrorFinding]
    comment: str | None


class GapResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    severity: Literal["high", "medium", "low"]
    regions: list[str]
    occasion: str | None
    season: str | None


class RetireGroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    total: int
    items: list[StyleItem]


class WardrobeReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_count: int
    enough_items: bool
    enough_wear_logged: bool
    gaps: list[GapResponse]
    retire: list[RetireGroupResponse]
    missing_colors: list[str]


async def _preferences(db: DbSession, user: User) -> UserPreference | None:
    return await PreferenceService(db).get_preferences(user.id)


async def _ready_items(db: DbSession, user: User) -> list[ClothingItem]:
    result = await db.execute(
        select(ClothingItem)
        .where(
            ClothingItem.user_id == user.id,
            ClothingItem.status == ItemStatus.ready,
            ClothingItem.is_archived.is_(False),
        )
        .order_by(ClothingItem.created_at, ClothingItem.id)
    )
    return list(result.scalars().all())


async def _read_photo(
    image: UploadFile,
    user: User,
    ai_endpoints: list[dict] | None,
    prompt: str,
    task_name: str,
    answer_schema: dict,
) -> str:
    try:
        require_internal_ai("vision")
    except AIDisabledError as e:
        raise CodedHTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "AI_VISION_DISABLED", "AI vision is disabled"
        ) from e
    await rate_limit_by_user(user.id, "style-photo", max_requests=10, window_seconds=60)
    try:
        content = await read_upload_within_limit(image, settings.max_upload_size_mb)
    except UploadTooLargeError as e:
        raise http_error(status.HTTP_413_CONTENT_TOO_LARGE, e, "IMAGE_TOO_LARGE") from None
    try:
        photo = await asyncio.to_thread(
            ImageService().upright_jpeg, content, image.content_type or ""
        )
    except ValueError as e:
        raise http_error(status.HTTP_400_BAD_REQUEST, e, "INVALID_IMAGE") from None
    try:
        return await AIService(endpoints=ai_endpoints).read_photo(
            photo, prompt, task_name, answer_schema
        )
    except GPUBusyError:
        raise
    except Exception as e:
        logger.error(f"AI {task_name} failed: {e}")
        raise CodedHTTPException(
            status.HTTP_502_BAD_GATEWAY, "AI_UNREACHABLE", "The AI service could not be reached"
        ) from e


def _color_profile(preferences: UserPreference | None) -> ColorProfileResponse | None:
    traits = traits_from_stored(preferences.color_profile) if preferences else None
    if traits is None:
        return None
    season, runner_up = rank_seasons(traits)[:2]
    return ColorProfileResponse(
        traits=ColorTraitsBody(
            undertone=traits.undertone, depth=traits.depth, clarity=traits.clarity
        ),
        season=season.id,
        runner_up=runner_up.id,
        palette=list(season.palette),
        best=list(season.best),
        avoid=list(season.avoid),
    )


def _match_group(items: list[ClothingItem]) -> ColorMatchGroup:
    return ColorMatchGroup(
        total=len(items),
        items=[StyleItem.model_validate(item) for item in items[:MAX_MATCHES_LISTED]],
    )


async def _colors_response(
    db: DbSession, user: User, preferences: UserPreference | None
) -> ColorsResponse:
    profile = _color_profile(preferences)
    groups: dict[str | None, list[ClothingItem]] = {"best": [], "avoid": [], "neutral": []}
    season: ColorSeason | None = season_from_stored(preferences.color_profile) if profile else None
    if season:
        for item in await _ready_items(db, user):
            groups.setdefault(season.match(item.primary_color), []).append(item)
    return ColorsResponse(
        profile=profile,
        best_items=_match_group(groups["best"]),
        avoid_items=_match_group(groups["avoid"]),
        neutral_total=len(groups["neutral"]),
    )


@router.get("/colors", response_model=ColorsResponse)
async def get_colors(db: DbSession, current_user: CurrentUser) -> ColorsResponse:
    """The saved seasonal colour profile and how the wardrobe matches it."""
    return await _colors_response(db, current_user, await _preferences(db, current_user))


@router.put("/colors", response_model=ColorsResponse)
async def save_colors(
    body: ColorTraitsBody, db: DbSession, current_user: CurrentUser
) -> ColorsResponse:
    """Save the user's colouring; the season follows from it."""
    preferences = await PreferenceService(db).set_color_profile(current_user.id, body.model_dump())
    return await _colors_response(db, current_user, preferences)


@router.delete("/colors", status_code=status.HTTP_204_NO_CONTENT)
async def delete_colors(db: DbSession, current_user: CurrentUser) -> None:
    await PreferenceService(db).set_color_profile(current_user.id, None)


@router.post("/colors/apply", status_code=status.HTTP_204_NO_CONTENT)
async def apply_colors(db: DbSession, current_user: CurrentUser) -> None:
    """Add the season's colours to the preferences that outfit suggestions use."""
    preferences = await _preferences(db, current_user)
    season = season_from_stored(preferences.color_profile) if preferences else None
    if season is None:
        raise CodedHTTPException(
            status.HTTP_409_CONFLICT, "COLOR_PROFILE_MISSING", "No colour profile saved"
        )
    await PreferenceService(db).add_season_colors(current_user.id, season.best, season.avoid)


async def wearable_items(
    db: DbSession, user: User, preferences: UserPreference | None
) -> list[ClothingItem]:
    """What may be offered as a swap: ready, clean, at hand and not set to never be suggested."""
    today = get_user_today(user)
    never_suggest = set(preferences.excluded_item_ids or []) if preferences else set()
    return [
        item
        for item in await _ready_items(db, user)
        if not item.needs_wash and not item.is_away(today) and item.id not in never_suggest
    ]


def _finding_response(finding: Finding, positions: list[int]) -> MirrorFinding:
    return MirrorFinding(
        code=finding.code,
        tone=finding.tone,
        garments=[positions[i] for i in finding.garments],
        swaps=[StyleItem.model_validate(item) for item in finding.swaps],
    )


@router.post("/check", response_model=StyleCheckResponse)
async def check_outfit(
    body: StyleCheckRequest, db: DbSession, current_user: CurrentUser
) -> StyleCheckResponse:
    """The mirror's verdict on an outfit made of the user's own items. Uses no AI."""
    preferences = await _preferences(db, current_user)
    result = await db.execute(
        select(ClothingItem).where(
            ClothingItem.id.in_(body.items), ClothingItem.user_id == current_user.id
        )
    )
    owned = {item.id: item for item in result.scalars()}
    if owned.keys() != set(body.items):
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "ITEMS_NOT_FOUND", "One or more items were not found"
        )
    # An item whose type is not known yet cannot be judged.
    judged = [(n, owned[i]) for n, i in enumerate(body.items) if owned[i].type in ITEM_ROLE]
    findings = review_outfit(
        [WornGarment.from_item(item) for _, item in judged],
        [
            item
            for item in await wearable_items(db, current_user, preferences)
            if item.id not in owned
        ],
        occasion=body.occasion,
        season=season_from_stored(preferences.color_profile) if preferences else None,
    )
    positions = [n for n, _ in judged]
    return StyleCheckResponse(findings=[_finding_response(f, positions) for f in findings])


@router.post("/shuffle", response_model=ShuffleResponse)
async def shuffle(
    body: ShuffleRequest, db: DbSession, current_user: CurrentUser
) -> ShuffleResponse:
    """A random outfit from the user's clothes around the locked pieces. Uses no AI."""
    preferences = await _preferences(db, current_user)
    owned = {item.id: item for item in await _ready_items(db, current_user)}
    if not owned.keys() >= set(body.locked):
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "ITEMS_NOT_FOUND", "One or more items were not found"
        )
    service = DislikeService(db, current_user.id)
    dislikes = await (service.for_occasion(body.occasion) if body.occasion else service.named())
    outfit = await asyncio.to_thread(
        shuffle_outfit,
        await wearable_items(db, current_user, preferences),
        [owned[item_id] for item_id in dict.fromkeys(body.locked)],
        occasion=body.occasion,
        season=season_for_user(current_user, get_user_today(current_user)),
        dislikes=dislikes,
        shown=body.shown,
    )
    return ShuffleResponse(items=[StyleItem.model_validate(item) for item in outfit])


@router.post("/mirror", response_model=MirrorResponse)
async def outfit_mirror(
    db: DbSession,
    current_user: CurrentUser,
    image: UploadFile = File(...),
    occasion: Annotated[Occasion | None, Form()] = None,
) -> MirrorResponse:
    """Review a photo of the user in an outfit, with swaps from their own wardrobe."""
    preferences = await _preferences(db, current_user)
    reply = await _read_photo(
        image,
        current_user,
        preferences.ai_endpoints if preferences else None,
        mirror_prompt(current_user.locale),
        "outfit mirror",
        MIRROR,
    )
    reading = parse_reading(reply)
    if not reading.garments:
        raise CodedHTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "NO_OUTFIT_FOUND", "No outfit in the photo"
        )

    findings = review_outfit(
        reading.garments,
        await wearable_items(db, current_user, preferences),
        occasion=occasion,
        season=season_from_stored(preferences.color_profile) if preferences else None,
    )
    return MirrorResponse(
        garments=[
            MirrorGarment(
                type=g.type, color=g.color, pattern=g.pattern, formality=g.formality, fit=g.fit
            )
            for g in reading.garments
        ],
        findings=[_finding_response(f, list(range(len(reading.garments)))) for f in findings],
        comment=reading.comment,
    )


@router.get("/wardrobe-review", response_model=WardrobeReviewResponse)
async def get_wardrobe_review(db: DbSession, current_user: CurrentUser) -> WardrobeReviewResponse:
    """What the wardrobe lacks and what has stopped being worn. Uses no AI."""
    preferences = await _preferences(db, current_user)
    today = get_user_today(current_user)
    review = review_wardrobe(
        await _ready_items(db, current_user),
        today=today,
        worn_days=await ItemService(db).worn_days(
            current_user.id, today - timedelta(days=DORMANT_DAYS)
        ),
        season=season_from_stored(preferences.color_profile) if preferences else None,
    )
    return WardrobeReviewResponse.model_validate(review)
