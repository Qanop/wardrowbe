"""What dismissing an outfit teaches the suggestions."""

import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.models import ClothingItem, ItemPairScore, Outfit, OutfitItem, User, UserFeedback
from app.models.item import ItemStatus
from app.models.outfit import OutfitSource, OutfitStatus, RejectReason
from app.services.dislikes import REMEMBER_DAYS, Dislikes, DislikeService, gather
from app.services.learning_service import LearningService
from app.services.recommendation_service import RecommendationService
from app.services.weather_service import WeatherData
from tests.migration_helpers import migration_downgrade

DISLIKES = "/api/v1/learning/dislikes"
YES, NO = OutfitStatus.accepted, OutfitStatus.rejected
A, B, C, D = (uuid4() for _ in range(4))


@pytest.fixture(autouse=True)
def no_suggestion_cache():
    with (
        patch("app.api.outfits.clear_suggestions", AsyncMock()),
        patch("app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)),
        patch("app.services.recommendation_service.push_suggestions", AsyncMock()) as push,
    ):
        yield push


def _look(ids, status=NO, reason=None, named=None, day=1, occasion="casual", worn=False) -> Outfit:
    look = Outfit(
        occasion=occasion,
        status=status,
        reject_reason=reason,
        reject_item_ids=named,
        responded_at=datetime(2026, 12, day, tzinfo=UTC),
        items=[OutfitItem(item_id=i, position=n) for n, i in enumerate(ids)],
    )
    if worn:
        look.feedback = UserFeedback(worn_at=date(2026, 12, day))
    return look


class TestGather:
    def test_a_named_piece_is_disliked_everywhere(self):
        looks = [_look([A, B, C], reason="piece", named=[A], occasion="work")]
        assert gather(looks, "casual") == Dislikes(pieces=frozenset([A]))

    def test_only_the_named_pieces_clash(self):
        dislikes = gather([_look([A, B, C, D], reason="clash", named=[A, B, C])], "work")
        assert dislikes.pairs == {frozenset(p) for p in ([A, B], [A, C], [B, C])}
        assert dislikes.pieces == frozenset()

    def test_a_dismissal_without_a_reason_is_only_about_that_look_and_occasion(self):
        looks = [_look([A, B])]
        assert gather(looks, "casual") == Dislikes(looks=frozenset([frozenset([A, B])]))
        assert gather(looks, "work") == Dislikes()

    def test_not_today_teaches_nothing(self):
        assert gather([_look([A, B], reason="not_today")] * 3, "casual") == Dislikes()

    def test_a_piece_suits_an_occasion_badly_after_the_second_time(self):
        once = [_look([A, B], reason="occasion", day=1)]
        twice = [*once, _look([A, C], reason="occasion", day=2)]
        assert gather(once, "casual").wrong_for_occasion == frozenset()
        assert gather(twice, "casual").wrong_for_occasion == {A}
        assert gather(twice, "work").wrong_for_occasion == frozenset()

    @pytest.mark.parametrize(
        "yes", [{"status": YES}, {"status": OutfitStatus.pending, "worn": True}, {"worn": True}]
    )
    def test_a_later_yes_cancels_an_earlier_no(self, yes):
        noes = [
            _look([A, B], reason="clash", named=[A, B], day=1),
            _look([A, B], reason="piece", named=[A], day=2),
            _look([A, B], day=3),
        ]
        assert gather([*noes, _look([A, B], day=4, **yes)], "casual") == Dislikes()

    def test_an_earlier_yes_does_not(self):
        looks = [_look([A, B], reason="piece", named=[A], day=5), _look([A, B], YES, day=4)]
        assert gather(looks).pieces == {A}

    def test_what_was_asked_for_is_not_held_against_an_outfit(self):
        dislikes = Dislikes(pieces=frozenset([A]), pairs=frozenset([frozenset([A, B])]))
        assert dislikes.named_in([A, B, C]) == 2
        assert dislikes.named_in([A, B, C], wanted=[A]) == 1
        assert dislikes.named_in([A, B, C], wanted=[A, B]) == 0


KINDS = (
    ("t-shirt", "black"),
    ("shirt", "white"),
    ("jeans", "blue"),
    ("pants", "gray"),
    ("sneakers", "white"),
)


@pytest_asyncio.fixture
async def wardrobe(db_session, test_user) -> list[ClothingItem]:
    items = [
        ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=kind,
            primary_color=color,
            image_path=f"{kind}.jpg",
            status=ItemStatus.ready,
        )
        for kind, color in KINDS
    ]
    db_session.add_all(items)
    await db_session.commit()
    return items


async def _suggested(db_session, user, items, *, days_ago=0, **fields) -> Outfit:
    values = {
        "id": uuid4(),
        "user_id": user.id,
        "occasion": "casual",
        "scheduled_for": date(2026, 1, 1),
        "status": OutfitStatus.pending,
        "source": OutfitSource.on_demand,
    }
    if days_ago:
        values["created_at"] = values["responded_at"] = datetime.now(UTC) - timedelta(days=days_ago)
    outfit = Outfit(**{**values, **fields})
    db_session.add(outfit)
    await db_session.flush()
    db_session.add_all(
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=n) for n, item in enumerate(items)
    )
    await db_session.commit()
    return outfit


async def _dismiss(client, headers, outfit, items=(), reason=None):
    return await client.post(
        f"/api/v1/outfits/{outfit.id}/reject",
        json={"item_ids": [str(item.id) for item in items], "reason": reason},
        headers=headers,
    )


async def _named(db_session, user) -> Dislikes:
    return await DislikeService(db_session, user.id).named()


class TestDismissing:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("named", "reason", "stored"),
        [
            ([0], None, RejectReason.piece),
            ([0, 2], "occasion", RejectReason.clash),
            ([], "occasion", RejectReason.occasion),
            ([], "not_today", RejectReason.not_today),
            ([], None, None),
        ],
    )
    async def test_the_reason_is_stored(
        self, client, db_session, test_user, auth_headers, wardrobe, named, reason, stored
    ):
        outfit = await _suggested(db_session, test_user, [wardrobe[n] for n in (0, 2, 4)])
        blamed = [wardrobe[n] for n in named]
        ids = {item.id for item in blamed}
        response = await _dismiss(client, auth_headers, outfit, blamed, reason)
        assert response.status_code == 200, response.text
        await db_session.refresh(outfit)
        assert outfit.status == NO and outfit.reject_reason == stored
        assert set(outfit.reject_item_ids or []) == ids

    @pytest.mark.asyncio
    async def test_a_piece_of_another_outfit_is_refused(
        self, client, db_session, test_user, auth_headers, wardrobe
    ):
        outfit = await _suggested(db_session, test_user, wardrobe[:2])
        response = await _dismiss(client, auth_headers, outfit, [wardrobe[4]])
        assert response.status_code == 400
        await db_session.refresh(outfit)
        assert outfit.status == OutfitStatus.pending

    @pytest.mark.asyncio
    async def test_accepting_it_after_all_drops_the_reason(
        self, client, db_session, test_user, auth_headers, wardrobe
    ):
        outfit = await _suggested(db_session, test_user, wardrobe[:2])
        await _dismiss(client, auth_headers, outfit, [wardrobe[0]])
        await client.post(f"/api/v1/outfits/{outfit.id}/accept", headers=auth_headers)
        await db_session.refresh(outfit)
        assert (outfit.reject_reason, outfit.reject_item_ids) == (None, None)
        assert await _named(db_session, test_user) == Dislikes()

    @pytest.mark.asyncio
    async def test_old_dislikes_fade(self, db_session, test_user, wardrobe):
        for days, expected in ((REMEMBER_DAYS + 1, 0), (REMEMBER_DAYS - 1, 1)):
            await _suggested(
                db_session,
                test_user,
                wardrobe[:2],
                days_ago=days,
                status=NO,
                reject_reason="piece",
                reject_item_ids=[wardrobe[0].id],
            )
            assert len((await DislikeService(db_session, test_user.id).named()).pieces) == expected


class TestLearningPage:
    @pytest.mark.asyncio
    async def test_dislikes_are_listed_and_can_be_forgotten(
        self, client, db_session, test_user, auth_headers, wardrobe
    ):
        tee, shirt, jeans = (str(item.id) for item in wardrobe[:3])
        for named in ([0], [1, 2]):
            outfit = await _suggested(db_session, test_user, wardrobe[:3])
            await _dismiss(client, auth_headers, outfit, [wardrobe[n] for n in named])

        listed = (await client.get(DISLIKES, headers=auth_headers)).json()
        assert [item["id"] for item in listed["pieces"]] == [tee]
        assert [{item["id"] for item in pair} for pair in listed["pairs"]] == [{shirt, jeans}]

        for ids in ([tee], [jeans, shirt]):
            url = f"{DISLIKES}/forget"
            for expected in (204, 404):
                response = await client.post(url, json={"item_ids": ids}, headers=auth_headers)
                assert response.status_code == expected
        assert (await client.get(DISLIKES, headers=auth_headers)).json() == {
            "pieces": [],
            "pairs": [],
        }


class TestPairScoresAndProfile:
    async def _learn(self, db_session, user) -> tuple[dict, dict]:
        profile = await LearningService(db_session).recompute_learning_profile(user.id)
        rows = await db_session.scalars(
            select(ItemPairScore).where(ItemPairScore.user_id == user.id)
        )
        scores = {frozenset((r.item1_id, r.item2_id)): float(r.compatibility_score) for r in rows}
        return scores, profile.color_scores

    @pytest.mark.asyncio
    async def test_answers_without_feedback_reach_the_pair_scores(
        self, db_session, test_user, wardrobe
    ):
        tee, shirt, jeans, pants, _ = wardrobe
        for _ in range(2):
            await _suggested(db_session, test_user, [tee, jeans], status=NO)
            await _suggested(db_session, test_user, [shirt, pants], status=YES)
        scores, _ = await self._learn(db_session, test_user)
        assert scores[frozenset((tee.id, jeans.id))] < 0 < scores[frozenset((shirt.id, pants.id))]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("reason", "named", "colors", "pairs"),
        [
            (None, None, {"black", "blue", "white"}, 3),
            ("piece", [0], {"black"}, 0),
            ("clash", [0, 2], set(), 1),
            ("occasion", None, set(), 0),
            ("not_today", None, set(), 0),
        ],
    )
    async def test_only_what_was_blamed_is_learned_from(
        self, db_session, test_user, wardrobe, reason, named, colors, pairs
    ):
        await _suggested(
            db_session,
            test_user,
            [wardrobe[n] for n in (0, 2, 4)],
            status=NO,
            reject_reason=reason,
            reject_item_ids=[wardrobe[n].id for n in named] if named else None,
        )
        scores, learned = await self._learn(db_session, test_user)
        assert set(learned) == colors
        assert len(scores) == pairs


class TestSuggestions:
    """The model always offers tee, jeans, sneakers first and shirt, pants, sneakers second."""

    async def _suggest(self, db_session, user: User, wardrobe, include=()) -> tuple[set, str]:
        prompts = []
        options = ([0, 2, 4], [1, 3, 4])

        async def answer(prompt, **kwargs):
            prompts.append(prompt)
            numbers = {number_of(prompt, item): item for item in wardrobe}
            back = {item.id: number for number, item in numbers.items()}
            outfits = [
                {"items": [back[wardrobe[n].id] for n in o], "headline": "Look"} for o in options
            ]
            return MagicMock(content=json.dumps({"outfits": outfits}), model="m", endpoint="e")

        def number_of(prompt, item):
            return next(n for n, item_id in self.numbers.items() if item_id == item.id)

        service = RecommendationService(db_session)
        original = service._format_items_for_prompt

        def remember(*args, **kwargs):
            text_, self.numbers = original(*args, **kwargs)
            return text_, self.numbers

        user = await db_session.get(User, user.id)
        user.preferences = None
        ai = MagicMock(generate_text=answer)
        with (
            patch("app.services.recommendation_service.AIService", return_value=ai),
            patch.object(service, "_format_items_for_prompt", remember),
        ):
            outfits = await service.generate_recommendations(
                user=user,
                occasion="casual",
                weather_override=WeatherData(
                    temperature=20,
                    feels_like=20,
                    humidity=50,
                    precipitation_chance=0,
                    precipitation_mm=0,
                    wind_speed=5,
                    condition="clear",
                    condition_code=0,
                    is_day=True,
                    uv_index=3,
                    timestamp=datetime.now(UTC),
                ),
                include_items=list(include),
            )
        return {oi.item_id for oi in outfits[0].items}, prompts[0]

    @pytest.mark.asyncio
    async def test_the_first_option_wins_without_dislikes(self, db_session, test_user, wardrobe):
        ids = [item.id for item in wardrobe]
        chosen, prompt = await self._suggest(db_session, test_user, wardrobe)
        assert chosen == {ids[0], ids[2], ids[4]}
        assert "does not want these worn together" not in prompt

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("reason", "named"), [("piece", [0]), ("clash", [0, 2]), (None, None), ("occasion", None)]
    )
    async def test_an_option_that_repeats_a_dislike_goes_last_and_is_not_kept(
        self, db_session, test_user, wardrobe, no_suggestion_cache, reason, named
    ):
        ids = [item.id for item in wardrobe]
        await _suggested(
            db_session,
            test_user,
            [wardrobe[n] for n in (0, 2, 4)],
            status=NO,
            reject_reason=reason,
            reject_item_ids=[ids[n] for n in named] if named else None,
        )
        chosen, prompt = await self._suggest(db_session, test_user, wardrobe)
        assert chosen == {ids[1], ids[3], ids[4]}
        assert ("does not want these worn together" in prompt) == (reason == "clash")
        no_suggestion_cache.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_disliked_piece_is_still_used_when_asked_for(
        self, db_session, test_user, wardrobe
    ):
        ids = [item.id for item in wardrobe]
        await _suggested(
            db_session,
            test_user,
            [wardrobe[0], wardrobe[2]],
            status=NO,
            reject_reason="piece",
            reject_item_ids=[ids[0]],
        )
        chosen, _ = await self._suggest(db_session, test_user, wardrobe, include=[ids[0]])
        assert ids[0] in chosen

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("reason", "named", "left_out"),
        [
            (None, None, {0, 2, 4}),
            ("not_today", None, {0, 2, 4}),
            ("piece", [0], {0}),
            ("clash", [0, 2], set()),
        ],
    )
    async def test_naming_the_problem_keeps_the_rest_available_today(
        self, db_session, test_user, wardrobe, reason, named, left_out
    ):
        ids = [item.id for item in wardrobe]
        await _suggested(
            db_session,
            test_user,
            [wardrobe[n] for n in (0, 2, 4)],
            status=NO,
            reject_reason=reason,
            reject_item_ids=[ids[n] for n in named] if named else None,
        )
        excluded = await RecommendationService(db_session)._get_rejected_item_ids(
            test_user, "casual", date(2026, 1, 1)
        )
        assert excluded == {ids[n] for n in left_out}


@pytest.mark.asyncio
async def test_the_migration_can_be_undone(db_session):
    query = text("SELECT 1 FROM information_schema.columns WHERE column_name = 'reject_reason'")
    async with migration_downgrade(db_session, "e6a1c9d3b7f2"):
        assert await db_session.scalar(query) is None
    assert await db_session.scalar(query) == 1
