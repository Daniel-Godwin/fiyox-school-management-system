"""Undoing the closing of a school: exactly what worked before works again."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.security import hash_password
from app.models import AuditLog, Role, School, User
from tests.conftest import headers

ADMIN = ("admin@gss-ikeja.ng", "admin123")


async def _owner(client):
    return await headers(client, "owner@fiyox.ng", "owner123")


async def _login(client, email, password):
    return (await client.post("/api/auth/login", data={
        "username": email, "password": password})).status_code


async def _add(ids, email, school_id=None, **over):
    async with ids["session_factory"]() as db:
        u = User(school_id=school_id or ids["school_id"], email=email, role=Role.TEACHER,
                 hashed_password=hash_password("teach12345"), first_name="T",
                 last_name=email.split("@")[0], **over)
        db.add(u)
        await db.commit()
        return u.id


async def _user(ids, uid):
    async with ids["session_factory"]() as db:
        return await db.get(User, uid)


async def test_reopening_restores_exactly_who_could_sign_in(ctx):
    client, ids = ctx
    sid, oh = ids["school_id"], await _owner(client)
    off = await _add(ids, "suspended@gss-ikeja.ng", is_active=False)
    gone = await _add(ids, "left@gss-ikeja.ng", is_active=False,
                      deleted_at=datetime.now(timezone.utc) - timedelta(days=30))
    works = await _add(ids, "works@gss-ikeja.ng")
    before = {s["id"]: s for s in (await client.get("/api/schools", headers=oh)).json()}[sid]

    assert (await client.delete(f"/api/schools/{sid}", headers=oh)).status_code == 200
    assert await _login(client, *ADMIN) != 200

    r = await client.post(f"/api/schools/{sid}/reopen", headers=oh)
    assert r.status_code == 200, r.text
    assert r.json()["accounts_still_inactive"] == 1
    assert r.json()["email_taken"] == [] and r.json()["check_accounts"] is False

    assert await _login(client, *ADMIN) == 200
    assert await _login(client, "works@gss-ikeja.ng", "teach12345") == 200
    assert await _login(client, "suspended@gss-ikeja.ng", "teach12345") != 200
    assert await _login(client, "left@gss-ikeja.ng", "teach12345") != 200
    assert (await _user(ids, works)).is_active is True
    assert (await _user(ids, off)).deleted_at is None and not (await _user(ids, off)).is_active
    assert (await _user(ids, gone)).deleted_at is not None

    after = {s["id"]: s for s in (await client.get("/api/schools", headers=oh)).json()}[sid]
    assert after == before
    assert (await client.get("/api/schools/departed", headers=oh)).json()["closed"] == []
    async with ids["session_factory"]() as db:
        log = (await db.execute(select(AuditLog).where(AuditLog.action == "reopen"))).scalars().one()
        assert log.school_id == sid
    # a second click changes nothing
    assert (await client.post(f"/api/schools/{sid}/reopen", headers=oh)).status_code == 409


async def test_an_email_given_away_meanwhile_is_not_taken_back(ctx):
    client, ids = ctx
    sid, oh = ids["school_id"], await _owner(client)
    old = await _add(ids, "shared@mail.ng")
    await client.delete(f"/api/schools/{sid}", headers=oh)
    async with ids["session_factory"]() as db:
        other = School(name="Other School", slug="other-school")
        db.add(other)
        await db.commit()
        other_id = other.id
    new = await _add(ids, "Shared@mail.ng", school_id=other_id)

    r = await client.post(f"/api/schools/{sid}/reopen", headers=oh)
    assert [a["email"] for a in r.json()["email_taken"]] == ["shared@mail.ng"]
    assert (await _user(ids, old)).deleted_at is not None
    assert (await _user(ids, new)).is_active is True


async def test_closing_again_starts_a_new_week_and_can_be_undone_again(ctx):
    client, ids = ctx
    sid, oh = ids["school_id"], await _owner(client)
    for _ in range(2):
        await client.delete(f"/api/schools/{sid}", headers=oh)
        closed = (await client.get("/api/schools/departed", headers=oh)).json()["closed"]
        assert closed[0]["erasable"] is False
        assert (await client.post(f"/api/schools/{sid}/reopen", headers=oh)).status_code == 200
        assert await _login(client, *ADMIN) == 200


async def test_only_the_platform_owner_can_reopen(ctx):
    client, ids = ctx
    ah = await headers(client, *ADMIN)
    assert (await client.post(f"/api/schools/{ids['school_id']}/reopen", headers=ah)).status_code == 403
    oh = await _owner(client)
    assert (await client.post("/api/schools/nope/reopen", headers=oh)).status_code == 404
