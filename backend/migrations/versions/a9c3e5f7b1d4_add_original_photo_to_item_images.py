"""keep the untouched photo with an additional image

Revision ID: a9c3e5f7b1d4
Revises: f7b2d4e8a1c5
"""

import sqlalchemy as sa
from alembic import op

revision = "a9c3e5f7b1d4"
down_revision = "f7b2d4e8a1c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("item_images", sa.Column("original_image_path", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("item_images", "original_image_path")
