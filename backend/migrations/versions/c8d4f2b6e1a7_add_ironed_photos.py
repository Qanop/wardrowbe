"""add ironed versions of item photos

Revision ID: c8d4f2b6e1a7
Revises: b7e3d1a9f5c2
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c8d4f2b6e1a7"
down_revision: str | None = "b7e3d1a9f5c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ironed_photos",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clothing_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_path", sa.String(500), nullable=False),
        sa.Column("job_id", sa.String(100), nullable=True),
        sa.Column("image_path", sa.String(500), nullable=True),
        sa.Column("error_code", sa.String(50), nullable=True),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_ironed_photos_item_id", "ironed_photos", ["item_id"])


def downgrade() -> None:
    op.drop_table("ironed_photos")
