"""Agreed once, taken off every new bill, until it ends or is stopped."""
from datetime import date

from sqlalchemy import select

from app.models.scholarships import Scholarship
from tests.test_activity_log import _principal
from tests.test_due_dates import day
from tests.test_left_and_older_debts import leave
from tests.test_payment_ledger import money  # noqa: F401


async def award(m, n=0, who=None, reason="Best in entrance exam", **what):
    what = {"ends_on": day(300), **what}
    return await m.c.post("/api/approvals", headers=who or m.bursar, json={
        "kind": "scholarship", "record_id": m.ids["student_ids"][n], "reason": reason,
        "scholarship": what})


async def given(m, n=0, **what):
    r = await award(m, n, **what)
    assert r.status_code == 201, r.text
    r = await m.approve(r.json()["id"])
    assert r.status_code == 200, r.text
    return r.json()


async def listed(m):
    return (await m.c.get("/api/scholarships", headers=m.bursar)).json()


async def test_every_new_bill_carries_it(money):  # noqa: F811
    m = await money.start()                     # 35,000 each this term
    asked = (await award(m, 0, percent=40)).json()
    assert asked["label"] == "40% off each bill"
    assert "This term's bill does not change" in asked["facts"]
    assert (await listed(m))["current"] == []           # nothing until approved
    assert (await m.approve(asked["id"], m.admin)).status_code == 403
    assert (await m.approve(asked["id"], await _principal(m))).status_code == 200
    await given(m, 1, amount=50000)                     # more than the bill
    assert (await m.bill())["discount"] == 0            # bills already issued stay

    t2 = await m.next_term()
    r = await m.generate(t2)
    assert r["on_scholarship"] == 2
    a, b, c = [await m.bill(i, t2) for i in (0, 1, 2)]
    assert (a["amount"], a["discount"], a["balance"], a["scholarship"]) == (35000, 14000, 21000, True)
    assert (b["discount"], b["balance"], b["status"]) == (35000, 0, "paid")
    assert (c["discount"], c["scholarship"]) == (0, False)

    now = {s["name"]: s for s in (await listed(m))["current"]}
    first = now["Chinedu Eze"]
    assert (first["worth"], first["given"], first["bills"], first["asked_by"]) == (
        "40% off each bill", 14000, 1, "Bola Ade")

    # it follows a re-issued bill
    fee = (await m.c.get("/api/fees/structures", headers=m.admin, params={"term_id": t2})).json()[0]
    await m.c.patch(f"/api/fees/structures/{fee['id']}", headers=m.admin, json={"amount": 40000})
    await m.c.post("/api/fees/invoices/reissue", headers=m.admin, json={
        "term_id": t2, "class_id": fee["class_id"]})
    a = await m.bill(0, t2)
    assert (a["amount"], a["discount"], a["balance"]) == (40000, 16000, 24000)

    # a discount agreed for one bill by itself takes over on that bill
    d = (await m.ask("discount", a["id"], "Extra hardship", 30000)).json()
    await m.approve(d["id"])
    a = await m.bill(0, t2)
    assert (a["discount"], a["scholarship"]) == (30000, False)

    f = (await m.c.get("/api/daily", headers=m.chief)).json()
    assert {x["label"] for x in f["scholarships"]} == {"40% off each bill", "NGN 50,000.00 off each bill"}
    assert f["cancelled"] == []
    log = (await m.c.get("/api/audit-logs/activity", headers=m.admin)).json()["entries"]
    assert any((e["did"], e["thing"], e["about"]) == ("approved", "scholarship", "Chinedu Eze")
               for e in log)


async def test_this_terms_bill_when_asked(money):  # noqa: F811
    from app.models.academics import Term
    m = await money.start()
    async with m.ids["session_factory"]() as db:
        (await db.get(Term, m.ids["term_id"])).is_current = True
        await db.commit()
    inv = await m.bill()
    await m.pay(inv, "TLR-1", 20000)
    a = (await award(m, 0, percent=50, this_term=True)).json()
    assert any("17,500.00 comes off" in x and "2,500.00 already paid is kept as credit" in x
               for x in a["facts"]), a["facts"]
    await m.approve(a["id"])
    b = await m.bill()
    assert (b["discount"], b["balance"], b["status"], b["scholarship"]) == (17500, -2500, "paid", True)
    assert (await listed(m))["this_term"] == 17500

    # a bigger discount already agreed is not taken away
    d = (await m.ask("discount", (await m.bill(1))["id"], "Staff child", 30000)).json()
    await m.approve(d["id"])
    await given(m, 1, percent=10, this_term=True)
    assert (await m.bill(1))["discount"] == 30000


async def test_it_ends_is_stopped_or_replaced(money):  # noqa: F811
    m = await money.start()
    await given(m, 0, percent=50)
    await given(m, 1, percent=50)
    await given(m, 2, percent=50)
    await given(m, 2, percent=100, reason="Now a full scholarship")
    async with m.ids["session_factory"]() as db:        # the first one's day has passed
        s = (await db.execute(select(Scholarship).where(
            Scholarship.student_id == m.ids["student_ids"][0]))).scalar_one()
        s.ends_on = date.fromisoformat(day(-1))
        await db.commit()
    second = next(s for s in (await listed(m))["current"] if s["student_id"] == m.ids["student_ids"][1])
    url = f"/api/scholarships/{second['id']}/stop"
    for who in (m.admin, m.bursar):
        assert (await m.c.post(url, headers=who, json={"reason": "Poor results"})).status_code == 403
    r = await m.c.post(url, headers=m.chief, json={"reason": "Poor results"})
    assert r.status_code == 200 and [s["worth"] for s in r.json()["current"]] == ["100% off each bill"]
    assert (await m.c.post(url, headers=m.chief, json={"reason": "Poor results"})).status_code == 409
    ended = {s["ended"].split(" on ")[0] for s in r.json()["past"]}
    assert ended == {"Ended", "Stopped by Chief Obi"} and len(r.json()["past"]) == 3

    t2 = await m.next_term()
    await m.generate(t2)
    assert [(await m.bill(i, t2))["discount"] for i in range(3)] == [0, 0, 35000]
    assert (await given(m, 0, percent=20))["decision"] == "approved"    # may start again


async def test_what_is_refused(money):  # noqa: F811
    m = await money.start()
    for bad in ({}, {"percent": 10, "amount": 500}, {"percent": 0}, {"percent": 101},
                {"amount": 0}, {"percent": 10, "ends_on": day(-1)},
                {"percent": 10, "ends_on": day(4000)}):
        assert (await award(m, 0, **bad)).status_code == 422, bad
    assert (await award(m, 0, percent=10)).status_code == 201
    assert (await award(m, 0, percent=20)).status_code == 409           # one at a time
    assert (await award(m, 1, who=m.chief, percent=20)).status_code == 403
    waiting = (await m.waiting())[0]
    await leave(m, 0)
    assert (await m.approve(waiting["id"])).status_code == 409          # gone since
    assert (await award(m, 0, percent=10)).status_code == 409
    r = await m.c.post("/api/approvals", headers=m.bursar, json={
        "kind": "scholarship", "record_id": "nobody", "reason": "Orphan",
        "scholarship": {"percent": 10, "ends_on": day(30)}})
    assert r.status_code == 404
