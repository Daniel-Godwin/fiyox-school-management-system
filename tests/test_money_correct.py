"""Bills say what they should, receipts always open, and a half-finished
sign-in opens nothing."""
from sqlalchemy import select

from app.core.security import create_2fa_challenge, hash_password
from app.models.audit import AuditLog
from app.models.school import Role, School, User
from tests.conftest import headers
from tests.test_fees import _setup_fees


async def _start(client, ids):
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    await _setup_fees(client, h, ids)          # 30,000 + 5,000
    fees = (await client.get("/api/fees/structures", headers=h)).json()
    return h, {f["amount"]: f for f in fees}


async def _generate(client, h, ids):
    return (await client.post("/api/fees/invoices/generate", headers=h, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()


async def _invoice(client, h, ids, n=0):
    return (await client.get("/api/fees/invoices", headers=h,
            params={"student_id": ids["student_ids"][n]})).json()[0]


async def test_a_removed_fee_is_not_billed_and_can_come_back(ctx):
    client, ids = ctx
    h, fees = await _start(client, ids)
    await client.delete(f"/api/fees/structures/{fees[5000]['id']}", headers=h)
    assert (await _generate(client, h, ids))["amount_per_student"] == 30000
    inv = await _invoice(client, h, ids)
    assert [i["amount"] for i in inv["items"]] == [30000]

    body = {k: fees[5000][k] for k in ("class_id", "term_id", "category_id")}
    r = await client.post("/api/fees/structures", headers=h, json={**body, "amount": 6000})
    assert r.status_code == 201 and r.json()["amount"] == 6000
    again = await client.post("/api/fees/structures", headers=h, json={**body, "amount": 1})
    assert again.status_code == 409


async def test_a_reissued_breakdown_adds_up(ctx):
    client, ids = ctx
    h, fees = await _start(client, ids)
    await _generate(client, h, ids)
    paid = await _invoice(client, h, ids, 1)
    await client.post("/api/fees/payments", headers=h, json={
        "invoice_id": paid["id"], "method": "cash", "reference": "PART-1", "amount": 32000})

    async def reissue(amount):
        await client.patch(f"/api/fees/structures/{fees[30000]['id']}", headers=h,
                           json={"amount": amount})
        await client.post("/api/fees/invoices/reissue", headers=h, json={
            "term_id": ids["term_id"], "class_id": fees[30000]["class_id"]})

    await reissue(40000)
    inv = await _invoice(client, h, ids)
    assert inv["amount"] == 45000 == sum(i["amount"] for i in inv["items"])

    # held at what was already paid: the difference is its own line
    await reissue(10000)
    kept = await _invoice(client, h, ids, 1)
    assert kept["amount"] == 32000 == sum(i["amount"] for i in kept["items"])


async def test_fees_cannot_use_another_schools_class(ctx):
    client, ids = ctx
    h, fees = await _start(client, ids)
    async with ids["session_factory"]() as db:
        other = School(name="Other", slug="other", state="Lagos")
        db.add(other)
        await db.flush()
        db.add(User(school_id=other.id, email="a@other.ng", role=Role.SCHOOL_ADMIN,
                    hashed_password=hash_password("pass12345"),
                    first_name="O", last_name="A"))
        await db.commit()
    o = await headers(client, "a@other.ng", "pass12345")
    cat = (await client.post("/api/fees/categories", headers=o, json={"name": "X"})).json()
    r = await client.post("/api/fees/structures", headers=o, json={
        "class_id": fees[5000]["class_id"], "term_id": ids["term_id"],
        "category_id": cat["id"], "amount": 7})
    assert r.status_code == 404


async def test_fee_setup_is_logged(ctx):
    client, ids = ctx
    await _start(client, ids)
    async with ids["session_factory"]() as db:
        tables = [a.table_name for a in (await db.execute(select(AuditLog))).scalars()]
    assert tables.count("fee_categories") == 2 and tables.count("fee_structures") == 2


async def test_receipts_open_whatever_was_typed(ctx):
    client, ids = ctx
    h, _ = await _start(client, ids)
    await _generate(client, h, ids)
    inv = await _invoice(client, h, ids)
    for ref in ("GTB <b 12", "A & B", "\u20a65,000 \u2013 teller"):
        p = (await client.post("/api/fees/payments", headers=h, json={
            "invoice_id": inv["id"], "method": "cash", "reference": ref, "amount": 100})).json()
        r = await client.get(f"/api/fees/payments/{p['payment_id']}/receipt", headers=h)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"


async def test_a_two_step_challenge_is_not_a_sign_in(ctx):
    client, ids = ctx
    async with ids["session_factory"]() as db:
        uid = (await db.execute(select(User.id).where(
            User.email == "admin@gss-ikeja.ng"))).scalar()
    h = {"Authorization": f"Bearer {create_2fa_challenge(uid)}"}
    for path in ("/api/auth/me", "/api/fees/invoices"):
        assert (await client.get(path, headers=h)).status_code == 401
    assert (await client.post("/api/auth/2fa/disable", headers=h)).status_code == 401


async def test_payroll_refuses_impossible_figures(ctx):
    client, ids = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    bad = await client.put("/api/finance/salaries", headers=h, json={
        "staff_user_id": ids["teacher_id"], "gross": 100, "deduction": 500})
    assert bad.status_code == 422
    await client.put("/api/finance/salaries", headers=h, json={
        "staff_user_id": ids["teacher_id"], "gross": 50000, "deduction": 500})
    assert (await client.post("/api/finance/payroll", headers=h,
                              json={"month": "2027-13"})).status_code == 422
    assert (await client.post("/api/finance/payroll", headers=h,
                              json={"month": "2027-12"})).status_code == 201
