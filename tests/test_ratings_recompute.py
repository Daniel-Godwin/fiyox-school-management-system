"""Ratings are typed in by hand, so they stay until someone changes them."""
from sqlalchemy import update

from app.core.security import create_access_token
from app.models.school import Role, User
from app.models.student import Student
from tests.conftest import headers
from tests.test_result_approval import _computed, _send, _teacher


async def _set_traits(ids):
    async with ids["session_factory"]() as db:
        from app.models.school import School
        s = await db.get(School, ids["school_id"])
        s.affective_traits = ["Punctuality", "Neatness"]
        s.psychomotor_traits = ["Handwriting", "Sports"]
        await db.commit()


def _where(ids):
    return {"arm_id": ids["arm_id"], "term_id": ids["term_id"]}


async def _rate(client, h, ids, ratings, kind="affective"):
    return await client.post(f"/api/results/{kind}", headers=h, json={**_where(ids), "ratings": ratings})


async def _read(client, h, ids, kind="affective"):
    g = (await client.get(f"/api/results/{kind}", headers=h, params=_where(ids))).json()
    return {s["student_id"]: s for s in g["students"]}


async def test_ratings_stay_through_computing(ctx):
    client, ids = ctx
    await _set_traits(ids)
    admin = await _computed(client, ids, gate=False)
    sid = ids["student_ids"][0]
    await _rate(client, admin, ids, {sid: {"Punctuality": 5, "Neatness": 4}})
    await _rate(client, admin, ids, {sid: {"Handwriting": 4, "Sports": 5}}, "psychomotor")
    for _ in range(2):
        assert (await client.post("/api/results/compute", headers=admin, json=_where(ids))).status_code == 200
    assert (await _read(client, admin, ids))[sid]["ratings"] == {"Punctuality": 5, "Neatness": 4}
    assert (await _read(client, admin, ids, "psychomotor"))[sid]["ratings"] == {"Handwriting": 4, "Sports": 5}
    row = next(r for r in (await client.get("/api/results", headers=admin, params=_where(ids))).json()
               if r["student_id"] == sid)
    assert row["character_rated"] and row["skills_rated"]


async def test_rating_before_any_marks_is_kept_and_printed(ctx):
    """It used to answer "saved" for nobody, and a compute dropped students without marks."""
    client, ids = ctx
    await _set_traits(ids)
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    first, second = ids["student_ids"][:2]
    r = await _rate(client, h, ids, {first: {"Punctuality": 3}, second: {"Punctuality": 2}})
    assert r.json() == {"saved": 2}
    await _computed(client, ids, gate=False)
    got = await _read(client, h, ids)
    assert got[first]["ratings"] == {"Punctuality": 3} and got[second]["ratings"] == {"Punctuality": 2}
    from app.services.report import build_report_data
    async with ids["session_factory"]() as db:
        card = await build_report_data(db, ids["school_id"], first, ids["term_id"])
    assert card["affective"] == {"Punctuality": 3}


async def test_saving_one_student_leaves_the_others_alone(ctx):
    client, ids = ctx
    await _set_traits(ids)
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    first, second = ids["student_ids"][:2]
    await _rate(client, h, ids, {first: {"Punctuality": 3}, second: {"Punctuality": 2}})
    await _rate(client, h, ids, {first: {"Punctuality": 5, "Unknown": 4, "Neatness": 9}})
    got = await _read(client, h, ids)
    assert got[first]["ratings"] == {"Punctuality": 5} and got[second]["ratings"] == {"Punctuality": 2}


async def test_a_teacher_rates_only_their_own_class_until_it_is_sent(ctx):
    client, ids = ctx
    await _set_traits(ids)
    sid = ids["student_ids"][0]
    async with ids["session_factory"]() as db:
        other = User(school_id=ids["school_id"], email="other@gss-ikeja.ng", hashed_password="x",
                     role=Role.TEACHER, first_name="Other", last_name="Class")
        db.add(other)
        await db.commit()
        stranger = {"Authorization": f"Bearer {create_access_token(other.id, other.school_id, 'teacher')}"}
    teacher = await _teacher(ids)
    assert (await _rate(client, teacher, ids, {sid: {"Punctuality": 4}})).status_code == 200
    assert (await _rate(client, stranger, ids, {sid: {"Punctuality": 1}})).status_code == 403
    admin, _ = await _send(client, ids)
    r = await _rate(client, teacher, ids, {sid: {"Punctuality": 1}})
    assert r.status_code == 409 and "locked" in r.json()["detail"]
    assert (await _read(client, teacher, ids))[sid]["locked"] is True
    assert (await _rate(client, admin, ids, {sid: {"Punctuality": 5}})).status_code == 200


async def test_ratings_follow_a_student_to_another_class(ctx):
    client, ids = ctx
    await _set_traits(ids)
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    sid = ids["student_ids"][0]
    await _rate(client, h, ids, {sid: {"Punctuality": 4}})
    arms = (await client.get("/api/academics/arms", headers=h)).json()
    other = next((a["id"] for a in arms if a["id"] != ids["arm_id"]), None)
    if other is None:
        return
    async with ids["session_factory"]() as db:
        await db.execute(update(Student).where(Student.id == sid).values(current_arm_id=other))
        await db.commit()
    got = await _read(client, h, {**ids, "arm_id": other})
    assert got[sid]["ratings"] == {"Punctuality": 4}


async def test_the_log_holds_one_line_for_rating_and_every_correction(ctx):
    from sqlalchemy import select
    from app.models.audit import AuditLog
    client, ids = ctx
    await _set_traits(ids)
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    first, second = ids["student_ids"][:2]
    for ratings in ({first: {"Punctuality": 3}}, {first: {"Punctuality": 3, "Neatness": 2}},
                    {second: {"Punctuality": 4}}, {second: {"Punctuality": 4}}):
        await _rate(client, h, ids, ratings)
    await _rate(client, h, ids, {first: {"Punctuality": 5}})
    async with ids["session_factory"]() as db:
        rows = (await db.execute(select(AuditLog.changes).where(
            AuditLog.record_id == ids["arm_id"]).order_by(AuditLog.created_at))).scalars().all()
        name = await db.get(Student, first)
    who = f"{name.first_name} {name.last_name}"
    assert rows == [{"character_ratings": {"old": None, "new": "started"}},
                    {f"{who}, Punctuality": {"old": 3, "new": 5},
                     f"{who}, Neatness": {"old": 2, "new": "none"}}]
    log = (await client.get("/api/audit-logs/activity", headers=h)).json()
    assert who in str(log)
