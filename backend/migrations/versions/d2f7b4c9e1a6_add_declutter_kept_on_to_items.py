"""remember which items the user chose to keep when decluttering

Revision ID: d2f7b4c9e1a6
Revises: b6e2f8a1d3c5
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d2f7b4c9e1a6"
down_revision: str | None = "b6e2f8a1d3c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("clothing_items", sa.Column("declutter_kept_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("clothing_items", "declutter_kept_on")
