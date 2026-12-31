"""CBT release 1: the clock, the paper and the marks cannot be bent, and a
score reaches the student and the score sheet only after a second person agrees."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text

from app.core.security import hash_password
from app.models.academics import ClassArm, Subject
from app.models.audit import AuditLog
from app.models.cbt import CBTAttempt, CBTExam
from app.models.results import ScoreEntry
from app.models.school import Role, School, User
from app.models.student import Student
from tests.conftest import headers
from tests.test_cbt import (
    _add_questions, _admin, _make_exam, _release, _score_entry, _student_login, _teacher,
)

RIGHT = {"single": "b", "boolean": "true", "short": "eight", "multiple": ["a", "c"]}   # 6 marks


async def _live(client, ids, th, **more):
    exam = await _make_exam(client, ids, th, **more)
    q = await _add_questions(client, th, exam)
    r = await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    assert r.status_code == 200, r.text
    return exam, q


async def _start(client, sh, exam):
    r = await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)
    assert r.status_code == 200, r.text
    return r.json()["attempt_id"]


async def _sit(client, ids, exam, q, idx=0, right=("single", "boolean", "short", "multiple")):
    sh = await _student_login(client, ids, idx)
    a = await _start(client, sh, exam)
    r = await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                          json={"answers": {q[k]: RIGHT[k] for k in right}})
    assert r.status_code == 200, r.text
    return sh, a, r.json()


async def _set(ids, model, row, **values):
    async with ids["session_factory"]() as db:
        x = await db.get(model, row)
        for k, v in values.items():
            setattr(x, k, v)
        await db.commit()


async def _get(ids, model, row):
    async with ids["session_factory"]() as db:
        return await db.get(model, row)


def ago(**k):
    return datetime.now(timezone.utc) - timedelta(**k)


async def _person(client, ids, role, email):
    async with ids["session_factory"]() as db:
        db.add(User(school_id=ids["school_id"], email=email, role=role,
                    hashed_password=hash_password("pass12345"), first_name="Ada", last_name="Eze"))
        await db.commit()
    return await headers(client, email, "pass12345")


async def _results(client, hdr, exam):
    return (await client.get(f"/api/cbt/exams/{exam}/results", headers=hdr)).json()


# ---------------------------------------------------------------- 1. the clock
async def test_answers_count_up_to_two_minutes_late(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await _set(ids, CBTAttempt, a, deadline_at=ago(seconds=90))
    r = (await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                           json={"answers": {q["single"]: "b"}, "auto": True})).json()
    assert r["score"] == 2


async def test_later_answers_wait_for_the_teacher(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th, component_id=ids["component_ids"][0])
    for idx, accept in ((0, True), (1, False)):
        sh = await _student_login(client, ids, idx)
        a = await _start(client, sh, exam)
        await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh,
                          json={"answers": {q["boolean"]: "true"}})
        await _set(ids, CBTAttempt, a, deadline_at=ago(hours=3))
        saved = (await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh,
                                   json={"answers": {q["single"]: "b"}})).json()
        assert saved["saved"] is False and saved["late"] is True
        r = await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                              json={"answers": {q["single"]: "b", q["short"]: "8"}})
        assert r.status_code == 200 and r.json()["late_waiting"] is True
        row = await _get(ids, CBTAttempt, a)
        assert row.score == 1 and row.ended_by == "time"        # only what was in on time

        await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
        held = await client.post(f"/api/cbt/exams/{exam}/scores/send", headers=th, json={})
        assert held.status_code == 409 and "late" in held.json()["detail"].lower()
        paper = (await client.get(f"/api/cbt/attempts/{a}/paper", headers=th)).json()
        assert paper["late"]["waiting"] and paper["late"]["minutes"] >= 179
        out = (await client.post(f"/api/cbt/attempts/{a}/late", headers=th,
                                 json={"accept": accept})).json()
        assert out["score"] == (4 if accept else 1)
        assert (await client.post(f"/api/cbt/attempts/{a}/late", headers=th,
                                  json={"accept": True})).status_code == 409
        await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)


async def test_late_answers_are_not_taken_for_ever(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await _set(ids, CBTAttempt, a, deadline_at=ago(days=2))
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                      json={"answers": {q["single"]: "b"}})
    row = await _get(ids, CBTAttempt, a)
    assert row.status == "submitted" and row.score == 0 and row.late_answers is None


# ------------------------------------------------- 2. nobody is left hanging
async def test_a_sitting_whose_time_ran_out_is_marked(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh,
                      json={"answers": {q["single"]: "b"}})
    await _set(ids, CBTAttempt, a, deadline_at=ago(minutes=10))
    row = (await _results(client, th, exam))["rows"][0]
    assert row["status"] == "submitted" and row["score"] == 2 and row["ended_by"] == "time"


async def test_closing_the_test_marks_whoever_is_still_writing(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh,
                      json={"answers": {q["single"]: "b"}})
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    row = await _get(ids, CBTAttempt, a)
    assert (row.status, row.score, row.ended_by) == ("submitted", 2, "teacher")


# --------------------------------------------------- 3. a column per class
async def test_each_class_has_its_own_test_for_a_column(ctx):
    client, ids = ctx
    ah = await _admin(client)
    async with ids["session_factory"]() as db:
        one = await db.get(ClassArm, ids["arm_id"])
        other = ClassArm(school_id=ids["school_id"], class_id=one.class_id, name="Z")
        db.add(other)
        await db.commit()
        other_id = other.id
    col = {"component_id": ids["component_ids"][0]}
    await _make_exam(client, ids, ah, **col)
    await _make_exam(client, ids, ah, arm_id=other_id, **col)       # was refused
    r = await client.post("/api/cbt/exams", headers=ah, json={
        "title": "Again", "subject_id": ids["subject_id"], "arm_id": other_id,
        "term_id": ids["term_id"], **col})
    assert r.status_code == 409


# ------------------------------------------------------ 4. a typed score stays
async def test_a_typed_score_is_kept_unless_the_teacher_says_so(ctx):
    client, ids = ctx
    th = await _teacher(client)
    comp, stu = ids["component_ids"][0], ids["student_ids"][0]
    await client.post("/api/scores", headers=th, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "rows": [{"student_id": stu, "scores": {comp: 9}}]})
    exam, q = await _live(client, ids, th, component_id=comp)
    await _sit(client, ids, exam, q, right=())
    row = (await _results(client, th, exam))["rows"][0]
    assert row["typed"] == 9 and row["for_sheet"] == 0          # the teacher is asked
    out = await _release(client, th, exam)
    assert out["kept_typed"] == 1 and (await _score_entry(ids, stu, comp)).score == 9

    ah = await _admin(client)
    await client.post(f"/api/cbt/exams/{exam}/scores/return", headers=ah, json={"note": "Use the test"})
    await _release(client, th, exam, replace_typed=True)
    entry = await _score_entry(ids, stu, comp)
    assert entry.score == 0 and entry.cbt_exam_id == exam
    async with ids["session_factory"]() as db:
        log = (await db.execute(select(AuditLog).where(
            AuditLog.record_id == entry.id).order_by(AuditLog.created_at.desc()))).scalars().first()
        admin = (await db.execute(select(User.id).where(
            User.email == "admin@gss-ikeja.ng"))).scalar_one()
    assert log.changes["score"] == {"old": 9, "new": 0} and log.user_id == admin


# ------------------------------------------------ 5. the bank is not for all
async def test_a_teacher_sees_only_the_bank_of_subjects_they_teach(ctx):
    client, ids = ctx
    ah, th = await _admin(client), await _teacher(client)
    async with ids["session_factory"]() as db:
        s = Subject(school_id=ids["school_id"], name="Physics", code="PHY")
        db.add(s)
        await db.commit()
        physics = s.id
    for subject in (physics, ids["subject_id"]):
        r = await client.post("/api/cbt/bank", headers=ah, json={
            "subject_id": subject, "type": "boolean", "text": "True?", "correct": True})
        assert r.status_code == 201
    seen = (await client.get("/api/cbt/bank", headers=th)).json()
    assert {x["subject_id"] for x in seen} == {ids["subject_id"]}
    assert len((await client.get("/api/cbt/bank", headers=ah)).json()) == 2
    for path in (f"/api/cbt/bank?subject_id={physics}", f"/api/cbt/bank/summary?subject_id={physics}"):
        assert (await client.get(path, headers=th)).status_code == 403
    r = await client.post("/api/cbt/bank/import", headers=th, json={
        "subject_id": physics, "questions": [{"type": "boolean", "text": "x", "correct": True}]})
    assert r.status_code == 403


# ------------------------------------------------ 6 and 7. the paper is fixed
async def test_changing_the_bank_changes_no_sitting(ctx):
    client, ids = ctx
    th = await _teacher(client)
    bank = (await client.post("/api/cbt/bank", headers=th, json={
        "subject_id": ids["subject_id"], "type": "single", "text": "2+2?", "marks": 1,
        "options": [{"id": "a", "text": "3"}, {"id": "b", "text": "4"}], "correct": "b"})).json()["id"]
    exam = await _make_exam(client, ids, th, source="pool", pool_size=1)
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await client.patch(f"/api/cbt/bank/{bank}", headers=th, json={"text": "Other", "correct": "a"})
    again = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    assert again["questions"][0]["text"] == "2+2?" and "correct" not in again["questions"][0]
    await client.delete(f"/api/cbt/bank/{bank}", headers=th)
    r = (await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                           json={"answers": {bank: "b"}})).json()
    assert r["score"] == 1


async def test_questions_are_fixed_once_somebody_sat(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    await _sit(client, ids, exam, q)
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    body = {"type": "boolean", "text": "New", "correct": True}
    url = f"/api/cbt/exams/{exam}/questions"
    assert (await client.post(url, headers=th, json=body)).status_code == 409
    assert (await client.patch(f"{url}/{q['single']}", headers=th, json=body)).status_code == 409
    assert (await client.delete(f"{url}/{q['single']}", headers=th)).status_code == 409


# --------------------------------------------- 8. no score before it is time
async def test_corrections_of_a_practice_test_wait_until_it_is_over(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh, a, body = await _sit(client, ids, exam, q)
    assert body["score"] == 6 and body["corrections"] is False
    assert "review" not in (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    seen = (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
    first = next(r for r in seen["review"] if r["question"] == "2 + 2 = ?")
    assert first["your_answer"] == "4" and first["right_answer"] == "4"


async def test_the_whole_road_from_test_to_student(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    head = await _person(client, ids, Role.PRINCIPAL, "head@gss-ikeja.ng")
    comp = ids["component_ids"][0]
    exam, q = await _live(client, ids, th, component_id=comp)
    sh, a, body = await _sit(client, ids, exam, q, right=("single",))
    base = f"/api/cbt/exams/{exam}"

    async def student():
        one = (await client.get("/api/cbt/available", headers=sh)).json()[0]["result"]
        two = (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
        assert one["state"] == two["state"]
        return two

    assert body["state"] == "waiting" and "score" not in await student()
    send = {"extra_marks": 1, "extra_reason": "Most of the class failed question 2"}
    assert (await client.post(f"{base}/scores/send", headers=th, json=send)).status_code == 409  # open
    await client.post(f"{base}/close", headers=th)
    assert (await client.post(f"{base}/scores/send", headers=th,
                              json={"extra_marks": 1})).status_code == 422       # no reason
    assert (await client.post(f"{base}/scores/send", headers=th, json=send)).status_code == 200

    # it waits: nobody edits it, the teacher cannot approve, the head is told
    assert (await client.post(f"/api/cbt/attempts/{a}/mark", headers=th, json={
        "question_id": q["short"], "marks": 1, "reason": "why"})).status_code == 409
    assert (await client.post(f"{base}/scores/approve", headers=th, json={})).status_code == 403
    assert (await client.get("/api/cbt/waiting", headers=head)).json()["count"] == 1
    assert "score" not in await student()

    # returned with a reason, corrected, sent again
    assert (await client.post(f"{base}/scores/return", headers=head,
                              json={"note": "Look at question 3 again"})).status_code == 200
    assert (await client.get("/api/cbt/waiting", headers=th)).json()["count"] == 1
    seen = (await _results(client, th, exam))["scores"]
    assert seen["status"] == "returned" and seen["note"] == "Look at question 3 again"
    r = await client.post(f"/api/cbt/attempts/{a}/mark", headers=th, json={
        "question_id": q["short"], "marks": 1, "reason": "He wrote Eight."})
    assert r.json()["score"] == 3
    assert (await client.post(f"/api/cbt/attempts/{a}/mark", headers=th, json={
        "question_id": q["short"], "marks": 5, "reason": "too many"})).status_code == 422
    await client.post(f"{base}/scores/send", headers=th, json=send)

    # an old page cannot approve what it did not show
    assert (await client.post(f"{base}/scores/approve", headers=head, json={
        "seen_sent_at": seen["sent_at"]})).status_code == 409
    now = (await _results(client, head, exam))["scores"]
    assert now["can_decide"] and now["extra_marks"] == 1
    assert await _score_entry(ids, ids["student_ids"][0], comp) is None
    r = await client.post(f"{base}/scores/approve", headers=head,
                          json={"seen_sent_at": now["sent_at"]})
    assert r.status_code == 200 and r.json()["recorded"] == 1

    # 3 earned + 1 for everyone = 4 of 6, and 6.67 in a 10-mark column
    s = await student()
    assert (s["score"], s["max_score"], s["extra_marks"]) == (4, 6, 1) and len(s["review"]) == 4
    assert (await _score_entry(ids, ids["student_ids"][0], comp)).score == 6.67
    assert (await _get(ids, CBTAttempt, a)).score == 3          # what was earned is kept

    # locked now; reopening hides it from the student again
    assert (await client.patch(base, headers=th, json={"component_id": None})).status_code == 409
    assert (await client.delete(base, headers=th)).status_code == 409
    assert (await client.post(f"{base}/publish", headers=th)).status_code == 409
    await client.post(f"{base}/scores/return", headers=ah, json={"note": "One more look"})
    assert "score" not in await student()


async def test_nobody_approves_their_own_test(ctx):
    client, ids = ctx
    ah = await _admin(client)
    head = await _person(client, ids, Role.PRINCIPAL, "head@gss-ikeja.ng")
    exam, q = await _live(client, ids, ah)
    await _sit(client, ids, exam, q)
    await _release(client, ah, exam, approve=False)
    r = await client.post(f"/api/cbt/exams/{exam}/scores/approve", headers=ah, json={})
    assert r.status_code == 403 and "another person" in r.json()["detail"]
    assert (await client.get("/api/cbt/waiting", headers=ah)).json()["count"] == 0
    assert (await _results(client, ah, exam))["scores"]["own_test"] is True
    assert (await client.post(f"/api/cbt/exams/{exam}/scores/approve", headers=head,
                              json={})).status_code == 200


async def test_extra_marks_never_pass_full_marks_and_more_needs_a_reason(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    exam, q = await _live(client, ids, th, component_id=ids["component_ids"][0])
    await _sit(client, ids, exam, q)                            # 6 of 6
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    url = f"/api/cbt/exams/{exam}/scores"
    assert (await client.post(f"{url}/send", headers=th, json={
        "extra_marks": 6, "extra_reason": "everything"})).status_code == 422
    await client.post(f"{url}/send", headers=th, json={"extra_marks": 1, "extra_reason": "hard"})
    assert (await client.post(f"{url}/approve", headers=ah,
                              json={"extra_marks": 2})).status_code == 422
    assert (await client.post(f"{url}/approve", headers=ah, json={
        "extra_marks": 2, "note": "The hall was dark"})).status_code == 200
    assert (await _score_entry(ids, ids["student_ids"][0], ids["component_ids"][0])).score == 10


async def test_a_wrong_answer_key_is_put_right_for_everyone(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    await _sit(client, ids, exam, q, 0)                         # said "4"
    _, b, _ = await _sit(client, ids, exam, q, 1, right=())
    url = f"/api/cbt/exams/{exam}/correct-key"
    bad = {"question_id": q["single"], "correct": "z", "reason": "typing"}
    assert (await client.post(url, headers=th, json=bad)).status_code == 422
    r = await client.post(url, headers=th, json={**bad, "correct": "a"})
    assert r.json()["changed"] == 1
    r = await client.post(url, headers=th, json={
        "question_id": q["boolean"], "everyone": True, "reason": "bad question"})
    assert r.json()["changed"] == 1
    scores = sorted(x["score"] for x in (await _results(client, th, exam))["rows"])
    assert scores == [1, 4]
    assert (await _get(ids, CBTAttempt, b)).breakdown[q["boolean"]]["by_teacher"] is True


async def test_those_who_owe_see_no_score_but_the_school_records_it(ctx):
    from app.models.fees import Invoice
    client, ids = ctx
    th, stu, comp = await _teacher(client), ids["student_ids"][0], ids["component_ids"][0]
    exam, q = await _live(client, ids, th, component_id=comp)
    practice, pq = await _live(client, ids, th)
    sh, a, _ = await _sit(client, ids, exam, q)
    async with ids["session_factory"]() as db:
        (await db.get(School, ids["school_id"])).withhold_results_on_debt = True
        db.add(Invoice(school_id=ids["school_id"], student_id=stu, term_id=ids["term_id"],
                       invoice_number="INV-1", amount=5000))
        await db.commit()
    await _release(client, th, exam)
    seen = (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
    assert seen["state"] == "withheld" and not {"score", "review", "percent"} & set(seen)
    p = await _start(client, sh, practice)
    r = (await client.post(f"/api/cbt/attempts/{p}/submit", headers=sh, json={"answers": {}})).json()
    assert r["state"] == "withheld" and "score" not in r
    listed = (await client.get("/api/cbt/available", headers=sh)).json()
    assert len(listed) == 2 and all("score" not in x["result"] for x in listed)
    assert (await _score_entry(ids, stu, comp)).score == 10


# ------------------------------------------- 9. extra time survives a refresh
async def test_a_student_given_longer_can_come_back_after_closing_time(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    r = await client.post(f"/api/cbt/attempts/{a}/extend", headers=th, json={"minutes": 30})
    assert r.status_code == 200
    await _set(ids, CBTExam, exam, closes_at=ago(minutes=5))
    again = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    assert again["attempt_id"] == a and len(again["questions"]) == 4
    assert (await client.get("/api/cbt/available", headers=sh)).json()[0]["can_start"] is True
    late = await _student_login(client, ids, 1)
    assert (await client.post(f"/api/cbt/exams/{exam}/start", headers=late)).status_code == 409


# ------------------------------------------------------------- smaller gaps
async def test_impossible_settings_are_refused(ctx):
    client, ids = ctx
    th = await _teacher(client)
    good = {"title": "T", "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
            "term_id": ids["term_id"]}
    for bad in ({"duration_minutes": -5}, {"max_attempts": 0}, {"term_id": "nowhere"},
                {"title": ""}, {"pool_size": -1}, {"max_violations": 0},
                {"opens_at": "2027-01-10T10:00:00Z", "closes_at": "2027-01-10T09:00:00Z"}):
        r = await client.post("/api/cbt/exams", headers=th, json={**good, **bad})
        assert r.status_code == 422, bad
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    assert (await client.post(f"/api/cbt/attempts/{a}/extend", headers=th,
                              json={"minutes": 999999})).status_code == 422
    await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {
        "junk": "x" * 5000, q["short"]: "y" * 5000, q["multiple"]: ["a", "nope"], q["single"]: {"a": 1}}})
    kept = (await _get(ids, CBTAttempt, a)).answers
    assert set(kept) == {q["short"], q["multiple"]}
    assert len(kept[q["short"]]) == 500 and kept[q["multiple"]] == ["a"]


async def test_what_staff_do_to_a_test_is_in_the_activity_log(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await client.post(f"/api/cbt/attempts/{a}/extend", headers=th, json={"minutes": 5})
    assert (await client.delete(f"/api/cbt/exams/{exam}", headers=th)).status_code == 409
    await client.post(f"/api/cbt/attempts/{a}/force-submit", headers=th)
    await _release(client, th, exam)
    await client.post(f"/api/cbt/exams/{exam}/scores/return", headers=ah, json={"note": "again"})
    await client.delete(f"/api/cbt/exams/{exam}", headers=th)
    async with ids["session_factory"]() as db:
        got = {(x.table_name, x.action) for x in (await db.execute(select(AuditLog))).scalars()}
    assert {("cbt_attempts", "extend"), ("cbt_attempts", "end"), ("cbt_exams", "end"),
            ("cbt_exams", "send"), ("cbt_exams", "approve"), ("cbt_exams", "reopen"),
            ("cbt_exams", "delete")} <= got


async def test_papers_from_before_this_release_still_work(ctx):
    """Sittings already in the database hold no copy of their questions."""
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh, a, _ = await _sit(client, ids, exam, q)
    async with ids["session_factory"]() as db:
        await db.execute(text("UPDATE cbt_attempts SET paper = NULL, ended_by = NULL"))
        await db.commit()
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    paper = (await client.get(f"/api/cbt/attempts/{a}/paper", headers=th)).json()
    assert len(paper["questions"]) == 4 and paper["score"] == 6
    assert len((await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()["review"]) == 4
    r = await client.post(f"/api/cbt/exams/{exam}/correct-key", headers=th, json={
        "question_id": q["single"], "correct": "a", "reason": "typing"})
    assert r.json()["changed"] == 1
    async with ids["session_factory"]() as db:
        assert (await db.execute(select(func.count()).select_from(ScoreEntry))).scalar() == 0


async def test_another_school_reaches_none_of_it(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    _, a, _ = await _sit(client, ids, exam, q)
    async with ids["session_factory"]() as db:
        other = School(name="Other", slug="other")
        db.add(other)
        await db.flush()
        db.add(User(school_id=other.id, email="a@other.ng", role=Role.SCHOOL_ADMIN,
                    hashed_password=hash_password("pass12345"), first_name="O", last_name="A"))
        await db.commit()
    oh = await headers(client, "a@other.ng", "pass12345")
    e, s = f"/api/cbt/exams/{exam}", f"/api/cbt/attempts/{a}"
    calls = [("get", f"{e}/results", None), ("get", f"{s}/paper", None),
             ("post", f"{s}/late", {"accept": True}),
             ("post", f"{s}/mark", {"question_id": q["single"], "marks": 0, "reason": "why"}),
             ("post", f"{e}/correct-key", {"question_id": q["single"], "correct": "a", "reason": "why"}),
             ("post", f"{e}/scores/send", {}), ("post", f"{e}/scores/approve", {}),
             ("post", f"{e}/scores/return", {"note": "why"}), ("post", f"{e}/scores/take-back", None)]
    for how, url, body in calls:
        r = await client.request(how.upper(), url, headers=oh, json=body)
        assert r.status_code == 404, (url, r.status_code)
    sh = await headers(client, "student0@gss.ng", "study123")
    for how, url, body in calls:
        assert (await client.request(how.upper(), url, headers=sh, json=body)).status_code == 403


# -------------------------------------------- release 2: the student's screen
async def test_reading_the_instructions_starts_no_clock(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th, instructions="Answer all questions.")
    sh = await _student_login(client, ids)
    b = (await client.get(f"/api/cbt/exams/{exam}/briefing", headers=sh)).json()
    assert b["instructions"] == "Answer all questions." and b["question_count"] == 4
    assert b["cannot_start"] is None and b["in_progress"] is None and b["minutes_now"] == 20
    assert not {"questions", "correct"} & set(b)
    async with ids["session_factory"]() as db:
        assert (await db.execute(select(func.count()).select_from(CBTAttempt))).scalar() == 0
    a = await _start(client, sh, exam)
    b = (await client.get(f"/api/cbt/exams/{exam}/briefing", headers=sh)).json()
    assert b["in_progress"] == a
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {}})
    b = (await client.get(f"/api/cbt/exams/{exam}/briefing", headers=sh)).json()
    assert b["cannot_start"] == "used" and b["last_attempt_id"] == a


async def test_the_briefing_says_why_a_test_cannot_start(ctx):
    client, ids = ctx
    th = await _teacher(client)
    sh = await _student_login(client, ids)
    draft = await _make_exam(client, ids, th)
    assert (await client.get(f"/api/cbt/exams/{draft}/briefing", headers=sh)).status_code == 404
    exam, _ = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}/briefing"
    await _set(ids, CBTExam, exam, opens_at=ago(hours=-2))
    assert (await client.get(url, headers=sh)).json()["cannot_start"] == "not_yet"
    await _set(ids, CBTExam, exam, opens_at=None, closes_at=ago(minutes=-7))
    assert (await client.get(url, headers=sh)).json()["minutes_now"] == 7      # not the full 20
    await _set(ids, CBTExam, exam, closes_at=ago(minutes=1))
    assert (await client.get(url, headers=sh)).json()["cannot_start"] == "closed"


async def test_extra_time_given_at_the_last_second_is_not_lost(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    beat = (await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {}})).json()
    await client.post(f"/api/cbt/attempts/{a}/extend", headers=th, json={"minutes": 10})
    after = (await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {}})).json()
    assert datetime.fromisoformat(after["deadline_at"]) - datetime.fromisoformat(
        beat["deadline_at"]) == timedelta(minutes=10)
    # a phone that has not heard yet hands in on its own: the sitting goes on
    r = (await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                           json={"answers": {q["single"]: "b"}, "auto": True})).json()
    assert r["state"] == "writing" and r["deadline_at"] == after["deadline_at"]
    assert (await _get(ids, CBTAttempt, a)).answers == {q["single"]: "b"}
    r = (await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {}})).json()
    assert r["state"] == "shown" and r["score"] == 2
