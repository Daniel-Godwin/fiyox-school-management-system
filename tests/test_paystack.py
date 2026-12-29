"""Online payment against a stand-in for Paystack: money is recorded only after
asking Paystack, once, on the right bill, and nothing is lost in silence."""
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.fees import Payment
from app.models.online import OnlinePayment
from app.models.school import Role, School, User
from app.services import online, paystack
from tests.conftest import headers
from tests.test_payment_ledger import money  # noqa: F401
from tests.test_school_switches import _parent

KEY = "sk_test_fiyox_secret"
SUB = "ACCT_school0001"


class Bank:
    """What Paystack would answer."""

    def __init__(self):
        self.tx, self.started, self.down, self.refunds = {}, [], False, []
        self.subs = {SUB: {"account_name": "GSS IKEJA FEES", "business_name": "GSS Ikeja",
                           "settlement_bank": "Test Bank", "account_number": "0123456789",
                           "percentage_charge": 0, "active": True, "currency": "NGN"}}

    async def call(self, method, path, *, json=None, params=None):
        if self.down:
            raise paystack.GatewayDown("down")
        if path == "/transaction/initialize":
            self.started.append(json)
            return {"data": {"authorization_url": f"https://checkout.test/{json['reference']}"}}
        if path == "/transaction":
            return {"data": [t for t in self.tx.values() if t["status"] == "success"]
                    if params["page"] == 1 else []}
        if path == "/refund":
            want = str(params.get("transaction", ""))
            return {"data": [r for r in self.refunds
                             if not want or str(r["transaction"]) == want]
                    if params["page"] == 1 else []}
        key = path.rsplit("/", 1)[1]
        if key.isdigit():
            return {"data": next(t for t in self.tx.values() if t["id"] == int(key))}
        found = (self.tx if "verify" in path else self.subs).get(key)
        if found is None:
            raise paystack.GatewayRefused(404, "not found")
        return {"data": found}

    def pays(self, reference, naira=None, **more):
        ask = next((s for s in self.started if s["reference"] == reference), None)
        self.tx[reference] = {
            "id": 900 + len(self.tx), "status": "success", "reference": reference,
            "currency": "NGN",
            "amount": int(naira * 100) if naira else ask["amount"], "fees": 15000,
            "channel": "card", "paid_at": datetime.now(timezone.utc).isoformat(),
            "subaccount": {"subaccount_code": SUB}, "metadata": ask and ask["metadata"], **more}


    def refunds_to(self, reference, naira, status="processed"):
        self.refunds.append({"id": 50 + len(self.refunds), "status": status,
                             "transaction": self.tx[reference]["id"], "amount": naira * 100})


@pytest.fixture
async def shop(money, monkeypatch):  # noqa: F811
    """A school connected and switched on, a 35,000 bill and its parent."""
    m = money
    bank = Bank()
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", KEY)
    monkeypatch.setattr(paystack, "call", bank.call)
    m.bank, m.mail = bank, []

    class Post:
        async def send_email(self, to, subject, body):
            m.mail.append(to)
    monkeypatch.setattr(online, "get_email_provider", Post)
    await m.start()
    m.inv = await m.bill(0)
    m.owner = await headers(m.c, "owner@fiyox.ng", "owner123")
    r = await m.c.post(f"/api/online/platform/{m.ids['school_id']}/connect",
                            headers=m.owner, json={"code": SUB})
    assert r.status_code == 200, r.text
    m.connection = r.json()
    await m.c.patch("/api/schools/me", headers=m.admin, json={"online_payments_enabled": True})
    m.ph = await _parent(m.c, m.ids)

    async def begin(amount=None, h=None):
        return await m.c.post(f"/api/online/pay/{m.inv['id']}", headers=h or m.ph,
                                   json={"amount": amount})

    async def tell(event, data, code=200):
        raw = json.dumps({"event": event, "data": data}).encode()
        r = await m.c.post("/api/online/webhook", content=raw, headers={
            "x-paystack-signature": hmac.new(KEY.encode(), raw, hashlib.sha512).hexdigest()})
        assert r.status_code == code, r.text
        return r.json()

    async def back(ref, h=None):
        return await m.c.post(f"/api/online/return/{ref}", headers=h or m.ph)

    async def paid():
        rows = (await m.c.get("/api/fees/invoices", headers=m.admin, params={
            "student_id": m.ids["student_ids"][0]})).json()
        return next(r for r in rows if r["id"] == m.inv["id"])

    async def rows(model):
        async with m.ids["session_factory"]() as db:
            return (await db.execute(select(model).order_by(model.created_at))).scalars().all()

    async def seen():
        return (await m.c.get("/api/online", headers=m.admin)).json()

    m.begin, m.tell, m.back, m.paid, m.rows, m.seen = begin, tell, back, paid, rows, seen
    return m


async def test_a_payment_settles_to_the_school_and_is_recorded_once(shop):
    m = shop
    r = (await m.begin()).json()
    sent = m.bank.started[0]
    assert (sent["subaccount"], sent["bearer"], sent["currency"]) == (SUB, "subaccount", "NGN")
    assert sent["amount"] == m.inv["balance"] * 100

    m.bank.pays(r["reference"])
    for _ in range(3):      # Paystack repeats itself
        await m.tell("charge.success", {"reference": r["reference"]})
    back = (await m.back(r["reference"])).json()
    assert back["state"] == "paid" and back["receipt_number"].startswith("RCT-")
    assert (await m.paid())["status"] == "paid"
    assert len(await m.rows(Payment)) == 1
    row = (await m.seen())["payments"][0]
    assert row["fee"] == 150 and row["problem"] is None


async def test_the_message_is_never_believed_on_its_own(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    # a perfectly signed message, but Paystack itself says otherwise
    await m.tell("charge.success", {"reference": ref, "amount": 6000000})
    m.bank.pays(ref, status="abandoned")
    await m.tell("charge.success", {"reference": ref, "amount": 6000000})
    assert not await m.rows(Payment)
    assert (await m.back(ref)).json()["state"] == "waiting"
    m.bank.pays(ref, status="failed")
    assert (await m.back(ref)).json()["state"] == "failed"


async def test_signatures_old_and_new(shop, monkeypatch):
    m = shop
    raw = b'{"event":"x","data":{}}'
    url = "/api/online/webhook"
    assert (await m.c.post(url, content=raw)).status_code == 401
    assert (await m.c.post(url, content=raw, headers={
        "x-paystack-signature": "0" * 128})).status_code == 401
    for bad in (b"[]", b"nonsense", b'{"event":"charge.success","data":"text"}'):
        sig = hmac.new(KEY.encode(), bad, hashlib.sha512).hexdigest()
        assert (await m.c.post(url, content=bad, headers={
            "x-paystack-signature": sig})).status_code == 400

    monkeypatch.setattr(settings, "PAYSTACK_WEBHOOK_SECRET", "whsec_abc")

    def new(t):
        h = hmac.new(b"whsec_abc", f"{t}.".encode() + raw, hashlib.sha512).hexdigest()
        return {"paystack-signature": f"t={t},v1=k1:{h}"}
    now = int(time.time())
    assert (await m.c.post(url, content=raw, headers=new(now))).status_code == 200
    assert (await m.c.post(url, content=raw, headers=new(now - 900))).status_code == 401


async def test_when_paystack_is_down_nothing_is_lost(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    m.bank.pays(ref)
    m.bank.down = True
    await m.tell("charge.success", {"reference": ref}, code=503)    # so it is sent again
    assert (await m.back(ref)).json()["state"] == "waiting"
    assert (await m.begin(500)).status_code == 503
    m.bank.down = False
    # no message ever comes again: the sweep finds it
    async with m.ids["session_factory"]() as db:
        for o in (await db.execute(select(OnlinePayment))).scalars():
            o.created_at -= timedelta(minutes=30)
        await db.commit()
        await online.sweep(db)
    assert (await m.paid())["status"] == "paid"


async def test_part_payment_limits_and_an_open_checkout_is_reused(shop):
    m = shop
    owed = m.inv["balance"]
    assert (await m.begin(owed + 1)).status_code == 422
    assert (await m.begin(50)).status_code == 422
    a, b = (await m.begin(20000)).json(), (await m.begin(20000)).json()
    assert a["reference"] == b["reference"]
    m.bank.pays(a["reference"])
    await m.back(a["reference"])
    inv = await m.paid()
    assert inv["paid"] == 20000 and inv["balance"] == owed - 20000


async def test_only_ones_own_bill(shop):
    m = shop
    other = await m.bill(1)
    r = await m.c.post(f"/api/online/pay/{other['id']}", headers=m.ph, json={})
    assert r.status_code == 403
    from app.core.security import hash_password
    from app.models.student import Student
    async with m.ids["session_factory"]() as db:
        u = User(school_id=m.ids["school_id"], email="stu@x.ng", role=Role.STUDENT,
                 hashed_password=hash_password("stud1234"), first_name="S", last_name="T")
        db.add(u)
        await db.flush()
        (await db.get(Student, m.ids["student_ids"][1])).user_id = u.id
        await db.commit()
    sh = await headers(m.c, "stu@x.ng", "stud1234")
    assert (await m.begin(h=sh)).status_code == 403
    r = await m.c.post(f"/api/online/pay/{other['id']}", headers=sh, json={})
    assert r.status_code == 200
    # and nobody else can look at that payment
    assert (await m.back(r.json()["reference"])).status_code == 404


async def test_paid_twice_is_kept_and_raised(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    await m.pay(m.inv, "TELLER-9", m.inv["balance"])     # at the bank, meanwhile
    m.bank.pays(ref)
    await m.tell("charge.success", {"reference": ref})
    row = (await m.seen())["payments"][0]
    assert "already paid" in row["problem"] and row["receipt_number"]
    url = f"/api/online/{row['id']}/handled"
    assert (await m.c.post(url, headers=m.admin, json={"note": "x"})).status_code == 422
    r = await m.c.post(url, headers=m.admin, json={"note": "Parent wants it for next term"})
    assert r.json()["handled"]["note"].startswith("Parent")
    assert (await m.c.post(url, headers=m.admin, json={"note": "again"})).status_code == 409


async def test_an_old_larger_checkout_is_raised(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]             # all 35,000
    await m.pay(m.inv, "TELLER-9", 5000)
    m.bank.pays(ref)
    await m.back(ref)
    assert (await m.paid())["balance"] == -5000
    assert "The extra NGN 5,000" in (await m.seen())["payments"][0]["problem"]


async def test_wrong_amount_currency_or_account_is_raised(shop):
    m = shop
    a = (await m.begin(10000)).json()["reference"]
    m.bank.pays(a, naira=9000)
    b = (await m.begin(11000)).json()["reference"]
    m.bank.pays(b, currency="USD")
    c = (await m.begin(12000)).json()["reference"]
    m.bank.pays(c, subaccount={})
    for ref in (a, b, c):
        await m.tell("charge.success", {"reference": ref})
    by = {r["reference"]: r["problem"] for r in (await m.seen())["payments"]}
    assert "9,000" in by[a] and "USD" in by[b] and "own account" in by[c]
    assert (await m.paid())["paid"] == 21000        # what really arrived in naira


async def test_money_with_no_checkout_waits_for_the_owner(shop):
    m = shop
    m.bank.pays("PSK-GHOST-1", naira=700)
    await m.tell("charge.success", {"reference": "PSK-GHOST-1"})
    # money for something else in the same Paystack business is left alone
    assert (await m.tell("charge.success", {"reference": "shop-55"}))["did"] == "not ours"
    assert not (await m.seen())["payments"]
    async with m.ids["session_factory"]() as db:
        await online.alert(db)
    assert m.mail == ["owner@fiyox.ng"]
    p = (await m.c.get("/api/online/platform", headers=m.owner)).json()
    assert [u["amount"] for u in p["unmatched"]] == [700]
    url = f"/api/online/{p['unmatched'][0]['id']}/handled"
    assert (await m.c.post(url, headers=m.admin, json={"note": "mine now"})).status_code == 404
    assert (await m.c.post(url, headers=m.owner,
                                json={"note": "Returned to payer"})).status_code == 200


async def test_refunds_in_part_and_whole(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    full = m.inv["balance"]
    m.bank.pays(ref)
    await m.back(ref)
    part = {"transaction_reference": ref, "refund_reference": "R1", "amount": "1000000"}
    await m.tell("refund.pending", part)
    assert (await m.paid())["balance"] == 0
    for _ in range(2):
        await m.tell("refund.processed", part)
    inv = await m.paid()
    assert inv["balance"] == 10000 and inv["status"] == "part_paid"
    # more than is left: only what is left leaves the bill, and it is raised
    await m.tell("refund.processed", {"transaction_reference": ref, "refund_reference": "R2",
                                      "amount": full * 100})
    assert (await m.paid())["paid"] == 0
    assert "more than" in (await m.seen())["payments"][0]["problem"]
    pays = await m.rows(Payment)
    assert [p.refund_of for p in pays[1:]] == [pays[0].id] * 2
    receipt = (await m.c.get(f"/api/receipts/{pays[0].receipt_code}")).json()
    assert receipt["refunded"] == full


async def test_a_refund_is_counted_once_whoever_says_so(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    m.bank.pays(ref)
    await m.back(ref)
    m.bank.refunds_to(ref, 700, status="pending")
    await m.c.post("/api/online/platform/compare", headers=m.owner)
    assert (await m.paid())["balance"] == 0             # not yet gone through

    # the message never came: the nightly check finds it
    m.bank.refunds[0]["status"] = "processed"
    m.bank.tx[ref]["status"] = "reversed"
    c = (await m.c.post("/api/online/platform/compare", headers=m.owner)).json()
    assert c["problems"] == 0 and (await m.paid())["balance"] == 700
    # then it does come, under another name, or with none
    for name in ("TRF_other", None):
        await m.tell("refund.processed", {"transaction_reference": ref, "amount": "70000",
                                          "refund_reference": name})
    assert (await m.paid())["balance"] == 700

    # the message first, before Paystack's own list shows it
    await m.tell("refund.processed", {"transaction_reference": ref, "amount": "30000",
                                      "refund_reference": None})
    assert (await m.paid())["balance"] == 1000
    m.bank.refunds_to(ref, 300)
    await m.c.post("/api/online/platform/compare", headers=m.owner)
    assert (await m.paid())["balance"] == 1000
    # a second one of the same size is a new refund
    m.bank.refunds_to(ref, 300)
    await m.tell("refund.processed", {"transaction_reference": ref, "amount": "30000"})
    assert (await m.paid())["balance"] == 1300
    assert (await m.seen())["payments"][0]["problem"] is None

    await m.tell("refund.needs-attention", {"transaction_reference": ref, "amount": "5000"})
    assert "bank account number" in (await m.seen())["payments"][0]["problem"]


async def test_a_dispute_is_raised_and_a_new_word_reopens_it(shop):
    m = shop
    ref = (await m.begin()).json()["reference"]
    m.bank.pays(ref)
    await m.back(ref)
    d = {"transaction": {"reference": ref}, "dueAt": "2026-12-30T10:00:00Z"}
    await m.tell("charge.dispute.create", d)
    row = (await m.seen())["payments"][0]
    assert "2026-12-30" in row["problem"]
    async with m.ids["session_factory"]() as db:
        assert [await online.alert(db), await online.alert(db)] == [1, 0]
    assert sorted(m.mail) == ["admin@gss-ikeja.ng", "bursar@x.ng", "chief@x.ng"]      # once each
    await m.c.post(f"/api/online/{row['id']}/handled", headers=m.admin,
                        json={"note": "Sent the receipt"})
    await m.tell("charge.dispute.remind", d)
    assert (await m.seen())["payments"][0]["handled"]       # the same news again
    await m.tell("charge.dispute.resolve", {**d, "resolution": "declined"})
    row = (await m.seen())["payments"][0]
    assert "declined" in row["problem"] and not row["handled"]


async def test_the_nightly_comparison(shop):
    m = shop
    good = (await m.begin(10000)).json()["reference"]
    missed = (await m.begin(20000)).json()["reference"]
    gone = (await m.begin(5000)).json()["reference"]
    for r in (good, missed, gone):
        m.bank.pays(r)
    await m.back(good)
    await m.back(gone)
    m.bank.tx[gone]["status"] = "reversed"          # taken back, and we were not told
    m.bank.pays("PSK-GHOST-2", naira=300)
    c = (await m.c.post("/api/online/platform/compare", headers=m.owner)).json()
    assert c["transactions"] == 3 and c["total"] == 30300 and c["problems"] == 2
    assert (await m.paid())["paid"] == 35000        # the missed one is now on the bill
    by = {r["reference"]: r["problem"] for r in (await m.seen())["payments"]}
    assert by[missed] is None and "reversed" in by[gone]


async def test_connecting_a_school(shop, monkeypatch):
    m = shop
    assert m.connection == {"name": "GSS IKEJA FEES", "bank": "Test Bank", "last4": "6789",
                            "mode": "test", "bearer": "subaccount", "usable": True}
    async with m.ids["session_factory"]() as db:
        s = await db.get(School, m.ids["school_id"])
        assert "0123456789" not in str(vars(s))     # the full number is not kept
    # only the platform owner
    for path in ("platform/look-up", f"platform/{m.ids['school_id']}/connect"):
        assert (await m.c.post(f"/api/online/{path}", headers=m.admin,
                                    json={"code": SUB})).status_code == 403
    assert (await m.c.get("/api/online/platform", headers=m.admin)).status_code == 403
    r = await m.c.post("/api/online/platform/look-up", headers=m.owner,
                            json={"code": "ACCT_unknown1"})
    assert r.status_code == 404
    m.bank.subs[SUB]["is_verified"] = False
    r = await m.c.post("/api/online/platform/look-up", headers=m.owner, json={"code": SUB})
    assert r.json()["verified"] is False

    # a test connection is worth nothing once the live key is in place
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", "sk_live_x")
    assert (await m.begin()).status_code == 400
    fees = (await m.c.get("/api/my/fees", headers=m.ph,
                               params={"term_id": m.ids["term_id"]})).json()
    assert fees[0]["can_pay_online"] is False
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", KEY)

    await m.c.post(f"/api/online/platform/{m.ids['school_id']}/disconnect", headers=m.owner)
    assert (await m.begin()).status_code == 400
    r = await m.c.patch("/api/schools/me", headers=m.admin,
                             json={"online_payments_enabled": True})
    assert r.status_code == 409


async def test_off_by_default_and_no_key(money):  # noqa: F811
    m = money
    await m.start()
    r = await m.c.patch("/api/schools/me", headers=m.admin,
                             json={"online_payments_enabled": True})
    assert r.status_code == 409 and "settlement account" in r.json()["detail"]
