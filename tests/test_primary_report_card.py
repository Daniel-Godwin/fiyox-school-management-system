"""Primary report-card variant: level-aware title and optional positions.

Nursery/primary report cards get their own title band and, when the school
switches ranking off, omit competitive class positions. Secondary cards are
never affected.
"""
from tests.conftest import headers
from app.services.report import build_report_data
from app.services.report_pdf import build_report_pdf
from app.models.academics import ClassCategory, SchoolClass, ClassArm
from app.models.school import School


async def _compute(client, admin, ids, arm_id, student_ids):
    comp = ids["component_ids"]
    rows = [{"student_id": s, "scores": {comp[0]: 9, comp[1]: 8, comp[2]: 9, comp[3]: 55}}
            for s in student_ids]
    await client.post("/api/scores", headers=admin, json={
        "subject_id": ids["subject_id"], "arm_id": arm_id,
        "term_id": ids["term_id"], "rows": rows})
    await client.post("/api/results/compute", headers=admin,
                      json={"arm_id": arm_id, "term_id": ids["term_id"]})


async def _primary_arm(ids, student_id):
    async with ids["session_factory"]() as db:
        klass = SchoolClass(school_id=ids["school_id"], name="Primary 3",
                            category=ClassCategory.PRIMARY, level_order=13)
        db.add(klass)
        await db.flush()
        arm = ClassArm(school_id=ids["school_id"], class_id=klass.id, name="A")
        db.add(arm)
        await db.flush()
        from app.models.student import Student
        (await db.get(Student, student_id)).current_arm_id = arm.id
        await db.commit()
        return arm.id


async def _set_rank(ids, value: bool):
    async with ids["session_factory"]() as db:
        s = await db.get(School, ids["school_id"])
        s.rank_nursery_primary = value
        await db.commit()


async def test_primary_report_title_and_positions_follow_the_flag(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    student = ids["student_ids"][0]
    arm = await _primary_arm(ids, student)
    await _compute(client, admin, ids, arm, [student])

    # default: ranking on → primary card is titled for the level but keeps positions
    async with ids["session_factory"]() as db:
        d = await build_report_data(db, ids["school_id"], student, ids["term_id"])
    assert d["title_label"] == "PRIMARY REPORT CARD"
    assert d["show_positions"] is True

    # switch ranking off → primary card drops positions
    await _set_rank(ids, False)
    async with ids["session_factory"]() as db:
        d = await build_report_data(db, ids["school_id"], student, ids["term_id"])
    assert d["show_positions"] is False
    # the PDF still builds cleanly without the position fields
    pdf = build_report_pdf(d)
    assert len(pdf) > 1000


async def test_secondary_card_keeps_positions_regardless(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    # the ctx default arm is junior (JSS1); compute it and turn ranking off
    await _compute(client, admin, ids, ids["arm_id"], ids["student_ids"])
    await _set_rank(ids, False)

    async with ids["session_factory"]() as db:
        d = await build_report_data(db, ids["school_id"], ids["student_ids"][0], ids["term_id"])
    assert d["title_label"] == "STUDENT REPORT CARD"
    assert d["show_positions"] is True            # the flag only affects nursery/primary


async def test_rank_toggle_via_settings(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = (await client.patch("/api/schools/me", headers=admin,
                            json={"rank_nursery_primary": False})).json()
    assert r["rank_nursery_primary"] is False
    g = (await client.get("/api/schools/me", headers=admin)).json()
    assert g["rank_nursery_primary"] is False
