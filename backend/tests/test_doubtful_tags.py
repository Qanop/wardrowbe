"""Tags that the description contradicts, for the user to decide about."""

import pytest
import pytest_asyncio

from app.models.item import ClothingItem, ItemStatus

URL = "/api/v1/items/doubtful-tags"


@pytest_asyncio.fixture
async def add(db_session, test_user):
    async def add_item(**change):
        item = ClothingItem(
            **{
                "user_id": test_user.id,
                "type": "hoodie",
                "primary_color": "gray",
                "colors": ["gray", "white"],
                "pattern": "solid",
                "tags": {"primary_color": "gray", "colors": ["gray", "white"], "pattern": "solid"},
                "ai_description": "This navy blue hoodie has a drawstring.",
                "image_path": "test/a.jpg",
                "status": ItemStatus.ready,
                **change,
            }
        )
        db_session.add(item)
        await db_session.commit()
        return str(item.id)

    return add_item


@pytest.mark.asyncio
class TestDoubtfulTags:
    async def _list(self, client, headers):
        response = await client.get(URL, headers=headers)
        assert response.status_code == 200
        return response.json()

    async def test_only_what_the_description_contradicts(self, client, auth_headers, add):
        color = await add()
        both = await add(pattern="striped")
        pattern = await add(pattern="striped", ai_description="This gray polo has a collar.")
        await add(ai_description="This gray hoodie has a drawstring.")
        await add(ai_description=None)
        await add(is_archived=True)
        await add(status=ItemStatus.processing)

        found = {
            i["id"]: (i["color"], i["pattern"]) for i in await self._list(client, auth_headers)
        }
        assert found == {
            color: (["gray", "navy"], None),
            both: (["gray", "navy"], ["striped", "solid"]),
            pattern: (None, ["striped", "solid"]),
        }

    @pytest.mark.parametrize("chosen", ["navy", "gray"])
    async def test_an_answer_settles_it(self, client, auth_headers, add, chosen):
        item = await add()
        response = await client.patch(
            f"/api/v1/items/{item}", json={"primary_color": chosen}, headers=auth_headers
        )
        assert response.json()["colors"] == [chosen, "white"]
        assert await self._list(client, auth_headers) == []

    async def test_a_pattern_is_answered_through_the_tags(self, client, auth_headers, add):
        item = await add(pattern="striped", ai_description="This gray polo has a collar.")
        response = await client.patch(
            f"/api/v1/items/{item}", json={"tags": {"pattern": "solid"}}, headers=auth_headers
        )
        assert response.json()["pattern"] == "solid"
        assert response.json()["primary_color"] == "gray"
        assert await self._list(client, auth_headers) == []
