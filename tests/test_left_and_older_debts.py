"""Students who leave while owing, and older debts holding back results."""
from sqlalchemy import select

from app.models.academics import AcademicSession, ClassArm, Term, TermName
from app.models.fees import Invoice
from app.models.school import School
from tests.conftest import headers
from tests.test_due_dates import dates, day, debtors, extra
from tests.test_payment_ledger import money  # noqa: F401
from tests.test_school_settings import _setup_fees_and_results


async def leave(m, *n, who=None, on=None, reason="Moved to Abuja"):
    return await m.c.post("/api/students/leave", headers=who or m.admin, json={
        "student_ids": [m.ids["student_ids"][i] for i in n],
        "left_on": on or day(0), "reason": reason})


async def test_leaving_does_not_settle_a_bill(money):  # noqa: F811
    m = await money.start()                     # 35,000 each
    n = len(m.ids["student_ids"])
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 5000)
    r = await leave(m, 0)
    assert r.json() == {"left": 1, "owing": 1, "owed": 30000}, r.text

    d = await debtors(m)
    assert d["count"] == n
    summary = (await m.c.get("/api/fees/summary", headers=m.bursar, params={
        "term_id": m.ids["term_id"]})).json()
    assert summary["outstanding"] == d["total_outstanding"] == 35000 * n - 5000
    gone = (await debtors(m, arm_id="left"))["debtors"]
    assert [(g["student_id"], g["left"], g["left_on"], g["outstanding"]) for g in gone] == [
        (m.ids["student_ids"][0], True, day(0), 30000)]

    # the money can still be collected, and cancelled if wrong
    assert (await m.pay(inv, "TLR-2", 30000)).status_code == 200
    assert (await debtors(m, arm_id="left"))["count"] == 0

    # a record removed before Fiyox knew about leaving still owes
    async with m.ids["session_factory"]() as db:
        from datetime import datetime, timezone
        from app.models.student import Student
        (await db.get(Student, m.ids["student_ids"][1])).deleted_at = datetime.now(timezone.utc)
        await db.commit()
    assert (await debtors(m, arm_id="left"))["total_outstanding"] == 35000


async def test_off_the_roll_and_back(money):  # noqa: F811
    m = await money.start()
    sid = m.ids["student_ids"][0]
    n = len(m.ids["student_ids"])
    where = {"arm_id": m.ids["arm_id"], "subject_id": m.ids["subject_id"], "term_id": m.ids["term_id"]}

    async def on_sheet():
        rows = (await m.c.get("/api/scores/preview", headers=m.admin, params=where)).json()
        return {s["student_id"] for s in rows["students"]}
    assert sid in await on_sheet()

    for who in (m.bursar, m.chief):
        assert (await leave(m, 0, who=who)).status_code == 403
    assert (await leave(m, 0, on=day(3))).status_code == 422
    assert (await leave(m, 0)).status_code == 200
    assert (await leave(m, 0, 1)).status_code == 409        # all or none
    assert sid not in await on_sheet()

    # not billed next term, though classmates are; an old bill is not re-issued
    t2 = await m.next_term()
    assert (await m.generate(t2))["created"] == n - 1
    fee = next(f for f in (await m.c.get("/api/fees/structures", headers=m.admin, params={
        "term_id": m.ids["term_id"]})).json())
    await m.c.patch(f"/api/fees/structures/{fee['id']}", headers=m.admin, json={"amount": fee["amount"] + 1000})
    await m.c.post("/api/fees/invoices/reissue", headers=m.admin, json={
        "term_id": m.ids["term_id"], "class_id": fee["class_id"]})
    assert ((await m.bill(0))["amount"], (await m.bill(1))["amount"]) == (35000, 36000)

    me = next(s for s in (await m.c.get("/api/students", headers=m.admin)).json() if s["id"] == sid)
    assert (me["is_active"], me["left_on"], me["left_reason"]) == (False, day(0), "Moved to Abuja")

    back = f"/api/students/{sid}/return"
    assert (await m.c.post(back, headers=m.bursar, json={"arm_id": m.ids["arm_id"]})).status_code == 403
    assert (await m.c.post(back, headers=m.admin, json={"arm_id": "nowhere"})).status_code == 404
    r = await m.c.post(back, headers=m.admin, json={"arm_id": m.ids["arm_id"]})
    assert (r.json()["is_active"], r.json()["left_on"]) == (True, None)
    assert (await m.c.post(back, headers=m.admin, json={"arm_id": m.ids["arm_id"]})).status_code == 409
    assert sid in await on_sheet()
    assert (await m.generate(t2))["created"] == 1
    assert {a for a, _ in await m.log("students")} >= {"leave", "return"}


async def test_another_schools_student(money):  # noqa: F811
    from app.models.student import Student
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        s = School(name="Other", slug="other-y", state="Adamawa")
        db.add(s)
        await db.flush()
        st = Student(school_id=s.id, admission_number="X/1", first_name="A", last_name="B",
                     gender="male")
        db.add(st)
        await db.commit()
        other = st.id
    r = await m.c.post("/api/students/leave", headers=m.admin, json={
        "student_ids": [other], "left_on": day(0), "reason": "Moved"})
    assert r.status_code == 404
    assert (await m.c.post(f"/api/students/{other}/return", headers=m.admin, json={
        "arm_id": m.ids["arm_id"]})).status_code == 404


async def _older_bill(m, year, name, amount=20000):
    """A bill for student 0 in another term."""
    async with m.ids["session_factory"]() as db:
        now = await db.get(Term, m.ids["term_id"])
        s = (await db.execute(select(AcademicSession).where(
            AcademicSession.school_id == now.school_id, AcademicSession.name == year))).scalars().first()
        if s is None:
            s = AcademicSession(school_id=now.school_id, name=year)
            db.add(s)
            await db.flush()
        t = Term(school_id=now.school_id, session_id=s.id, name=name)
        db.add(t)
        await db.flush()
        inv = Invoice(school_id=now.school_id, student_id=m.ids["student_ids"][0], term_id=t.id,
                      invoice_number=f"OLD-{year}-{name.value}", amount=amount)
        db.add(inv)
        await db.commit()
        return {"id": inv.id}


async def test_older_debts_hold_back_results(ctx):
    from tests.test_payment_ledger import Money
    client, ids = ctx
    m = Money(client, ids)
    await _setup_fees_and_results(client, ids)          # one fee of 20,000, results published
    m.admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    from app.core.security import hash_password
    from app.models.school import Role, User
    async with ids["session_factory"]() as db:
        now = await db.get(Term, ids["term_id"])
        year = (await db.get(AcademicSession, now.session_id)).name
        for mail, role in (("bursar@x.ng", Role.BURSAR), ("chief@x.ng", Role.PROPRIETOR)):
            db.add(User(school_id=ids["school_id"], email=mail, role=role, first_name="A",
                        last_name="B", hashed_password=hash_password("pass12345")))
        await db.commit()
    m.bursar = await headers(client, "bursar@x.ng", "pass12345")
    m.chief = await headers(client, "chief@x.ng", "pass12345")
    await client.patch("/api/schools/me", headers=m.admin, json={"withhold_results_on_debt": True})
    ph = await headers(client, "mum@x.ng", "mumpass1")

    async def look():
        r = await client.get(f"/api/report/{ids['student_ids'][0]}", headers=ph,
                             params={"term_id": ids["term_id"]})
        return r.status_code, r.json().get("detail", "")

    inv = await m.bill()
    await m.pay(inv, "TLR-1", inv["balance"])
    assert (await look())[0] == 200
    old = await _older_bill(m, "2019/2020", TermName.THIRD)
    code, why = await look()
    assert code == 402 and "20,000.00 for third term 2019/2020" in why

    # approved extra time opens it, while the family keeps to its dates
    a = (await extra(m, old, (day(10), 5000), (day(40), None))).json()
    assert (await look())[0] == 402                     # asking is not enough
    assert (await m.approve(a["id"])).status_code == 200
    assert (await look())[0] == 200
    async with ids["session_factory"]() as db:          # the first date goes by unpaid
        row = await db.get(Invoice, old["id"])
        row.agreement = {**row.agreement, "parts": [
            {"due": day(-1), "amount": 5000}, {"due": day(40), "amount": None}]}
        await db.commit()
    assert (await look())[0] == 402
    await m.pay(old, "TLR-2", 5000)                     # caught up
    assert (await look())[0] == 200
    await m.pay(old, "TLR-3", 15000)

    # a later bill does not hide a result already paid for
    later = f"{int(year[:4]) + 1}/{int(year[:4]) + 2}"
    await _older_bill(m, later, TermName.FIRST)
    assert (await look())[0] == 200


async def test_the_schools_own_dates_are_not_extra_time(ctx):
    client, ids = ctx
    ah = await _setup_fees_and_results(client, ids)
    await client.patch("/api/schools/me", headers=ah, json={"withhold_results_on_debt": True})
    from tests.test_payment_ledger import Money
    m = Money(client, ids)
    m.admin = ah
    assert (await dates(m, (day(30), 100))).status_code == 200
    ph = await headers(client, "mum@x.ng", "mumpass1")
    r = await client.get(f"/api/report/{ids['student_ids'][0]}", headers=ph,
                         params={"term_id": ids["term_id"]})
    assert r.status_code == 402


async def test_a_class_of_graduates_can_be_closed(money):  # noqa: F811
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        assert await db.get(ClassArm, m.ids["arm_id"])
    url = f"/api/academics/arms/{m.ids['arm_id']}"
    assert (await m.c.delete(url, headers=m.admin)).status_code == 409
    await leave(m, *range(len(m.ids["student_ids"])))
    assert (await m.c.delete(url, headers=m.admin)).status_code == 200
    assert (await debtors(m, arm_id="left"))["debtors"][0]["class"]     # still says which class
