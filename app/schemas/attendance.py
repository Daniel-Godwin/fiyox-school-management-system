"""Attendance schemas.

Backward-compatible with the single-status roll call: a record may carry just
`status` (applied to both sessions) or explicit `morning_status`/
`afternoon_status`. Session fields win when present.
"""
from datetime import date
from pydantic import BaseModel
from app.models.attendance import AttendanceStatus, SessionStatus


class MarkRecord(BaseModel):
    student_id: str
    # legacy whole-day status — applied to both sessions when the per-session
    # fields are absent, so the current single-call UI keeps working unchanged
    status: AttendanceStatus | None = None
    morning_status: SessionStatus | None = None
    afternoon_status: SessionStatus | None = None
    remark: str | None = None


class MarkAttendanceIn(BaseModel):
    arm_id: str
    date: date
    records: list[MarkRecord]


class AttendanceRow(BaseModel):
    student_id: str
    date: date
    # legacy single status (derived from the sessions), kept for the current UI
    status: AttendanceStatus | None = None
    morning_status: SessionStatus
    afternoon_status: SessionStatus
    remark: str | None = None


class AttendanceSummary(BaseModel):
    student_id: str
    # legacy day-based counts (one per recorded day) — kept for back-compat
    days_recorded: int
    present: int
    absent: int
    late: int
    excused: int
    # session-based figures (two per day) — what the report card reads
    sessions_opened: int = 0
    sessions_present: int = 0
    sessions_absent: int = 0
