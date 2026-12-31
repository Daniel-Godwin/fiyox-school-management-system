"""Money recorded is never edited away: cancelling, credit, shared transfers,
dates, and a log of who did what."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.security import hash_password
from app.models.academics import Term, TermName
from app.models.audit import AuditLog
from app.models.fees import Payment
from app.models.school import Role, User
from tests.conftest import headers
from tests.test_fees import _setup_fees


@pytest.fixture
def money(ctx):
    return Money(*ctx)


class Money:
    def __init__(self, client, ids):
        self.c, self.ids = client, ids

    async def start(self):
        self.admin = await headers(self.c, "admin@gss-ikeja.ng", "admin123")
        await _setup_fees(self.c, self.admin, self.ids)      # 35,000 each
        async with self.ids["session_factory"]() as db:
            db.add(User(school_id=self.ids["school_id"], email="bursar@x.ng",
                        hashed_password=hash_password("pass12345"), role=Role.BURSAR,
                        first_name="Bola", last_name="Ade"))
            db.add(User(school_id=self.ids["school_id"], email="chief@x.ng",
                        hashed_password=hash_password("pass12345"), role=Role.PROPRIETOR,
                        first_name="Chief", last_name="Obi"))
            await db.commit()
        self.chief = await headers(self.c, "chief@x.ng", "pass12345")
        self.bursar = await headers(self.c, "bursar@x.ng", "pass12345")
        await self.generate(self.ids["term_id"])
        return self

    async def generate(self, term_id):
        r = await self.c.post("/api/fees/invoices/generate", headers=self.admin,
                              json={"arm_id": self.ids["arm_id"], "term_id": term_id})
        assert r.status_code == 200, r.text
        return r.json()

    async def bill(self, n=0, term_id=None):
        return (await self.c.get("/api/fees/invoices", headers=self.admin, params={
            "student_id": self.ids["student_ids"][n],
            "term_id": term_id or self.ids["term_id"]})).json()[0]

    async def pay(self, inv, ref, amount, who=None, **more):
        return await self.c.post("/api/fees/payments", headers=who or self.bursar, json={
            "invoice_id": inv["id"], "method": "cash", "reference": ref,
            "amount": amount, **more})

    async def history(self, inv):
        return (await self.c.get(f"/api/fees/invoices/{inv['id']}/payments",
                                 headers=self.admin)).json()

    async def ask(self, kind, record_id, reason="Entered by mistake", amount=None, who=None):
        return await self.c.post("/api/approvals", headers=who or self.bursar, json={
            "kind": kind, "record_id": record_id, "reason": reason, "amount": amount})

    async def approve(self, approval_id, who=None):
        return await self.c.post(f"/api/approvals/{approval_id}/approve",
                                 headers=who or self.chief)

    async def cancel(self, payment_id, reason="Entered by mistake"):
        """The bursar asks, the proprietor approves."""
        r = await self.ask("payment_cancel", payment_id, reason)
        assert r.status_code == 201, r.text
        return await self.approve(r.json()["id"])

    async def waiting(self, who=None):
        return (await self.c.get("/api/approvals", headers=who or self.admin)).json()["waiting"]

    async def log(self, table):
        async with self.ids["session_factory"]() as db:
            return [(a.action, a.changes) for a in (await db.execute(select(AuditLog).where(
                AuditLog.table_name == table))).scalars()]

    async def next_term(self):
        """A second term with one 35,000 fee."""
        async with self.ids["session_factory"]() as db:
            first = await db.get(Term, self.ids["term_id"])
            t = Term(school_id=first.school_id, session_id=first.session_id,
                     name=TermName.SECOND)
            db.add(t)
            await db.commit()
            tid = t.id
        fee = (await self.c.get("/api/fees/structures", headers=self.admin)).json()[0]
        await self.c.post("/api/fees/structures", headers=self.admin, json={
            "class_id": fee["class_id"], "category_id": fee["category_id"],
            "term_id": tid, "amount": 35000})
        return tid


async def test_the_bursar_asks_and_the_proprietor_cancels(money):
    m = await money.start()
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-1", 3500)).json()["payment_id"]
    url = f"/api/fees/payments/{pid}"
    why = "Typed 3,500 instead of 35,000"

    assert (await m.ask("payment_cancel", pid, "x")).status_code == 422
    asked = (await m.ask("payment_cancel", pid, why)).json()
    assert (await m.bill())["paid"] == 3500            # nothing moves until approved
    assert (await m.approve(asked["id"], m.bursar)).status_code == 403
    assert (await m.approve(asked["id"], m.admin)).status_code == 403     # runs the school, not its money
    assert (await m.ask("payment_cancel", pid, why)).status_code == 409    # once is enough
    assert (await m.history(inv))[0]["cancel_request"]["by"] == "Bola Ade"

    assert [(w["amount"], w["asked_by"], w["about"].split(" (")[0])
            for w in await m.waiting()] == [(3500, "Bola Ade", "Chinedu Eze")]

    r = await m.approve(asked["id"])
    assert r.status_code == 200, r.text
    after = await m.bill()
    assert (after["paid"], after["balance"], after["status"]) == (0, 35000, "unpaid")

    # both entries stay, and it cannot be cancelled twice
    rows = await m.history(inv)
    assert sorted(x["amount"] for x in rows) == [-3500, 3500]
    assert (await m.approve(asked["id"])).status_code == 409
    assert (await m.ask("payment_cancel", pid, why)).status_code == 409
    assert [a for a, _ in await m.log("payments")] == ["create", "cancel_request", "cancel"]

    # the same teller number may now carry the right amount
    assert (await m.pay(inv, "TLR-1", 35000)).status_code == 200
    assert (await m.bill())["status"] == "paid"

    # the cancelled receipt still opens, the balancing entry has none
    assert (await m.c.get(f"{url}/receipt", headers=m.admin)).status_code == 200
    opposite = next(x for x in rows if x["amount"] < 0)
    assert (await m.c.get(f"/api/fees/payments/{opposite['payment_id']}/receipt",
                          headers=m.admin)).status_code == 409


async def test_a_declined_request_leaves_the_payment_alone(money):
    m = await money.start()
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-2", 1000)).json()["payment_id"]
    asked = (await m.ask("payment_cancel", pid, "wrong child")).json()
    url = f"/api/approvals/{asked['id']}/decline"
    assert (await m.c.post(url, headers=m.chief, json={})).status_code == 422    # say why
    r = (await m.c.post(url, headers=m.chief, json={"note": "It is the right child"})).json()
    assert (r["decision"], r["note"], r["decided_by"]) == (
        "declined", "It is the right child", "Chief Obi")
    assert await m.waiting() == []
    assert (await m.history(inv))[0]["cancel_request"] is None
    assert (await m.bill())["paid"] == 1000


async def test_paying_too_much_needs_a_yes_and_becomes_credit(money):
    m = await money.start()
    inv = await m.bill()
    r = await m.pay(inv, "TLR-3", 350000)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "overpayment"
    assert (await m.bill())["paid"] == 0

    r = await m.pay(inv, "TLR-3", 45000, allow_credit=True)
    assert r.json()["credit"] == 10000

    second = await m.next_term()
    assert (await m.generate(second))["credit_used"] == 10000
    old, new = await m.bill(), await m.bill(term_id=second)
    assert (old["balance"], old["status"]) == (0, "paid")
    assert (new["paid"], new["balance"], new["status"]) == (10000, 25000, "part_paid")

    # no money appeared: income is still what the parent handed over
    today = str(school_today())
    ov = (await m.c.get("/api/finance/overview", headers=m.admin, params={
        "start": str(school_today() - timedelta(days=2)),
        "end": str(school_today() + timedelta(days=2))})).json()
    assert ov["fee_income"] == 45000, today

    # cancelling the payment brings its credit back from the later bill
    pid = next(x["payment_id"] for x in await m.history(inv) if x["reference"] == "TLR-3")
    r = await m.cancel(pid, "Cheque was returned")
    assert r.status_code == 200, r.text
    old, new = await m.bill(), await m.bill(term_id=second)
    assert (old["paid"], old["balance"]) == (0, 35000)
    assert (new["paid"], new["balance"], new["status"]) == (0, 35000, "unpaid")


async def test_one_transfer_can_pay_for_two_children(money):
    m = await money.start()
    a, b = await m.bill(0), await m.bill(1)
    await m.pay(a, "TRF-900", 35000)
    r = await m.pay(b, "trf-900 ", 35000)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "shared_reference"
    assert "Chinedu Eze" in r.json()["detail"]["message"]

    r = await m.pay(b, "TRF-900", 35000, shared_reference=True)
    assert r.status_code == 200 and r.json()["duplicate"] is False
    assert (await m.bill(1))["status"] == "paid"
    # a replay counts once; the same number with another amount is refused
    assert (await m.pay(b, "TRF-900", 35000, shared_reference=True)).json()["duplicate"]
    c = await m.bill(2)
    await m.pay(c, "TLR-9", 100)
    assert (await m.pay(c, "TLR-9", 200)).json()["detail"]["code"] == "reference_used"


async def test_dates_cannot_hide_a_payment(money):
    m = await money.start()
    inv = await m.bill()
    today = school_today()
    ahead = str(today + timedelta(days=3))
    old = str(today - timedelta(days=30))
    assert (await m.pay(inv, "TLR-4", 100, paid_at=ahead)).status_code == 422
    assert (await m.pay(inv, "TLR-4", 100, paid_at=old)).json()["detail"]["code"] == "late_reason"
    assert (await m.pay(inv, "TLR-4", 100, paid_at=old,
                        note="Teller found in the file")).status_code == 200
    # typed offline weeks ago and only now reaching the server: accepted
    assert (await m.pay(inv, "TLR-5", 100, paid_at=old, entered_on=old)).status_code == 200

    from app.services.payments import school_today
    day = (await m.c.get("/api/fees/reconciliation", headers=m.admin,
                         params={"date": str(school_today())})).json()
    assert day["count"] == 0
    assert {r["reference"] for r in day["entered_under_other_dates"]} == {"TLR-4", "TLR-5"}


async def test_fiyox_references_cannot_be_typed(money):
    m = await money.start()
    inv = await m.bill()
    for ref in ("PSK-INV-1", "rev-1", "CR-ABC"):
        assert (await m.pay(inv, ref, 100)).json()["detail"]["code"] == "reserved_reference"
    r = await m.c.post("/api/fees/payments", headers=m.bursar, json={
        "invoice_id": inv["id"], "method": "credit", "reference": "ABC", "amount": 5})
    assert r.status_code == 422


async def test_the_owner_working_in_a_school_is_named(money):
    m = await money.start()
    inv = await m.bill()
    owner = await headers(m.c, "owner@fiyox.ng", "owner123")
    token = (await m.c.post(f"/api/schools/{m.ids['school_id']}/impersonate",
                            headers=owner)).json()["access_token"]
    await m.pay(inv, "TLR-6", 500, who={"Authorization": f"Bearer {token}"})
    assert (await m.history(inv))[0]["recorded_by"] == "Fiyox support"
    assert (await m.log("payments"))[0][1]["acted_by_platform_owner"]

    # and the school's own staff are not marked
    await m.pay(inv, "TLR-7", 500)
    assert "acted_by_platform_owner" not in (await m.log("payments"))[1][1]


async def test_expenses_and_income_are_cancelled_not_deleted(money):
    m = await money.start()
    for path, body, table in (
        ("expenses", {"spent_on": "2026-01-05", "description": "Diesel", "amount": 50000}, "expenses"),
        ("income", {"received_on": "2026-01-05", "source": "Donation", "amount": 90000}, "income_entries"),
    ):
        eid = (await m.c.post(f"/api/finance/{path}", headers=m.bursar, json=body)).json()["id"]
        kind = "expense_cancel" if path == "expenses" else "income_cancel"
        asked = (await m.ask(kind, eid, "Entered twice")).json()
        listed = (await m.c.get(f"/api/finance/{path}", headers=m.admin)).json()
        assert listed["total"] == body["amount"] and listed[path][0]["waiting"]
        assert (await m.approve(asked["id"])).status_code == 200
        listed = (await m.c.get(f"/api/finance/{path}", headers=m.admin)).json()
        assert listed["total"] == 0 and listed[path][0]["cancelled"]["reason"] == "Entered twice"
        assert [a for a, _ in await m.log(table)] == ["create", "cancel_request", "cancel"]
        day = "spent_on" if path == "expenses" else "received_on"
        future = str(school_today() + timedelta(days=5))
        assert (await m.c.post(f"/api/finance/{path}", headers=m.bursar,
                               json={**body, day: future})).status_code == 422


async def test_pay_changes_are_logged(money):
    m = await money.start()
    await m.c.put("/api/finance/salaries", headers=m.bursar, json={
        "staff_user_id": m.ids["teacher_id"], "gross": 90000})
    run = (await m.c.post("/api/finance/payroll", headers=m.bursar,
                          json={"month": "2026-12"})).json()
    slip = (await m.c.get(f"/api/finance/payroll/{run['id']}",
                          headers=m.bursar)).json()["payslips"][0]
    await m.approve((await m.ask("payroll", run["id"], "December salaries")).json()["id"])
    await m.c.post(f"/api/finance/payroll/{run['id']}/payslips/{slip['id']}/pay",
                   headers=m.bursar)
    action, change = (await m.log("salary_structures"))[0]
    assert action == "update" and change["gross"]["new"] == 90000
    assert [a for a, _ in await m.log("payslips")] == ["pay"]
    assert "create" in [a for a, _ in await m.log("payroll_runs")]
    assert (await m.c.delete(f"/api/finance/payroll/{run['id']}",
                             headers=m.bursar)).status_code == 409


async def test_another_school_cannot_cancel(money):
    m = await money.start()
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-8", 500)).json()["payment_id"]
    from app.models.school import School
    async with m.ids["session_factory"]() as db:
        s = School(name="Other", slug="other", state="Lagos")
        db.add(s)
        await db.flush()
        db.add(User(school_id=s.id, email="a@other.ng", role=Role.SCHOOL_ADMIN,
                    hashed_password=hash_password("pass12345"), first_name="O", last_name="A"))
        await db.commit()
    o = await headers(m.c, "a@other.ng", "pass12345")
    asked = (await m.ask("payment_cancel", pid)).json()
    assert (await m.ask("payment_cancel", pid, who=o)).status_code == 404
    assert (await m.approve(asked["id"], o)).status_code == 403
    assert (await m.c.post(f"/api/approvals/{asked['id']}/decline", headers=o,
                           json={"note": "not mine"})).status_code == 403
    assert await m.waiting(o) == []
    async with m.ids["session_factory"]() as db:
        assert len((await db.execute(select(Payment))).scalars().all()) == 1
