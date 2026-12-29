from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.color import ColorList
from app.schemas.outfit import Occasion
from app.utils.preference_defaults import (
    DEFAULT_CURRENCY,
    DEFAULT_LAYERING_PREFERENCE,
    DEFAULT_MORNING_OUTFITS,
    DEFAULT_OCCASION,
    DEFAULT_PREFER_UNDERUSED_ITEMS,
    DEFAULT_TEMPERATURE_SENSITIVITY,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_VARIETY_LEVEL,
)
from app.utils.scales import (
    AVOID_REPEAT_DAYS_MAX,
    AVOID_REPEAT_DAYS_MIN,
    COLD_THRESHOLD_MAX,
    COLD_THRESHOLD_MIN,
    DEFAULT_AVOID_REPEAT_DAYS,
    DEFAULT_COLD_THRESHOLD,
    DEFAULT_HOT_THRESHOLD,
    DEFAULT_STYLE_SCORE,
    HOT_THRESHOLD_MAX,
    HOT_THRESHOLD_MIN,
    STYLE_SCORE_MAX,
    STYLE_SCORE_MIN,
)


def _one_line(text: str) -> str | None:
    return " ".join(text.split()) or None


# These go into an AI prompt as one line, so they cannot pose as a section of their own. The
# length belongs here and not on the field, where it would also run on the None of a blank text.
StyleRules = Annotated[str, Field(max_length=500), AfterValidator(_one_line)]
SuggestNote = Annotated[str, Field(max_length=300), AfterValidator(_one_line)]


class AIEndpoint(BaseModel):
    name: str = Field(description="Display name for this endpoint")
    url: str = Field(description="Base URL for the AI API (e.g., http://localhost:11434/v1)")
    vision_model: str = Field(default="moondream", description="Model for image analysis")
    text_model: str = Field(default="phi3:mini", description="Model for text generation")
    enabled: bool = Field(default=True, description="Whether this endpoint is active")


def _web_address(url: str) -> str:
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    # Reading a port that is not a number raises a ValueError too.
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.port == 0:
        raise ValueError("must be an http:// or https:// address")
    return url


class PictureServer(BaseModel):
    url: Annotated[str, Field(max_length=500), AfterValidator(_web_address)] = Field(
        description="Address of a ComfyUI server (e.g., http://192.0.2.10:8188)"
    )
    shares_gpu: bool = Field(
        default=False, description="Whether Ollama runs on the same graphics card"
    )


class StyleProfile(BaseModel):
    casual: int = Field(
        default=DEFAULT_STYLE_SCORE,
        ge=STYLE_SCORE_MIN,
        le=STYLE_SCORE_MAX,
        description="Casual style preference 0-100",
    )
    formal: int = Field(
        default=DEFAULT_STYLE_SCORE,
        ge=STYLE_SCORE_MIN,
        le=STYLE_SCORE_MAX,
        description="Formal style preference 0-100",
    )
    sporty: int = Field(
        default=DEFAULT_STYLE_SCORE,
        ge=STYLE_SCORE_MIN,
        le=STYLE_SCORE_MAX,
        description="Sporty style preference 0-100",
    )
    minimalist: int = Field(
        default=DEFAULT_STYLE_SCORE,
        ge=STYLE_SCORE_MIN,
        le=STYLE_SCORE_MAX,
        description="Minimalist style preference 0-100",
    )
    bold: int = Field(
        default=DEFAULT_STYLE_SCORE,
        ge=STYLE_SCORE_MIN,
        le=STYLE_SCORE_MAX,
        description="Bold/statement style preference 0-100",
    )


MorningOutfits = Annotated[
    list[Occasion], Field(max_length=6), AfterValidator(lambda names: list(dict.fromkeys(names)))
]


class PreferenceBase(BaseModel):
    # Color preferences
    color_favorites: list[str] = Field(default_factory=list, description="Favorite colors")
    color_avoid: list[str] = Field(default_factory=list, description="Colors to avoid")

    # Style preferences
    style_profile: StyleProfile = Field(default_factory=StyleProfile)
    style_rules: str | None = Field(
        default=None, description="Standing wishes for every suggestion, in the user's own words"
    )

    # Occasion settings
    default_occasion: str = Field(
        default=DEFAULT_OCCASION, description="Default occasion for recommendations"
    )

    currency: str = Field(default=DEFAULT_CURRENCY, description="ISO 4217 code shown with prices")

    # Temperature/comfort
    temperature_unit: str = Field(
        default=DEFAULT_TEMPERATURE_UNIT,
        pattern="^(celsius|fahrenheit)$",
        description="Preferred temperature display unit",
    )
    temperature_sensitivity: str = Field(
        default=DEFAULT_TEMPERATURE_SENSITIVITY,
        pattern="^(low|normal|high)$",
        description="Temperature sensitivity level",
    )
    cold_threshold: int = Field(
        default=DEFAULT_COLD_THRESHOLD,
        ge=COLD_THRESHOLD_MIN,
        le=COLD_THRESHOLD_MAX,
        description="Temperature (C) considered cold",
    )
    hot_threshold: int = Field(
        default=DEFAULT_HOT_THRESHOLD,
        ge=HOT_THRESHOLD_MIN,
        le=HOT_THRESHOLD_MAX,
        description="Temperature (C) considered hot",
    )
    layering_preference: str = Field(
        default=DEFAULT_LAYERING_PREFERENCE,
        pattern="^(minimal|moderate|heavy)$",
        description="Layering preference",
    )

    # Recommendation settings
    avoid_repeat_days: int = Field(
        default=DEFAULT_AVOID_REPEAT_DAYS,
        ge=AVOID_REPEAT_DAYS_MIN,
        le=AVOID_REPEAT_DAYS_MAX,
        description="Days before repeating items",
    )
    prefer_underused_items: bool = Field(
        default=DEFAULT_PREFER_UNDERUSED_ITEMS, description="Prioritize less worn items"
    )
    variety_level: str = Field(
        default=DEFAULT_VARIETY_LEVEL,
        pattern="^(low|moderate|high)$",
        description="Outfit variety preference",
    )
    morning_outfits: MorningOutfits = Field(
        default_factory=lambda: list(DEFAULT_MORNING_OUTFITS),
        description="Occasions for which outfits are prepared every morning",
    )
    show_original_photo: bool = Field(
        default=False, description="Show the original photo of an item below the current one"
    )

    # AI Settings
    ai_endpoints: list[AIEndpoint] = Field(
        default_factory=list,
        description="AI endpoints in priority order (first available is used)",
    )
    picture_server: PictureServer | None = Field(
        default=None, description="ComfyUI for try-on pictures; null uses the server's own setting"
    )


class PreferenceCreate(PreferenceBase):
    pass


class PreferenceUpdate(BaseModel):
    color_favorites: ColorList | None = None
    color_avoid: ColorList | None = None
    style_profile: StyleProfile | None = None
    style_rules: StyleRules | None = None
    default_occasion: Occasion | None = None
    # Left out means "no change"; null is refused, because the column is not nullable.
    currency: str = Field(default=DEFAULT_CURRENCY, pattern="^[A-Z]{3}$")
    temperature_unit: str | None = Field(default=None, pattern="^(celsius|fahrenheit)$")
    temperature_sensitivity: str | None = Field(default=None, pattern="^(low|normal|high)$")
    cold_threshold: int | None = Field(default=None, ge=COLD_THRESHOLD_MIN, le=COLD_THRESHOLD_MAX)
    hot_threshold: int | None = Field(default=None, ge=HOT_THRESHOLD_MIN, le=HOT_THRESHOLD_MAX)
    layering_preference: str | None = Field(default=None, pattern="^(minimal|moderate|heavy)$")
    avoid_repeat_days: int | None = Field(
        default=None, ge=AVOID_REPEAT_DAYS_MIN, le=AVOID_REPEAT_DAYS_MAX
    )
    prefer_underused_items: bool | None = None
    variety_level: str | None = Field(default=None, pattern="^(low|moderate|high)$")
    # Left out means "no change"; null is refused, because the column is not nullable.
    morning_outfits: MorningOutfits = Field(default_factory=list)
    show_original_photo: bool | None = None
    ai_endpoints: list[AIEndpoint] | None = None
    picture_server: PictureServer | None = None


class PreferenceResponse(PreferenceBase):
    excluded_item_ids: list[UUID] = Field(
        default_factory=list, description="Items that must never be suggested in outfits"
    )

    class Config:
        from_attributes = True
