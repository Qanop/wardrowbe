import asyncio
from typing import Annotated
from urllib.parse import urlparse, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, status

from app.config import get_settings
from app.database import DbSession
from app.models.user import User
from app.schemas.outfit import stored_occasion_or_default
from app.schemas.preference import (
    PictureServer,
    PreferenceResponse,
    PreferenceUpdate,
    StyleProfile,
)
from app.services.comfyui import check_server
from app.services.preference_service import PreferenceService
from app.utils.auth import get_current_user
from app.utils.errors import CodedHTTPException
from app.utils.preference_defaults import (
    DEFAULT_CURRENCY,
    DEFAULT_LAYERING_PREFERENCE,
    DEFAULT_MORNING_OUTFITS,
    DEFAULT_PREFER_UNDERUSED_ITEMS,
    DEFAULT_TEMPERATURE_SENSITIVITY,
    DEFAULT_TEMPERATURE_UNIT,
    DEFAULT_VARIETY_LEVEL,
)
from app.utils.rate_limit import rate_limit_by_user
from app.utils.scales import (
    DEFAULT_AVOID_REPEAT_DAYS,
    DEFAULT_COLD_THRESHOLD,
    DEFAULT_HOT_THRESHOLD,
)
from app.utils.wake import send_wake_signal

router = APIRouter(prefix="/users/me/preferences", tags=["Preferences"])


def _build_preference_response(preferences) -> PreferenceResponse:
    return PreferenceResponse(
        color_favorites=preferences.color_favorites
        if preferences.color_favorites is not None
        else [],
        color_avoid=preferences.color_avoid if preferences.color_avoid is not None else [],
        style_profile=preferences.style_profile
        if preferences.style_profile is not None
        else StyleProfile().model_dump(),
        style_rules=preferences.style_rules,
        default_occasion=stored_occasion_or_default(preferences.default_occasion),
        currency=preferences.currency or DEFAULT_CURRENCY,
        temperature_unit=preferences.temperature_unit
        if preferences.temperature_unit is not None
        else DEFAULT_TEMPERATURE_UNIT,
        temperature_sensitivity=preferences.temperature_sensitivity
        if preferences.temperature_sensitivity is not None
        else DEFAULT_TEMPERATURE_SENSITIVITY,
        cold_threshold=preferences.cold_threshold
        if preferences.cold_threshold is not None
        else DEFAULT_COLD_THRESHOLD,
        hot_threshold=preferences.hot_threshold
        if preferences.hot_threshold is not None
        else DEFAULT_HOT_THRESHOLD,
        layering_preference=preferences.layering_preference
        if preferences.layering_preference is not None
        else DEFAULT_LAYERING_PREFERENCE,
        avoid_repeat_days=preferences.avoid_repeat_days
        if preferences.avoid_repeat_days is not None
        else DEFAULT_AVOID_REPEAT_DAYS,
        prefer_underused_items=preferences.prefer_underused_items
        if preferences.prefer_underused_items is not None
        else DEFAULT_PREFER_UNDERUSED_ITEMS,
        variety_level=preferences.variety_level
        if preferences.variety_level is not None
        else DEFAULT_VARIETY_LEVEL,
        morning_outfits=preferences.morning_outfits
        if preferences.morning_outfits is not None
        else list(DEFAULT_MORNING_OUTFITS),
        show_original_photo=bool(preferences.show_original_photo),
        ai_endpoints=preferences.ai_endpoints if preferences.ai_endpoints is not None else [],
        picture_server=preferences.picture_server,
        excluded_item_ids=preferences.excluded_item_ids
        if preferences.excluded_item_ids is not None
        else [],
    )


@router.get("", response_model=PreferenceResponse)
async def get_preferences(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PreferenceResponse:
    service = PreferenceService(db)
    preferences = await service.get_or_create_preferences(current_user.id)
    return _build_preference_response(preferences)


@router.patch("", response_model=PreferenceResponse)
async def update_preferences(
    data: PreferenceUpdate,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PreferenceResponse:
    service = PreferenceService(db)
    preferences = await service.update_preferences(current_user.id, data)
    return _build_preference_response(preferences)


@router.post("/reset", response_model=PreferenceResponse)
async def reset_preferences(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PreferenceResponse:
    service = PreferenceService(db)
    preferences = await service.reset_preferences(current_user.id)
    return _build_preference_response(preferences)


@router.post("/excluded-items/{item_id}", response_model=dict)
async def add_excluded_item(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    service = PreferenceService(db)
    preferences = await service.add_excluded_item(current_user.id, item_id)
    return {"excluded_item_ids": [str(i) for i in preferences.excluded_item_ids]}


@router.delete("/excluded-items/{item_id}", response_model=dict)
async def remove_excluded_item(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    service = PreferenceService(db)
    preferences = await service.remove_excluded_item(current_user.id, item_id)
    return {"excluded_item_ids": [str(i) for i in preferences.excluded_item_ids]}


VISION_NAMES = ("moondream", "llava", "vision", "-vl", "vl:", "minicpm-v")


async def _sees_images(client: httpx.AsyncClient, tags_url: str, model: str) -> bool:
    """Ask Ollama what the model can do; older servers do not say, so its name has to do."""
    try:
        response = await client.post(
            tags_url.replace("/api/tags", "/api/show"), json={"model": model}
        )
        capabilities = response.json().get("capabilities") if response.is_success else None
    except (httpx.HTTPError, ValueError, AttributeError):
        capabilities = None
    if isinstance(capabilities, list):
        return "vision" in capabilities
    return any(name in model.lower() for name in VISION_NAMES)


@router.post("/test-ai-endpoint", response_model=dict)
async def test_ai_endpoint(
    data: dict,
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    url = data.get("url", "").rstrip("/")
    if not url:
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "URL_REQUIRED",
            "URL is required",
        )

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise CodedHTTPException(
            status.HTTP_400_BAD_REQUEST,
            "URL_SCHEME_UNSUPPORTED",
            "Only HTTP and HTTPS URLs are allowed",
        )

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            # Try Ollama-style health check
            health_url = url.replace("/v1", "/api/tags")
            response = await client.get(health_url)

            if response.status_code == 200:
                data = response.json()
                models = data.get("models", [])
                model_names = [m.get("name", "") for m in models]

                # Categorize models
                sees = await asyncio.gather(
                    *(_sees_images(client, health_url, name) for name in model_names)
                )
                vision_models = [m for m, can in zip(model_names, sees, strict=True) if can]
                text_models = [m for m in model_names if m not in vision_models]

                return {
                    "status": "connected",
                    "available_models": model_names,
                    "vision_models": vision_models,
                    "text_models": text_models,
                }
            else:
                return {
                    "status": "error",
                    "error": f"HTTP {response.status_code}",
                    "error_code": "AI_ENDPOINT_HTTP_ERROR",
                    "params": {"status": response.status_code},
                }
    except httpx.ConnectError:
        return {
            "status": "error",
            "error": "Connection refused - is the server running?",
            "error_code": "AI_ENDPOINT_REFUSED",
        }
    except httpx.TimeoutException:
        return {
            "status": "error",
            "error": "Connection timed out",
            "error_code": "AI_ENDPOINT_TIMEOUT",
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "error_code": "AI_ENDPOINT_FAILED",
        }


def _host(url: str | None) -> str | None:
    """The host and port alone, because an address may hold a password."""
    return urlsplit(url).netloc.rpartition("@")[2] or None if url else None


@router.get("/server-defaults", response_model=dict)
async def get_server_defaults(current_user: Annotated[User, Depends(get_current_user)]) -> dict:
    """What is used where the user has set up no server of their own."""
    settings = get_settings()
    ai_host = _host(settings.ai_base_url)
    return {
        "ai": {
            "host": ai_host,
            "vision_model": settings.ai_vision_model,
            "text_model": settings.ai_text_model,
        }
        if ai_host
        else None,
        "picture_server": _host(settings.comfyui_url),
        "can_wake": bool(settings.wake_url),
    }


@router.post("/wake", response_model=dict)
async def wake_computer(current_user: Annotated[User, Depends(get_current_user)]) -> dict:
    """Ask for a wake-up signal to the computer behind the server's own settings."""
    if not get_settings().wake_url:
        raise CodedHTTPException(status.HTTP_404_NOT_FOUND, "WAKE_NOT_SET_UP", "Not set up")
    await rate_limit_by_user(current_user.id, "wake", 20, 60)
    if not await send_wake_signal():
        raise CodedHTTPException(status.HTTP_502_BAD_GATEWAY, "WAKE_FAILED", "No signal was sent")
    return {"sent": True}


@router.post("/test-picture-server", response_model=dict)
async def test_picture_server(
    current_user: Annotated[User, Depends(get_current_user)], data: PictureServer | None = None
) -> dict:
    """Test the address in the body, or without one the server's own setting."""
    url = data.url if data else get_settings().comfyui_url
    if not url:
        raise CodedHTTPException(status.HTTP_400_BAD_REQUEST, "URL_REQUIRED", "URL is required")
    await rate_limit_by_user(current_user.id, "test-picture-server", 20, 60)
    return await check_server(url)
