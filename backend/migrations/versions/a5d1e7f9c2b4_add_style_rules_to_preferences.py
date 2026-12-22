"""store the user's standing style rules

Revision ID: a5d1e7f9c2b4
Revises: f4c9d6e8b1a3
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a5d1e7f9c2b4"
down_revision: str | None = "f4c9d6e8b1a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences",
        sa.Column("style_rules", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "style_rules")
