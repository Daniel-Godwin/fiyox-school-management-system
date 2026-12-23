"""Phase-3b: central assignment management — form-master rows via the API.

The admin screen creates and removes both subject-teacher and form-master
assignments. These cover the form-master path: one per arm, the legacy
ClassArm.form_teacher_id column kept in sync, and removal clearing it.
"""
from sqlalchemy import select
from tests.conftest import headers
from tests.test_security_phase1 import _create_and_login


async def _assign_fm(client, h, teacher_id, arm_id):
    return await client.post("/api/users/assignments", headers=h, json={
        "teacher_id": teacher_id, "kind": "form_master", "arm_id": arm_id})


async def test_form_master_assignment_syncs_column_and_is_unique(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    t1 = await _create_and_login(client, admin, role="teacher", email="fm1@gss.ng")
    t2 = await _create_and_login(client, admin, role="teacher", email="fm2@gss.ng")

    async def uid(email):
        async with ids["session_factory"]() as db:
            from app.models.school import User
            u = (await db.execute(select(User).where(
                User.email == email))).scalars().first()
            return u.id
    t1_id, t2_id = await uid("fm1@gss.ng"), await uid("fm2@gss.ng")

    # assign t1 as form master -> 201 and the legacy column is set
    r = await _assign_fm(client, admin, t1_id, ids["arm_id"])
    assert r.status_code == 201 and r.json()["kind"] == "form_master"
    async with ids["session_factory"]() as db:
        from app.models.academics import ClassArm
        arm = await db.get(ClassArm, ids["arm_id"])
        assert arm.form_teacher_id == t1_id

    # a second form master for the same arm is refused (409)
    r = await _assign_fm(client, admin, t2_id, ids["arm_id"])
    assert r.status_code == 409

    # t1 can now take the register (form-master access), with no subject taught
    fm1 = await headers(client, "fm1@gss.ng", "passw0rd")
    mark = await client.post("/api/attendance/mark", headers=fm1, json={
        "arm_id": ids["arm_id"], "date": "2026-07-06",
        "records": [{"student_id": ids["student_ids"][0], "status": "present"}]})
    assert mark.status_code == 200


async def test_removing_form_master_clears_the_column(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm = await _create_and_login(client, admin, role="teacher", email="fmdel@gss.ng")
    async with ids["session_factory"]() as db:
        from app.models.school import User
        fm_id = (await db.execute(select(User).where(
            User.email == "fmdel@gss.ng"))).scalars().first().id

    r = await _assign_fm(client, admin, fm_id, ids["arm_id"])
    assert r.status_code == 201
    aid = r.json()["id"]
    # remove it -> column cleared and the teacher loses attendance access
    d = await client.delete(f"/api/users/assignments/{aid}", headers=admin)
    assert d.status_code == 200
    async with ids["session_factory"]() as db:
        from app.models.academics import ClassArm
        arm = await db.get(ClassArm, ids["arm_id"])
        assert arm.form_teacher_id is None
    fmh = await headers(client, "fmdel@gss.ng", "passw0rd")
    mark = await client.post("/api/attendance/mark", headers=fmh, json={
        "arm_id": ids["arm_id"], "date": "2026-07-06",
        "records": [{"student_id": ids["student_ids"][0], "status": "present"}]})
    assert mark.status_code == 403


async def test_list_filters_by_kind_and_current_session(ctx):
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    fm = await _create_and_login(client, admin, role="teacher", email="fmlist@gss.ng")
    async with ids["session_factory"]() as db:
        from app.models.school import User
        fm_id = (await db.execute(select(User).where(
            User.email == "fmlist@gss.ng"))).scalars().first().id
    await _assign_fm(client, admin, fm_id, ids["arm_id"])

    # kind filter
    fms = (await client.get("/api/users/assignments", headers=admin,
                            params={"kind": "form_master"})).json()
    assert len(fms) == 1 and fms[0]["subject_name"] == "Form master"
    # current-session filter returns the newly-stamped rows
    cur = (await client.get("/api/users/assignments", headers=admin,
                            params={"session_id": "current"})).json()
    assert any(a["kind"] == "form_master" for a in cur)
