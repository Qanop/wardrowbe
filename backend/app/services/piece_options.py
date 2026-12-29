"""What could take the place of one piece of an outfit while the rest stays."""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem
from app.models.outfit import Outfit
from app.models.user import User
from app.services.item_scorer import (
    rank_by_fit,
    rank_by_season,
    season_for_user,
    without_bare_legs,
)
from app.services.planner_service import PlannerService
from app.services.weather_service import WeatherData
from app.utils.clothing import can_wear_together, covered_regions
from app.utils.garment_vocabulary import ITEM_ROLE, LAYERABLE_TOP_TYPES
from app.utils.timezone import get_user_today

MAX_OPTIONS = 40
TOP, LAYER, OUTER = "top", "layer", "outer"


def _place(item: ClothingItem) -> str:
    """Where on the body it is worn. Accessories are only swapped for their own kind."""
    role = ITEM_ROLE.get(item.type)
    if item.type in LAYERABLE_TOP_TYPES or role == "mid_layer":
        return LAYER
    if role in ("base_top", "full_body"):
        return TOP
    if role in ("outer_layer", "suit"):
        return OUTER
    return item.type if role in (None, "accessory") else role


def replaceable_by(piece: ClothingItem, rest: list[ClothingItem], other: ClothingItem) -> bool:
    places = {_place(piece)}
    # The only piece on the upper body can be a shirt as well as a sweater.
    if places <= {TOP, LAYER} and not any(_place(item) in (TOP, LAYER) for item in rest):
        places = {TOP, LAYER}
    if _place(other) not in places:
        return False
    if not all(can_wear_together(other.type, item.type) for item in rest):
        return False

    def dressed(items: list[ClothingItem]) -> set[str]:
        return covered_regions([i.id for i in items], {i.id: i.type for i in items})

    # A vest is no stand-in for the only shirt.
    return dressed([*rest, other]) >= dressed([*rest, piece])


async def piece_options(
    db: AsyncSession, user: User, outfit: Outfit, piece: ClothingItem
) -> list[tuple[ClothingItem, bool]]:
    """Best first, each with whether it is planned for a day around. Those come
    after the others."""
    rest = [entry.item for entry in outfit.items if entry.item_id != piece.id]
    day = outfit.scheduled_for or get_user_today(user)
    planner = PlannerService(db)
    stored = outfit.weather_data
    weather = (
        WeatherData(**{**stored, "timestamp": datetime.fromisoformat(stored["timestamp"])})
        if stored
        else None
    )
    preferences = user.preferences
    options = [
        item
        for item in await planner.recommendations.get_candidate_items(
            user=user,
            weather=weather,
            occasion=outfit.occasion,
            preferences=preferences,
            exclude_items=[entry.item_id for entry in outfit.items],
            day=day,
        )
        if replaceable_by(piece, rest, item)
    ]
    season = season_for_user(user, day)
    if weather is None:
        ranked = rank_by_season(options, season)
    else:
        options = without_bare_legs(options, weather, outfit.occasion, preferences)
        order = rank_by_fit(options, weather, outfit.occasion, season, preferences, None)
        by_id = {item.id: item for item in options}
        ranked = [by_id[item_id] for item_id in order]
    planned = {item_id for _, used in await planner.planned_items(user, day) for item_id in used}
    ranked.sort(key=lambda item: item.id in planned)
    return [(item, item.id in planned) for item in ranked[:MAX_OPTIONS]]
