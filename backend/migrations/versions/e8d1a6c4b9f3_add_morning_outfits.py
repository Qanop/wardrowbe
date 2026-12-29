"""outfits prepared every morning

Revision ID: e8d1a6c4b9f3
Revises: c3f8b5d2e7a1
Create Date: 2026-12-29

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8d1a6c4b9f3"
down_revision: str | None = "c3f8b5d2e7a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outfits", sa.Column("morning", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.add_column(
        "user_preferences",
        sa.Column(
            "morning_outfits",
            sa.ARRAY(sa.String(50)),
            server_default="{casual,office}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "morning_outfits")
    op.drop_column("outfits", "morning")
