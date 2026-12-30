"""A list must not need more trips to the database as the school grows."""
from sqlalchemy import event

from app.models.school import Role, User
from app.models.student import Guardian, Student
from tests.conftest import headers
from tests.test_due_dates import dates, day
from tests.test_payment_ledger import money  # noqa: F401


async def _admit(m, n, tag):
    async with m.ids["session_factory"]() as db:
        new = [Student(school_id=m.ids["school_id"], admission_number=f"{tag}/{i}", gender="male",
                       first_name=tag, last_name=str(i), current_arm_id=m.ids["arm_id"])
               for i in range(n)]
        db.add_all(new)
        await db.commit()
        return [s.id for s in new]


async def test_trips_do_not_grow_with_the_school(money):  # noqa: F811
    m = await money.start()
    term = m.ids["term_id"]
    async with m.ids["session_factory"]() as db:
        p = User(school_id=m.ids["school_id"], email="mama@x.ng", role=Role.PARENT,
                 first_name="M", last_name="E",
                 hashed_password=(await db.get(User, (await m.c.get(
                     "/api/auth/me", headers=m.bursar)).json()["id"])).hashed_password)
        db.add(p)
        await db.flush()
        db.add(Guardian(school_id=m.ids["school_id"], parent_user_id=p.id,
                        student_id=m.ids["student_ids"][0]))
        await db.commit()
        parent = p.id
    ph = await headers(m.c, "mama@x.ng", "pass12345")
    await dates(m, (day(-5), 50), (day(30), 50))
    pid = (await m.pay(await m.bill(0), "A-0", 5000)).json()["payment_id"]
    await m.ask("payment_cancel", pid)

    trips = [0]
    engine = m.ids["session_factory"].kw["bind"].sync_engine

    def count(*_):
        trips[0] += 1
    event.listen(engine, "before_cursor_execute", count)

    async def used(who, path, method="GET", body=None):
        trips[0] = 0
        r = await m.c.request(method, path, headers=who, json=body)
        assert r.status_code == 200, (path, r.text)
        return trips[0]

    today = day(0)
    lists = [(m.bursar, f"/api/fees/summary?term_id={term}"),
             (m.bursar, f"/api/fees/invoices?term_id={term}"),
             (m.bursar, f"/api/fees/invoices?term_id={term}&items=false"),
             (m.bursar, "/api/fees/debtors"),
             (m.bursar, f"/api/fees/reconciliation?date={today}"),
             (m.bursar, "/api/approvals"), (ph, f"/api/my/fees?term_id={term}"),
             (ph, "/api/my/payments"), (ph, "/api/my/wards")]
    before = {path: await used(who, path) for who, path in lists}
    register = {"arm_id": m.ids["arm_id"], "date": today}

    def marks(ids):
        return {**register, "records": [{"student_id": s, "status": "present"} for s in ids]}
    few = await used(m.admin, "/api/attendance/mark", "POST", marks(m.ids["student_ids"][:1]))

    new = await _admit(m, 25, "NEW")
    async with m.ids["session_factory"]() as db:
        db.add_all([Guardian(school_id=m.ids["school_id"], parent_user_id=parent, student_id=s)
                    for s in new[:6]])
        await db.commit()
    await m.generate(term)
    bills = {b["student_id"]: b for b in (await m.c.get(
        f"/api/fees/invoices?term_id={term}", headers=m.bursar)).json()}
    for i, s in enumerate(new):
        pid = (await m.pay(bills[s], f"N-{i}", 1000)).json()["payment_id"]
        await m.ask("payment_cancel", pid)

    after = {path: await used(who, path) for who, path in lists}
    many = await used(m.admin, "/api/attendance/mark", "POST", marks(new))
    event.remove(engine, "before_cursor_execute", count)
    assert {p: (before[p], after[p]) for p in before if after[p] > before[p]} == {}
    assert many <= few + 1
    assert max(after.values()) <= 12


async def test_the_short_list_says_the_same(money):  # noqa: F811
    m = await money.start()
    url = f"/api/fees/invoices?term_id={m.ids['term_id']}"
    full = (await m.c.get(url, headers=m.bursar)).json()
    short = (await m.c.get(url + "&items=false", headers=m.bursar)).json()
    assert all(b["items"] for b in full) and not any(b["items"] for b in short)
    assert [{**b, "items": []} for b in full] == short
