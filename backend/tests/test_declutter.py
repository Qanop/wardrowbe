"""The declutter list: what is offered, and what each decision does to it."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.user import User
from app.services.declutter import declutter_candidates
from app.services.wardrobe_review import KEEP_DAYS, MIN_LOGGED_DAYS, review_wardrobe
from app.utils.timezone import get_user_today

TODAY = date(2026, 12, 22)
LOGGED = [TODAY - timedelta(days=n) for n in range(MIN_LOGGED_DAYS)]
DECLUTTER = "/api/v1/style/declutter"


def _item(type_: str = "shirt", *, today: date = TODAY, **fields) -> ClothingItem:
    values = {
        "id": uuid4(),
        "type": type_,
        "image_path": "x.jpg",
        "status": ItemStatus.ready,
        "wear_count": 3,
        "favorite": False,
        "is_archived": False,
        "created_at": datetime(today.year, today.month, 1, tzinfo=UTC) - timedelta(days=500),
        "last_worn_at": today - timedelta(days=5),
    }
    return ClothingItem(**{**values, **fields})


def _worn_basics(**fields) -> list[ClothingItem]:
    return [_item(t, **fields) for t in ("shirt", "pants", "shoes", "jacket", "dress")]


def _offered(items, worn_days=LOGGED):
    found = declutter_candidates([*_worn_basics(), *items], today=TODAY, worn_days=worn_days)
    return [(c.item, c.reason) for c in found]


UNWORN = {"wear_count": 0, "last_worn_at": None}


class TestCandidates:
    def test_a_small_wardrobe_offers_nothing(self):
        assert declutter_candidates([_item(**UNWORN)], today=TODAY, worn_days=LOGGED) == []

    def test_wears_logged_before_a_piece_was_added_say_nothing_about_it(self):
        added = datetime(2026, 9, 1, tzinfo=UTC)
        before = [added.date() - timedelta(days=n) for n in range(1, MIN_LOGGED_DAYS + 1)]
        piece = _item(created_at=added, **UNWORN)

        assert _offered([piece], before) == []
        assert _offered([piece]) == [(piece, "neverWorn")]

    def test_a_kept_piece_comes_back_after_the_keep_period(self):
        kept = _item(declutter_kept_on=TODAY - timedelta(days=KEEP_DAYS - 1), **UNWORN)
        assert _offered([kept]) == []
        review = review_wardrobe([*_worn_basics(), kept], today=TODAY, worn_days=LOGGED)
        assert review.retire == []

        kept.declutter_kept_on = TODAY - timedelta(days=KEEP_DAYS)
        assert _offered([kept]) == [(kept, "neverWorn")]

    def test_lookalikes_leave_out_the_most_worn_and_still_count_the_kept(self):
        same = [_item("t-shirt", primary_color="black", wear_count=n) for n in range(1, 5)]
        same[0].declutter_kept_on = TODAY
        found = declutter_candidates([*_worn_basics(), *same], today=TODAY, worn_days=[])

        assert [(c.item, c.reason, c.group_total) for c in found] == [
            (same[1], "lookalikes", 4),
            (same[2], "lookalikes", 4),
        ]

    def test_a_piece_with_two_reasons_is_offered_once(self):
        same = [_item("t-shirt", primary_color="black", wear_count=n) for n in range(2, 5)]
        never = _item("t-shirt", primary_color="black", **UNWORN)

        assert _offered([never, *same]) == [
            (never, "neverWorn"),
            (same[0], "lookalikes"),
            (same[1], "lookalikes"),
        ]


@pytest.fixture
def add_wardrobe(db_session):
    """Five worn basics, a full wear log and one piece that was never worn."""

    async def add(user: User, *, logged_days: int = MIN_LOGGED_DAYS) -> ClothingItem:
        today = get_user_today(user)
        basics = _worn_basics(today=today)
        never = _item(
            "coat",
            today=today,
            name="Loden",
            brand="Acme",
            material="wool",
            tags={"size": "M"},
            purchase_price=Decimal("80.00"),
            **UNWORN,
        )
        for item in (*basics, never):
            item.user_id = user.id
            db_session.add(item)
        await db_session.flush()
        for n in range(logged_days):
            # Two pieces on one day are still one day of logging.
            for item in basics[:2]:
                db_session.add(ItemHistory(item_id=item.id, worn_at=today - timedelta(days=n)))
        await db_session.commit()
        return never

    return add


@pytest.fixture
async def other_user(db_session) -> User:
    user = User(
        external_id=f"other-{uuid4()}", email=f"other-{uuid4()}@example.com", display_name="Other"
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest.mark.asyncio
class TestDeclutterEndpoints:
    async def _listed(self, client: AsyncClient, headers) -> list[dict]:
        response = await client.get(DECLUTTER, headers=headers)
        assert response.status_code == 200, response.json()
        return response.json()["items"]

    @pytest.mark.parametrize(
        ("method", "path"),
        [("GET", ""), ("PUT", f"/{uuid4()}/keep"), ("DELETE", f"/{uuid4()}/keep")],
    )
    async def test_all_need_a_signed_in_user(self, client: AsyncClient, method, path):
        assert (await client.request(method, DECLUTTER + path)).status_code == 401

    async def test_lists_the_stored_facts(
        self, client: AsyncClient, test_user, auth_headers, add_wardrobe
    ):
        await add_wardrobe(test_user)

        [piece] = await self._listed(client, auth_headers)

        assert piece["reason"] == "neverWorn"
        assert (piece["name"], piece["brand"], piece["material"], piece["size"]) == (
            "Loden",
            "Acme",
            "wool",
            "M",
        )
        assert (piece["wear_count"], piece["last_worn_at"]) == (0, None)
        assert (piece["purchase_price"], piece["cost_per_wear"]) == (80, 80)

    async def test_an_account_with_few_logged_days_is_not_told_what_it_never_wears(
        self, client: AsyncClient, test_user, auth_headers, add_wardrobe
    ):
        await add_wardrobe(test_user, logged_days=MIN_LOGGED_DAYS - 1)

        assert await self._listed(client, auth_headers) == []
        review = await client.get("/api/v1/style/wardrobe-review", headers=auth_headers)
        assert (review.json()["retire"], review.json()["enough_wear_logged"]) == ([], False)

    async def test_keep_and_its_undo(
        self, client: AsyncClient, test_user, auth_headers, add_wardrobe
    ):
        piece = await add_wardrobe(test_user)
        keep = f"{DECLUTTER}/{piece.id}/keep"

        assert (await client.put(keep, headers=auth_headers)).status_code == 204
        assert await self._listed(client, auth_headers) == []
        assert (await client.delete(keep, headers=auth_headers)).status_code == 204
        assert len(await self._listed(client, auth_headers)) == 1

    async def test_the_archive_takes_a_piece_off_the_list_and_restore_puts_it_back(
        self, client: AsyncClient, test_user, auth_headers, add_wardrobe
    ):
        piece = await add_wardrobe(test_user)
        item = f"/api/v1/items/{piece.id}"

        sold = await client.post(f"{item}/archive", json={"reason": "sell"}, headers=auth_headers)
        assert sold.json()["archive_reason"] == "sell"
        assert await self._listed(client, auth_headers) == []
        await client.post(f"{item}/restore", headers=auth_headers)
        assert len(await self._listed(client, auth_headers)) == 1

    async def test_other_users_pieces_are_out_of_reach(
        self, client: AsyncClient, db_session, other_user, auth_headers, add_wardrobe
    ):
        theirs = await add_wardrobe(other_user)

        assert await self._listed(client, auth_headers) == []
        for method in ("PUT", "DELETE"):
            response = await client.request(
                method, f"{DECLUTTER}/{theirs.id}/keep", headers=auth_headers
            )
            assert (response.status_code, response.json()["error_code"]) == (404, "ITEM_NOT_FOUND")
        await db_session.refresh(theirs)
        assert theirs.declutter_kept_on is None
