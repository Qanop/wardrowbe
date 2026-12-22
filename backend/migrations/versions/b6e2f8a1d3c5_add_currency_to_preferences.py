"""store the currency of the user's purchase prices

Revision ID: b6e2f8a1d3c5
Revises: a5d1e7f9c2b4
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6e2f8a1d3c5"
down_revision: str | None = "a5d1e7f9c2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences",
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "currency")
