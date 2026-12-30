"""Finance reports for any period, beside the one before."""
from datetime import date, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app.models.academics import AcademicSession, Term, TermName
from app.models.fees import Payment
from app.services import finance_report as fr
from tests.conftest import headers
from tests.test_activity_log import _principal
from tests.test_payment_ledger import money  # noqa: F401


@pytest.fixture
def on(monkeypatch):
    """Pretend it is another day, for choosing periods."""
    return lambda d: monkeypatch.setattr(fr, "school_today", lambda: date.fromisoformat(d))


async def _term(m, **k):
    async with m.ids["session_factory"]() as db:
        t = await db.get(Term, m.ids["term_id"])
        for a, v in k.items():
            setattr(t, a, date.fromisoformat(v) if v else None)
        await db.commit()


async def _another(m, name, start, ends=None, begins=None, session=None):
    async with m.ids["session_factory"]() as db:
        t = await db.get(Term, m.ids["term_id"])
        sid = t.session_id
        if session:
            s = AcademicSession(school_id=t.school_id, name=session)
            db.add(s)
            await db.flush()
            sid = s.id
        x = Term(school_id=t.school_id, session_id=sid, name=name,
                 start_date=date.fromisoformat(start),
                 end_date=date.fromisoformat(ends) if ends else None,
                 next_term_begins=date.fromisoformat(begins) if begins else None)
        db.add(x)
        await db.commit()
        return x.id


async def _spend(m, day, amount, what="Diesel", cat=None):
    r = await m.c.post("/api/finance/expenses", headers=m.bursar, json={
        "spent_on": day, "description": what, "amount": amount, "category_id": cat})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _earn(m, day, amount, source="PTA levy"):
    r = await m.c.post("/api/finance/income", headers=m.bursar, json={
        "received_on": day, "source": source, "amount": amount})
    assert r.status_code == 201, r.text


async def get(m, period, who=None, **q):
    r = await m.c.get("/api/finance/report", headers=who or m.bursar, params={"period": period, **q})
    return r.json() if r.status_code == 200 else (r.status_code, r.json()["detail"])


async def test_a_term_keeps_its_holiday(money, on):  # noqa: F811
    m = await money.start()
    await _term(m, start_date="2025-09-15", end_date="2025-12-12", next_term_begins="2026-01-12")
    second = await _another(m, TermName.SECOND, "2026-01-12", "2026-04-03")
    on("2026-04-20")
    for day, amount in (("2025-09-14", 1), ("2025-09-15", 1000), ("2025-12-28", 200),
                        ("2026-01-11", 30), ("2026-01-12", 4)):
        await _earn(m, day, amount)
    first = f"term:{m.ids['term_id']}"
    r = await get(m, first)
    assert (r["label"][:10], r["start"], r["end"], r["other_income"]) == (
        "First term", "2025-09-15", "2026-01-11", 1230)
    assert r["before"] is None and r["bills"]["billed"] == 35000 * len(m.ids["student_ids"])
    r = await get(m, f"term:{second}")
    # nothing says when the third term begins, so it stops at its own end
    assert (r["end"], r["other_income"], r["before"]["other_income"]) == ("2026-04-03", 4, 1230)

    keys = {c["label"]: c["key"] for c in (await m.c.get(
        "/api/finance/periods", headers=m.bursar)).json()}
    assert keys["This term"] == first and "This session" in keys
    r = await get(m, keys["This session"])
    assert (r["start"], r["end"], r["other_income"]) == ("2025-09-15", "2026-04-03", 1234)


async def test_a_running_period_is_compared_fairly(money, on):  # noqa: F811
    m = await money.start()
    await _earn(m, "2025-10-05", 100)
    await _earn(m, "2025-10-20", 900)
    await _earn(m, "2025-11-03", 50)
    on("2025-11-10")
    r = await get(m, "this_month")
    assert (r["label"], r["start"], r["end"], r["running"]) == (
        "November 2025", "2025-11-01", "2025-11-10", True)
    assert (r["before"]["label"], r["before"]["end"], r["before"]["money_in"]) == (
        "October 2025, to the same point", "2025-10-10", 100)
    on("2025-12-02")
    r = await get(m, "last_month")
    assert (r["running"], r["money_in"], r["before"]["label"], r["before"]["money_in"]) == (
        False, 50, "October 2025", 1000)
    on("2026-03-31")                                    # February is shorter
    r = await get(m, "this_month")                      # and nothing was recorded in it
    assert (r["before"], r["nothing_before"][:13]) == (None, "February 2026")
    await _earn(m, "2026-02-05", 1)
    assert (await get(m, "this_month"))["before"]["end"] == "2026-02-28"


async def test_any_two_dates(money, on):  # noqa: F811
    m = await money.start()
    on("2025-11-30")
    await _earn(m, "2025-10-31", 7)
    await _earn(m, "2025-11-01", 10)
    r = await get(m, "dates", start="2025-11-01", end="2025-11-10")
    assert (r["money_in"], r["before"]["start"], r["before"]["end"], r["before"]["money_in"]) == (
        10, "2025-10-22", "2025-10-31", 7)
    for q in ({}, {"start": "2025-11-02", "end": "2025-11-01"},
              {"start": "2010-01-01", "end": "2025-01-01"},
              {"start": "2026-01-01", "end": "2026-02-01"}):
        assert (await get(m, "dates", **q))[0] == 422, q
    assert (await get(m, "nonsense"))[0] == 422
    assert (await get(m, "term:elsewhere"))[0] == 404


async def test_the_sums(money):  # noqa: F811
    m = await money.start()
    today = str(fr.school_today())
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 10000)
    pid = (await m.pay(inv, "TLR-2", 4000)).json()["payment_id"]
    await m.pay(inv, "TRF-1", 6000, method="transfer")
    await m.cancel(pid)
    # overpaid on one bill, moved to the next: money that came in once
    t2 = await m.next_term()
    await m.pay(inv, "TRF-2", 25000, method="transfer", allow_credit=True)
    await m.generate(t2)
    cat = (await m.c.post("/api/finance/expense-categories", headers=m.admin,
                          json={"name": "Power & fuel"})).json()["id"]
    await _spend(m, today, 9000, cat=cat)
    await _spend(m, today, 1000, "=1+1")
    await _earn(m, today, 5000)
    r = await get(m, "this_month")
    assert r["fees_by_method"] == [{"name": "Bank transfer", "amount": 31000},
                                   {"name": "Cash", "amount": 10000}]
    assert (r["fees"], r["taken_back"], r["money_in"], r["money_out"], r["left"]) == (
        41000, 4000, 46000, 10000, 36000)
    assert r["expenses_by_category"][0] == {"name": "Power & fuel", "amount": 9000}
    assert sum(x["in"] - x["out"] for x in r["months"]) == r["left"]
    ov = (await m.c.get("/api/finance/overview", headers=m.bursar)).json()
    assert (ov["fee_income"], ov["net"]) == (r["fees"], r["left"])

    for who in (m.bursar, m.admin, m.chief, await _principal(m)):
        pdf = await m.c.get("/api/finance/report.pdf", headers=who)
        assert pdf.status_code == 200
        text = "".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
        assert "Power & fuel" in text and "36,000.00" in text and "4,000.00 taken back" in text
    wb = load_workbook(BytesIO((await m.c.get("/api/finance/report.xlsx", headers=m.chief)).content))
    assert wb.sheetnames == ["Summary", "By month", "Fee payments", "Other income", "Expenses"]
    assert sum(row[-1] for row in list(wb["Fee payments"].values)[1:]) == r["fees"]
    assert sum(row[-1] for row in list(wb["Expenses"].values)[1:]) == r["expenses"]
    typed = next(c for c in wb["Expenses"]["C"] if c.value == "=1+1")
    assert typed.data_type == "s"                       # text, not a formula


async def test_a_reported_period_does_not_change(money):  # noqa: F811
    """A payment cancelled later comes off on the day it was cancelled."""
    m = await money.start()
    pid = (await m.pay(await m.bill(), "TLR-1", 10000)).json()["payment_id"]
    earlier = fr.school_today().replace(day=1) - timedelta(days=5)
    async with m.ids["session_factory"]() as db:
        (await db.get(Payment, pid)).paid_at = earlier
        await db.commit()
    assert (await get(m, "last_month"))["fees"] == 10000
    await m.cancel(pid)
    assert (await get(m, "last_month"))["fees"] == 10000
    assert (await get(m, "this_month"))["fees"] == -10000


async def test_who_may_see_it(money):  # noqa: F811
    m = await money.start()
    th = await headers(m.c, "teacher@gss-ikeja.ng", "teach123")
    for path in ("periods", "report", "report.pdf", "report.xlsx"):
        assert (await m.c.get(f"/api/finance/{path}", headers=th)).status_code == 403
        assert (await m.c.get(f"/api/finance/{path}")).status_code == 401
