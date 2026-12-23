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
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.school import Role, User
from app.models.student import TeachingAssignment
from app.models.academics import ClassArm


async def teaches(db: AsyncSession, school_id: str, teacher_id: str,
                  subject_id: str, arm_id: str) -> bool:
    row = (await db.execute(select(TeachingAssignment).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.subject_id == subject_id,
        TeachingAssignment.arm_id == arm_id,
        TeachingAssignment.deleted_at.is_(None)))).scalars().first()
    return row is not None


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
    return list((await db.execute(select(TeachingAssignment).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.deleted_at.is_(None)))).scalars().all())


# --------------------------------------------------------------------------
# Class-level (ReBAC) access — the form master or any subject teacher of an
# arm. Used for attendance (one register per arm, not per subject) and any
# other whole-class operation. Admins pass through everywhere.
# --------------------------------------------------------------------------
async def teaches_arm(db: AsyncSession, school_id: str, teacher_id: str,
                      arm_id: str) -> bool:
    """True if the teacher teaches ANY subject in this arm."""
    row = (await db.execute(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.arm_id == arm_id,
        TeachingAssignment.deleted_at.is_(None)))).scalars().first()
    return row is not None


async def is_form_master(db: AsyncSession, school_id: str, teacher_id: str,
                         arm_id: str) -> bool:
    arm = await db.get(ClassArm, arm_id)
    return bool(arm and arm.school_id == school_id
                and arm.form_teacher_id == teacher_id)


async def may_access_arm(db: AsyncSession, user: User, school_id: str,
                         arm_id: str) -> bool:
    """Admin/principal: yes. Teacher: only if they form-master the arm or teach
    a subject in it. Everyone else: no."""
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN, Role.PRINCIPAL):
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
    """True if the teacher teaches this subject in ANY arm."""
    row = (await db.execute(select(TeachingAssignment.id).where(
        TeachingAssignment.school_id == school_id,
        TeachingAssignment.teacher_id == teacher_id,
        TeachingAssignment.subject_id == subject_id,
        TeachingAssignment.deleted_at.is_(None)))).scalars().first()
    return row is not None


async def assert_teaches_subject(db: AsyncSession, user: User, school_id: str,
                                 subject_id: str) -> None:
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN):
        return
    if user.role != Role.TEACHER or not await teaches_subject(
            db, school_id, user.id, subject_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only manage question-bank entries for subjects you teach.")
