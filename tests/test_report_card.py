"""Report card — auto comments (class-relative), human overrides, branding."""
import base64
import io
from app.services.comments import generate_comments
from tests.conftest import headers


def _png_bytes(color=(11, 79, 108), size=(60, 60)) -> bytes:
    from PIL import Image
    img = Image.new("RGB", size, color)
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def _big_jpeg_bytes() -> bytes:
    """A realistic photo-sized logo: base64 of this is tens of thousands of
    characters, which is what broke production (varchar(400) columns)."""
    from PIL import Image
    import random
    img = Image.new("RGB", (400, 400))
    px = img.load()
    rnd = random.Random(7)
    for x in range(400):          # noise defeats JPEG compression -> big payload
        for y in range(400):
            px[x, y] = (rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=85)
    return b.getvalue()


def test_every_student_in_a_class_gets_a_different_comment():
    """The whole point: a top student and a failing student must not receive
    the same words. (Bug report: 'comments go the same to all students'.)"""
    class_avg = 55.0
    roll = [("Fatima", 88, 1), ("Chinedu", 74, 2), ("Ngozi", 64, 3),
            ("Ibrahim", 57, 5), ("Tunde", 50, 8), ("Musa", 46, 10),
            ("Sani", 24, 12)]
    teacher, principal = [], []
    for name, avg, pos in roll:
        t, p = generate_comments(first_name=name, average=float(avg),
                                 position=pos, class_size=12,
                                 class_average=class_avg)
        teacher.append(t)
        principal.append(p)

    # the top and the bottom of the class must read completely differently
    assert teacher[0] != teacher[-1]
    assert principal[0] != principal[-1]
    assert "outstanding" in teacher[0].lower()
    assert any(w in teacher[-1].lower() for w in ("poor", "intervention", "behind"))
    assert any(w in principal[-1].lower() for w in ("unacceptable", "not acceptable",
                                                    "very poor"))
    # a healthy spread, not one comment repeated
    assert len(set(teacher)) >= 5, "teacher comments are not varying by performance"
    assert len(set(principal)) >= 3, "principal comments are not varying by performance"


def test_comment_is_internally_consistent():
    """A comment must never praise and scold in the same breath — the old
    version could say 'A fair performance ... Among the very best in the class'."""
    t, _ = generate_comments(first_name="Ngozi", average=64, position=3,
                             class_size=12, class_average=55)
    positive = any(w in t.lower() for w in ("strong", "very good", "well",
                                            "confidently", "understands"))
    negative = any(w in t.lower() for w in ("weak term", "disappointing",
                                            "struggling", "very poor"))
    assert positive and not negative


def test_standing_reflects_the_class_not_just_the_mark():
    # the same 62% means different things in different classes
    in_strong_class, _ = generate_comments(first_name="Bola", average=62,
                                           position=18, class_size=20,
                                           class_average=78)
    in_weak_class, _ = generate_comments(first_name="Bola", average=62,
                                         position=1, class_size=20,
                                         class_average=41)
    assert "below the class average" in in_strong_class.lower()
    assert "best result in the class" in in_weak_class.lower()


def test_a_failing_mark_is_never_praised_even_at_the_top_of_a_weak_class():
    """Being first in a class that is failing is not a pass."""
    t, p = generate_comments(first_name="Zainab", average=34, position=1,
                             class_size=20, class_average=28)
    assert "outstanding" not in t.lower()
    assert not any(w in p.lower() for w in ("excellent", "splendid"))


async def test_compute_generates_comments_and_class_average(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    comp = ids["component_ids"]
    for sid, mark in zip(ids["student_ids"], [65, 50, 35]):
        await client.post("/api/scores", headers=ah, json={
            "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
            "term_id": ids["term_id"],
            "rows": [{"student_id": sid, "scores": {comp[3]: mark}}]})
    res = (await client.post("/api/results/compute", headers=ah, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert res["class_average"] == 50.0   # (65+50+35)/3

    report = (await client.get(f"/api/report/{ids['student_ids'][0]}", headers=ah,
              params={"term_id": ids["term_id"]})).json()
    assert report["summary"]["class_average"] == 50.0
    assert report["comments"]["form_teacher"]           # generated, not blank
    assert report["comments"]["principal"]
    assert "Chinedu" in report["comments"]["form_teacher"]


async def test_human_comment_survives_recompute(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    comp = ids["component_ids"]
    for sid, mark in zip(ids["student_ids"], [65, 50, 35]):
        await client.post("/api/scores", headers=ah, json={
            "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
            "term_id": ids["term_id"],
            "rows": [{"student_id": sid, "scores": {comp[3]: mark}}]})
    await client.post("/api/results/compute", headers=ah,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    rows = (await client.get("/api/results", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    trid = rows[0]["term_result_id"]
    mine = "A pleasure to teach. Chinedu should lead the science club next term."
    await client.patch(f"/api/term-results/{trid}", headers=ah,
                       json={"form_teacher_comment": mine})

    # a score correction forces a recompute — the teacher's words must survive
    await client.post("/api/scores", headers=ah, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": ids["student_ids"][0], "scores": {comp[0]: 9}}]})
    await client.post("/api/results/compute", headers=ah,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    report = (await client.get(f"/api/report/{ids['student_ids'][0]}", headers=ah,
              params={"term_id": ids["term_id"]})).json()
    assert report["comments"]["form_teacher"] == mine     # not overwritten
    assert report["comments"]["principal"]                # still auto-filled


async def test_branding_upload_and_appears_on_pdf(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")

    for asset in ("logo", "signature", "stamp"):
        r = await client.post(f"/api/schools/me/branding/{asset}", headers=ah,
                              files={"file": (f"{asset}.png", _png_bytes(), "image/png")})
        assert r.status_code == 200 and r.json()["saved"] is True

    settings = (await client.get("/api/schools/me", headers=ah)).json()
    assert settings["has_logo"] and settings["has_signature"] and settings["has_stamp"]

    await client.patch("/api/schools/me", headers=ah,
                       json={"principal_name": "Rev. J. A. Danjuma"})

    # produce a real PDF with the branding embedded
    comp = ids["component_ids"]
    await client.post("/api/scores", headers=ah, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": ids["student_ids"][0], "scores": {comp[3]: 60}}]})
    await client.post("/api/results/compute", headers=ah,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    pdf = await client.get(f"/api/report/{ids['student_ids'][0]}/pdf", headers=ah,
                           params={"term_id": ids["term_id"]})
    assert pdf.status_code == 200
    assert pdf.content[:4] == b"%PDF"
    assert len(pdf.content) > 3000        # images actually embedded

    # a realistic image must actually PERSIST — the stored data URI runs to tens
    # of thousands of characters, so the column must be TEXT, not VARCHAR(400).
    # (Production rejected exactly this with StringDataRightTruncation.)
    big = _big_jpeg_bytes()
    r = await client.post("/api/schools/me/branding/logo", headers=ah,
                          files={"file": ("photo.jpg", big, "image/jpeg")})
    assert r.status_code == 200
    from app.models.school import School
    async with ids["session_factory"]() as db:
        school = await db.get(School, ids["school_id"])
        assert school.logo_url and len(school.logo_url) > 20_000, (
            "the image did not persist in full")

    # a PNG mislabelled by the browser (very common on Windows) is still accepted:
    # the format is decided by the file's magic bytes, not the label
    odd = await client.post("/api/schools/me/branding/logo", headers=ah,
                            files={"file": ("logo.png", _png_bytes(),
                                            "application/octet-stream")})
    assert odd.status_code == 200

    # but a non-image is rejected even if it claims to be a PNG
    bad = await client.post("/api/schools/me/branding/logo", headers=ah,
                            files={"file": ("x.png", b"not an image", "image/png")})
    assert bad.status_code == 400
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    denied = await client.post("/api/schools/me/branding/logo", headers=th,
                               files={"file": ("l.png", _png_bytes(), "image/png")})
    assert denied.status_code == 403


async def test_class_report_cards_bundle(ctx):
    """Whole-class report cards merge into one PDF for term-end printing."""
    from tests.conftest import headers
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    comp = ids["component_ids"]
    for sid, m in zip(ids["student_ids"], [60, 50, 45]):
        await client.post("/api/scores", headers=ah, json={
            "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
            "term_id": ids["term_id"], "rows": [{"student_id": sid, "scores": {comp[3]: m}}]})
    await client.post("/api/results/compute", headers=ah,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})

    r = await client.get("/api/report-cards.pdf", headers=ah, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    from io import BytesIO
    from pypdf import PdfReader
    from sqlalchemy import event
    pages = PdfReader(BytesIO(r.content)).pages
    assert len(pages) == 3                  # one child on each page

    # the class is read in one go: each child's card says what it says alone,
    # and more children never mean more trips to the database
    from app.models.student import Student
    from app.services.report import build_report_data, build_reports
    async with ids["session_factory"]() as db:
        kids = [await db.get(Student, s) for s in ids["student_ids"]]
        alone = [await build_report_data(db, ids["school_id"], k.id, ids["term_id"]) for k in kids]
        asked: list[str] = []
        sync = (await db.connection()).sync_connection
        event.listen(sync, "before_cursor_execute", lambda *a: asked.append(a[2]))
        together = await build_reports(db, ids["school_id"], kids, ids["term_id"])
        many = len(asked)
        asked.clear()
        await build_reports(db, ids["school_id"], kids[:1], ids["term_id"])
    assert together == alone
    assert many == len(asked)

    # a teacher cannot pull a whole class bundle
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    assert (await client.get("/api/report-cards.pdf", headers=th, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).status_code == 403


def test_a_good_mark_is_never_called_disappointing():
    """Somebody is always last. In a strong class of five, 68.67% in 4th place
    used to read 'A disappointing term ... You must work much harder'."""
    harsh = ("disappointing", "struggling", "fallen behind", "poor", "weak result",
             "intervention", "unacceptable", "not acceptable", "below expectation",
             "much harder", "invite your parents")
    for average in (50, 55, 60, 68.67, 75, 90):
        for position in range(1, 21):
            for seed in range(6):
                t, p = generate_comments(first_name="Grace", average=average, position=position,
                                         class_size=20, class_average=average + 1, seed=str(seed))
                said = f"{t} {p}".lower()
                assert not any(w in said for w in harsh), (average, position, said)


def test_only_a_failing_mark_brings_the_strongest_words():
    for seed in range(6):
        _, passed = generate_comments(first_name="Tobi", average=46, position=5, class_size=5,
                                      class_average=70, seed=str(seed))
        assert "acceptable" not in passed.lower() and "invite" not in passed


async def test_the_card_names_its_session_and_reads_like_a_letter(ctx):
    """Two years of second-term cards must not look the same."""
    from app.models.academics import AcademicSession, Term
    from app.services.report import build_report_data
    client, ids = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    await client.post("/api/scores", headers=h, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "rows": [{"student_id": ids["student_ids"][0], "scores": {ids["component_ids"][3]: 60}}]})
    await client.post("/api/results/compute", headers=h,
                      json={"arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    async with ids["session_factory"]() as db:
        term = await db.get(Term, ids["term_id"])
        session = await db.get(AcademicSession, term.session_id)
        card = await build_report_data(db, ids["school_id"], ids["student_ids"][0], ids["term_id"])
    assert card["term"]["session"] == session.name
    assert card["term"]["next_term_begins"] == "12 January 2026"


def test_marks_read_plainly():
    from app.services.report_pdf import _num
    assert [_num(v) for v in (8.0, 80.0, 100.0, 0.0, 9.5, 86.33, 7, "-")] == [
        "8", "80", "100", "0", "9.5", "86.33", "7", "-"]
