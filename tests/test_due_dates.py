"""Due dates, instalments, extra time and how old each debt is."""
from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook

from app.services.payments import school_today
from tests.conftest import headers
from tests.test_activity_log import _principal
from tests.test_payment_ledger import money  # noqa: F401


def day(n):
    return str(school_today() + timedelta(days=n))


async def dates(m, *parts, who=None):
    return await m.c.put("/api/fees/dates", headers=who or m.admin, json={
        "term_id": m.ids["term_id"], "parts": [{"due": d, "percent": p} for d, p in parts]})


async def extra(m, inv, *parts, who=None, reason="Salary comes late"):
    return await m.c.post("/api/approvals", headers=who or m.bursar, json={
        "kind": "extra_time", "record_id": inv["id"], "reason": reason,
        "dates": [{"due": d, "amount": a} for d, a in parts]})


async def debtors(m, **q):
    return (await m.c.get("/api/fees/debtors", headers=m.bursar, params=q)).json()


async def test_a_term_paid_in_parts(money):  # noqa: F811
    m = await money.start()                     # 35,000 each
    n = len(m.ids["student_ids"])
    b = await m.bill()
    assert (b["dates_from"], b["schedule"], b["overdue"], b["days_overdue"]) == (None, [], 0, None)
    assert (await debtors(m))["ages"]["no_date"] == 35000 * n

    r = await dates(m, (day(-40), 40), (day(-10), 30), (day(20), 30))
    assert r.status_code == 200, r.text
    b = await m.bill()                          # bills already issued follow at once
    assert [(p["amount"], p["state"]) for p in b["schedule"]] == [
        (14000, "overdue"), (10500, "overdue"), (10500, "coming")]
    assert (b["overdue"], b["days_overdue"], b["next_due"], b["next_amount"]) == (
        24500, 40, day(20), 10500)

    # the oldest part is paid first
    await m.pay(b, "TLR-1", 16000)
    b = await m.bill()
    assert [(p["left"], p["state"]) for p in b["schedule"]] == [
        (0, "paid"), (8500, "overdue"), (10500, "coming")]
    assert (b["overdue"], b["days_overdue"]) == (8500, 10)

    d = await debtors(m)
    assert d["total_overdue"] == 8500 + 24500 * (n - 1)
    assert d["ages"] == {"not_due": 10500 * n, "days_1_30": 8500 + 10500 * (n - 1),
                         "days_31_60": 14000 * (n - 1), "days_61_90": 0, "over_90": 0,
                         "no_date": 0}
    assert sum(d["ages"].values()) == d["total_outstanding"]

    # paying what is due takes a family off the overdue list, not off the debtors
    await m.pay(b, "TLR-2", 8500)
    assert (await debtors(m, overdue_only=True))["count"] == n - 1
    assert (await debtors(m))["count"] == n

    # a cancelled payment brings the overdue amount straight back
    pid = next(p["payment_id"] for p in await m.history(b) if p["reference"] == "TLR-2")
    await m.cancel(pid)
    assert (await m.bill())["overdue"] == 8500

    f = (await m.c.get("/api/daily", headers=m.chief)).json()
    assert f["term"]["overdue"] == d["total_overdue"]

    wb = load_workbook(BytesIO((await m.c.get(
        "/api/fees/debtors.xlsx", headers=m.bursar)).content)).active
    total = next(r for r in wb.values if "TOTAL" in r)
    head = [c.value for c in wb[1]]
    assert total[head.index("Overdue (NGN)")] == d["total_overdue"]
    assert total[-1] == d["total_outstanding"]

    # no dates again
    assert (await dates(m)).status_code == 200
    assert (await m.bill())["dates_from"] is None


async def test_due_today_is_not_late(money):  # noqa: F811
    m = await money.start()
    await dates(m, (day(0), 100))
    assert ((await m.bill())["overdue"], (await m.bill())["days_overdue"]) == (0, 0)
    await dates(m, (day(-1), 100))
    assert ((await m.bill())["overdue"], (await m.bill())["days_overdue"]) == (35000, 1)


async def test_the_terms_dates_replace_one_given_with_the_bill(money):  # noqa: F811
    from datetime import date
    from app.models.fees import Invoice
    m = await money.start()
    inv = await m.bill()
    async with m.ids["session_factory"]() as db:
        (await db.get(Invoice, inv["id"])).due_date = date.fromisoformat(day(-9))
        await db.commit()
    assert ((await m.bill())["dates_from"], (await m.bill())["days_overdue"]) == ("bill", 9)
    await dates(m, (day(9), 100))
    assert ((await m.bill())["dates_from"], (await m.bill())["overdue"]) == ("school", 0)


async def test_dates_must_make_sense(money):  # noqa: F811
    m = await money.start()
    for parts in ([(day(5), 60), (day(9), 30)],             # not 100%
                  [(day(9), 50), (day(5), 50)],             # wrong order
                  [(day(5), 50), (day(5), 50)],             # same day twice
                  [(day(900), 100)],                        # a slip in the year
                  [(day(i), 10) for i in range(10)]):       # too many
        assert (await dates(m, *parts)).status_code == 422
    for who in (m.bursar, m.chief):
        assert (await dates(m, (day(5), 100), who=who)).status_code == 403
        assert (await m.c.get("/api/fees/dates", headers=who, params={
            "term_id": m.ids["term_id"]})).json() == {"parts": []}


async def test_extra_time_needs_the_principal_or_proprietor(money):  # noqa: F811
    m = await money.start()
    await dates(m, (day(-30), 100))
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 5000)                         # 30,000 left

    for parts in ([], [(day(-1), None)], [(day(400), None)], [(day(5), 30000), (day(9), None)],
                  [(day(5), 0), (day(9), None)], [(day(9), 100), (day(5), None)]):
        assert (await extra(m, inv, *parts)).status_code == 422, parts

    a = await extra(m, inv, (day(10), 12000), (day(40), None))
    assert a.status_code == 201, a.text
    a = a.json()
    assert a["amount"] == 30000 and "the rest by" in a["facts"][0]
    assert any("already overdue, by 30 days" in f for f in a["facts"])
    assert (await m.bill())["overdue"] == 30000             # asking changes nothing
    assert (await m.approve(a["id"], m.admin)).status_code == 403

    assert (await m.approve(a["id"], await _principal(m))).status_code == 200
    b = await m.bill()
    assert (b["dates_from"], b["overdue"], b["balance"]) == ("agreement", 0, 30000)
    assert [(p["due"], p["amount"]) for p in b["schedule"]] == [(day(10), 12000), (day(40), 18000)]

    # the school's dates change for everyone else only
    await dates(m, (day(-5), 100))
    assert (await m.bill())["overdue"] == 0
    assert (await m.bill(1))["overdue"] == 35000

    # money that comes in counts towards the nearest date
    await m.pay(b, "TLR-2", 13000)
    assert [p["left"] for p in (await m.bill())["schedule"]] == [0, 17000]
    # and a payment from before that turns out to be wrong is owed at once
    pid = next(p["payment_id"] for p in await m.history(b) if p["reference"] == "TLR-1")
    await m.cancel(pid)
    b = await m.bill()
    assert sum(p["left"] for p in b["schedule"]) == b["balance"] == 22000

    # back to the school's own dates
    back = (await extra(m, b)).json()
    assert back["facts"][0] == "Asked for: the school's own dates"
    await m.approve(back["id"])
    assert (await m.bill())["dates_from"] == "school"

    day_ = (await m.c.get("/api/daily", headers=m.chief)).json()
    assert len(day_["extra_time"]) == 2 and len(day_["cancelled"]) == 1
    log = (await m.c.get("/api/audit-logs/activity", headers=m.admin)).json()["entries"]
    assert {"changed the payment dates of", "asked for extra time on"} <= {e["did"] for e in log}


async def test_a_discount_after_the_dates(money):  # noqa: F811
    m = await money.start()
    await dates(m, (day(-3), 50), (day(30), 50))
    inv = await m.bill()
    a = (await m.ask("discount", inv["id"], "Staff child", 15000)).json()
    await m.approve(a["id"])
    b = await m.bill()                                      # 20,000 now, still in halves
    assert [p["amount"] for p in b["schedule"]] == [10000, 10000]
    a = (await extra(m, inv, (day(5), 15000), (day(9), None))).json()
    await m.approve(a["id"])
    a = (await m.ask("discount", inv["id"], "Full hardship", 25000)).json()
    await m.approve(a["id"])
    b = await m.bill()                                      # 10,000: the first date covers it
    assert [(p["amount"], p["left"]) for p in b["schedule"]] == [(10000, 10000)]


async def test_reminders_say_when(money):  # noqa: F811
    from sqlalchemy import select
    from app.core.security import hash_password
    from app.models.notifications import MessageLog
    from app.models.school import Role, User
    from app.models.student import Guardian
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        p = User(school_id=m.ids["school_id"], email="mama@x.ng", role=Role.PARENT,
                 hashed_password=hash_password("pass12345"), first_name="Mama", last_name="Eze")
        db.add(p)
        await db.flush()
        db.add(Guardian(school_id=m.ids["school_id"], parent_user_id=p.id,
                        student_id=m.ids["student_ids"][0]))
        await db.commit()
    await dates(m, (day(6), 50), (day(30), 50))

    async def remind(**k):
        return (await m.c.post("/api/fees/debtors/remind", headers=m.bursar, json=k)).json()
    assert (await remind(overdue_only=True))["debtors"] == 0        # nobody is late
    assert (await remind())["sent"] == 1
    await dates(m, (day(-6), 50), (day(30), 50))
    assert (await remind(overdue_only=True))["sent"] == 1
    async with m.ids["session_factory"]() as db:
        first, second = [x.body for x in (await db.execute(select(MessageLog).where(
            MessageLog.recipient == "mama@x.ng").order_by(MessageLog.created_at))).scalars()]
    assert "17,500.00 is due by" in first and "was due" not in first
    assert "17,500.00 was due by" in second

    ph = await headers(m.c, "mama@x.ng", "pass12345")
    mine = (await m.c.get("/api/my/fees", headers=ph, params={"term_id": m.ids["term_id"]})).json()[0]
    assert (mine["overdue"], mine["next_amount"]) == (17500, 17500)


async def test_another_schools_term(money):  # noqa: F811
    from app.models.academics import AcademicSession, Term, TermName
    from app.models.school import School
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        s = School(name="Other", slug="other-x", state="Adamawa")
        db.add(s)
        await db.flush()
        y = AcademicSession(school_id=s.id, name="2026/2027")
        db.add(y)
        await db.flush()
        t = Term(school_id=s.id, session_id=y.id, name=TermName.FIRST)
        db.add(t)
        await db.commit()
        tid = t.id
    assert (await m.c.get("/api/fees/dates", headers=m.admin, params={"term_id": tid})).status_code == 404
    assert (await m.c.put("/api/fees/dates", headers=m.admin, json={
        "term_id": tid, "parts": []})).status_code == 404
