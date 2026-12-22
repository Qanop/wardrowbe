"""store the user's colouring for seasonal colour analysis

Revision ID: f4c9d6e8b1a3
Revises: e3b8a5c7d2f4
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4c9d6e8b1a3"
down_revision: str | None = "e3b8a5c7d2f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences",
        sa.Column("color_profile", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "color_profile")
