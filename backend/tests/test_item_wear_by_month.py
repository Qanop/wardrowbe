from datetime import date

import pytest

from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.services.item_service import ItemService


@pytest.mark.asyncio
async def test_every_one_of_the_last_six_months_is_counted(db_session, test_user):
    item = ClothingItem(
        user_id=test_user.id, type="shirt", image_path="a.jpg", status=ItemStatus.ready
    )
    db_session.add(item)
    await db_session.flush()
    # 30-day steps back from 1 March skip February.
    for worn_at in (date(2025, 9, 30), date(2025, 10, 1), date(2026, 2, 10)):
        db_session.add(ItemHistory(item_id=item.id, worn_at=worn_at))
    await db_session.flush()

    stats = await ItemService(db_session).get_wear_stats(item, date(2026, 3, 1))

    assert stats["wear_by_month"] == {
        "2025-10": 1,
        "2025-11": 0,
        "2025-12": 0,
        "2026-01": 0,
        "2026-02": 1,
        "2026-03": 0,
    }
