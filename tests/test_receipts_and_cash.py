"""Receipts anyone can check, a payment history for parents, and a cash count
that locks the day."""
from datetime import timedelta

from sqlalchemy import select

from app.core.security import hash_password
from app.models.fees import Payment
from app.models.school import Role, User
from app.models.student import Guardian, Student
from app.services.payments import school_today
from tests.conftest import headers
from tests.test_activity_log import _principal
from tests.test_payment_ledger import money  # noqa: F401  (fixture)


async def _rows(m):
    async with m.ids["session_factory"]() as db:
        return (await db.execute(select(Payment).order_by(Payment.receipt_no))).scalars().all()


async def test_receipts_are_numbered_without_gaps(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 1000)
    await m.pay(inv, "TLR-1", 1000)                 # a replay
    await m.pay(inv, "TLR-2", 9_000_000)            # refused
    await m.pay(inv, "TLR-3", 2000)
    nos = [h["receipt_number"] for h in await m.history(inv)]
    assert sorted(nos) == ["RCT-000001", "RCT-000002"]


async def test_a_reprint_says_what_the_first_one_said(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 5000)
    await m.pay(inv, "TLR-2", 30000)
    async with m.ids["session_factory"]() as db:    # the name is corrected later
        (await db.get(Student, m.ids["student_ids"][0])).last_name = "Changed"
        await db.commit()
    first, second = await _rows(m)
    assert first.receipt_snapshot["invoice"]["balance"] == 30000
    assert first.receipt_snapshot["student_name"] == "Chinedu Eze"
    assert second.receipt_snapshot["invoice"]["balance"] == 0
    assert sum(i["amount"] for i in first.receipt_snapshot["items"]) == 35000
    r = await m.c.get(f"/api/fees/payments/{first.id}/receipt", headers=m.admin)
    assert r.content[:4] == b"%PDF"


async def test_anyone_can_check_a_receipt(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-1", 5000)).json()["payment_id"]
    code = (await _rows(m))[0].receipt_code
    typed = f"{code[:4]}-{code[4:8]}-{code[8:]}".lower()
    r = (await m.c.get(f"/api/receipts/{typed}")).json()        # no sign-in
    assert (r["school"], r["receipt_number"], r["amount"], r["student"], r["cancelled_on"]) == (
        "GSS Ikeja", "RCT-000001", 5000, "Chinedu E.", None)
    assert "TLR-1" not in str(r)
    assert (await m.c.get("/api/receipts/AAAA-BBBB-CCCC")).status_code == 404
    assert (await m.c.get("/api/receipts/x")).status_code == 404

    await m.c.post(f"/api/fees/payments/{pid}/cancel", headers=m.admin,
                   json={"reason": "Cheque was returned"})
    r = (await m.c.get(f"/api/receipts/{code}")).json()
    assert r["cancelled_on"] and "Cheque" not in str(r)


async def test_parents_see_their_own_history_and_receipts(money):  # noqa: F811
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        mum = User(school_id=m.ids["school_id"], email="mum@x.ng", role=Role.PARENT,
                   hashed_password=hash_password("pass12345"),
                   first_name="Mama", last_name="Eze")
        db.add(mum)
        await db.flush()
        db.add(Guardian(school_id=m.ids["school_id"], parent_user_id=mum.id,
                        student_id=m.ids["student_ids"][0]))
        await db.commit()
    h = await headers(m.c, "mum@x.ng", "pass12345")
    mine = (await m.pay(await m.bill(0), "TLR-1", 5000)).json()["payment_id"]
    gone = (await m.pay(await m.bill(0), "TLR-2", 700)).json()["payment_id"]
    other = (await m.pay(await m.bill(1), "TLR-3", 900)).json()["payment_id"]
    await m.c.post(f"/api/fees/payments/{gone}/cancel", headers=m.admin,
                   json={"reason": "wrong child"})

    wards = (await m.c.get("/api/my/payments", headers=h)).json()
    assert len(wards) == 1 and wards[0]["owed"] == 30000
    pays = {p["amount"]: p for p in wards[0]["bills"][0]["payments"]}
    assert set(pays) == {5000, 700}
    assert pays[700]["cancelled_on"] and not pays[5000]["cancelled_on"]
    assert (await m.c.get(f"/api/my/payments/{mine}/receipt", headers=h)).content[:4] == b"%PDF"
    assert (await m.c.get(f"/api/my/payments/{other}/receipt", headers=h)).status_code == 404
    assert (await m.c.get("/api/my/payments", headers=m.bursar)).status_code == 403


async def test_closing_the_day_locks_its_cash(money):  # noqa: F811
    m = await money.start()
    p = await _principal(m)
    inv, today = await m.bill(), str(school_today())
    pid = (await m.pay(inv, "TLR-1", 5000)).json()["payment_id"]
    await m.c.post("/api/fees/payments", headers=m.bursar, json={
        "invoice_id": inv["id"], "method": "transfer", "reference": "TRF-1", "amount": 8000})

    assert (await m.c.get("/api/fees/cash/day", headers=m.bursar,
                          params={"day": today})).json()["expected"] == 5000
    short = {"day": today, "counted": 4500}
    r = await m.c.post("/api/fees/cash/close", headers=m.bursar, json=short)
    assert r.status_code == 422 and "500.00 less" in r.json()["detail"]
    r = await m.c.post("/api/fees/cash/close", headers=m.bursar,
                       json={**short, "note": "Bought diesel"})
    assert r.status_code == 201 and r.json()["difference"] == -500
    cid = r.json()["id"]
    assert (await m.c.post("/api/fees/cash/close", headers=m.admin,
                           json=short)).status_code == 409

    # cash is locked, a transfer is not
    r = await m.pay(inv, "TLR-2", 100)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "day_closed"
    assert (await m.c.post("/api/fees/payments", headers=m.bursar, json={
        "invoice_id": inv["id"], "method": "transfer", "reference": "TRF-2",
        "amount": 100})).status_code == 200
    assert (await m.c.post(f"/api/fees/payments/{pid}/cancel", headers=m.admin,
                           json={"reason": "wrong child"})).status_code == 409

    # the bursar cannot sign, the principal can, once
    sign = f"/api/fees/cash/{cid}/sign"
    assert (await m.c.post(sign, headers=m.bursar)).status_code == 403
    assert (await m.c.post(sign, headers=p)).json()["signed_by"] == "Ngozi Head"
    assert (await m.c.post(sign, headers=m.admin)).status_code == 409

    # only the admin reopens, and the first count stays on record
    again = f"/api/fees/cash/{cid}/reopen"
    assert (await m.c.post(again, headers=p, json={"reason": "mistake"})).status_code == 403
    assert (await m.c.post(again, headers=m.admin, json={"reason": "Missed a teller"})).status_code == 200
    assert (await m.pay(inv, "TLR-2", 100)).status_code == 200
    assert (await m.c.post("/api/fees/cash/close", headers=m.admin,
                           json={"day": today, "counted": 5100})).status_code == 201
    days = (await m.c.get("/api/fees/cash", headers=m.bursar)).json()
    assert len(days["closings"]) == 2
    assert [a for a, _ in await m.log("cash_closings")] == ["create", "sign", "reopen", "create"]
    # whoever counted cannot sign
    mine = next(c for c in days["closings"] if not c["reopened"])
    assert (await m.c.post(f"/api/fees/cash/{mine['id']}/sign", headers=m.admin)).status_code == 403


async def test_days_never_counted_are_listed(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    before = str(school_today() - timedelta(days=2))
    await m.pay(inv, "TLR-1", 100, paid_at=before)
    await m.pay(inv, "TLR-2", 100)
    assert (await m.c.get("/api/fees/cash", headers=m.admin)).json()["not_counted"] == [before]
    ahead = str(school_today() + timedelta(days=1))
    assert (await m.c.post("/api/fees/cash/close", headers=m.bursar,
                           json={"day": ahead, "counted": 0})).status_code == 422
