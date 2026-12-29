"""The proprietor sees the whole school and has the final word on its money."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.notifications import MessageStatus
from app.models.school import School, User
from app.services import daily
from app.services.payments import school_today
from tests.conftest import headers
from tests.test_activity_log import _principal
from tests.test_payment_ledger import money  # noqa: F401


async def _uid(m, email):
    async with m.ids["session_factory"]() as db:
        return (await db.execute(select(User.id).where(User.email == email))).scalar()


async def test_sees_everything_and_changes_only_what_is_theirs(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    arm, term, subject = m.ids["arm_id"], m.ids["term_id"], m.ids["subject_id"]
    student = m.ids["student_ids"][0]
    for path in ("/api/students", "/api/users", "/api/finance/salaries", "/api/finance/payroll",
                 "/api/finance/overview", f"/api/fees/summary?term_id={term}", "/api/fees/debtors",
                 "/api/online", "/api/fees/cash", "/api/approvals", "/api/audit-logs/activity",
                 "/api/schools/me", "/api/announcements", "/api/analytics/overview",
                 f"/api/results/scores/preview?arm_id={arm}&subject_id={subject}&term_id={term}",
                 f"/api/fees/invoices/{inv['id']}/payments", "/api/academics/arms",
                 f"/api/students/{student}", "/api/notifications"):
        r = await m.c.get(path, headers=m.chief)
        assert r.status_code in (200, 404) and r.status_code != 403, (path, r.status_code)
    for method, path, body in (
            ("POST", "/api/fees/payments", {"invoice_id": inv["id"], "method": "cash",
                                            "reference": "1234", "amount": 5}),
            ("POST", "/api/approvals", {"kind": "discount", "record_id": inv["id"],
                                        "reason": "because", "amount": 5}),
            ("POST", "/api/finance/expenses", {"spent_on": "2026-01-10", "description": "x",
                                               "amount": 1}),
            ("PUT", "/api/finance/salaries", {"staff_user_id": "x", "gross": 1}),
            ("PATCH", "/api/schools/me", {"name": "Mine"}),
            ("POST", "/api/fees/invoices/generate", {"arm_id": arm, "term_id": term})):
        r = await m.c.request(method, path, headers=m.chief, json=body)
        assert r.status_code == 403, (method, path, r.status_code)


async def test_nobody_can_take_over_a_deciders_account(money):  # noqa: F811
    m = await money.start()
    await _principal(m)
    head, chief = await _uid(m, "p@x.ng"), await _uid(m, "chief@x.ng")
    ways = [("PATCH", "", {"email": "mine@x.ng"}), ("POST", "/reset-password", None),
            ("PATCH", "/status", {"is_active": False}), ("DELETE", "", None)]
    for uid in (head, chief):
        for method, tail, body in ways:
            r = await m.c.request(method, f"/api/users/{uid}{tail}", headers=m.admin, json=body)
            assert r.status_code == 403, (method, tail)
    for role in ("principal", "proprietor"):
        r = await m.c.post("/api/users", headers=m.admin, json={
            "email": "new@x.ng", "role": role, "first_name": "A", "last_name": "B"})
        assert r.status_code == 403

    # the proprietor manages the principal's account, but not another proprietor's
    r = await m.c.post(f"/api/users/{head}/reset-password", headers=m.chief)
    assert r.status_code == 200 and r.json()["temporary_password"]
    new = {"email": "vice@x.ng", "role": "principal", "first_name": "A", "last_name": "B"}
    assert (await m.c.post("/api/users", headers=m.chief, json=new)).status_code == 201
    assert (await m.c.post("/api/users", headers=m.chief, json={
        **new, "email": "two@x.ng", "role": "proprietor"})).status_code == 403

    # Fiyox support can, both directly and from inside the school
    owner = await headers(m.c, "owner@fiyox.ng", "owner123")
    sid = m.ids["school_id"]
    r = await m.c.post(f"/api/schools/{sid}/accounts", headers=owner, json={
        "role": "proprietor", "first_name": "Ada", "last_name": "Obi", "email": "ada@x.ng"})
    assert r.status_code == 201
    token = (await m.c.post(f"/api/schools/{sid}/impersonate",
                            headers=owner)).json()["access_token"]
    inside = {"Authorization": f"Bearer {token}"}
    assert (await m.c.post(f"/api/users/{chief}/reset-password",
                           headers=inside)).status_code == 200
    # but support has no say over the school's money
    pid = (await m.pay(await m.bill(), "TLR-1", 500)).json()["payment_id"]
    asked = (await m.ask("payment_cancel", pid)).json()
    assert (await m.approve(asked["id"], inside)).status_code == 403


async def test_the_days_figures(money):  # noqa: F811
    m = await money.start()
    today = str(school_today())
    before = str(school_today() - timedelta(days=3))
    inv = await m.bill()
    wrong = (await m.pay(inv, "TLR-1", 3500)).json()["payment_id"]
    await m.pay(inv, "TRF-1", 8000, method="transfer")
    await m.pay(inv, "TLR-OLD", 1000, paid_at=before)
    await m.cancel(wrong, "Typed it twice")
    await m.approve((await m.ask("discount", inv["id"], "Staff child", 5000)).json()["id"])
    await m.ask("discount", (await m.bill(1))["id"], "Sibling", 100)
    await m.c.post("/api/finance/expenses", headers=m.bursar, json={
        "spent_on": today, "description": "Diesel", "amount": 2500})
    await m.c.post("/api/fees/cash/close", headers=m.bursar, json={
        "day": today, "counted": 200, "note": "Change left over"})

    f = (await m.c.get("/api/daily", headers=m.chief)).json()
    assert (f["collected"], f["undone"]) == (8000, 3500)    # what stayed, and what did not
    assert f["by_method"][0] == {"method": "transfer", "total": 8000}
    assert f["late"] == {"total": 1000, "count": 1} and f["spent"] == 2500
    assert f["cash"]["difference"] == 200 and f["cash"]["signed_by"] is None
    assert [(c["amount"], c["reason"], c["decided_by"]) for c in f["cancelled"]] == [
        (3500, "Typed it twice", "Chief Obi")]
    assert [d["amount"] for d in f["discounts"]] == [5000] and f["waiting"] == 1
    bills = len(m.ids["student_ids"])
    assert f["term"]["billed"] == 35000 * bills - 5000 and f["term"]["paid"] == 9000
    assert (await m.c.get("/api/daily", headers=await _principal(m))).status_code == 200
    for h in (m.admin, m.bursar):
        assert (await m.c.get("/api/daily", headers=h)).status_code == 403
    assert (await m.c.get("/api/daily?day=2099-01-01", headers=m.chief)).status_code == 422


async def test_the_morning_email(money, monkeypatch):  # noqa: F811
    m = await money.start()
    box = []

    class Post:
        async def send_email(self, to, subject, body):
            box.append((to, subject, body))
            return MessageStatus.SENT, "1", None
    monkeypatch.setattr(daily, "get_email_provider", Post)
    await m.pay(await m.bill(), "TLR-1", 3500)

    def at(hour, days=1):       # Nigeria is an hour ahead of UTC
        d = school_today() + timedelta(days=days)
        return datetime(d.year, d.month, d.day, hour - 1, tzinfo=timezone.utc)

    async def go(when):
        async with m.ids["session_factory"]() as db:
            return await daily.send_summaries(db, when)
    assert await go(at(5)) == 0                                 # too early
    assert [await go(at(7)), await go(at(8))] == [1, 0]         # once a day
    to, subject, body = box[0]
    assert to == "chief@x.ng" and "NGN 3,500.00 collected" in subject
    assert "Cash count: NOT DONE" in body and "/dashboard/daily" in body
    assert await go(at(7, 2)) == 0                              # nothing happened that day

    assert (await m.c.put("/api/daily/email", headers=m.admin,
                          json={"enabled": False})).status_code == 403
    await m.c.put("/api/daily/email", headers=m.chief, json={"enabled": False})
    async with m.ids["session_factory"]() as db:
        (await db.get(School, m.ids["school_id"])).daily_summary_day = None
        await db.commit()
    assert await go(at(7)) == 0
