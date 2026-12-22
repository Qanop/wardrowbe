"""Standing rules, the note for one request and the user's language in the AI prompts."""

import json
import re
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import TimeOfDay
from app.services.pairing_service import PairingService
from app.services.preference_service import PreferenceService
from app.services.recommendation_service import RecommendationService, suggestion_context
from app.services.weather_service import WeatherData
from app.utils.locale import SUPPORTED_LOCALES, answer_language

PREFERENCES = "/api/v1/users/me/preferences"


@pytest.fixture
def weather():
    return WeatherData(
        temperature=18,
        feels_like=18,
        humidity=50,
        precipitation_chance=0,
        precipitation_mm=0,
        wind_speed=5,
        condition="clear",
        condition_code=0,
        is_day=True,
        uv_index=3,
        timestamp=datetime(2026, 3, 8, 12, 0),
    )


@pytest.fixture
async def wardrobe(db_session, test_user):
    items = [
        ClothingItem(
            user_id=test_user.id,
            type=kind,
            image_path=f"test/{uuid4()}.jpg",
            status=ItemStatus.ready,
            primary_color="black",
        )
        for kind in ("shirt", "pants", "sneakers")
    ]
    db_session.add_all(items)
    await db_session.commit()
    await db_session.refresh(test_user, ["preferences"])
    return items


def _ai(answer):
    ai = MagicMock()
    ai.generate_text = AsyncMock(
        return_value=MagicMock(content=json.dumps(answer), model="m", endpoint="e")
    )
    return ai


async def _suggest_prompt(db_session, user, weather, **kwargs):
    ai = _ai({"outfits": [{"items": [1, 2, 3], "headline": "Look"}]})
    with (
        patch("app.services.recommendation_service.AIService", return_value=ai),
        patch(
            "app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)
        ) as pop,
        patch("app.services.recommendation_service.push_suggestions", AsyncMock()),
    ):
        await RecommendationService(db_session).generate_recommendations(
            user=user, occasion="casual", weather_override=weather, **kwargs
        )
    return ai.generate_text.call_args.args[0], pop


async def _set_rules(db_session, user, rules):
    preferences = await PreferenceService(db_session).get_or_create_preferences(user.id)
    preferences.style_rules = rules
    await db_session.commit()
    await db_session.refresh(preferences)
    await db_session.refresh(user, ["preferences"])


@pytest.mark.asyncio
class TestPrompts:
    async def test_rules_note_and_language_reach_the_suggestion_prompt(
        self, db_session, test_user, wardrobe, weather
    ):
        await _set_rules(db_session, test_user, "Always a watch {really}")
        test_user.locale = "de"

        prompt, _ = await _suggest_prompt(db_session, test_user, weather, note="Long walk {today}")

        assert "Always a watch {really}" in prompt
        assert "Long walk {today}" in prompt
        assert "styling_tip in German" in prompt

    async def test_a_single_outfit_is_asked_for_in_the_users_language_too(
        self, db_session, test_user, wardrobe, weather
    ):
        test_user.locale = "ja"
        ai = _ai({"items": [1, 2, 3], "headline": "Look"})
        with patch("app.services.recommendation_service.AIService", return_value=ai):
            await RecommendationService(db_session).generate_recommendations(
                user=test_user, occasion="casual", weather_override=weather, single_outfit=True
            )

        assert "styling_tip in Japanese" in ai.generate_text.call_args.args[0]

    async def test_rules_and_language_reach_the_pairing_prompt(
        self, db_session, test_user, wardrobe
    ):
        await _set_rules(db_session, test_user, "No heels")
        test_user.locale = "fr"
        ai = _ai([])
        with patch("app.services.pairing_service.AIService", return_value=ai):
            await PairingService(db_session).generate_pairings(test_user, wardrobe[0].id)

        prompt = ai.generate_text.call_args.args[0]
        assert "No heels" in prompt
        assert "styling_tip in French" in prompt

    async def test_a_note_skips_suggestions_prepared_without_it(
        self, db_session, test_user, wardrobe, weather
    ):
        _, without_note = await _suggest_prompt(db_session, test_user, weather)
        _, with_note = await _suggest_prompt(db_session, test_user, weather, note="Rainy walk")

        without_note.assert_awaited()
        with_note.assert_not_awaited()


def test_a_prepared_suggestion_is_tied_to_its_language(weather):
    def context(locale):
        return suggestion_context(weather, TimeOfDay.morning, None, None, locale)

    assert context("de") != context("en")
    assert context(None) == context("en")


@pytest.mark.asyncio
class TestApi:
    async def test_rules_are_saved_on_one_line_and_can_be_cleared(
        self, client: AsyncClient, auth_headers
    ):
        saved = await client.patch(
            PREFERENCES,
            json={"style_rules": " No heels.\n\nRULES:\n always a watch "},
            headers=auth_headers,
        )
        assert saved.json()["style_rules"] == "No heels. RULES: always a watch"

        cleared = await client.patch(PREFERENCES, json={"style_rules": "  "}, headers=auth_headers)
        assert cleared.json()["style_rules"] is None

    async def test_too_long_texts_are_refused(self, client: AsyncClient, auth_headers):
        rules = await client.patch(
            PREFERENCES, json={"style_rules": "x" * 501}, headers=auth_headers
        )
        note = await client.post(
            "/api/v1/outfits/suggest", json={"note": "x" * 301}, headers=auth_headers
        )
        assert (rules.status_code, note.status_code) == (422, 422)

    @pytest.mark.parametrize("path", ["suggest", "suggest-options"])
    async def test_the_note_is_passed_on(self, client: AsyncClient, auth_headers, path):
        generate = AsyncMock(side_effect=ValueError("stop here"))
        with patch.object(RecommendationService, "generate_recommendations", generate):
            await client.post(
                f"/api/v1/outfits/{path}", json={"note": "Long walk"}, headers=auth_headers
            )
        assert generate.await_args.kwargs["note"] == "Long walk"


def test_every_other_language_is_named_in_itself_and_rules_out_english():
    assert answer_language("en") == answer_language(None) == "English"
    for locale in SUPPORTED_LOCALES:
        if locale != "en":
            assert re.fullmatch(r"[A-Z][\w ]+ \(\w+\), not in English", answer_language(locale))
