"""Money the school gives up on every bill of one student, until a set day."""
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Money, TenantMixin, TimestampMixin, UUIDMixin


class Scholarship(Base, UUIDMixin, TimestampMixin, TenantMixin):
    """A share of each bill or a fixed amount off it, never both."""
    __tablename__ = "scholarships"
    __table_args__ = (
        CheckConstraint("(percent IS NULL) <> (amount IS NULL)", name="ck_scholarship_one_kind"),
        Index("uq_scholarship_standing", "student_id", unique=True,
              postgresql_where=text("stopped_at IS NULL"),
              sqlite_where=text("stopped_at IS NULL")),
    )

    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    percent: Mapped[int | None] = mapped_column(Integer)
    amount: Mapped[float | None] = mapped_column(Money)
    ends_on: Mapped[date] = mapped_column(Date)         # the last day a new bill gets it
    reason: Mapped[str] = mapped_column(String(300))
    requested_by: Mapped[str] = mapped_column(String(36))
    approved_by: Mapped[str] = mapped_column(String(36))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_by: Mapped[str | None] = mapped_column(String(36))
    stop_reason: Mapped[str | None] = mapped_column(String(300))
