"""Deleting a departed school's records for good.

What must hold: only the platform owner can do it, only to a closed school, only
with the name typed; everything of that school goes, nothing of any other
school does; and a proof of deletion stays behind without personal details.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.security import hash_password
from app.models import (
    AuditLog, Base, Gender, Guardian, Role, School, Student, User,
)
from app.services.erasure import school_owned_tables
from tests.conftest import headers

# tables that belong to the platform, not to a school
PLATFORM_TABLES = {"schools", "demo_requests", "gateway_checks"}


async def _fill_every_table(ids):
    """Put at least one row for the school in every table that can hold its
    records, building each row from the column types."""
    async with ids["session_factory"]() as db:
        conn = await db.connection()
        have: dict[str, str] = {"schools": ids["school_id"]}
        for table in Base.metadata.sorted_tables:
            if "school_id" not in table.c:
                continue
            existing = (await conn.execute(select(table.c.id).where(
                table.c.school_id == ids["school_id"]).limit(1))).scalar()
            if existing is None:
                row = {}
                for col in table.c:
                    if col.name == "school_id":
                        row[col.name] = ids["school_id"]
                    elif col.foreign_keys:
                        target = next(iter(col.foreign_keys)).column.table.name
                        row[col.name] = have.get(target)
                    elif col.default is None and not col.nullable:
                        kind = col.type.python_type
                        row[col.name] = (
                            "x" if kind is str else date(2026, 1, 5) if kind is date
                            else kind() if kind in (int, float, bool, dict, list, bytes)
                            else __import__("datetime").datetime(2026, 1, 5) if
                            kind.__name__ == "datetime" else
                            next(iter(kind)) if hasattr(kind, "__members__") else kind(0))
                if table.name == "scholarships":
                    row["percent"] = 50         # a share or an amount, never neither
                await conn.execute(table.insert().values(**row))
                existing = (await conn.execute(select(table.c.id).where(
                    table.c.school_id == ids["school_id"]).limit(1))).scalar()
            have[table.name] = existing
        await db.commit()


async def _closed_days_ago(ids, days: float):
    async with ids["session_factory"]() as db:
        school = await db.get(School, ids["school_id"])
        school.deleted_at = datetime.now(timezone.utc) - timedelta(days=days)
        await db.commit()


async def _counts(ids, school_id) -> dict[str, int]:
    async with ids["session_factory"]() as db:
        return {t.name: (await db.execute(select(func.count()).select_from(t).where(
            t.c.school_id == school_id))).scalar_one() for t in school_owned_tables()}


async def _second_school(ids) -> str:
    async with ids["session_factory"]() as db:
        other = School(name="Other School", slug="other-school")
        db.add(other)
        await db.flush()
        parent = User(school_id=other.id, email="p@other.ng", role=Role.PARENT,
                      hashed_password=hash_password("par12345"),
                      first_name="P", last_name="O")
        child = Student(school_id=other.id, admission_number="OS/1",
                        first_name="Stays", last_name="Here", gender=Gender.FEMALE)
        db.add_all([parent, child])
        await db.flush()
        db.add(Guardian(school_id=other.id, parent_user_id=parent.id,
                        student_id=child.id))
        db.add(AuditLog(school_id=other.id, action="update", table_name="students"))
        await db.commit()
        return other.id


async def test_erasing_removes_every_record_and_leaves_other_schools_alone(ctx):
    client, ids = ctx
    sid = ids["school_id"]
    other = await _second_school(ids)
    await _fill_every_table(ids)
    before = await _counts(ids, sid)
    assert all(before.values()), [t for t, n in before.items() if not n]
    other_before = await _counts(ids, other)

    oh = await headers(client, "owner@fiyox.ng", "owner123")
    assert (await client.delete(f"/api/schools/{sid}", headers=oh)).status_code == 200
    await _closed_days_ago(ids, 8)
    closed = (await client.get("/api/schools/departed", headers=oh)).json()["closed"]
    assert [c["name"] for c in closed] == ["GSS Ikeja"]

    r = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                          json={"confirm_name": " gss ikeja "})
    assert r.status_code == 200, r.text
    assert r.json()["records"] == closed[0]["records"]

    assert not any((await _counts(ids, sid)).values())
    assert await _counts(ids, other) == other_before
    async with ids["session_factory"]() as db:
        assert await db.get(School, sid) is None
        proof = (await db.execute(select(AuditLog).where(
            AuditLog.action == "erase"))).scalars().one()
    # the proof names the school and counts rows; it holds no person's details
    assert proof.school_id is None
    assert set(proof.changes) == {"school", "closed_at", "records_deleted"}
    assert all(isinstance(n, int) for n in proof.changes["records_deleted"].values())

    after = (await client.get("/api/schools/departed", headers=oh)).json()
    assert after["closed"] == []
    assert after["erased"][0]["name"] == "GSS Ikeja"
    assert after["erased"][0]["records"] == closed[0]["records"]

    again = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                              json={"confirm_name": "GSS Ikeja"})
    assert again.status_code == 404


async def test_a_live_school_or_a_wrong_name_deletes_nothing(ctx):
    client, ids = ctx
    sid = ids["school_id"]
    oh = await headers(client, "owner@fiyox.ng", "owner123")
    before = await _counts(ids, sid)

    live = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                             json={"confirm_name": "GSS Ikeja"})
    assert live.status_code == 409
    assert await _counts(ids, sid) == before

    await client.delete(f"/api/schools/{sid}", headers=oh)
    await _closed_days_ago(ids, 8)
    before = await _counts(ids, sid)
    wrong = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                              json={"confirm_name": "GSS Ikorodu"})
    assert wrong.status_code == 400
    assert await _counts(ids, sid) == before


async def test_records_are_kept_for_a_week_after_closing(ctx):
    client, ids = ctx
    sid = ids["school_id"]
    oh = await headers(client, "owner@fiyox.ng", "owner123")
    await client.delete(f"/api/schools/{sid}", headers=oh)
    before = await _counts(ids, sid)
    for days in (0, 6.9):
        await _closed_days_ago(ids, days)
        row = (await client.get("/api/schools/departed", headers=oh)).json()["closed"][0]
        assert row["erasable"] is False
        r = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                              json={"confirm_name": "GSS Ikeja"})
        assert r.status_code == 409 and "7 days" in r.json()["detail"]
        assert await _counts(ids, sid) == before

    await _closed_days_ago(ids, 7.1)
    row = (await client.get("/api/schools/departed", headers=oh)).json()["closed"][0]
    assert row["erasable"] is True
    r = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                          json={"confirm_name": "GSS Ikeja"})
    assert r.status_code == 200


async def test_only_the_platform_owner_can_see_or_erase_departed_schools(ctx):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    assert (await client.get("/api/schools/departed", headers=ah)).status_code == 403
    r = await client.post(f"/api/schools/{ids['school_id']}/erase", headers=ah,
                          json={"confirm_name": "GSS Ikeja"})
    assert r.status_code == 403


async def test_a_platform_owner_account_is_never_deleted_with_a_school(ctx):
    client, ids = ctx
    sid = ids["school_id"]
    oh = await headers(client, "owner@fiyox.ng", "owner123")
    await client.delete(f"/api/schools/{sid}", headers=oh)
    await _closed_days_ago(ids, 8)
    async with ids["session_factory"]() as db:
        owner = (await db.execute(select(User).where(
            User.role == Role.SUPER_ADMIN))).scalars().one()
        owner.school_id = sid
        await db.commit()
    r = await client.post(f"/api/schools/{sid}/erase", headers=oh,
                          json={"confirm_name": "GSS Ikeja"})
    assert r.status_code == 409


def test_every_table_is_either_a_schools_or_the_platforms():
    """A new table without school_id would be missed by the deletion. Give it a
    school_id, or add it to PLATFORM_TABLES if it holds no school's records."""
    owned = {t.name for t in school_owned_tables()}
    assert set(Base.metadata.tables) - owned == PLATFORM_TABLES


async def test_a_closed_school_stops_taking_admission_applications(ctx):
    client, ids = ctx
    assert (await client.get("/api/admissions/gss-ikeja/info")).status_code == 200
    oh = await headers(client, "owner@fiyox.ng", "owner123")
    await client.delete(f"/api/schools/{ids['school_id']}", headers=oh)
    assert (await client.get("/api/admissions/gss-ikeja/info")).status_code == 404


async def test_browsers_are_told_not_to_keep_api_responses(ctx):
    client, _ = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    r = await client.get("/api/students", headers=ah)
    assert r.headers["cache-control"] == "no-store"
