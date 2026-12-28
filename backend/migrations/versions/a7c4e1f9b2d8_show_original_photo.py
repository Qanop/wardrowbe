"""setting to show the original photo of an item

Revision ID: a7c4e1f9b2d8
Revises: f3a9d2c6b1e4
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c4e1f9b2d8"
down_revision: str | None = "f3a9d2c6b1e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences",
        sa.Column("show_original_photo", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "show_original_photo")
