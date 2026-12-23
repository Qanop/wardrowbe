"""Learning system API endpoints."""

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.database import DbSession
from app.models.item import ClothingItem
from app.models.learning import StyleInsight, UserLearningProfile
from app.models.user import User
from app.services.dislikes import DislikeService
from app.services.learning_service import (
    LearningService,
    insight_message,
    score_interpretation,
)
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.signed_urls import sign_optional
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/learning", tags=["Learning"])


# Response schemas
class LearnedColorScore(BaseModel):
    """Color preference score."""

    color: str
    score: float
    # English label kept for older clients; interpretation_key picks the translated one.
    interpretation: str
    interpretation_key: str | None = None


class LearnedStyleScore(BaseModel):
    """Style preference score."""

    style: str
    score: float


class OccasionPattern(BaseModel):
    """Learned occasion pattern."""

    occasion: str
    preferred_colors: list[str]
    success_rate: float


class WeatherPreference(BaseModel):
    """Learned weather preference."""

    weather_type: str  # cold, cool, mild, hot
    preferred_layers: float
    success_rate: float


class LearningProfileResponse(BaseModel):
    """User's learning profile."""

    has_learning_data: bool
    feedback_count: int
    outfits_rated: int
    overall_acceptance_rate: float | None = None
    average_rating: float | None = None
    average_comfort_rating: float | None = None
    average_style_rating: float | None = None
    color_preferences: list[LearnedColorScore]
    style_preferences: list[LearnedStyleScore]
    occasion_patterns: list[OccasionPattern]
    weather_preferences: list[WeatherPreference]
    last_computed_at: datetime | None = None


class ItemPairResponse(BaseModel):
    """Item pair that works well together."""

    item1: dict
    item2: dict
    compatibility_score: float
    times_paired: int
    times_accepted: int


class InsightResponse(BaseModel):
    """Style insight."""

    id: UUID
    category: str
    insight_type: str
    title: str
    description: str
    confidence: float
    created_at: datetime
    # title and description are English; newer clients render message_key instead.
    message_key: str | None = None
    message_params: dict = {}


def _insight_response(insight: StyleInsight) -> InsightResponse:
    message_key, message_params = insight_message(insight)
    return InsightResponse(
        id=insight.id,
        category=insight.category,
        insight_type=insight.insight_type,
        title=insight.title,
        description=insight.description,
        confidence=float(insight.confidence),
        created_at=insight.created_at,
        message_key=message_key,
        message_params=message_params,
    )


class LearningInsightsResponse(BaseModel):
    """Learning insights response."""

    profile: LearningProfileResponse
    best_pairs: list[ItemPairResponse]
    insights: list[InsightResponse]
    preference_suggestions: dict


class DislikedItem(BaseModel):
    id: UUID
    type: str
    name: str | None
    primary_color: str | None
    thumbnail_url: str | None


class DislikesResponse(BaseModel):
    """What the user named when dismissing outfits, as long as it still counts."""

    pieces: list[DislikedItem]
    pairs: list[list[DislikedItem]]


class ForgetRequest(BaseModel):
    # One id for a piece, two for a combination.
    item_ids: list[UUID] = Field(min_length=1, max_length=2)


_INTERPRETATION_EN = {
    "stronglyLiked": "strongly liked",
    "liked": "liked",
    "neutral": "neutral",
    "disliked": "disliked",
    "stronglyDisliked": "strongly disliked",
}


def _color_score(color: str, score: float) -> LearnedColorScore:
    key = score_interpretation(score)
    return LearnedColorScore(
        color=color, score=score, interpretation=_INTERPRETATION_EN[key], interpretation_key=key
    )


def _profile_response(profile: UserLearningProfile | None) -> LearningProfileResponse:
    if profile is None:
        return LearningProfileResponse(
            has_learning_data=False,
            feedback_count=0,
            outfits_rated=0,
            color_preferences=[],
            style_preferences=[],
            occasion_patterns=[],
            weather_preferences=[],
        )

    has_data = profile.last_computed_at is not None
    color_scores = profile.color_scores if has_data else {}
    style_scores = profile.style_scores if has_data else {}
    occasion_patterns = profile.occasion_patterns if has_data else {}
    weather_preferences = profile.weather_preferences if has_data else {}

    return LearningProfileResponse(
        has_learning_data=has_data,
        feedback_count=profile.feedback_count,
        outfits_rated=profile.outfits_rated,
        overall_acceptance_rate=float(profile.overall_acceptance_rate)
        if profile.overall_acceptance_rate is not None
        else None,
        average_rating=float(profile.average_overall_rating)
        if profile.average_overall_rating is not None
        else None,
        average_comfort_rating=float(profile.average_comfort_rating)
        if profile.average_comfort_rating is not None
        else None,
        average_style_rating=float(profile.average_style_rating)
        if profile.average_style_rating is not None
        else None,
        color_preferences=[
            _color_score(color, score)
            for color, score in sorted(color_scores.items(), key=lambda x: x[1], reverse=True)
        ],
        style_preferences=[
            LearnedStyleScore(style=style, score=score)
            for style, score in sorted(style_scores.items(), key=lambda x: x[1], reverse=True)
        ],
        occasion_patterns=[
            OccasionPattern(
                occasion=occasion,
                preferred_colors=data.get("preferred_colors", []),
                success_rate=data.get("success_rate", 0),
            )
            for occasion, data in occasion_patterns.items()
        ],
        weather_preferences=[
            WeatherPreference(
                weather_type=weather,
                preferred_layers=data.get("preferred_layers", 0),
                success_rate=data.get("success_rate", 0),
            )
            for weather, data in weather_preferences.items()
        ],
        last_computed_at=profile.last_computed_at,
    )


@router.get("", response_model=LearningInsightsResponse)
async def get_learning_insights(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> LearningInsightsResponse:
    """
    Get comprehensive learning insights for the current user.

    Returns the user's learning profile, best item pairs, active insights,
    and suggested preference updates based on feedback history.
    """
    learning_service = LearningService(db)

    # Get or compute learning profile
    result = await db.execute(
        select(UserLearningProfile).where(UserLearningProfile.user_id == current_user.id)
    )
    profile = result.scalar_one_or_none()

    profile_response = _profile_response(profile)

    # Get best item pairs
    best_pairs_data = await learning_service.get_best_item_pairs(current_user.id, limit=10)
    best_pairs = [
        ItemPairResponse(
            item1=pair["item1"],
            item2=pair["item2"],
            compatibility_score=pair["compatibility_score"],
            times_paired=pair["times_paired"],
            times_accepted=pair["times_accepted"],
        )
        for pair in best_pairs_data
    ]

    # Get active insights
    active_insights = await learning_service.get_active_insights(current_user.id)
    insights = [_insight_response(insight) for insight in active_insights]

    # Get preference suggestions
    suggestions = await learning_service.apply_learning_to_preferences(current_user.id)

    return LearningInsightsResponse(
        profile=profile_response,
        best_pairs=best_pairs,
        insights=insights,
        preference_suggestions=suggestions,
    )


@router.get("/dislikes", response_model=DislikesResponse)
async def get_dislikes(
    db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> DislikesResponse:
    dislikes = await DislikeService(db, current_user.id).named()
    ids = dislikes.pieces.union(*dislikes.pairs)
    result = await db.scalars(
        select(ClothingItem)
        .where(
            ClothingItem.id.in_(ids),
            ClothingItem.user_id == current_user.id,
            ClothingItem.is_archived.is_(False),
        )
        .order_by(ClothingItem.created_at, ClothingItem.id)
    )
    items = [
        DislikedItem(
            id=item.id,
            type=item.type,
            name=item.name,
            primary_color=item.primary_color,
            thumbnail_url=sign_optional(item.thumbnail_path),
        )
        for item in result
    ]
    pairs = [[item for item in items if item.id in pair] for pair in dislikes.pairs]
    return DislikesResponse(
        pieces=[item for item in items if item.id in dislikes.pieces],
        pairs=sorted((pair for pair in pairs if len(pair) == 2), key=lambda p: (p[0].id, p[1].id)),
    )


@router.post("/dislikes/forget", status_code=status.HTTP_204_NO_CONTENT)
async def forget_dislike(
    request: ForgetRequest, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
) -> None:
    """Stop holding a piece or a combination against new suggestions."""
    if not await DislikeService(db, current_user.id).forget(request.item_ids):
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND, "ITEMS_NOT_FOUND", "Nothing is remembered about these items"
        )
    if len(set(request.item_ids)) == 2:
        await LearningService(db).rebuild_pair_scores(
            current_user.id, [tuple(sorted(request.item_ids))]
        )
        await db.commit()


@router.post("/recompute", response_model=LearningProfileResponse)
async def recompute_learning_profile(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> LearningProfileResponse:
    """
    Force recomputation of the learning profile.

    This analyzes all historical feedback to update learned preferences.
    Usually happens automatically, but can be triggered manually.
    """
    learning_service = LearningService(db)

    profile = await learning_service.recompute_learning_profile(current_user.id)

    return _profile_response(profile)


@router.post("/generate-insights", response_model=list[InsightResponse])
async def generate_insights(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[InsightResponse]:
    """
    Generate new style insights based on learning data.

    Creates human-readable insights about the user's style patterns.
    """
    learning_service = LearningService(db)

    insights = await learning_service.generate_insights(current_user.id)

    return [_insight_response(insight) for insight in insights]


@router.post("/insights/{insight_id}/acknowledge")
async def acknowledge_insight(
    insight_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    """Mark an insight as acknowledged/dismissed."""
    learning_service = LearningService(db)

    success = await learning_service.acknowledge_insight(current_user.id, insight_id)

    if not success:
        raise CodedHTTPException(
            status.HTTP_404_NOT_FOUND,
            "INSIGHT_NOT_FOUND",
            "Insight not found",
        )

    return {"acknowledged": True}


@router.get("/item-pairs/{item_id}", response_model=list[dict])
async def get_item_pair_suggestions(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    limit: int = Query(5, ge=1, le=20),
) -> list[dict]:
    """
    Get items that pair well with a specific item.

    Based on historical feedback, returns items that have been
    positively received when combined with the given item.
    """
    learning_service = LearningService(db)
    today = get_user_today(current_user)

    pairs = await learning_service.get_item_pair_suggestions(current_user.id, item_id, limit=limit)

    return [
        {
            "item": {
                "id": str(item.id),
                "type": item.type,
                "name": item.name,
                "primary_color": item.primary_color,
                "thumbnail_path": item.thumbnail_path,
            },
            "compatibility_score": score,
        }
        for item, score in pairs
        if not item.is_away(today)
    ]
