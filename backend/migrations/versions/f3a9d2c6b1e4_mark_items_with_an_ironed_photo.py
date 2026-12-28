"""mark items with an ironed photo

Revision ID: f3a9d2c6b1e4
Revises: e5b8c1d7a2f6
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a9d2c6b1e4"
down_revision: str | None = "e5b8c1d7a2f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "clothing_items",
        sa.Column("is_ironed", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("clothing_items", "is_ironed")
