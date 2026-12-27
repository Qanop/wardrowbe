import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, false, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TryOnPhoto(Base):
    """The one photo of themselves a user keeps for try-on pictures."""

    __tablename__ = "try_on_photos"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TryOnPicture(Base):
    """An outfit's picture of the user wearing it, one of each kind. A new one replaces it."""

    __tablename__ = "try_on_pictures"

    outfit_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outfits.id", ondelete="CASCADE"), primary_key=True
    )
    # "plain" shows the outfit as it is, "improved" with the changes below.
    kind: Mapped[str] = mapped_column(
        String(20), primary_key=True, default="plain", server_default="plain"
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Set while a picture is being made. A job only writes to the row that carries its id.
    job_id: Mapped[str | None] = mapped_column(String(100))
    # The last finished picture, kept until a new one replaces it.
    image_path: Mapped[str | None] = mapped_column(String(500))
    # What the finished picture adds to the outfit, see services/improve.py.
    changes: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # Why the last job made no picture.
    error_code: Mapped[str | None] = mapped_column(String(50))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ShopTryOn(Base):
    """A picture of the user in a piece they think of buying, made from a photo of the piece."""

    __tablename__ = "shop_try_ons"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Type, colour and pattern of the piece, in the words of the garment vocabulary.
    piece: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # The user's own items worn with it.
    item_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    shop_path: Mapped[str] = mapped_column(String(500), nullable=False)
    # Set while the picture is being made. A job only writes to the row that carries its id.
    job_id: Mapped[str | None] = mapped_column(String(100))
    image_path: Mapped[str | None] = mapped_column(String(500))
    error_code: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class NewLook(Base):
    """A picture of the user in a new style, in clothes they do not own (services/new_looks.py)."""

    __tablename__ = "new_looks"
    __table_args__ = (Index("ix_new_looks_user_id_day", "user_id", "day"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # The user's own day the look was made for.
    day: Mapped[date] = mapped_column(Date, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    style: Mapped[str] = mapped_column(String(30), nullable=False)
    pieces: Mapped[list[dict]] = mapped_column(JSONB, nullable=False)
    pose: Mapped[str] = mapped_column(String(20), nullable=False)
    # Made by itself in the morning. Its picture is also put on the inspo board.
    morning: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Liked looks are kept, the others go after a few days.
    liked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Set while the picture is being made. A job only writes to the row that carries its id.
    job_id: Mapped[str | None] = mapped_column(String(100))
    image_path: Mapped[str | None] = mapped_column(String(500))
    error_code: Mapped[str | None] = mapped_column(String(50))
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
