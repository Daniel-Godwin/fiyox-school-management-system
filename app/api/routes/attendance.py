"""Attendance endpoints.

- Staff mark a whole arm for a day in one call (upsert; corrections audited).
- Each day holds a morning and an afternoon session. A record may send a single
  `status` (applied to both sessions — the current single-call UI) or explicit
  `morning_status`/`afternoon_status`.
- The daily register and per-student summary are staff-readable; a parent can
  read the summary of their own ward only.
"""
from datetime import date as date_type
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from app.core.deps import DbDep, CurrentUser, require_roles, tenant_scope
from app.services.teaching import assert_may_mark_attendance, may_access_arm
from app.models.school import User, Role
from app.models.student import Student, Guardian
from app.models.academics import ClassArm
from app.models.attendance import (
    Attendance, AttendanceStatus, SessionStatus, PRESENT_LIKE,
)
from app.schemas import MarkAttendanceIn, AttendanceRow, AttendanceSummary
from app.schemas.attendance import MarkRecord
from app.services.audit import record_audit

router = APIRouter(prefix="/api/attendance", tags=["attendance"])


def _resolve_sessions(rec: MarkRecord) -> tuple[SessionStatus, SessionStatus]:
    """Work out the morning/afternoon session statuses for one record.

    Per-session fields win; otherwise the legacy whole-day `status` is applied
    to both sessions (so the single-call UI maps to a full day)."""
    base = SessionStatus(rec.status.value) if rec.status else None
    am = rec.morning_status or base or SessionStatus.PRESENT
    pm = rec.afternoon_status or base or am
    return am, pm


def _legacy_status(rec: MarkRecord, am: SessionStatus) -> AttendanceStatus | None:
    """Keep the legacy whole-day column in sync for consumers still reading it."""
    if rec.status:
        return rec.status
    mapping = {
        SessionStatus.PRESENT: AttendanceStatus.PRESENT,
        SessionStatus.LATE: AttendanceStatus.LATE,
        SessionStatus.EXCUSED: AttendanceStatus.EXCUSED,
        SessionStatus.ABSENT: AttendanceStatus.ABSENT,
        SessionStatus.SICK: AttendanceStatus.ABSENT,
        SessionStatus.HOLIDAY: None,
    }
    return mapping.get(am)


@router.post("/mark")
async def mark_attendance(
    payload: MarkAttendanceIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    # per-class authorisation: only the form master or a subject teacher of this
    # arm (or an admin) may take its register
    await assert_may_mark_attendance(db, user, school_id, payload.arm_id)

    # data-integrity: the arm and every student written must belong to this
    # school (an admin's access check doesn't by itself confirm the arm's tenant,
    # and student ids come straight from the payload).
    arm = await db.get(ClassArm, payload.arm_id)
    if not arm or arm.school_id != school_id:
        raise HTTPException(status_code=404, detail="Class not found")
    student_ids = {r.student_id for r in payload.records}
    if student_ids:
        valid = set((await db.execute(select(Student.id).where(
            Student.school_id == school_id,
            Student.id.in_(student_ids)))).scalars().all())
        if student_ids - valid:
            raise HTTPException(
                status_code=422,
                detail="One or more students do not belong to this school.")

    ip = request.client.host if request.client else None
    created = updated = unchanged = 0
    already = {a.student_id: a for a in (await db.execute(select(Attendance).where(
        Attendance.school_id == school_id, Attendance.date == payload.date,
        Attendance.student_id.in_(student_ids)))).scalars()} if student_ids else {}

    for rec in payload.records:
        am, pm = _resolve_sessions(rec)
        legacy = _legacy_status(rec, am)
        existing = already.get(rec.student_id)
        if existing:
            changes = {}
            if existing.morning_status != am:
                changes["morning_status"] = {"old": existing.morning_status, "new": am.value}
            if existing.afternoon_status != pm:
                changes["afternoon_status"] = {"old": existing.afternoon_status, "new": pm.value}
            if changes:
                await record_audit(
                    db, school_id=school_id, user_id=user.id, action="update",
                    table_name="attendance", record_id=existing.id,
                    changes=changes, ip_address=ip)
                existing.morning_status = am
                existing.afternoon_status = pm
                existing.status = legacy
                existing.remark = rec.remark
                existing.updated_by = user.id
                updated += 1
            else:
                unchanged += 1
        else:
            a = already[rec.student_id] = Attendance(
                school_id=school_id, student_id=rec.student_id,
                arm_id=payload.arm_id, date=payload.date,
                status=legacy, morning_status=am, afternoon_status=pm,
                remark=rec.remark, recorded_by=user.id, created_by=user.id)
            db.add(a)
            created += 1

    await db.commit()
    return {"date": str(payload.date), "created": created,
            "updated": updated, "unchanged": unchanged}


@router.get("/register", response_model=list[AttendanceRow])
async def daily_register(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))],
    arm_id: str = Query(...),
    date: date_type = Query(...),
):
    school_id = tenant_scope(user)
    await assert_may_mark_attendance(db, user, school_id, arm_id)
    arm = await db.get(ClassArm, arm_id)
    if not arm or arm.school_id != school_id:
        raise HTTPException(status_code=404, detail="Class not found")
    rows = (await db.execute(select(Attendance).where(
        Attendance.school_id == school_id,
        Attendance.arm_id == arm_id,
        Attendance.date == date))).scalars().all()
    return [AttendanceRow(
        student_id=r.student_id, date=r.date, status=r.status,
        morning_status=SessionStatus(_sv(r.morning_status)),
        afternoon_status=SessionStatus(_sv(r.afternoon_status)),
        remark=r.remark) for r in rows]


def _sv(v) -> str:
    return v.value if hasattr(v, "value") else str(v)


@router.get("/summary", response_model=AttendanceSummary)
async def student_summary(
    db: DbDep, user: CurrentUser,
    student_id: str = Query(...),
    date_from: date_type | None = Query(None),
    date_to: date_type | None = Query(None),
):
    school_id = tenant_scope(user)
    student = await db.get(Student, student_id)
    if not student or student.school_id != school_id:
        raise HTTPException(status_code=404, detail="Student not found")

    # access: admin/principal always; a teacher only for a class they teach or
    # form-master; parent only for their ward; student only for self
    if user.role == Role.PARENT:
        link = (await db.execute(select(Guardian).where(
            Guardian.parent_user_id == user.id,
            Guardian.student_id == student_id))).scalars().first()
        if not link:
            raise HTTPException(status_code=403, detail="Not your ward")
    elif user.role == Role.STUDENT and student.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not allowed")
    elif user.role == Role.TEACHER:
        if not student.current_arm_id or not await may_access_arm(
                db, user, school_id, student.current_arm_id):
            raise HTTPException(status_code=403,
                                detail="Not a student in a class you teach")

    stmt = select(Attendance).where(Attendance.school_id == school_id,
                                    Attendance.student_id == student_id)
    if date_from:
        stmt = stmt.where(Attendance.date >= date_from)
    if date_to:
        stmt = stmt.where(Attendance.date <= date_to)
    rows = (await db.execute(stmt)).scalars().all()

    # legacy day-based counts (fall back to the morning session if a row predates
    # or skips the legacy column) — kept for existing consumers
    day_counts = {s: 0 for s in AttendanceStatus}
    sessions_opened = sessions_present = sessions_absent = 0
    for r in rows:
        legacy = r.status or _legacy_status(MarkRecord(student_id=student_id),
                                             SessionStatus(_sv(r.morning_status)))
        if legacy:
            day_counts[AttendanceStatus(_sv(legacy))] += 1
        for st in (r.morning_status, r.afternoon_status):
            v = _sv(st)
            if v == SessionStatus.HOLIDAY.value:
                continue
            sessions_opened += 1
            if v in PRESENT_LIKE:
                sessions_present += 1
            else:
                sessions_absent += 1

    return AttendanceSummary(
        student_id=student_id, days_recorded=len(rows),
        present=day_counts[AttendanceStatus.PRESENT],
        absent=day_counts[AttendanceStatus.ABSENT],
        late=day_counts[AttendanceStatus.LATE],
        excused=day_counts[AttendanceStatus.EXCUSED],
        sessions_opened=sessions_opened,
        sessions_present=sessions_present,
        sessions_absent=sessions_absent)
