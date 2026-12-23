"""add daily pictures of the user in new styles

Revision ID: b7e3d1a9f5c2
Revises: f4a9c2e7b8d3
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7e3d1a9f5c2"
down_revision: str | None = "f4a9c2e7b8d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "new_looks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("style", sa.String(30), nullable=False),
        sa.Column("pieces", postgresql.JSONB(), nullable=False),
        sa.Column("pose", sa.String(20), nullable=False),
        sa.Column("liked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("job_id", sa.String(100), nullable=True),
        sa.Column("image_path", sa.String(500), nullable=True),
        sa.Column("error_code", sa.String(50), nullable=True),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_new_looks_user_id_day", "new_looks", ["user_id", "day"])
    op.add_column(
        "user_preferences",
        sa.Column("daily_looks", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("user_preferences", "daily_looks")
    op.drop_table("new_looks")
