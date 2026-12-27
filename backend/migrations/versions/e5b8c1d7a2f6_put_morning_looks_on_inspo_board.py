"""put the looks of the morning on the inspo board

Revision ID: e5b8c1d7a2f6
Revises: d2e7a9c4f8b3
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5b8c1d7a2f6"
down_revision: str | None = "d2e7a9c4f8b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "new_looks",
        sa.Column("morning", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("inspo_looks", sa.Column("style", sa.String(30), nullable=True))


def downgrade() -> None:
    # Without the column nobody could tell that these show the user.
    op.execute("DELETE FROM inspo_looks WHERE style IS NOT NULL")
    op.drop_column("inspo_looks", "style")
    op.drop_column("new_looks", "morning")
