"""add why an item cannot be worn right now and when it is back

Revision ID: c4e8a2b6d9f1
Revises: a9c3e5f7b1d4
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a2b6d9f1"
down_revision: str | None = "a9c3e5f7b1d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("clothing_items", sa.Column("away_reason", sa.String(20), nullable=True))
    op.add_column("clothing_items", sa.Column("away_until", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("clothing_items", "away_until")
    op.drop_column("clothing_items", "away_reason")
