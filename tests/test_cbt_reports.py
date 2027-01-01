"""CBT release 7: what a test says about the class, and the test on paper."""
import io

from pypdf import PdfReader
from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.school import Role
from app.services.cbt_insights import spread
from app.services.cbt_print import rich
from tests.test_cbt import _make_exam, _student_login, _teacher
from tests.test_cbt_fairness import _live, _person, _sit
from tests.test_cbt_theory import NET, _mark, _paper, _write


def _text(r) -> str:
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    return " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages).split())


def test_scores_fall_in_the_right_step():
    assert spread([], 40) is None
    s = spread([(0, "a"), (39.9, "b"), (40, "c"), (100, "d")], 40)
    assert [len(b["students"]) for b in s["bands"]] == [1, 0, 0, 1, 1, 0, 0, 0, 0, 1]
    assert (s["passed"], s["pass_rate"], s["middle"], s["highest"], s["lowest"]) == (2, 50, 40.0, 100, 0)


def test_maths_on_paper():
    assert rich("x^{2} + H_{2}O") == "x<super>2</super> + H<sub>2</sub>O"
    assert rich("{1/2} of √{49}") == "<super>1</super>\u2044<sub>2</sub> of √49"
    assert rich("{x + 1/y}") == "(x + 1)/y" and rich("10^-3 < 5") == "10<super>-3</super> &lt; 5"
    assert rich("√{x^{2} + 1}") == "√(x<super>2</super> + 1)"
    assert rich("2^{x^{2}}") == "2<super>x^(2)</super>" and rich("a {b} c ^{") == "a {b} c ^{"


async def test_what_the_class_missed(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}/insights"
    empty = (await client.get(url, headers=th)).json()
    assert empty["scores"] is None and empty["questions"] == []
    await _sit(client, ids, exam, q)                                    # all 6 marks
    sh = await _student_login(client, ids, 1)
    a = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()["attempt_id"]
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {
        q["boolean"]: "true", q["single"]: "a", q["short"]: " SEVEN "}})
    d = (await client.get(url, headers=th)).json()
    assert d["scores"]["students"] == 2 and d["scores"]["pass_rate"] == 50
    by = {x["id"]: x for x in d["questions"]}
    assert d["questions"][-1]["id"] == q["boolean"] and by[q["boolean"]]["percent"] == 100
    one = by[q["single"]]
    assert (one["asked"], one["right"], one["percent"], one["empty"]) == (2, 1, 50, 0)
    assert {(c["text"], c["count"], c["right"]) for c in one["choices"]} >= {("4", 1, True), ("3", 1, False)}
    assert by[q["short"]]["wrong_answers"] == [{"text": "seven", "count": 1}]
    assert by[q["multiple"]]["empty"] == 1 and not one["check_key"]


async def test_topics_come_with_the_questions(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam = await _make_exam(client, ids, th)
    url = f"/api/cbt/exams/{exam}/questions"
    a = (await client.post(url, headers=th, json={"type": "boolean", "text": "Ice is cold", "correct": True,
                                                  "marks": 1, "topic": " Heat "})).json()
    assert a["topic"] == "Heat"
    await client.post("/api/cbt/bank", headers=th, json={
        "subject_id": ids["subject_id"], "type": "boolean", "text": "Light bends", "correct": True, "topic": "Light"})
    await client.post(f"{url}/from-bank", headers=th, json={"count": 1})
    qs = {x["topic"]: x["id"] for x in (await client.get(f"/api/cbt/exams/{exam}", headers=th)).json()["questions"]}
    # an older page that sends no topic does not wipe it
    await client.patch(f"{url}/{a['id']}", headers=th, json={"type": "boolean", "text": "Ice is cold", "correct": True})
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    await _write(client, ids, exam, {qs["Heat"]: "true"})
    d = (await client.get(f"/api/cbt/exams/{exam}/insights", headers=th)).json()
    assert d["topics"] == [{"topic": "Light", "percent": 0, "questions": 1},
                           {"topic": "Heat", "percent": 100, "questions": 1}]


async def test_a_paper_still_being_marked_is_left_out(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, (why, obj, _) = await _paper(client, ids, th)
    _, a, _ = await _write(client, ids, exam, {why: NET, obj: "b"})
    url = f"/api/cbt/exams/{exam}/insights"
    d = (await client.get(url, headers=th)).json()
    assert d["waiting"] == 1 and d["scores"] is None
    assert why not in {x["id"] for x in d["questions"]}
    await _mark(client, th, a, why, 3)
    d = (await client.get(url, headers=th)).json()
    assert d["waiting"] == 0 and next(x for x in d["questions"] if x["id"] == why)["percent"] == 50


async def test_the_question_paper_holds_no_answer(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _paper(client, ids, th)
    base = f"/api/cbt/exams/{exam}"
    paper = _text(await client.get(f"{base}/paper.pdf", headers=th))
    assert "Explain two ways" in paper and "Section B" in paper and "A. 3" in paper
    assert "3 marks for each way" not in paper and "Answers" not in paper
    key = _text(await client.get(f"{base}/answers.pdf", headers=th))
    assert "3 marks for each way" in key and "For teachers only" in key and "B 4" in key
    code = paper.split("code ")[1][:5]
    assert f"code {code}" in key.replace("the code", "code")
    async with ids["session_factory"]() as db:
        kept = (await db.execute(select(AuditLog).where(AuditLog.action == "export"))).scalars().all()
    assert {x.changes["file"] for x in kept} == {"question paper A", "answers to paper A"}


async def test_each_letter_is_always_the_same_paper(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam = await _make_exam(client, ids, th)
    for i in range(12):
        await client.post(f"/api/cbt/exams/{exam}/questions", headers=th, json={
            "type": "single", "text": f"Question word{i}", "marks": 1, "correct": "a",
            "options": [{"id": x, "text": f"opt {x}{i}"} for x in "abcd"]})
    url = f"/api/cbt/exams/{exam}/paper.pdf?version="
    a, b, c, b2 = [_text(await client.get(url + v, headers=th)) for v in "ABCB"]
    assert b == b2 and len({a, b, c}) == 3
    assert a.index("word0") < a.index("word5") < a.index("word11")
    assert (await client.get(url + "E", headers=th)).status_code == 422


async def test_a_bank_test_prints_one_set_for_all(ctx):
    client, ids = ctx
    th = await _teacher(client)
    for i in range(8):
        await client.post("/api/cbt/bank", headers=th, json={
            "subject_id": ids["subject_id"], "type": "boolean", "text": f"Fact{i} is so", "correct": True})
    exam = await _make_exam(client, ids, th, source="pool", pool_size=4)
    one, two = [{w for w in _text(await client.get(f"/api/cbt/exams/{exam}/paper.pdf?version={v}", headers=th)).split()
                 if w.startswith("Fact")} for v in "AB"]
    assert one == two and len(one) == 4
    await client.patch(f"/api/cbt/exams/{exam}", headers=th, json={"pool_size": 20})
    assert (await client.get(f"/api/cbt/exams/{exam}/paper.pdf", headers=th)).status_code == 409


async def test_who_may_look_and_print(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    sh = await _student_login(client, ids)
    head = await _person(client, ids, Role.PRINCIPAL, "head@gss-ikeja.ng")
    other = await _person(client, ids, Role.TEACHER, "other@gss-ikeja.ng")
    for what in ("insights", "paper.pdf", "answers.pdf"):
        url = f"/api/cbt/exams/{exam}/{what}"
        assert (await client.get(url, headers=head)).status_code == 200
        for h in (sh, other):
            assert (await client.get(url, headers=h)).status_code == 403
