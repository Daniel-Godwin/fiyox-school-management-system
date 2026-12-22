"""Attendance — one row per student per school day, split into two sessions.

Each school day has a *morning* and an *afternoon* session (the Nigerian
register's `\\` and `/`, a full present day being `\\/`). Marking is an upsert:
re-marking the same day updates the row (changes are audited old->new), so a
teacher can correct a mistake without duplicates.

The legacy single `status` column is kept (and still written) for backward
compatibility with analytics/export while the UI migrates to split sessions;
the two session columns are the source of truth for report-card attendance.
"""
import enum
from datetime import date
from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, UUIDMixin, TimestampMixin, TenantMixin


class AttendanceStatus(str, enum.Enum):
    """Legacy whole-day status (kept for back-compat with existing consumers)."""
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"
    EXCUSED = "excused"


class SessionStatus(str, enum.Enum):
    """Status of a single roll-call session (morning or afternoon).

    HOLIDAY marks a non-school session, which is excluded from "Times School
    Opened" and therefore from every attendance total and percentage.
    """
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"
    SICK = "sick"
    EXCUSED = "excused"
    HOLIDAY = "holiday"


# sessions where the child counts as having attended (for Times Present / %)
PRESENT_LIKE = {SessionStatus.PRESENT.value, SessionStatus.LATE.value}


class Attendance(Base, UUIDMixin, TimestampMixin, TenantMixin):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("student_id", "date", name="uq_attendance_student_day"),
    )

    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    arm_id: Mapped[str] = mapped_column(ForeignKey("class_arms.id"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    # legacy whole-day status — kept nullable and still written so analytics and
    # exports that read it keep working until they move to the session columns.
    status: Mapped[AttendanceStatus | None] = mapped_column(String(10), nullable=True)
    # the two roll-call sessions — the source of truth for report-card totals
    morning_status: Mapped[SessionStatus] = mapped_column(
        String(10), default=SessionStatus.PRESENT, server_default="present")
    afternoon_status: Mapped[SessionStatus] = mapped_column(
        String(10), default=SessionStatus.PRESENT, server_default="present")
    remark: Mapped[str | None] = mapped_column(String(200))
    recorded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
