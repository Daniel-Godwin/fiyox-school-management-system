"""Schools the platform owner is talking to, from the first request to permanent use.

A row starts as a "Request a pilot" form from the public site, or is added by
hand. It holds the owner's own notes, so no school ever sees it. Once the school
has an account, `school_id` points at it, and erasing that school erases this too.
"""
from datetime import date

from sqlalchemy import JSON, Boolean, Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDMixin, TimestampMixin


class DemoRequest(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "demo_requests"

    school_name: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255))     # "" when added by hand without one
    phone: Mapped[str | None] = mapped_column(String(40))
    message: Mapped[str | None] = mapped_column(Text)

    # attended to; the date is unknown for requests handled before it was kept
    handled: Mapped[bool] = mapped_column(Boolean, default=False)
    contacted_on: Mapped[date | None] = mapped_column(Date)
    training_on: Mapped[date | None] = mapped_column(Date)
    training_done_on: Mapped[date | None] = mapped_column(Date)
    pilot_started_on: Mapped[date | None] = mapped_column(Date)
    pilot_ends_on: Mapped[date | None] = mapped_column(Date)
    terms_agreed_on: Mapped[date | None] = mapped_column(Date)
    permanent_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    checklist: Mapped[list | None] = mapped_column(JSON)   # [{"text": ..., "done": ...}]
    school_id: Mapped[str | None] = mapped_column(
        ForeignKey("schools.id", ondelete="SET NULL"), unique=True)

    @property
    def stage(self) -> str:
        if self.permanent_on:
            return "permanent"
        if self.pilot_started_on:
            return "pilot"
        if self.training_on or self.training_done_on:
            return "training"
        return "contacted" if self.handled else "new"
