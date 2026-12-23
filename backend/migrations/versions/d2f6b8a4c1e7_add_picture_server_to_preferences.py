"""add the user's own ComfyUI server to the preferences

Revision ID: d2f6b8a4c1e7
Revises: c4e8a2b6d9f1
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d2f6b8a4c1e7"
down_revision: str | None = "c4e8a2b6d9f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_preferences", sa.Column("picture_server", postgresql.JSONB(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "picture_server")
