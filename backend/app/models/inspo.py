import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class InspoLook(Base):
    """A photo of a look the user likes, with the garments the vision model saw in it."""

    __tablename__ = "inspo_looks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    # NULL until a reading finds something. Never changed after that, because wishlist entries
    # point at positions in it.
    garments: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    # The style of the new look it shows (services/new_looks.py). Then it is a picture of the user
    # made from their photo, and is deleted together with that photo.
    style: Mapped[str | None] = mapped_column(String(30))
    # The look it is a copy of, as long as that one exists.
    new_look_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("new_looks.id", ondelete="SET NULL"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WishlistItem(Base):
    __tablename__ = "wishlist_items"
    __table_args__ = (UniqueConstraint("look_id", "garment", name="uq_wishlist_look_garment"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # The piece is copied rather than referenced, so it stays wanted after its look is deleted.
    look_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inspo_looks.id", ondelete="SET NULL")
    )
    garment: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    color: Mapped[str | None] = mapped_column(String(50))
    pattern: Mapped[str | None] = mapped_column(String(50))
    formality: Mapped[str | None] = mapped_column(String(50))
    fit: Mapped[str | None] = mapped_column(String(50))
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
