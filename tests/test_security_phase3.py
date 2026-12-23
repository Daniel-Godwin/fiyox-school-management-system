"""Phase-3: assignments are bound to an academic session.

Only assignments for the school's CURRENT session grant access; when the school
rolls over to a new session, last session's teachers lose their classes until
they are reassigned. Form masters can be recorded as assignment rows
(``kind=form_master``), not only via the ``class_arms.form_teacher_id`` column.
"""
from sqlalchemy import select
from tests.conftest import headers
from tests.test_security_phase1 import _create_and_login
from tests.test_security_phase2 import _mark


async def _current_session(db, school_id):
    from app.models.academics import AcademicSession
    return (await db.execute(select(AcademicSession).where(
        AcademicSession.school_id == school_id,
        AcademicSession.is_current.is_(True)))).scalars().first()


async def test_access_follows_the_current_session(ctx):
    client, ids = ctx
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    # baseline: the Maths teacher of arm A can take its register
    assert (await _mark(client, teacher, ids)).status_code == 200

    # bind that subject assignment to the (currently current) session
    async with ids["session_factory"]() as db:
        from app.models.student import TeachingAssignment, AssignmentKind
        cur = await _current_session(db, ids["school_id"])
        ta = (await db.execute(select(TeachingAssignment).where(
            TeachingAssignment.teacher_id == ids["teacher_id"],
            TeachingAssignment.kind == AssignmentKind.SUBJECT_TEACHER.value
        ))).scalars().first()
        ta.session_id = cur.id
        await db.commit()
    # still the current session -> still allowed
    assert (await _mark(client, teacher, ids, date="2026-07-07")).status_code == 200

    # roll the school over to a brand-new session
    async with ids["session_factory"]() as db:
        from app.models.academics import AcademicSession
        cur = await _current_session(db, ids["school_id"])
        cur.is_current = False
        db.add(AcademicSession(school_id=ids["school_id"], name="2026/2027",
                               is_current=True))
        await db.commit()
    # the assignment now belongs to LAST session -> access is gone
    assert (await _mark(client, teacher, ids, date="2026-07-08")).status_code == 403


async def test_form_master_via_assignment_row(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm = await _create_and_login(client, admin, role="teacher", email="fmrow@gss.ng")
    # no subject assignment and no form_teacher_id column -> blocked
    assert (await _mark(client, fm, ids)).status_code == 403
    # record them as a form-master ASSIGNMENT ROW (not the column) this session
    async with ids["session_factory"]() as db:
        from app.models.student import TeachingAssignment, AssignmentKind
        from app.models.school import User
        cur = await _current_session(db, ids["school_id"])
        u = (await db.execute(select(User).where(
            User.email == "fmrow@gss.ng"))).scalars().first()
        db.add(TeachingAssignment(
            school_id=ids["school_id"], teacher_id=u.id, subject_id=None,
            arm_id=ids["arm_id"], kind=AssignmentKind.FORM_MASTER.value,
            session_id=cur.id))
        await db.commit()
    # now they may take the register, with no subject assignment at all
    assert (await _mark(client, fm, ids)).status_code == 200


async def test_stale_form_master_row_does_not_grant(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm = await _create_and_login(client, admin, role="teacher", email="oldfm@gss.ng")
    # a form-master row bound to a PAST session grants nothing
    async with ids["session_factory"]() as db:
        from app.models.student import TeachingAssignment, AssignmentKind
        from app.models.academics import AcademicSession
        from app.models.school import User
        old = AcademicSession(school_id=ids["school_id"], name="2024/2025",
                              is_current=False)
        db.add(old)
        await db.flush()
        u = (await db.execute(select(User).where(
            User.email == "oldfm@gss.ng"))).scalars().first()
        db.add(TeachingAssignment(
            school_id=ids["school_id"], teacher_id=u.id, subject_id=None,
            arm_id=ids["arm_id"], kind=AssignmentKind.FORM_MASTER.value,
            session_id=old.id))
        await db.commit()
    assert (await _mark(client, fm, ids)).status_code == 403
