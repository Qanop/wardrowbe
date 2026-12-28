"""put any new look on the inspo board

Revision ID: c3f8b5d2e7a1
Revises: a7c4e1f9b2d8
Create Date: 2026-12-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3f8b5d2e7a1"
down_revision: str | None = "a7c4e1f9b2d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "inspo_looks", sa.Column("new_look_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_inspo_looks_new_look_id",
        "inspo_looks",
        "new_looks",
        ["new_look_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint("uq_inspo_looks_new_look_id", "inspo_looks", ["new_look_id"])
    # The morning looks are on the board already: the first copy made after each was asked for.
    op.execute(
        """
        UPDATE inspo_looks SET new_look_id = pair.new_look
        FROM (
            SELECT DISTINCT ON (copy.id) copy.id AS copy, look.id AS new_look
            FROM new_looks look
            CROSS JOIN LATERAL (
                SELECT id FROM inspo_looks
                WHERE user_id = look.user_id AND style = look.style
                    AND created_at BETWEEN look.requested_at
                        AND look.requested_at + interval '1 day'
                ORDER BY created_at LIMIT 1
            ) copy
            WHERE look.morning AND look.image_path IS NOT NULL
            ORDER BY copy.id, look.requested_at DESC
        ) pair
        WHERE inspo_looks.id = pair.copy
        """
    )


def downgrade() -> None:
    op.drop_column("inspo_looks", "new_look_id")
