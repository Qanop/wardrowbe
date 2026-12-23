"""add what was wrong with a dismissed outfit

Revision ID: f7b2d4e8a1c5
Revises: e6a1c9d3b7f2
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f7b2d4e8a1c5"
down_revision: str | None = "e6a1c9d3b7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("outfits", sa.Column("reject_reason", sa.String(20), nullable=True))
    op.add_column(
        "outfits",
        sa.Column(
            "reject_item_ids", postgresql.ARRAY(postgresql.UUID(as_uuid=True)), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("outfits", "reject_item_ids")
    op.drop_column("outfits", "reject_reason")
