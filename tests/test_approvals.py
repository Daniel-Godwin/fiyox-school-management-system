"""Nobody takes money off the books alone."""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.approvals import Approval
from app.models.school import User
from tests.conftest import headers
from tests.test_activity_log import _log, _principal
from tests.test_payment_ledger import money  # noqa: F401


async def test_the_admin_asks_and_never_decides(money):  # noqa: F811
    m = await money.start()
    p = await _principal(m)
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-1", 3500, who=m.admin)).json()["payment_id"]
    asked = (await m.ask("payment_cancel", pid, who=m.admin)).json()
    assert asked["can_withdraw"] and not asked["can_decide"]
    assert (await m.approve(asked["id"], m.admin)).status_code == 403
    # nor may the admin settle what the bursar asked
    other = (await m.ask("discount", inv["id"], "Staff child", 500)).json()
    assert (await m.approve(other["id"], m.admin)).status_code == 403
    assert (await m.c.post(f"/api/approvals/{other['id']}/decline", headers=m.admin,
                           json={"note": "no, thanks"})).status_code == 403
    assert (await m.bill())["paid"] == 3500

    async def count(h):
        return (await m.c.get("/api/approvals/count", headers=h)).json()["count"]
    assert [await count(h) for h in (p, m.chief, m.admin, m.bursar)] == [2, 2, 0, 0]
    r = (await m.approve(asked["id"], p)).json()
    assert r["decided_by"] == "Ngozi Head" and r["invoice"]["paid"] == 0


async def test_a_school_with_nobody_to_decide(money):  # noqa: F811
    m = await money.start()
    pid = (await m.pay(await m.bill(), "TLR-1", 500)).json()["payment_id"]
    async with m.ids["session_factory"]() as db:
        (await db.execute(select(User).where(User.email == "chief@x.ng"))).scalar_one().is_active = False
        await db.commit()
    r = await m.ask("payment_cancel", pid)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_second_person"


async def test_the_database_keeps_the_rule_too(money):  # noqa: F811
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        me = (await db.execute(select(User.id).where(User.email == "bursar@x.ng"))).scalar()
        db.add(Approval(school_id=m.ids["school_id"], kind="payroll", record_id="x", amount=1,
                        reason="alone", requested_by=me, decided_by=me, decision="approved"))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_a_discount_with_approval(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()                                        # 35,000
    await m.pay(inv, "TLR-1", 30000)
    assert (await m.ask("discount", inv["id"], "Staff child")).status_code == 422
    assert (await m.ask("discount", inv["id"], "Staff child", 40000)).status_code == 422
    assert (await m.ask("discount", inv["id"], "Staff child", 0)).status_code == 422
    asked = (await m.ask("discount", inv["id"], "Staff child", 5000)).json()
    assert "nothing is left to pay" in " ".join(asked["facts"])
    assert (await m.bill())["discount"] == 0
    await m.approve(asked["id"])
    after = await m.bill()
    assert (after["discount"], after["balance"], after["status"]) == (5000, 0, "paid")
    top = (await _log(m, m.admin, area="money"))["entries"][0]
    assert top["did"] == "changed the discount on" and "Chinedu Eze" in top["about"]
    assert {"field": "discount", "old": "₦0.00", "new": "₦5,000.00"} in top["details"]

    # taking it away again needs a second person as well
    asked = (await m.ask("discount", inv["id"], "Parent left the staff", 0)).json()
    await m.approve(asked["id"])
    assert (await m.bill())["balance"] == 5000


async def test_the_asker_may_take_it_back(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    asked = (await m.ask("discount", inv["id"], "Sibling", 1000, who=m.bursar)).json()
    url = f"/api/approvals/{asked['id']}/decline"
    r = await m.c.post(url, headers=m.bursar, json={})
    assert r.json()["decision"] == "withdrawn"
    assert (await m.approve(asked["id"])).status_code == 409
    # and may then ask afresh; a bursar cannot refuse somebody else's request
    p = await _principal(m)
    asked = (await m.ask("discount", inv["id"], "Sibling", 1500, who=m.admin)).json()
    url = f"/api/approvals/{asked['id']}/decline"
    assert (await m.c.post(url, headers=m.bursar, json={"note": "no money"})).status_code == 403
    assert (await m.c.post(url, headers=p, json={"note": "no money"})).status_code == 200


async def test_payroll_is_approved_then_paid(money):  # noqa: F811
    m = await money.start()
    p = await _principal(m)

    async def salary(gross):
        await m.c.put("/api/finance/salaries", headers=m.bursar, json={
            "staff_user_id": m.ids["teacher_id"], "gross": gross})

    async def run(month):
        return (await m.c.post("/api/finance/payroll", headers=m.bursar,
                               json={"month": month})).json()
    await salary(90000)
    nov = await run("2026-11")
    await salary(900000)            # a slip, or worse
    dec = await run("2026-12")
    url = f"/api/finance/payroll/{dec['id']}"
    slip = (await m.c.get(url, headers=m.bursar)).json()["payslips"][0]
    pay, change = f"{url}/payslips/{slip['id']}/pay", f"{url}/payslips/{slip['id']}"
    for path in (pay, f"{url}/pay-all"):
        assert (await m.c.post(path, headers=m.bursar)).status_code == 409

    asked = (await m.ask("payroll", dec["id"], "December salaries")).json()
    seen = (await m.waiting(p))[0]
    assert "NGN 810,000.00 more" in " ".join(seen["facts"]) and "Bello" not in str(seen)
    # nothing may change under the person deciding
    assert (await m.c.patch(change, headers=m.bursar, json={"gross": 1})).status_code == 409
    assert (await m.c.delete(url, headers=m.bursar)).status_code == 409
    await m.approve(asked["id"], p)
    assert (await m.c.get(url, headers=m.bursar)).json()["status"] == "approved"

    # a change after approval needs approval again
    r = await m.c.patch(change, headers=m.bursar, json={"gross": 95000})
    assert r.json()["approve_again"] is True
    assert (await m.c.post(pay, headers=m.bursar)).status_code == 409
    asked = (await m.ask("payroll", dec["id"], "Corrected")).json()
    await m.approve(asked["id"], p)
    assert (await m.c.post(pay, headers=m.bursar)).status_code == 200
    assert (await m.c.get(url, headers=m.bursar)).json()["status"] == "paid"
    assert nov["status"] == "draft"


async def test_a_change_that_cannot_be_made_stays_waiting(money):  # noqa: F811
    m = await money.start()
    from app.services.payments import school_today
    pid = (await m.pay(await m.bill(), "TLR-1", 500)).json()["payment_id"]
    asked = (await m.ask("payment_cancel", pid)).json()
    await m.c.post("/api/fees/cash/close", headers=m.bursar,
                   json={"day": str(school_today()), "counted": 500})
    r = await m.approve(asked["id"])
    assert r.status_code == 409 and r.json()["detail"]["code"] == "day_closed"
    assert len(await m.waiting()) == 1 and (await m.bill())["paid"] == 500


async def test_who_may_see_and_ask(money):  # noqa: F811
    m = await money.start()
    t = await headers(m.c, "teacher@gss-ikeja.ng", "teach123")
    assert (await m.c.get("/api/approvals", headers=t)).status_code == 403
    assert (await m.ask("payroll", "x", who=t)).status_code == 403
    assert (await m.ask("payroll", "x")).status_code == 404
    assert (await m.ask("anything", "x")).status_code == 422
