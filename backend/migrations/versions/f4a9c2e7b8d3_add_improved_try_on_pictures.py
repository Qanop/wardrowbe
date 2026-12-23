"""keep an improved picture next to an outfit's plain try-on picture

Revision ID: f4a9c2e7b8d3
Revises: d2f6b8a4c1e7
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4a9c2e7b8d3"
down_revision: str | None = "d2f6b8a4c1e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "try_on_pictures"
KEY = "try_on_pictures_pkey"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("kind", sa.String(20), server_default="plain", nullable=False))
    op.add_column(TABLE, sa.Column("changes", postgresql.JSONB(), nullable=True))
    op.drop_constraint(KEY, TABLE, type_="primary")
    op.create_primary_key(KEY, TABLE, ["outfit_id", "kind"])


def downgrade() -> None:
    op.execute(f"DELETE FROM {TABLE} WHERE kind <> 'plain'")
    op.drop_constraint(KEY, TABLE, type_="primary")
    op.create_primary_key(KEY, TABLE, ["outfit_id"])
    op.drop_column(TABLE, "changes")
    op.drop_column(TABLE, "kind")
