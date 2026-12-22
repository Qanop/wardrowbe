from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.item import ClothingItem, ItemStatus

READY = ItemStatus.ready
ANALYTICS = "/api/v1/analytics"
PREFERENCES = "/api/v1/users/me/preferences"


@pytest.fixture
def add_items(db_session, test_user):
    async def add(*rows):
        items = [
            ClothingItem(
                user_id=test_user.id,
                type="shirt",
                name=name,
                image_path=f"test/{name}.jpg",
                status=status,
                purchase_price=price,
                wear_count=wears,
            )
            for name, price, wears, status in rows
        ]
        db_session.add_all(items)
        await db_session.commit()
        return items

    return add


@pytest.mark.asyncio
class TestCostPerWear:
    async def test_value_lists_split_the_priced_items(
        self, client: AsyncClient, auth_headers, add_items
    ):
        await add_items(
            ("jeans", 80, 40, READY),
            ("tee", 20, 4, READY),
            ("boots", 150, 3, READY),
            ("gala", Decimal("99.99"), 0, READY),
            ("gift", 0, 9, READY),
            ("no price", None, 5, READY),
            ("archived", 500, 1, ItemStatus.archived),
        )

        value = (await client.get(ANALYTICS, headers=auth_headers)).json()["value"]

        assert (value["priced_items"], value["total_spent"]) == (5, 349.99)
        assert [(i["name"], i["cost_per_wear"]) for i in value["best"]] == [
            ("jeans", 2.0),
            ("tee", 5.0),
        ]
        assert [(i["name"], i["cost_per_wear"]) for i in value["worst"]] == [
            ("gala", 99.99),
            ("boots", 50.0),
        ]

    async def test_no_prices_means_an_empty_section(
        self, client: AsyncClient, auth_headers, add_items
    ):
        await add_items(("tee", None, 4, READY))

        value = (await client.get(ANALYTICS, headers=auth_headers)).json()["value"]

        assert value == {"priced_items": 0, "total_spent": 0.0, "best": [], "worst": []}

    async def test_never_worn_pieces_are_not_good_value(
        self, client: AsyncClient, auth_headers, add_items
    ):
        await add_items(("cheap", 1, 0, READY), ("dear", 100, 0, READY))

        value = (await client.get(ANALYTICS, headers=auth_headers)).json()["value"]

        assert value["best"] == []
        assert [i["name"] for i in value["worst"]] == ["dear"]

    async def test_a_price_is_saved_shown_per_wear_and_cleared(
        self, client: AsyncClient, auth_headers, add_items
    ):
        [item] = await add_items(("tee", None, 4, READY))
        url = f"/api/v1/items/{item.id}"

        saved = await client.patch(
            url,
            json={"purchase_price": 21, "purchase_date": "2026-05-01"},
            headers=auth_headers,
        )
        assert saved.json()["cost_per_wear"] == 5.25
        assert saved.json()["purchase_date"] == "2026-05-01"

        cleared = await client.patch(url, json={"purchase_price": None}, headers=auth_headers)
        assert (cleared.json()["purchase_price"], cleared.json()["cost_per_wear"]) == (None, None)

    @pytest.mark.parametrize("price", [-1, 100_000_000, 1.234])
    async def test_impossible_prices_are_refused(
        self, client: AsyncClient, auth_headers, add_items, price
    ):
        [item] = await add_items(("tee", None, 4, READY))
        response = await client.patch(
            f"/api/v1/items/{item.id}", json={"purchase_price": price}, headers=auth_headers
        )
        assert response.status_code == 422

    async def test_currency_is_a_code(self, client: AsyncClient, auth_headers):
        saved = await client.patch(PREFERENCES, json={"currency": "PLN"}, headers=auth_headers)
        refused = await client.patch(PREFERENCES, json={"currency": "zloty"}, headers=auth_headers)

        assert saved.json()["currency"] == "PLN"
        assert refused.status_code == 422

    async def test_an_unworn_bargain_does_not_take_a_place_among_the_best(
        self, client: AsyncClient, auth_headers, add_items
    ):
        await add_items(
            ("a", 10, 5, READY),
            ("unworn", 5, 0, READY),
            ("b", 60, 10, READY),
            ("c", 50, 1, READY),
            ("d", 100, 1, READY),
        )

        value = (await client.get(ANALYTICS, headers=auth_headers)).json()["value"]

        assert [item["name"] for item in value["best"]] == ["a", "b"]
        assert [item["name"] for item in value["worst"]] == ["d", "c"]
