"""Teaching assignments — who may touch whose scores.

The rule Fiyox enforces:

    A **teacher** may read and write scores only for the (subject, arm) pairs
    they are actually assigned to teach. The Maths teacher of JSS1 A cannot
    open — let alone alter — the English marks of JSS1 A, or the Maths marks
    of JSS2 B.

    A **school admin** is not restricted: they must be able to correct any
    sheet, cover for an absent teacher, and audit the whole school. Their
    edits are audited like everyone else's, so the trail still names them.

This is deliberately *deny by default*: a teacher with no assignments can do
nothing until the admin assigns them, rather than quietly having access to
everything (which was the old behaviour).
"""
from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import Select

from app.models.school import Role, User
from app.models.student import TeachingAssignment, AssignmentKind
from app.models.academics import ClassArm, AcademicSession


async def current_session_id(db: AsyncSession, school_id: str) -> str | None:
    """The school's current academic session, or None if none is marked."""
    return (await db.execute(select(AcademicSession.id).where(
        AcademicSession.school_id == school_id,
        AcademicSession.is_current.is_(True),
        AcademicSession.deleted_at.is_(None)).order_by(
            AcademicSession.created_at.desc()))).scalars().first()


def _active(stmt: "Select", cur_session: str | None) -> "Select":
    """Narrow a TeachingAssignment select to rows that grant access *now*:
    not soft-deleted, in the current session (legacy rows with no session still
    count, so nothing breaks before sessions are backfilled), and within any
    effective-date window.

    When the school has no current session (``cur_session`` is None) the session
    predicate is skipped — we never lock a school out for not having set one.
    """
    today = date.today()
    stmt = stmt.where(TeachingAssignment.deleted_at.is_(None))
    if cur_session is not None:
        stmt = stmt.where(or_(TeachingAssignment.session_id.is_(None),
                              TeachingAssignment.session_id == cur_session))
    stmt = stmt.where(
        or_(TeachingAssignment.starts_on.is_(None),
            TeachingAssignment.starts_on <= today),
        or_(TeachingAssignment.ends_on.is_(None),
            TeachingAssignment.ends_on >= today))
    return stmt


async def teaches(db: AsyncSession, school_id: str, teacher_id: str,
                  subject_id: str, arm_id: str) -> bool:
    cur = await current_session_id(db, school_id)
    stmt = _active(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.subject_id == subject_id,
        TeachingAssignment.arm_id == arm_id,
        TeachingAssignment.kind == AssignmentKind.SUBJECT_TEACHER.value), cur)
    return (await db.execute(stmt)).scalars().first() is not None


async def assert_may_touch_scores(db: AsyncSession, user: User, school_id: str,
                                  subject_id: str, arm_id: str) -> None:
    """Raise 403 unless this user may enter/see scores for this subject+arm.

    Admins pass through; teachers must hold the assignment.
    """
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN):
        return

    if user.role != Role.TEACHER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Not allowed to enter scores")

    if not await teaches(db, school_id, user.id, subject_id, arm_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=("You are not assigned to teach this subject in this class. "
                    "Ask the school admin if this is a mistake."))


async def assignments_for(db: AsyncSession, school_id: str,
                          teacher_id: str) -> list[TeachingAssignment]:
    """All currently-active assignments (subject + form-master) for a teacher."""
    cur = await current_session_id(db, school_id)
    stmt = _active(select(TeachingAssignment).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id), cur)
    return list((await db.execute(stmt)).scalars().all())


# --------------------------------------------------------------------------
# Class-level (ReBAC) access — the form master or any subject teacher of an
# arm. Used for attendance (one register per arm, not per subject) and any
# other whole-class operation. Admins pass through everywhere.
# --------------------------------------------------------------------------
async def teaches_arm(db: AsyncSession, school_id: str, teacher_id: str,
                      arm_id: str) -> bool:
    """True if the teacher teaches ANY subject in this arm (active, this session)."""
    cur = await current_session_id(db, school_id)
    stmt = _active(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.arm_id == arm_id,
        TeachingAssignment.kind == AssignmentKind.SUBJECT_TEACHER.value), cur)
    return (await db.execute(stmt)).scalars().first() is not None


async def is_form_master(db: AsyncSession, school_id: str, teacher_id: str,
                         arm_id: str) -> bool:
    """Form master of an arm, by either source of truth: an active
    ``kind=form_master`` assignment row (the model), or the legacy
    ``class_arms.form_teacher_id`` pointer (kept in sync, back-compat)."""
    cur = await current_session_id(db, school_id)
    stmt = _active(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.arm_id == arm_id,
        TeachingAssignment.kind == AssignmentKind.FORM_MASTER.value), cur)
    if (await db.execute(stmt)).scalars().first() is not None:
        return True
    arm = await db.get(ClassArm, arm_id)
    return bool(arm and arm.school_id == school_id
                and arm.form_teacher_id == teacher_id)


async def may_access_arm(db: AsyncSession, user: User, school_id: str,
                         arm_id: str) -> bool:
    """Admin/principal: yes. Teacher: only if they form-master the arm or teach
    a subject in it. Everyone else: no."""
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN, Role.PRINCIPAL, Role.PROPRIETOR):
        return True
    if user.role != Role.TEACHER:
        return False
    return (await is_form_master(db, school_id, user.id, arm_id)
            or await teaches_arm(db, school_id, user.id, arm_id))


async def assert_may_mark_attendance(db: AsyncSession, user: User,
                                     school_id: str, arm_id: str) -> None:
    """Record/correct/read a class's attendance: form master or a subject
    teacher of that arm (admins pass)."""
    if not await may_access_arm(db, user, school_id, arm_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=("You can only take attendance for a class you teach or are "
                    "the form master of. Ask the school admin if this is a mistake."))


# --------------------------------------------------------------------------
# Subject-level access for the shared question bank: a teacher may only
# manage bank questions for subjects they actually teach.
# --------------------------------------------------------------------------
async def teaches_subject(db: AsyncSession, school_id: str, teacher_id: str,
                          subject_id: str) -> bool:
    """True if the teacher teaches this subject in ANY arm (active, this session)."""
    cur = await current_session_id(db, school_id)
    stmt = _active(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.subject_id == subject_id,
        TeachingAssignment.kind == AssignmentKind.SUBJECT_TEACHER.value), cur)
    return (await db.execute(stmt)).scalars().first() is not None


async def assert_teaches_subject(db: AsyncSession, user: User, school_id: str,
                                 subject_id: str) -> None:
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN):
        return
    if user.role != Role.TEACHER or not await teaches_subject(
            db, school_id, user.id, subject_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only manage question-bank entries for subjects you teach.")
