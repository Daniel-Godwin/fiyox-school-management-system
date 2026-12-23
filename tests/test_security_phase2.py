"""Phase-2 authorisation hardening:

- F1: attendance is per-class — only a subject teacher of the arm, its form
  master, or an admin may take/read its register.
- F4: question-bank writes require the teacher to teach that subject.
"""
from sqlalchemy import select
from tests.conftest import headers
from tests.test_security_phase1 import _create_and_login


async def _mark(client, h, ids, date="2026-07-06"):
    return await client.post("/api/attendance/mark", headers=h, json={
        "arm_id": ids["arm_id"], "date": date,
        "records": [{"student_id": ids["student_ids"][0], "status": "present"}]})


async def test_attendance_requires_class_access(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    # the assigned Maths teacher of arm A can take its register
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    assert (await _mark(client, teacher, ids)).status_code == 200
    # a teacher with no assignment to this arm cannot mark OR read it
    outsider = await _create_and_login(client, admin, role="teacher",
                                       email="outsider@gss.ng")
    assert (await _mark(client, outsider, ids)).status_code == 403
    reg = await client.get("/api/attendance/register", headers=outsider,
                           params={"arm_id": ids["arm_id"], "date": "2026-07-06"})
    assert reg.status_code == 403
    # admin is unrestricted
    assert (await _mark(client, admin, ids, date="2026-07-07")).status_code == 200


async def test_form_master_may_mark_without_teaching(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm = await _create_and_login(client, admin, role="teacher", email="fm@gss.ng")
    # not assigned to teach anything in the arm -> blocked
    assert (await _mark(client, fm, ids)).status_code == 403
    # make them the arm's form master
    async with ids["session_factory"]() as db:
        from app.models.academics import ClassArm
        from app.models.school import User
        u = (await db.execute(select(User).where(
            User.email == "fm@gss.ng"))).scalars().first()
        arm = await db.get(ClassArm, ids["arm_id"])
        arm.form_teacher_id = u.id
        await db.commit()
    # now they may take the register even without a subject assignment
    assert (await _mark(client, fm, ids)).status_code == 200


async def test_bank_write_requires_teaching_the_subject(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    q = {"subject_id": ids["subject_id"], "topic": "algebra", "difficulty": "easy",
         "type": "single", "text": "1+1?", "marks": 1,
         "options": [{"id": "a", "text": "2"}, {"id": "b", "text": "3"}],
         "correct": "a"}
    # the subject's teacher can add
    assert (await client.post("/api/cbt/bank", headers=teacher, json=q)).status_code == 201
    # a teacher who doesn't teach this subject cannot
    outsider = await _create_and_login(client, admin, role="teacher",
                                       email="nobank@gss.ng")
    assert (await client.post("/api/cbt/bank", headers=outsider, json=q)).status_code == 403
