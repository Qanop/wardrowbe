"""add pictures of the user in a piece from a shop

Revision ID: d2e7a9c4f8b3
Revises: c8d4f2b6e1a7
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d2e7a9c4f8b3"
down_revision: str | None = "c8d4f2b6e1a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shop_try_ons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("piece", postgresql.JSONB(), nullable=False),
        sa.Column("item_ids", postgresql.JSONB(), nullable=False),
        sa.Column("shop_path", sa.String(500), nullable=False),
        sa.Column("job_id", sa.String(100), nullable=True),
        sa.Column("image_path", sa.String(500), nullable=True),
        sa.Column("error_code", sa.String(50), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_shop_try_ons_user_id", "shop_try_ons", ["user_id"])


def downgrade() -> None:
    op.drop_table("shop_try_ons")
