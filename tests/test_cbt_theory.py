"""CBT release 6: a written answer waits for the teacher, and no score moves on
before every one is marked."""
from app.models.cbt import CBTAttempt
from app.models.school import Role
from app.services.cbt_import import parse_text, parse_document, template_xlsx
from tests.test_cbt import _admin, _make_exam, _score_entry, _student_login, _teacher
from tests.test_cbt_fairness import _get, _person, _results, _set, _start, ago

OBJ = {"type": "single", "text": "2 + 2 = ?", "correct": "b", "marks": 2,
       "options": [{"id": "a", "text": "3"}, {"id": "b", "text": "4"}]}
WHY = {"type": "theory", "text": "Explain two ways to prevent malaria.", "marks": 6,
       "correct": "3 marks for each way"}
NET = ("Sleep under a treated net every night because the mosquito that carries malaria bites "
       "mostly after dark, and clear the gutters so that no water stands near the house for "
       "it to lay eggs in during the rains.")


async def _paper(client, ids, th, **more):
    """A published test: two theory questions around one objective."""
    exam = await _make_exam(client, ids, th, **more)
    made = []
    for q in (WHY, OBJ, {**WHY, "text": "Describe the life of a mosquito.", "marks": 4, "correct": ""}):
        r = await client.post(f"/api/cbt/exams/{exam}/questions", headers=th, json=q)
        assert r.status_code == 201, r.text
        made.append(r.json()["id"])
    assert (await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)).status_code == 200
    return exam, made


async def _write(client, ids, exam, answers, idx=0):
    sh = await _student_login(client, ids, idx)
    a = await _start(client, sh, exam)
    r = await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": answers})
    assert r.status_code == 200, r.text
    return sh, a, r.json()


async def _mark(client, hdr, a, qid, marks, comment=""):
    return await client.post(f"/api/cbt/attempts/{a}/theory", headers=hdr, json={
        "question_id": qid, "marks": marks, "comment": comment})


async def test_from_writing_to_the_report_card(ctx):
    client, ids = ctx
    th = await _teacher(client)
    head = await _person(client, ids, Role.PRINCIPAL, "head@gss-ikeja.ng")
    comp = ids["component_ids"][0]
    exam, (why, obj, life) = await _paper(client, ids, th, component_id=comp)
    sh, a, said = await _write(client, ids, exam, {why: NET, obj: "b"})
    assert said["state"] == "waiting" and said["marking"] is True and "score" not in said
    base = f"/api/cbt/exams/{exam}"

    row = (await _results(client, th, exam))
    assert row["to_mark"] == 1 and row["has_theory"] and row["rows"][0]["score"] == 2
    assert row["rows"][0]["corrected"] is False
    # nobody is called to mark while the class may still be writing
    assert (await client.get("/api/cbt/waiting", headers=th)).json()["count"] == 0
    await client.post(f"{base}/close", headers=th)
    assert (await client.get("/api/cbt/waiting", headers=th)).json()["count"] == 1
    assert next(e for e in (await client.get("/api/cbt/exams", headers=th)).json()
                if e["id"] == exam)["to_mark"] == 1
    r = await client.post(f"{base}/scores/send", headers=th, json={})
    assert r.status_code == 409 and "1 written answer is not marked" in r.json()["detail"]

    todo = (await client.get(f"{base}/marking", headers=th)).json()
    assert todo["left"] == 1 and todo["question_id"] == why and todo["can_edit"]
    by = {q["id"]: q for q in todo["questions"]}
    assert set(by) == {why, life} and by[why]["guide"] == "3 marks for each way"
    assert by[life]["empty"] == 1 and by[life]["left"] == 0         # nothing written is 0 by itself
    assert todo["answers"][0]["answer"] == NET and todo["answers"][0]["marks"] is None

    assert (await _mark(client, th, a, why, 7)).status_code == 422
    assert (await _mark(client, th, a, obj, 1)).status_code == 404
    done = (await _mark(client, th, a, why, 4.5, " Good. Say why the net is treated. ")).json()
    assert done == {"score": 6.5, "max_score": 12, "to_mark": 0}
    assert (await client.get("/api/cbt/waiting", headers=th)).json()["count"] == 0

    assert (await client.post(f"{base}/scores/send", headers=th, json={})).status_code == 200
    assert (await _mark(client, th, a, why, 1)).status_code == 409          # it is with the principal
    assert (await client.get(f"{base}/marking", headers=th)).json()["can_edit"] is False
    assert (await client.post(f"{base}/scores/approve", headers=head, json={})).json()["recorded"] == 1
    assert (await _score_entry(ids, ids["student_ids"][0], comp)).score == 5.42
    seen = (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
    mine = next(x for x in seen["review"] if x["question"] == WHY["text"])
    assert (mine["marks"], mine["comment"]) == (4.5, "Good. Say why the net is treated.")
    assert mine["right_answer"] == "" and "3 marks for each way" not in str(seen)


async def test_a_marking_guide_never_reaches_a_student(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _paper(client, ids, th)
    sh = await _student_login(client, ids)
    got = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    assert "3 marks for each way" not in str(got)
    # the theory part comes last, in the teacher's order
    assert [q["type"] for q in got["questions"]] == ["single", "theory", "theory"]
    assert [q["marks"] for q in got["questions"]] == [2, 6, 4]


async def test_a_practice_test_shows_its_score_when_marking_is_done(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, obj, _) = await _paper(client, ids, th)
    sh, a, said = await _write(client, ids, exam, {why: "Use a net", obj: "b"})
    assert said["state"] == "waiting" and said["marking"]
    await _mark(client, th, a, why, 3)
    now = (await client.get(f"/api/cbt/attempts/{a}", headers=sh)).json()
    assert now["state"] == "shown" and now["score"] == 5
    # with nothing written there is nothing to wait for
    _, _, blank = await _write(client, ids, exam, {obj: "b", why: "   "}, idx=1)
    assert blank["state"] == "shown" and blank["score"] == 2


async def test_late_writing_is_marked_only_if_accepted(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, obj, life) = await _paper(client, ids, th)
    sh = await _student_login(client, ids)
    a = await _start(client, sh, exam)
    await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {why: "A net", life: "Eggs"}})
    await _set(ids, CBTAttempt, a, deadline_at=ago(hours=1))
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {why: NET}})
    await _mark(client, th, a, why, 1)
    await _mark(client, th, a, life, 2, "Short")
    await client.post(f"/api/cbt/attempts/{a}/late", headers=th, json={"accept": True})
    row = await _get(ids, CBTAttempt, a)
    assert row.to_mark == 1 and row.score == 2                 # the changed answer is read again
    assert row.breakdown[life]["comment"] == "Short"           # the other keeps its mark


async def test_a_bad_theory_question_gives_everyone_its_marks(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, obj, _) = await _paper(client, ids, th)
    _, a, _ = await _write(client, ids, exam, {why: "Use a net"})
    url = f"/api/cbt/exams/{exam}/correct-key"
    assert (await client.post(url, headers=th, json={
        "question_id": why, "correct": "x", "reason": "no"})).status_code == 422
    await client.post(url, headers=th, json={"question_id": why, "everyone": True, "reason": "Not taught"})
    row = await _get(ids, CBTAttempt, a)
    assert (row.to_mark, row.score) == (0, 6)
    # putting an objective answer right leaves the written marks alone
    await client.post(url, headers=th, json={"question_id": obj, "correct": "a", "reason": "wrong key"})
    assert (await _get(ids, CBTAttempt, a)).score == 6


async def test_only_those_who_teach_the_class_mark(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    exam, (why, *_) = await _paper(client, ids, th)
    sh, a, _ = await _write(client, ids, exam, {why: "Use a net"})
    head = await _person(client, ids, Role.PRINCIPAL, "head@gss-ikeja.ng")
    other = await _person(client, ids, Role.TEACHER, "other@gss-ikeja.ng")
    for h in (head, other, sh):
        assert (await _mark(client, h, a, why, 3)).status_code == 403
        assert (await client.get(f"/api/cbt/exams/{exam}/marking", headers=h)).status_code == 403
    assert (await _mark(client, ah, a, why, 3)).status_code == 200


async def test_theory_comes_into_a_test_only_by_hand(ctx):
    client, ids = ctx
    th = await _teacher(client)
    made = []
    for q in (WHY, OBJ):
        r = await client.post("/api/cbt/bank", headers=th, json={**q, "subject_id": ids["subject_id"]})
        assert r.status_code == 201, r.text
        made.append(r.json()["id"])
    url = f"/api/cbt/bank/summary?subject_id={ids['subject_id']}"
    assert (await client.get(url, headers=th)).json()["total"] == 2
    assert (await client.get(f"{url}&type=objective", headers=th)).json()["total"] == 1
    pool = await _make_exam(client, ids, th, source="pool", pool_size=2)
    assert (await client.post(f"/api/cbt/exams/{pool}/publish", headers=th)).status_code == 409
    own = await _make_exam(client, ids, th)
    fill = f"/api/cbt/exams/{own}/questions/from-bank"
    assert (await client.post(fill, headers=th, json={"count": 5})).json()["added"] == 1
    assert (await client.post(fill, headers=th, json={"ids": [made[0]]})).json()["added"] == 1
    got = (await client.get(f"/api/cbt/exams/{own}", headers=th)).json()["questions"]
    assert got[1]["type"] == "theory" and got[1]["correct"] == WHY["correct"]


async def test_the_same_writing_is_worth_a_look(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, *_) = await _paper(client, ids, th)
    await _write(client, ids, exam, {why: NET})
    await _write(client, ids, exam, {why: "Yes. " + NET.replace("gutters", "drains")}, idx=1)
    look = (await client.get(f"/api/cbt/exams/{exam}/worth-a-look", headers=th)).json()
    assert len(look["writing"]) == 1 and look["writing"][0]["percent"] > 60
    assert look["alike"] == []


async def test_a_long_answer_is_kept_and_a_flood_is_cut(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, *_) = await _paper(client, ids, th)
    _, a, _ = await _write(client, ids, exam, {why: "word " * 5000})
    assert len((await _get(ids, CBTAttempt, a)).answers[why]) == 10_000


def test_theory_is_read_from_text_and_excel():
    a, b = parse_text("1. Explain osmosis. [theory] [5 marks]\n(a) Define it.\n(b) Give one example.\n"
                      "Marking guide: 2 marks for the meaning\n3 marks for the example\n"
                      "2. What is 2 + 2?\nA) 3 B) 4\nAnswer: B")
    assert (a.type, a.marks, a.options, a.issues) == ("theory", 5, [], [])
    assert a.text == "Explain osmosis.\n(a) Define it.\n(b) Give one example."
    assert a.correct == "2 marks for the meaning\n3 marks for the example"
    assert (b.type, b.correct) == ("single", "b")
    rows = parse_document("t.xlsx", template_xlsx())
    assert rows[-1].type == "theory" and rows[-1].marks == 6 and not rows[-1].issues
    bare = parse_text("1. Write about your school. [essay]")[0]
    assert (bare.type, bare.correct, bare.issues) == ("theory", "", [])
