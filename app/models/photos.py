"""Profile pictures, in a table of their own so that no list of people ever
carries pictures along with it."""
from sqlalchemy import ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class UserPhoto(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "user_photos"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    # empty for the platform owner, who belongs to no school
    school_id: Mapped[str | None] = mapped_column(
        ForeignKey("schools.id", ondelete="CASCADE"), index=True, nullable=True)
    # always a square JPEG made by app.services.photos, never the file as sent
    image: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    mime: Mapped[str] = mapped_column(String(20), default="image/jpeg", nullable=False)
