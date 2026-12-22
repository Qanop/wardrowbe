"""The style page: seasonal colours, the outfit mirror and the wardrobe review."""

import json
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.user import User
from app.services.ai_service import AIService
from app.services.color_season import (
    CLARITIES,
    DEPTHS,
    SEASONS,
    UNDERTONES,
    ColorTraits,
    rank_seasons,
)
from app.services.outfit_mirror import (
    MAX_IMPROVEMENTS,
    MIRROR_EXAMPLE,
    WornGarment,
    mirror_prompt,
    parse_reading,
    review_outfit,
)
from app.services.wardrobe_review import LOOKALIKE_COUNT, MIN_LOGGED_DAYS, review_wardrobe
from app.utils.garment_vocabulary import COLORS

TODAY = date(2026, 12, 22)
LOGGED = [TODAY - timedelta(days=n) for n in range(MIN_LOGGED_DAYS)]


def _item(type_: str = "shirt", **fields) -> ClothingItem:
    values = {
        "id": uuid4(),
        "type": type_,
        "image_path": "x.jpg",
        "status": ItemStatus.ready,
        "colors": [],
        "season": [],
        "wear_count": 3,
        "favorite": False,
        "needs_wash": False,
        "is_archived": False,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "last_worn_at": TODAY - timedelta(days=5),
    }
    return ClothingItem(**{**values, **fields})


def _photo(size=(300, 500)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, "navy").save(output, "JPEG")
    return output.getvalue()


def _upload(content: bytes | None = None, content_type="image/jpeg") -> dict:
    return {"image": ("me.jpg", _photo() if content is None else content, content_type)}


def _codes(findings, tone=None) -> list[str]:
    return [f.code for f in findings if tone is None or f.tone == tone]


class TestColorSeasons:
    def test_the_data_uses_only_stored_colours_and_never_contradicts_itself(self):
        assert len(SEASONS) == 12
        for season in SEASONS.values():
            assert {*season.best, *season.avoid} <= set(COLORS), season.id
            assert not set(season.best) & set(season.avoid), season.id
            assert len(set(season.palette)) == 8, season.id

    @pytest.mark.parametrize(
        ("traits", "season"),
        [
            (("warm", "light", "medium"), "light-spring"),
            (("warm", "deep", "medium"), "deep-autumn"),
            (("cool", "deep", "bright"), "deep-winter"),
            (("cool", "medium", "medium"), "true-summer"),
            (("neutral", "medium", "soft"), "soft-summer"),
        ],
    )
    def test_traits_give_the_closest_season(self, traits, season):
        assert rank_seasons(ColorTraits(*traits))[0].id == season

    def test_undertone_never_lands_on_the_opposite_family(self):
        for depth in DEPTHS:
            for clarity in CLARITIES:
                warm = rank_seasons(ColorTraits("warm", depth, clarity))[0].id
                cool = rank_seasons(ColorTraits("cool", depth, clarity))[0].id
                assert warm.endswith(("spring", "autumn"))
                assert cool.endswith(("summer", "winter"))

    def test_every_season_can_be_reached_as_a_first_or_second_result(self):
        reached = {
            season.id
            for u in UNDERTONES
            for d in DEPTHS
            for c in CLARITIES
            for season in rank_seasons(ColorTraits(u, d, c))[:2]
        }
        assert reached == set(SEASONS)


class TestParseReading:
    def test_keeps_known_values_and_drops_the_rest(self):
        reading = parse_reading(
            json.dumps(
                {
                    "garments": [
                        {
                            "type": "T-Shirt",
                            "color": "dark blue",
                            "fit": "Slim",
                            "pattern": "swirly",
                        },
                        {"type": "spacesuit", "color": "white"},
                        "noise",
                    ],
                    "comment": " Nice. ",
                }
            )
        )

        assert reading.garments == [WornGarment("t-shirt", color="navy", fit="slim")]
        assert reading.comment == "Nice."

    @pytest.mark.parametrize("reply", ["", "no", "[]", json.dumps(MIRROR_EXAMPLE), '{"a": 1}'])
    def test_an_unusable_reply_has_no_garments(self, reply):
        assert parse_reading(reply).garments == []

    def test_the_prompt_is_filled_in_and_asks_for_the_users_language(self):
        prompt = mirror_prompt("de")

        assert "<<" not in prompt
        assert "German" in prompt


class TestReviewOutfit:
    def test_an_even_calm_outfit_gets_only_praise(self):
        findings = review_outfit(
            [
                WornGarment("shirt", "white", "solid", "smart-casual", "slim"),
                WornGarment("pants", "navy", "solid", "smart-casual", "slim"),
                WornGarment("shoes", "brown", "solid", "business-casual"),
            ],
            [],
        )

        assert _codes(findings) == ["evenFormality", "calmColors"]

    def test_sneakers_at_a_wedding_are_too_casual_and_owned_shoes_are_offered(self):
        oxfords = _item("shoes", formality="formal")
        findings = review_outfit(
            [
                WornGarment("suit", "navy", "solid", "formal"),
                WornGarment("shirt", "white", "solid", "formal"),
                WornGarment("sneakers", "white", "solid", "casual"),
            ],
            [
                oxfords,
                _item("sandals", formality="very-casual"),
                _item("shoes", formality=None),
                _item("shirt", formality="formal"),
            ],
            occasion="wedding",
        )

        [casual] = [f for f in findings if f.code == "tooCasual"]
        assert casual.garments == [2]
        assert casual.swaps == [oxfords]

    def test_the_far_end_of_a_formality_clash_is_the_piece_to_swap(self):
        loafers = _item("shoes", formality="business-casual")
        findings = review_outfit(
            [
                WornGarment("blazer", formality="formal"),
                WornGarment("shirt", formality="formal"),
                WornGarment("sneakers", formality="casual"),
            ],
            [loafers, _item("blazer", formality="casual")],
        )

        [clash] = _codes(findings, "improve")
        assert clash == "mixedFormality"
        assert next(f for f in findings if f.code == clash).swaps == [loafers]

    def test_two_different_patterns_compete_but_a_matching_set_does_not(self):
        shirt = WornGarment("shirt", pattern="floral")
        assert "busyPatterns" in _codes(
            review_outfit([shirt, WornGarment("skirt", pattern="plaid")], [])
        )
        assert "busyPatterns" not in _codes(
            review_outfit([shirt, WornGarment("skirt", pattern="floral")], [])
        )

    def test_blue_jeans_and_accessories_do_not_count_as_colours(self):
        findings = review_outfit(
            [
                WornGarment("top", "red"),
                WornGarment("jeans", "blue"),
                WornGarment("jacket", "green"),
                WornGarment("sneakers", "yellow"),
                WornGarment("bag", "pink"),
            ],
            [],
        )

        assert "manyColors" not in _codes(findings)

    def test_the_garment_nearest_the_face_is_checked_against_the_season(self):
        season = SEASONS["deep-winter"]
        burgundy = _item("shirt", primary_color="burgundy")
        findings = review_outfit(
            [WornGarment("coat", "black"), WornGarment("shirt", "beige")],
            [burgundy, _item("shirt", primary_color="tan")],
            season=season,
        )

        [off] = [f for f in findings if f.code == "offPalette"]
        assert off.garments == [1]
        assert off.swaps == [burgundy]

    def test_improvements_are_capped_and_favourites_are_offered_first(self):
        favourite = _item("skirt", pattern="solid", favorite=True)
        rested = _item("skirt", pattern="solid", last_worn_at=None)
        findings = review_outfit(
            [
                WornGarment("top", "red", "floral", "very-casual", "oversized"),
                WornGarment("jacket", "green", "plaid", "very-formal"),
                WornGarment("skirt", "yellow", "striped", "casual", "relaxed"),
                WornGarment("sneakers", "pink", "solid", "casual"),
            ],
            [rested, favourite],
            season=SEASONS["true-winter"],
        )

        assert len(_codes(findings, "improve")) == MAX_IMPROVEMENTS
        assert next(f for f in findings if f.code == "busyPatterns").swaps == [favourite, rested]

    def test_nothing_is_claimed_about_a_single_unclear_garment(self):
        assert review_outfit([WornGarment("shirt")], []) == []


def _basics(**fields) -> list[ClothingItem]:
    return [
        _item("shirt", **fields),
        _item("t-shirt", **fields),
        _item("jeans", **fields),
        _item("sneakers", **fields),
        _item("jacket", **fields),
    ]


class TestReviewWardrobe:
    def test_a_tiny_wardrobe_is_not_reviewed(self):
        review = review_wardrobe(_basics()[:4], today=TODAY)

        assert not review.enough_items
        assert review.gaps == []

    def test_untagged_basics_have_no_gaps(self):
        assert review_wardrobe(_basics(), today=TODAY).gaps == []

    def test_a_missing_region_is_reported_once_not_per_occasion(self):
        items = [i for i in _basics() if i.type != "sneakers"] + [_item("shirt")]
        gaps = review_wardrobe(items, today=TODAY).gaps

        assert [(g.code, g.severity, g.regions) for g in gaps] == [("missing", "high", ["feet"])]

    def test_occasion_and_season_gaps_name_what_is_lacking(self):
        items = _basics(formality="casual", season=["summer"])
        items[0].formality = "formal"
        gaps = review_wardrobe(items, today=TODAY).gaps

        formal = next(g for g in gaps if g.occasion == "formal")
        winter = next(g for g in gaps if g.code == "season" and g.season == "winter")
        assert formal.regions == ["lower", "feet"]
        assert winter.regions == ["upper", "lower", "feet"]
        assert any(g.code == "noWinterLayer" for g in gaps)
        assert not any(g.season == "summer" for g in gaps)

    def test_a_dress_covers_both_halves(self):
        items = [_item("dress") for _ in range(4)] + [_item("heels"), _item("coat")]

        assert review_wardrobe(items, today=TODAY).gaps == []

    def test_unworn_pieces_are_listed_but_new_and_favourite_ones_are_not(self):
        unworn = {"wear_count": 0, "last_worn_at": None}
        old = _item("shirt", **unworn)
        new = _item("shirt", created_at=datetime(2026, 12, 1, tzinfo=UTC), **unworn)
        loved = _item("shirt", favorite=True, **unworn)
        dormant = _item("coat", last_worn_at=TODAY - timedelta(days=400))
        items = [*_basics(), old, new, loved, dormant]
        review = review_wardrobe(items, today=TODAY, worn_days=LOGGED)

        assert [(g.code, g.items) for g in review.retire] == [
            ("neverWorn", [old]),
            ("dormant", [dormant]),
        ]
        assert review.enough_wear_logged

    def test_nothing_is_called_unworn_when_few_wears_are_logged(self):
        never = _item("shirt", wear_count=0, last_worn_at=None)
        dormant = _item("coat", last_worn_at=TODAY - timedelta(days=400))
        review = review_wardrobe([*_basics(), never, dormant], today=TODAY, worn_days=LOGGED[:-1])

        assert review.retire == []
        assert not review.enough_wear_logged

    def test_lookalikes_are_grouped_by_type_colour_and_pattern(self):
        same = [
            _item("t-shirt", primary_color="black", pattern="solid", wear_count=n)
            for n in range(1, LOOKALIKE_COUNT + 1)
        ]
        review = review_wardrobe([*_basics(), *reversed(same)], today=TODAY)

        [group] = review.retire
        assert (group.code, group.total, group.items) == ("lookalikes", LOOKALIKE_COUNT, same)

    def test_missing_colours_come_from_the_season(self):
        items = _basics(primary_color="black", colors=["black", "white"])
        season = SEASONS["deep-winter"]
        review = review_wardrobe(items, today=TODAY, season=season)

        assert review.missing_colors == [c for c in season.best if c not in ("black", "white")]


WARM_DEEP = {"undertone": "warm", "depth": "deep", "clarity": "medium"}


async def _own(db: AsyncSession, user: User, *items: ClothingItem) -> None:
    for item in items:
        item.user_id = user.id
        db.add(item)
    await db.commit()


@pytest.mark.asyncio
class TestStyleEndpoints:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/colors"),
            ("PUT", "/colors"),
            ("DELETE", "/colors"),
            ("POST", "/colors/apply"),
            ("POST", "/mirror"),
            ("POST", "/check"),
            ("GET", "/wardrobe-review"),
        ],
    )
    async def test_all_need_a_signed_in_user(self, client: AsyncClient, method, path):
        response = await client.request(method, f"/api/v1/style{path}")

        assert response.status_code == 401

    async def test_colours_are_saved_matched_and_deleted(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        await _own(
            db_session,
            test_user,
            _item("shirt", name="good", primary_color="olive"),
            _item("shirt", name="bad", primary_color="pink"),
            _item("shirt", name="meh", primary_color="black"),
            _item("shirt", name="gone", primary_color="olive", is_archived=True),
        )
        empty = (await client.get("/api/v1/style/colors", headers=auth_headers)).json()
        assert empty["profile"] is None

        saved = await client.put("/api/v1/style/colors", json=WARM_DEEP, headers=auth_headers)
        body = (await client.get("/api/v1/style/colors", headers=auth_headers)).json()
        assert saved.json() == body
        assert body["profile"]["season"] == "deep-autumn"
        assert body["profile"]["runner_up"] != "deep-autumn"
        assert [i["name"] for i in body["best_items"]["items"]] == ["good"]
        assert [i["name"] for i in body["avoid_items"]["items"]] == ["bad"]
        assert body["neutral_total"] == 1

        deleted = await client.delete("/api/v1/style/colors", headers=auth_headers)
        assert deleted.status_code == 204
        after = (await client.get("/api/v1/style/colors", headers=auth_headers)).json()
        assert after["profile"] is None

    async def test_apply_adds_colours_without_moving_the_users_own(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
        test_user_with_preferences: User,
        auth_headers,
    ):
        url = "/api/v1/style/colors/apply"
        missing = await client.post(url, headers=auth_headers)
        assert missing.json()["error_code"] == "COLOR_PROFILE_MISSING"

        await client.put("/api/v1/style/colors", json=WARM_DEEP, headers=auth_headers)
        for _ in range(2):
            assert (await client.post(url, headers=auth_headers)).status_code == 204

        saved = await db_session.get(UserPreference, test_user_with_preferences.id)
        await db_session.refresh(saved)
        # orange is a deep-autumn colour, but this user already chose to avoid it.
        assert saved.color_avoid == ["orange", "light-blue", "pink", "silver"]
        assert saved.color_favorites[:3] == ["black", "navy", "white"]
        assert "olive" in saved.color_favorites
        assert len(saved.color_favorites) == len(set(saved.color_favorites))

    async def test_mirror_offers_only_pieces_that_can_be_worn_now(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        clean = _item("shoes", name="clean", formality="formal")
        hidden = _item("shoes", name="hidden", formality="formal")
        await _own(
            db_session,
            test_user,
            clean,
            hidden,
            _item("shoes", name="dirty", formality="formal", needs_wash=True),
            _item("shoes", name="archived", formality="formal", is_archived=True),
        )
        db_session.add(UserPreference(user_id=test_user.id, excluded_item_ids=[hidden.id]))
        await db_session.commit()
        reply = json.dumps(
            {
                "garments": [
                    {"type": "suit", "color": "navy", "formality": "formal"},
                    {"type": "sneakers", "color": "white", "formality": "casual"},
                ],
                "comment": "Sharp suit.",
            }
        )
        with patch.object(AIService, "read_photo", AsyncMock(return_value=reply)):
            response = await client.post(
                "/api/v1/style/mirror",
                files=_upload(),
                data={"occasion": "wedding"},
                headers=auth_headers,
            )

        body = response.json()
        assert response.status_code == 200, body
        assert body["comment"] == "Sharp suit."
        assert [g["type"] for g in body["garments"]] == ["suit", "sneakers"]
        casual = next(f for f in body["findings"] if f["code"] == "tooCasual")
        assert [i["name"] for i in casual["swaps"]] == ["clean"]

    async def test_check_judges_own_items_and_offers_others(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        odd = _item("unknown", name="odd")
        top = _item("shirt", name="top", pattern="plaid", formality="casual")
        bottom = _item("pants", name="bottom", pattern="striped", formality="casual")
        plain = _item("pants", name="plain", pattern="solid", formality="casual")
        dirty = _item("pants", name="dirty", pattern="solid", formality="casual", needs_wash=True)
        await _own(db_session, test_user, odd, top, bottom, plain, dirty)

        response = await client.post(
            "/api/v1/style/check",
            json={"items": [str(i.id) for i in (odd, top, bottom)], "occasion": "casual"},
            headers=auth_headers,
        )

        assert response.status_code == 200, response.json()
        [clash] = [f for f in response.json()["findings"] if f["tone"] == "improve"]
        assert (clash["code"], clash["garments"]) == ("busyPatterns", [1, 2])
        assert [i["name"] for i in clash["swaps"]] == ["plain"]

    async def test_check_refuses_items_of_someone_else(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        mine = _item("shirt")
        await _own(db_session, test_user, mine)

        response = await client.post(
            "/api/v1/style/check",
            json={"items": [str(mine.id), "00000000-0000-0000-0000-000000000001"]},
            headers=auth_headers,
        )

        assert (response.status_code, response.json()["error_code"]) == (404, "ITEMS_NOT_FOUND")

    async def test_the_mirror_photo_is_sent_to_the_model_but_never_stored(
        self, client: AsyncClient, auth_headers, tmp_path
    ):
        reply = '{"garments": [{"type": "shirt"}], "comment": null}'
        ask = AsyncMock(return_value=(reply, None, None))
        with (
            patch.object(AIService, "_call_with_fallback", ask),
            patch("app.services.image_service.settings.storage_path", str(tmp_path)),
        ):
            response = await client.post(
                "/api/v1/style/mirror", files=_upload(), headers=auth_headers
            )

        assert response.status_code == 200
        [_, user_message] = ask.await_args.args[0]
        assert user_message["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert list(tmp_path.iterdir()) == []

    async def test_mirror_refusals(self, client: AsyncClient, auth_headers):
        async def send(**upload):
            response = await client.post(
                "/api/v1/style/mirror", files=_upload(**upload), headers=auth_headers
            )
            return response.status_code, response.json()["error_code"]

        with patch.object(AIService, "read_photo", AsyncMock(return_value='{"garments": []}')):
            assert await send() == (422, "NO_OUTFIT_FOUND")
            assert await send(content=b"not a photo") == (400, "INVALID_IMAGE")
            assert await send(content=_photo()[:400]) == (400, "INVALID_IMAGE")
            assert await send(content_type="text/plain") == (400, "INVALID_IMAGE")
        with patch.object(AIService, "read_photo", AsyncMock(side_effect=RuntimeError("down"))):
            assert await send() == (502, "AI_UNREACHABLE")
        with patch.object(get_settings(), "ai_vision_enabled", False):
            assert await send() == (503, "AI_VISION_DISABLED")

    async def test_wardrobe_review_is_the_users_own(
        self, client: AsyncClient, db_session: AsyncSession, test_user: User, auth_headers
    ):
        await _own(
            db_session, test_user, *[i for i in _basics() if i.type != "jacket"], _item("shirt")
        )

        body = (await client.get("/api/v1/style/wardrobe-review", headers=auth_headers)).json()

        assert body["item_count"] == 5
        assert [g["code"] for g in body["gaps"]] == ["noOuterLayer"]
