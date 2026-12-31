"""Result approval workflow — report cards reach parents only after sign-off.

The gate: draft -> submitted (form teacher) -> approved (principal) -> publish.
Nothing a parent can see should ever have skipped the principal's approval, and
a result whose marks are recomputed must lose any approval it had.
"""
from tests.conftest import headers


async def _enable_gate(client, ids):
    """Switch the approval requirement on for the test school."""
    async with ids["session_factory"]() as db:
        from app.models.school import School
        school = await db.get(School, ids["school_id"])
        school.result_approval_required = True
        await db.commit()


async def _computed(client, ids, gate=True):
    """Enter one score for the whole arm and compute, leaving results in draft."""
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    if gate:
        await _enable_gate(client, ids)
    comp = ids["component_ids"]
    for sid in ids["student_ids"]:
        await client.post("/api/scores", headers=h, json={
            "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
            "term_id": ids["term_id"],
            "rows": [{"student_id": sid, "scores": {comp[3]: 55}}]})
    await client.post("/api/results/compute", headers=h,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    return h


def _statuses(rows):
    return {(r["approval_status"], r["is_published"]) for r in rows}


async def test_with_approval_off_admin_publishes_directly(ctx):
    """Default behaviour: a school that has not switched approval on publishes
    in one step, exactly as before — the pilot school sees no change."""
    client, ids = ctx
    h = await _computed(client, ids, gate=False)   # gate stays off

    pub = (await client.post("/api/results/publish", headers=h, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert pub["published"] == len(ids["student_ids"])
    assert pub["blocked_unapproved"] == 0


async def test_results_start_in_draft_and_cannot_be_published(ctx):
    client, ids = ctx
    h = await _computed(client, ids)

    rows = (await client.get("/api/results", headers=h, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("draft", False)}

    # publishing a draft does nothing and says why
    r = (await client.post("/api/results/publish", headers=h, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert r["published"] == 0 and r["blocked_unapproved"] == len(ids["student_ids"])
    assert "approve" in r["note"].lower()


async def test_full_happy_path_submit_approve_publish(ctx):
    client, ids = ctx
    await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")

    assert (await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()["submitted"] \
        == len(ids["student_ids"])

    assert (await client.post("/api/results/approve", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()["approved"] \
        == len(ids["student_ids"])

    pub = (await client.post("/api/results/publish", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert pub["published"] == len(ids["student_ids"]) and pub["blocked_unapproved"] == 0

    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("approved", True)}
    # the approver is recorded
    async with ids["session_factory"]() as db:
        from app.models.results import TermResult
        from sqlalchemy import select
        tr = (await db.execute(select(TermResult))).scalars().first()
        assert tr.approved_by is not None and tr.approved_at is not None


async def test_a_teacher_cannot_approve_their_own_results(ctx):
    client, ids = ctx
    await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    # approval is the principal's authority, not the submitter's
    assert (await client.post("/api/results/approve", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).status_code == 403


async def test_principal_can_return_results_with_a_reason(ctx):
    client, ids = ctx
    await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    r = (await client.post(
        f"/api/results/return?arm_id={ids['arm_id']}&term_id={ids['term_id']}",
        headers=ah, json={"form_teacher_comment": "Re-check the Maths exam column"})).json()
    assert r["returned"] == len(ids["student_ids"])

    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("rejected", False)}
    assert rows[0]["approval_note"] == "Re-check the Maths exam column"

    # a returned result cannot be published until it goes round again
    assert (await client.post("/api/results/publish", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()["published"] == 0


async def test_rejected_reason_survives_recompute_then_resubmit(ctx):
    client, ids = ctx
    ah = await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    await client.post(
        f"/api/results/return?arm_id={ids['arm_id']}&term_id={ids['term_id']}",
        headers=ah, json={"form_teacher_comment": "Fix the exam column"})

    # teacher fixes a mark; admin recomputes — the rejection + reason stay visible
    comp = ids["component_ids"]
    await client.post("/api/scores", headers=ah, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": ids["student_ids"][0], "scores": {comp[3]: 60}}]})
    await client.post("/api/results/compute", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("rejected", False)}
    assert rows[0]["approval_note"] == "Fix the exam column"

    # resubmitting a rejected result sends it back for approval and clears the note
    assert (await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()["submitted"] \
        == len(ids["student_ids"])
    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("submitted", False)}


async def test_approved_scores_are_locked_for_the_teacher(ctx):
    client, ids = ctx
    ah = await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    await client.post("/api/results/approve", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    # a teacher can no longer change an approved student's mark
    comp = ids["component_ids"]
    stu = ids["student_ids"][0]
    r = (await client.post("/api/scores", headers=th, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": stu, "scores": {comp[0]: 9}}]})).json()
    assert r["scores_written"] == 0 and r.get("locked_skipped") == 1

    # the admin can still correct it
    r2 = (await client.post("/api/scores", headers=ah, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": stu, "scores": {comp[0]: 9}}]})).json()
    assert r2["scores_written"] == 1


async def test_edit_endpoint_cannot_bypass_the_approval_gate(ctx):
    client, ids = ctx
    await _computed(client, ids)
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    trid = rows[0]["term_result_id"]

    # trying to flip is_published directly on a draft result is refused
    r = await client.patch(f"/api/term-results/{trid}", headers=ah,
                           json={"is_published": True})
    assert r.status_code == 400
    assert "approved" in r.json()["detail"].lower()


async def test_recompute_voids_a_prior_approval(ctx):
    client, ids = ctx
    ah = await _computed(client, ids)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    await client.post("/api/results/submit", headers=th, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    await client.post("/api/results/approve", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    await client.post("/api/results/publish", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    # the marks change, so the term is recomputed — approval must not survive
    comp = ids["component_ids"]
    await client.post("/api/scores", headers=ah, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": ids["student_ids"][0], "scores": {comp[3]: 59}}]})
    await client.post("/api/results/compute", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert _statuses(rows) == {("draft", False)}   # back to square one, correctly


async def _send(client, ids):
    admin = await _computed(client, ids)
    where = {"arm_id": ids["arm_id"], "term_id": ids["term_id"]}
    r = await client.post("/api/results/submit", headers=admin, json=where)
    assert r.status_code == 200, r.text
    return admin, where


def _mark(ids, score):
    return {"subject_id": ids["subject_id"], "arm_id": ids["arm_id"], "term_id": ids["term_id"],
            "rows": [{"student_id": ids["student_ids"][0], "scores": {ids["component_ids"][3]: score}}]}


async def _teacher(ids):
    from app.core.security import create_access_token
    from app.models.student import TeachingAssignment
    from app.models.school import Role, User
    async with ids["session_factory"]() as db:
        t = User(school_id=ids["school_id"], email="marks@gss-ikeja.ng", hashed_password="x",
                 role=Role.TEACHER, first_name="Mark", last_name="Keeper")
        db.add(t)
        await db.flush()
        db.add(TeachingAssignment(school_id=ids["school_id"], teacher_id=t.id,
                                  subject_id=ids["subject_id"], arm_id=ids["arm_id"]))
        await db.commit()
        return {"Authorization": f"Bearer {create_access_token(t.id, t.school_id, t.role.value)}"}


async def test_marks_are_locked_from_the_moment_they_are_sent(ctx):
    client, ids = ctx
    admin, where = await _send(client, ids)
    teacher = await _teacher(ids)
    r = (await client.post("/api/scores", headers=teacher, json=_mark(ids, 5))).json()
    assert r["scores_written"] == 0 and "waiting for approval" in r["note"]
    # returned for revision: the teacher can work again
    await client.post("/api/results/return", headers=admin, params=where,
                      json={"form_teacher_comment": "Check maths"})
    r = (await client.post("/api/scores", headers=teacher, json=_mark(ids, 5))).json()
    assert r["scores_written"] == 1


async def test_a_result_that_no_longer_matches_its_marks_goes_nowhere(ctx):
    client, ids = ctx
    admin, where = await _send(client, ids)
    # the admin may still correct a mark, so every later step checks
    await client.post("/api/scores", headers=admin, json=_mark(ids, 41))
    r = await client.post("/api/results/approve", headers=admin, json=where)
    assert r.status_code == 409 and "Marks of 1 student changed" in r.json()["detail"]
    await client.post("/api/results/compute", headers=admin, json=where)
    for step in ("submit", "approve"):
        assert (await client.post(f"/api/results/{step}", headers=admin, json=where)).status_code == 200
    await client.post("/api/scores", headers=admin, json=_mark(ids, 42))
    assert (await client.post("/api/results/publish", headers=admin, json=where)).status_code == 409


async def test_cbt_scores_approved_late_do_not_change_sent_marks(ctx):
    from tests.test_cbt import _add_questions, _make_exam, _release, _student_login, _teacher
    client, ids = ctx
    th = await _teacher(client)
    exam = await _make_exam(client, ids, th, component_id=ids["component_ids"][3])
    await _add_questions(client, th, exam)
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    sh = await _student_login(client, ids)
    a = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()["attempt_id"]
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {}})
    await _send(client, ids)            # the results are now with the principal
    out = await _release(client, th, exam, replace_typed=True)
    assert out["locked"] == 1 and out["recorded"] == 0
