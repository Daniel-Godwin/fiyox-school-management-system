"""Phase-4: the authorisation matrix.

Locks in the audit's remaining verification scenarios as executable tests:
  (4) a form master can see a class's performance but cannot alter its marks;
  (6) a multi-class teacher reaches exactly their authorised classes;
  (7) combined roles grant the union, no extra privilege;
  + cross-tenant isolation: school A cannot reach school B's data (404), while
    reference endpoints only ever return the caller's own school (F5 is safe).
"""
from datetime import date
from sqlalchemy import select
from tests.conftest import headers


# ---- helpers ---------------------------------------------------------------

async def _mk_teacher(ids, email, first="T", last="Eacher"):
    from app.models.school import User, Role
    from app.core.security import hash_password
    async with ids["session_factory"]() as db:
        t = User(school_id=ids["school_id"], email=email,
                 hashed_password=hash_password("teach123"),
                 role=Role.TEACHER, first_name=first, last_name=last)
        db.add(t)
        await db.commit()
        await db.refresh(t)
        return t.id


async def _add_arm(ids, name):
    """A new arm (and one student in it) under the seeded class, same school."""
    from app.models.academics import ClassArm
    from app.models.student import Student, Gender
    async with ids["session_factory"]() as db:
        seed_arm = await db.get(ClassArm, ids["arm_id"])
        arm = ClassArm(school_id=ids["school_id"], class_id=seed_arm.class_id, name=name)
        db.add(arm)
        await db.flush()
        st = Student(school_id=ids["school_id"], admission_number=f"GSS/25/{name}01",
                     first_name="Stu", last_name=name, gender=Gender.MALE,
                     current_arm_id=arm.id)
        db.add(st)
        await db.flush()
        out = (arm.id, st.id)
        await db.commit()
        return out


async def _assign_subject(client, ah, teacher_id, subject_id, arm_id, co=False):
    return await client.post("/api/users/assignments", headers=ah, json={
        "teacher_id": teacher_id, "subject_id": subject_id,
        "arm_id": arm_id, "allow_co_teacher": co})


async def _assign_fm(client, ah, teacher_id, arm_id):
    return await client.post("/api/users/assignments", headers=ah, json={
        "teacher_id": teacher_id, "kind": "form_master", "arm_id": arm_id})


async def _mark_access(client, h, arm_id):
    """Probe attendance access for an arm with no records (isolates authz)."""
    return await client.post("/api/attendance/mark", headers=h, json={
        "arm_id": arm_id, "date": "2026-07-06", "records": []})


async def _seed_school_b(ids):
    """A second tenant with its own admin, session, class/arm, subject, student."""
    from app.models.school import School, User, Role
    from app.models.academics import (
        AcademicSession, SchoolClass, ClassArm, Subject, ClassCategory)
    from app.models.student import Student, Gender
    from app.core.security import hash_password
    async with ids["session_factory"]() as db:
        s = School(name="Unity High", slug="unity-high", state="Kano",
                   address="1 Unity Ave", primary_color="#114B5F")
        db.add(s)
        await db.flush()
        db.add(User(school_id=s.id, email="admin@unity.ng",
                    hashed_password=hash_password("admin123"),
                    role=Role.SCHOOL_ADMIN, first_name="Bala", last_name="Sani"))
        ses = AcademicSession(school_id=s.id, name="2025/2026", is_current=True)
        db.add(ses)
        cls = SchoolClass(school_id=s.id, name="JSS1",
                          category=ClassCategory.JUNIOR, level_order=1)
        db.add(cls)
        await db.flush()
        arm = ClassArm(school_id=s.id, class_id=cls.id, name="A")
        subj = Subject(school_id=s.id, name="Mathematics", category=ClassCategory.JUNIOR)
        db.add(arm); db.add(subj)
        await db.flush()
        st = Student(school_id=s.id, admission_number="UH/25/001", first_name="Zara",
                     last_name="Musa", gender=Gender.FEMALE, current_arm_id=arm.id)
        db.add(st)
        await db.flush()
        out = {"school_id": s.id, "arm_id": arm.id, "subject_id": subj.id,
               "student_id": st.id}
        await db.commit()
        return out


# ---- scenario 4 ------------------------------------------------------------

async def test_form_master_sees_performance_but_cannot_alter_marks(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm_id = await _mk_teacher(ids, "fm4@gss.ng", "Form", "Master")
    stranger_id = await _mk_teacher(ids, "stranger4@gss.ng", "No", "One")
    assert (await _assign_fm(client, ah, fm_id, ids["arm_id"])).status_code == 201

    student = ids["student_ids"][0]
    params = {"term_id": ids["term_id"]}

    # the form master is PERMITTED to view the report (404 = no computed result
    # yet, not a permission denial — the access check passed)
    fmh = await headers(client, "fm4@gss.ng", "teach123")
    rpt = await client.get(f"/api/report/{student}", headers=fmh, params=params)
    assert rpt.status_code != 403

    # a teacher with no tie to this class is DENIED the view (contrast)
    sh = await headers(client, "stranger4@gss.ng", "teach123")
    assert (await client.get(f"/api/report/{student}", headers=sh,
                             params=params)).status_code == 403

    # and the form master CANNOT enter marks for a subject they don't teach
    deny = await client.post("/api/scores", headers=fmh, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "subject_id": ids["subject_id"],
        "rows": [{"student_id": student, "scores": {ids["component_ids"][0]: 8}}]})
    assert deny.status_code == 403


# ---- scenario 6 ------------------------------------------------------------

async def test_multi_class_teacher_reaches_only_authorised_classes(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    arm_b, _ = await _add_arm(ids, "B")
    arm_c, _ = await _add_arm(ids, "C")
    t_id = await _mk_teacher(ids, "multi@gss.ng", "Multi", "Class")
    # teaches Maths in A and B, nothing in C
    assert (await _assign_subject(client, ah, t_id, ids["subject_id"], ids["arm_id"], co=True)).status_code == 201
    assert (await _assign_subject(client, ah, t_id, ids["subject_id"], arm_b)).status_code == 201

    th = await headers(client, "multi@gss.ng", "teach123")
    assert (await _mark_access(client, th, ids["arm_id"])).status_code == 200
    assert (await _mark_access(client, th, arm_b)).status_code == 200
    assert (await _mark_access(client, th, arm_c)).status_code == 403


# ---- scenario 7 ------------------------------------------------------------

async def test_combined_roles_grant_the_union_only(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    arm_b, student_b = await _add_arm(ids, "B")
    t_id = await _mk_teacher(ids, "combo@gss.ng", "Com", "Bo")
    # subject teacher of Maths in A; form master of B (teaches no subject in B)
    assert (await _assign_subject(client, ah, t_id, ids["subject_id"], ids["arm_id"], co=True)).status_code == 201
    assert (await _assign_fm(client, ah, t_id, arm_b)).status_code == 201

    th = await headers(client, "combo@gss.ng", "teach123")
    # attendance: both arms reachable (subject teacher of A, form master of B)
    assert (await _mark_access(client, th, ids["arm_id"])).status_code == 200
    assert (await _mark_access(client, th, arm_b)).status_code == 200
    # scores: may enter Maths in A (teaches it)…
    ok = await client.post("/api/scores", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "subject_id": ids["subject_id"],
        "rows": [{"student_id": ids["student_ids"][0],
                  "scores": {ids["component_ids"][0]: 7}}]})
    assert ok.status_code == 200
    # …but NOT Maths in B, where they are only the form master (no extra privilege)
    deny = await client.post("/api/scores", headers=th, json={
        "arm_id": arm_b, "term_id": ids["term_id"], "subject_id": ids["subject_id"],
        "rows": [{"student_id": student_b, "scores": {ids["component_ids"][0]: 7}}]})
    assert deny.status_code == 403


# ---- cross-tenant isolation ------------------------------------------------

async def test_cross_tenant_access_is_denied(ctx):
    client, ids = ctx
    b = await _seed_school_b(ids)
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")  # school A admin

    # A's admin cannot read B's student report
    assert (await client.get(f"/api/report/{b['student_id']}", headers=ah,
                             params={"term_id": ids["term_id"]})).status_code == 404
    # cannot mark attendance for B's arm (arm not in A's school)
    assert (await client.post("/api/attendance/mark", headers=ah, json={
        "arm_id": b["arm_id"], "date": "2026-07-06",
        "records": []})).status_code == 404
    # cannot read B's attendance register
    reg = await client.get("/api/attendance/register", headers=ah,
                           params={"arm_id": b["arm_id"], "date": "2026-07-06"})
    assert reg.status_code in (403, 404)


async def test_reference_lists_are_tenant_scoped(ctx):
    """F5: reference metadata endpoints only return the caller's own school."""
    client, ids = ctx
    b = await _seed_school_b(ids)
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")

    arms = (await client.get("/api/academics/arms", headers=ah)).json()
    assert all(a["id"] != b["arm_id"] for a in arms)
    subjects = (await client.get("/api/academics/subjects", headers=ah)).json()
    assert all(s["id"] != b["subject_id"] for s in subjects)
