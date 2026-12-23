"""Phase-1 authorisation hardening:

- F2: GET /api/students is staff-only (students/parents cannot enumerate the roster).
- F3: a teacher may view a report only for a class they teach or form-master;
  the bursar has no academic-report access; admin keeps full oversight.
"""
from tests.conftest import headers
from tests.test_cbt import _make_exam, _add_questions


async def _create_and_login(client, admin_h, *, role, email, pw="passw0rd", wards=None):
    body = {"email": email, "role": role, "first_name": "T", "last_name": role}
    body["password"] = pw
    if wards:
        body["ward_student_ids"] = wards
    r = await client.post("/api/users", headers=admin_h, json=body)
    assert r.status_code == 201, r.text
    return await headers(client, email, pw)


async def test_student_list_is_staff_only(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    # staff can list the roster
    assert (await client.get("/api/students", headers=admin)).status_code == 200
    assert (await client.get("/api/students", headers=teacher)).status_code == 200
    # a parent must NOT be able to enumerate every student
    parent = await _create_and_login(client, admin, role="parent",
                                     email="parent@gss.ng",
                                     wards=[ids["student_ids"][0]])
    assert (await client.get("/api/students", headers=parent)).status_code == 403


async def test_report_access_is_scoped(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    sid = ids["student_ids"][0]

    def report(h, student_id=sid):
        return client.get(f"/api/report/{student_id}", headers=h,
                          params={"term_id": ids["term_id"]})

    # teacher teaches this arm -> _can_view passes (next gate is "no computed
    # result", a 404 — NOT a 403 from the access check)
    r = await report(teacher)
    assert r.status_code != 403, r.text

    # bursar has no academic-report access
    bursar = await _create_and_login(client, admin, role="bursar", email="bursar@gss.ng")
    assert (await report(bursar)).status_code == 403

    # a student in an arm the teacher does not teach -> denied
    async with ids["session_factory"]() as db:
        from app.models.academics import ClassArm
        from app.models.student import Student
        arm_a = await db.get(ClassArm, ids["arm_id"])
        arm_b = ClassArm(school_id=ids["school_id"], class_id=arm_a.class_id, name="B")
        db.add(arm_b)
        await db.flush()
        other = await db.get(Student, ids["student_ids"][1])
        other.current_arm_id = arm_b.id
        await db.commit()
        other_id = other.id
    assert (await report(teacher, other_id)).status_code == 403

    # admin keeps full oversight (passes _can_view; 404 for no result, not 403)
    assert (await report(admin)).status_code != 403


async def test_cbt_answer_key_change_is_audited(ctx):
    """F9: editing a question (incl. the correct answer) is on the audit trail."""
    client, ids = ctx
    teacher = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    exam_id = await _make_exam(client, ids, teacher)
    qmap = await _add_questions(client, teacher, exam_id)
    qid = qmap["single"]  # correct answer was "b"
    r = await client.patch(
        f"/api/cbt/exams/{exam_id}/questions/{qid}", headers=teacher,
        json={"type": "single", "text": "2 + 2 = ?", "marks": 2,
              "options": [{"id": "a", "text": "3"}, {"id": "b", "text": "4"}],
              "correct": "a"})
    assert r.status_code == 200, r.text
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    logs = (await client.get("/api/audit-logs", headers=admin,
            params={"table_name": "cbt_questions"})).json()
    assert logs, "no cbt_questions audit entries were written"
    upd = next(l for l in logs
               if l["changes"].get("correct", {}).get("new") == "a")
    assert upd["changes"]["correct"]["old"] == "b"
