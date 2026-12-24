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


async def _uid(ids, email):
    from app.models.school import User
    async with ids["session_factory"]() as db:
        u = (await db.execute(select(User).where(
            User.email == email))).scalars().first()
        return u.id


async def test_effective_dates_bound_when_an_assignment_grants_access(ctx):
    """The admin screen's optional From/Until dates must actually gate access."""
    client, ids = ctx
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    await _create_and_login(client, admin, role="teacher", email="dated@gss.ng")
    t_id = await _uid(ids, "dated@gss.ng")

    async def assign(**extra):
        return await client.post("/api/users/assignments", headers=admin, json={
            "teacher_id": t_id, "subject_id": ids["subject_id"],
            "arm_id": ids["arm_id"], "allow_co_teacher": True, **extra})

    async def can_mark():
        th = await headers(client, "dated@gss.ng", "passw0rd")
        r = await client.post("/api/attendance/mark", headers=th, json={
            "arm_id": ids["arm_id"], "date": "2026-07-06", "records": []})
        return r.status_code

    # a future start date -> not active yet -> no access
    assert (await assign(starts_on="2099-01-01")).status_code == 201
    assert await can_mark() == 403
    # remove it, then an open window (past start, future end) -> access
    async with ids["session_factory"]() as db:
        from app.models.student import TeachingAssignment
        from datetime import datetime, timezone
        row = (await db.execute(select(TeachingAssignment).where(
            TeachingAssignment.teacher_id == t_id,
            TeachingAssignment.deleted_at.is_(None)))).scalars().first()
        row.deleted_at = datetime.now(timezone.utc)
        await db.commit()
    assert (await assign(starts_on="2020-01-01", ends_on="2099-01-01")).status_code == 201
    assert await can_mark() == 200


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
