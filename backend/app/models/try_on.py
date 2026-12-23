import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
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
