"""Clothes that cannot be worn right now: lent out, being repaired and so on."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.api.style import _wearable_items
from app.models.item import ClothingItem, ItemStatus
from app.services.pairing_service import PairingService
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today

ITEMS = "/api/v1/items"


async def _item(db_session, user, type_="shirt", **fields) -> ClothingItem:
    item = ClothingItem(
        user_id=user.id, type=type_, image_path=f"{uuid4()}.jpg", status=ItemStatus.ready, **fields
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def _candidates(db_session, user, day=None) -> set:
    items = await RecommendationService(db_session).get_candidate_items(
        user, None, "casual", None, [], day=day
    )
    return {item.id for item in items}


@pytest.mark.asyncio
async def test_an_item_is_marked_away_and_brought_back(client, auth_headers, db_session, test_user):
    shirt = await _item(db_session, test_user)
    back = str(get_user_today(test_user) + timedelta(days=5))

    away = await client.put(
        f"{ITEMS}/{shirt.id}/away", json={"reason": "lent", "until": back}, headers=auth_headers
    )
    assert away.status_code == 200
    assert (away.json()["away_reason"], away.json()["away_until"]) == ("lent", back)
    assert away.json()["is_archived"] is False

    returned = await client.delete(f"{ITEMS}/{shirt.id}/away", headers=auth_headers)
    assert (returned.json()["away_reason"], returned.json()["away_until"]) == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("days", [0, -1])
async def test_the_day_it_is_back_must_be_after_today(
    client, auth_headers, db_session, test_user, days
):
    shirt = await _item(db_session, test_user)
    until = str(get_user_today(test_user) + timedelta(days=days))
    response = await client.put(
        f"{ITEMS}/{shirt.id}/away", json={"reason": "repair", "until": until}, headers=auth_headers
    )
    assert response.status_code == 400
    assert response.json()["error_code"] == "AWAY_UNTIL_PAST"


@pytest.mark.asyncio
async def test_unknown_items_and_reasons_are_refused(client, auth_headers, db_session, test_user):
    shirt = await _item(db_session, test_user)
    body = {"reason": "lent"}
    assert (
        await client.put(f"{ITEMS}/{uuid4()}/away", json=body, headers=auth_headers)
    ).status_code == 404
    assert (
        await client.put(f"{ITEMS}/{shirt.id}/away", json={"reason": "lost"}, headers=auth_headers)
    ).status_code == 422
    gone = await _item(db_session, test_user, is_archived=True)
    assert (
        await client.put(f"{ITEMS}/{gone.id}/away", json=body, headers=auth_headers)
    ).status_code == 409


@pytest.mark.asyncio
async def test_suggestions_skip_it_until_the_day_it_is_back(db_session, test_user):
    today = get_user_today(test_user)
    here = await _item(db_session, test_user)
    lent = await _item(db_session, test_user, away_reason="lent")
    soon = await _item(
        db_session, test_user, away_reason="cleaner", away_until=today + timedelta(days=3)
    )

    assert await _candidates(db_session, test_user) == {here.id}
    assert await _candidates(db_session, test_user, today + timedelta(days=2)) == {here.id}
    assert await _candidates(db_session, test_user, today + timedelta(days=3)) == {here.id, soon.id}
    assert lent.id not in await _candidates(db_session, test_user, today + timedelta(days=99))


@pytest.mark.asyncio
async def test_pairings_and_swaps_skip_it(db_session, test_user):
    set_committed_value(test_user, "preferences", None)
    source = await _item(db_session, test_user, "jeans")
    here = await _item(db_session, test_user)
    await _item(db_session, test_user, away_reason="elsewhere")

    paired = await PairingService(db_session).get_available_items(test_user, source.id)
    assert {item.id for item in paired} == {here.id}
    swaps = await _wearable_items(db_session, test_user, None)
    assert {item.id for item in swaps} == {here.id, source.id}


@pytest.mark.asyncio
async def test_the_wardrobe_can_show_only_what_is_away(client, auth_headers, db_session, test_user):
    today = get_user_today(test_user)
    here = await _item(db_session, test_user)
    lent = await _item(db_session, test_user, away_reason="lent")
    returned = await _item(
        db_session, test_user, away_reason="lent", away_until=today - timedelta(days=2)
    )

    async def shown(query: str) -> set:
        response = await client.get(f"{ITEMS}{query}", headers=auth_headers)
        return {item["id"] for item in response.json()["items"]}

    assert await shown("?away=true") == {str(lent.id)}
    assert await shown("?away=false") == {str(here.id), str(returned.id)}
    assert len(await shown("")) == 3
