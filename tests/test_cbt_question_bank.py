"""CBT release 5: a bank sorted by class, term and topic, pictures, and reading
questions from Excel, Word and pasted text."""
import base64
import io

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from app.models.academics import SchoolClass, Subject
from app.models.school import Role, School, User
from app.core.security import hash_password
from app.services.cbt_import import parse_document, parse_text, template_xlsx
from tests.conftest import headers
from tests.test_cbt import _add_questions, _admin, _make_exam, _student_login, _teacher

OPTS = [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]


async def _add(client, hdr, ids, text, **more):
    r = await client.post("/api/cbt/bank", headers=hdr, json={
        "subject_id": ids["subject_id"], "type": "single", "text": text, "options": OPTS,
        "correct": "a", "marks": 1, **more})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _classes(ids):
    """The seeded class and a second one."""
    from app.models.academics import ClassArm
    async with ids["session_factory"]() as db:
        mine = (await db.get(ClassArm, ids["arm_id"])).class_id
        other = SchoolClass(school_id=ids["school_id"], name="SS3",
                            category=(await db.get(SchoolClass, mine)).category, level_order=9)
        db.add(other)
        await db.commit()
        return mine, other.id


def _png(w=1600, h=1200, mode="RGB", colour="navy"):
    out = io.BytesIO()
    Image.effect_noise((w, h), 90).convert(mode).save(out, "PNG") if colour is None else \
        Image.new(mode, (w, h), colour).save(out, "PNG")
    return out.getvalue()


async def _picture(client, hdr, data=None, name="d.png"):
    return await client.post("/api/cbt/images", headers=hdr,
                             files={"file": (name, data or _png(), "image/png")})


# ------------------------------------------------------------------ sorting
async def test_a_test_draws_only_its_own_class_and_what_is_for_all(ctx):
    client, ids = ctx
    th = await _teacher(client)
    mine, ss3 = await _classes(ids)
    for i in range(3):
        await _add(client, th, ids, f"mine {i}", class_id=mine)
        await _add(client, th, ids, f"ss3 {i}", class_id=ss3)
    await _add(client, th, ids, "for all")
    url = f"/api/cbt/bank/summary?subject_id={ids['subject_id']}"
    s = (await client.get(url, headers=th)).json()
    assert s["total"] == 7 and s["all_classes"] == 1
    assert (await client.get(f"{url}&class_id={mine}", headers=th)).json()["total"] == 4
    assert (await client.get(f"{url}&class_id={mine}&only_class=true", headers=th)).json()["total"] == 3
    assert (await client.get(f"{url}&class_id=all", headers=th)).json()["total"] == 1

    exam = await _make_exam(client, ids, th, source="pool", pool_size=5)
    r = await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    assert r.status_code == 409 and "Add 1 more" in r.json()["detail"]
    await client.patch(f"/api/cbt/exams/{exam}", headers=th, json={"pool_size": 4})
    assert (await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)).status_code == 200
    sh = await _student_login(client, ids)
    got = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()["questions"]
    assert {q["text"] for q in got} == {"mine 0", "mine 1", "mine 2", "for all"}


async def test_topics_and_term_narrow_a_pool_and_a_fill(ctx):
    client, ids = ctx
    th = await _teacher(client)
    await _add(client, th, ids, "algebra first", topic="Algebra", term_name="first")
    await _add(client, th, ids, "algebra second", topic="Algebra", term_name="second")
    await _add(client, th, ids, "sets first", topic="Sets", term_name="first")
    s = (await client.get(f"/api/cbt/bank/summary?subject_id={ids['subject_id']}&topic=Algebra&term=first",
                          headers=th)).json()
    assert s["total"] == 1 and s["topics"] == [{"topic": "Algebra", "count": 1}, {"topic": "Sets", "count": 1}]
    exam = await _make_exam(client, ids, th, source="pool", pool_size=1,
                            pool_topics=["Algebra"], pool_term="second")
    seen = (await client.get(f"/api/cbt/exams/{exam}", headers=th)).json()
    assert seen["pool_topics"] == ["Algebra"] and seen["pool_term"] == "second"
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    sh = await _student_login(client, ids)
    got = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()["questions"]
    assert [q["text"] for q in got] == ["algebra second"]
    # and when filling a test the teacher writes
    own = await _make_exam(client, ids, th)
    url = f"/api/cbt/exams/{own}/questions/from-bank"
    r = await client.post(url, headers=th, json={"count": 10, "topics": ["Algebra"], "term": "first"})
    assert r.json()["added"] == 1
    # the same question never comes in twice
    r = await client.post(url, headers=th, json={"count": 10})
    assert r.json()["added"] == 2
    assert (await client.post(url, headers=th, json={"count": 10})).status_code == 409


async def test_choosing_questions_by_hand_keeps_the_order(ctx):
    client, ids = ctx
    th = await _teacher(client)
    a, b, c = [await _add(client, th, ids, x) for x in ("one", "two", "three")]
    exam = await _make_exam(client, ids, th)
    url = f"/api/cbt/exams/{exam}/questions/from-bank"
    assert (await client.post(url, headers=th, json={"ids": [c, a]})).json()["added"] == 2
    seen = (await client.get(f"/api/cbt/exams/{exam}", headers=th)).json()["questions"]
    assert [q["text"] for q in seen] == ["three", "one"]
    assert (await client.post(url, headers=th, json={"ids": [b, "gone"]})).status_code == 422


async def test_finding_and_sorting_many_questions(ctx):
    client, ids = ctx
    th = await _teacher(client)
    mine, _ = await _classes(ids)
    made = [await _add(client, th, ids, t) for t in ("What is 50% of 8?", "Name a planet", "50 cows")]
    base = f"/api/cbt/bank?subject_id={ids['subject_id']}"
    assert len((await client.get(f"{base}&q=50%25", headers=th)).json()) == 1       # % is a sign, not "anything"
    assert len((await client.get(f"{base}&limit=2", headers=th)).json()) == 2
    assert len((await client.get(f"{base}&limit=2&offset=2", headers=th)).json()) == 1
    r = await client.post("/api/cbt/bank/bulk", headers=th, json={
        "ids": made[:2], "class_id": mine, "term_name": "third", "topic": " Numbers "})
    assert r.json()["changed"] == 2
    row = next(x for x in (await client.get(base, headers=th)).json() if x["id"] == made[0])
    assert (row["class_id"], row["term_name"], row["topic"], row["difficulty"]) == (mine, "third", "Numbers", "medium")
    await client.post("/api/cbt/bank/bulk", headers=th, json={"ids": made[:1], "class_id": None})
    assert len((await client.get(f"{base}&class_id=all", headers=th)).json()) == 2
    assert (await client.post("/api/cbt/bank/bulk", headers=th, json={"ids": made})).status_code == 422
    await client.post("/api/cbt/bank/bulk", headers=th, json={"ids": made[1:], "delete": True})
    assert len((await client.get(base, headers=th)).json()) == 1


async def test_a_teacher_cannot_sort_another_subjects_questions(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    async with ids["session_factory"]() as db:
        s = Subject(school_id=ids["school_id"], name="Physics", code="PHY")
        db.add(s)
        await db.commit()
        physics = s.id
    q = await _add(client, ah, {**ids, "subject_id": physics}, "force")
    r = await client.post("/api/cbt/bank/bulk", headers=th, json={"ids": [q], "delete": True})
    assert r.status_code == 403
    r = await client.post("/api/cbt/bank/parse-text", headers=th, json={
        "text": "1. x?\nAnswer: y", "subject_id": physics})
    assert r.status_code == 403
    r = await client.post("/api/cbt/bank", headers=th, json={
        "subject_id": ids["subject_id"], "type": "boolean", "text": "t", "correct": True, "class_id": "nowhere"})
    assert r.status_code == 422


# ----------------------------------------------------------------- pictures
async def test_a_picture_is_made_small_and_reaches_the_student(ctx):
    client, ids = ctx
    th = await _teacher(client)
    r = await _picture(client, th, _png(colour=None))        # noise: the hardest to make small
    assert r.status_code == 201
    pic, uri = r.json()["id"], r.json()["image"]
    data = base64.b64decode(uri.split(",")[1])
    with Image.open(io.BytesIO(data)) as im:
        assert im.format == "WEBP" and im.width <= 900 and im.height <= 700
    q = await _add(client, th, ids, "What does the diagram show?", image_id=pic)
    exam = await _make_exam(client, ids, th)
    await client.post(f"/api/cbt/exams/{exam}/questions/from-bank", headers=th, json={"ids": [q]})
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    sh = await _student_login(client, ids)
    got = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    assert got["questions"][0]["image_id"] == pic and got["images"] == {pic: uri}
    await client.post(f"/api/cbt/attempts/{got['attempt_id']}/submit", headers=sh, json={"answers": {}})
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    seen = (await client.get(f"/api/cbt/attempts/{got['attempt_id']}", headers=sh)).json()
    assert seen["images"] == {pic: uri} and seen["review"][0]["image_id"] == pic
    paper = (await client.get(f"/api/cbt/attempts/{got['attempt_id']}/paper", headers=th)).json()
    assert paper["images"] == {pic: uri}
    # students cannot ask for pictures, which may belong to a test to come
    assert (await client.get(f"/api/cbt/images?ids={pic}", headers=sh)).status_code == 403
    assert (await client.get(f"/api/cbt/images?ids={pic},none", headers=th)).json() == {pic: uri}


async def test_only_pictures_and_only_our_own(ctx):
    client, ids = ctx
    th = await _teacher(client)
    assert (await _picture(client, th, b"<svg onload=alert(1)>", "a.svg")).status_code == 400
    assert (await _picture(client, th, b"x" * 5_000_001)).status_code == 413
    pic = (await _picture(client, th, _png(40, 40, "RGBA", (0, 0, 0, 0)))).json()["id"]
    async with ids["session_factory"]() as db:
        other = School(name="Other", slug="other")
        db.add(other)
        await db.flush()
        db.add(User(school_id=other.id, email="a@other.ng", role=Role.SCHOOL_ADMIN,
                    hashed_password=hash_password("pass12345"), first_name="O", last_name="A"))
        s = Subject(school_id=other.id, name="Maths", code="M")
        db.add(s)
        await db.commit()
        theirs = s.id
    oh = await headers(client, "a@other.ng", "pass12345")
    assert (await client.get(f"/api/cbt/images?ids={pic}", headers=oh)).json() == {}
    r = await client.post("/api/cbt/bank", headers=oh, json={
        "subject_id": theirs, "type": "boolean", "text": "t", "correct": True, "image_id": pic})
    assert r.status_code == 422


# ------------------------------------------------------------------ reading
def _xlsx(rows):
    book = Workbook()
    for r in rows:
        book.active.append(r)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_the_template_reads_back_without_a_problem():
    qs = parse_document("t.xlsx", template_xlsx())
    assert [q.type for q in qs] == ["single", "multiple", "boolean", "short", "single", "theory"]
    assert not any(q.issues or q.notes for q in qs)
    assert (qs[0].correct, qs[1].correct, qs[2].correct, qs[3].correct) == (
        "b", ["a", "c"], True, ["carbon dioxide", "CO2"])
    assert load_workbook(io.BytesIO(template_xlsx())).sheetnames == ["Questions", "How to fill it"]


def test_a_spreadsheet_with_mistakes_says_what_is_wrong():
    qs = parse_document("x.xlsx", _xlsx([
        ["My JSS1 questions"], ["Question Text", "Option A", "Option B", "Correct Answer", "Marks", "Difficulty"],
        ["2 + 2", 3, 4, 4, "two", "tough"],          # the words of the option, not its letter
        ["No answer", "p", "q", None, 1, None],
        ["", "p", "q", "A", 1, ""], [None] * 6,
        ["Gap", "p", None, "A", 1, ""], ["Too much", "p", "q", "A", 500, ""]]))
    assert len(qs) == 5
    assert qs[0].correct == "b" and qs[0].issues == [] and len(qs[0].notes) == 2
    assert qs[0].options[0]["text"] == "3"            # not 3.0
    assert qs[1].issues == ["Choose the correct answer"]
    assert qs[2].issues == ["The question has no words"]
    assert qs[3].issues == ["Needs at least two options"]
    assert qs[4].issues == ["Marks must be from 1 to 100"]
    with pytest.raises(ValueError, match="headings"):
        parse_document("x.xlsx", _xlsx([["a", "b"], ["1", "2"]]))
    for name, data in (("x.xlsx", b"not a file"), ("x.docx", b"no"), ("x.pdf", b"no"), ("x.xls", b""), ("x.exe", b"")):
        with pytest.raises(ValueError):
            parse_document(name, data)


def test_csv_from_an_older_excel():
    qs = parse_document("x.csv", "Question;A;B;Answer\nCosts £5?;yes;no;A\n".encode("cp1252"))
    assert qs[0].text == "Costs £5?" and qs[0].correct == "a"


def test_pasted_text_in_the_ways_teachers_write_it():
    qs = parse_text("""
JSS1 FIRST CA
1. What is 2 + 2? [easy] [2 marks]
A) 3   B) 4   C) 5
Answer: B
2) A trader bought
3.5 kg of rice. How much is left?
(a) none
(b) some of it,
    but not all
Ans: b) some
3. Which is an article? A. a cat B. running C. blue
Answer: a cat
4. Pick two. A) x B) y C) z
Correct answer: A and C
5. True or false: ice is cold.
Answer: True
6. Gas plants need
Answer: carbon dioxide / CO2
7. No key here
A) p
B) q
""")
    assert [q.type for q in qs] == ["single", "single", "single", "multiple", "boolean", "short", "single"]
    assert (qs[0].text, qs[0].marks, qs[0].difficulty, qs[0].correct) == ("What is 2 + 2?", 2, "easy", "b")
    assert "3.5 kg of rice" in qs[1].text and qs[1].correct == "b"
    assert qs[1].options[1]["text"] == "some of it, but not all"
    assert [o["text"] for o in qs[2].options] == ["a cat", "running", "blue"] and qs[2].correct == "a"
    assert qs[3].correct == ["a", "c"] and qs[4].correct is True
    assert qs[5].correct == ["carbon dioxide", "CO2"]
    assert qs[6].issues == ["Choose the correct answer"]


def test_cells_copied_from_a_spreadsheet():
    qs = parse_text("Question\tA\tB\tAnswer\nSky?\tblue\tgreen\tA\n")
    assert qs[0].text == "Sky?" and qs[0].correct == "a"


def test_word_keeps_powers_and_says_when_a_picture_is_lost():
    from docx import Document
    doc = Document()
    p = doc.add_paragraph("1. Simplify x")
    p.add_run("2").font.superscript = True
    p.add_run(" in H")
    p.add_run("2").font.subscript = True
    p.add_run("O")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "A) yes", "B) no"
    doc.add_paragraph("Answer: A")
    doc.add_paragraph("2. What is this?")
    doc.add_picture(io.BytesIO(_png(20, 20)))
    doc.add_paragraph("Answer: a leaf")
    out = io.BytesIO()
    doc.save(out)
    one, two = parse_document("q.docx", out.getvalue())
    assert one.text == "Simplify x^{2} in H_{2}O" and one.correct == "a" and len(one.options) == 2
    assert two.issues == ["This question had a picture. Add it here"]


async def test_preview_points_out_what_is_there_already(ctx):
    client, ids = ctx
    th = await _teacher(client)
    mine, _ = await _classes(ids)
    await _add(client, th, ids, "What is 2 + 2?")
    r = (await client.post("/api/cbt/bank/parse-text", headers=th, json={
        "subject_id": ids["subject_id"],
        "text": "1. what is  2 + 2\nAnswer: 4\n2. New one\nAnswer: 5\n3. New one\nAnswer: 5"})).json()
    assert [q["known"] for q in r["questions"]] == [True, False, True]
    r = await client.post("/api/cbt/bank/import", headers=th, json={
        "subject_id": ids["subject_id"], "class_id": mine, "term_name": "first", "topic": "Sums",
        "questions": [{**r["questions"][1], "topic": ""}, {**r["questions"][1], "topic": "Own"}]})
    assert r.json()["created"] == 2
    rows = (await client.get(f"/api/cbt/bank?subject_id={ids['subject_id']}&class_id={mine}&only_class=true",
                             headers=th)).json()
    assert {x["topic"] for x in rows} == {"Sums", "Own"} and {x["term_name"] for x in rows} == {"first"}


async def test_the_template_and_a_file_through_the_door(ctx):
    client, ids = ctx
    th = await _teacher(client)
    r = await client.get("/api/cbt/bank/template", headers=th)
    assert r.status_code == 200 and r.content[:2] == b"PK"
    r = await client.post("/api/cbt/bank/parse", headers=th, data={"subject_id": ids["subject_id"]},
                          files={"file": ("t.xlsx", r.content)})
    assert r.json()["valid"] == 6
    sh = await _student_login(client, ids)
    for how, url in (("get", "/api/cbt/bank/template"), ("post", "/api/cbt/bank/parse-text")):
        assert (await client.request(how.upper(), url, headers=sh, json={"text": "x"})).status_code == 403


async def test_pictures_on_a_question_written_in_the_test(ctx):
    client, ids = ctx
    th = await _teacher(client)
    pic = (await _picture(client, th)).json()["id"]
    exam = await _make_exam(client, ids, th)
    q = await _add_questions(client, th, exam)
    url = f"/api/cbt/exams/{exam}/questions/{q['boolean']}"
    body = {"type": "boolean", "text": "See", "correct": True, "marks": 1}
    assert (await client.patch(url, headers=th, json={**body, "image_id": pic})).json()["image_id"] == pic
    assert (await client.patch(url, headers=th, json={**body, "image_id": "none"})).status_code == 422
    assert (await client.patch(url, headers=th, json=body)).json()["image_id"] is None
