"""The activity log says who did what, in words, to the people meant to see it."""
from tests.conftest import headers
from tests.test_payment_ledger import money  # noqa: F401  (fixture)
from app.core.security import hash_password
from app.models.school import Role, User


async def _principal(m):
    async with m.ids["session_factory"]() as db:
        db.add(User(school_id=m.ids["school_id"], email="p@x.ng", role=Role.PRINCIPAL,
                    hashed_password=hash_password("pass12345"),
                    first_name="Ngozi", last_name="Head"))
        await db.commit()
    return await headers(m.c, "p@x.ng", "pass12345")


async def _log(m, h, **params):
    r = await m.c.get("/api/audit-logs/activity", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_entries_read_like_sentences(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    pid = (await m.pay(inv, "TLR-1", 3500)).json()["payment_id"]
    await m.c.post(f"/api/fees/payments/{pid}/cancel", headers=m.admin,
                   json={"reason": "Typed 3,500 instead of 35,000"})
    cancelled, recorded = (await _log(m, m.admin, area="money"))["entries"][:2]
    assert (cancelled["who"], cancelled["did"], cancelled["thing"], cancelled["about"]) == (
        "Amaka Okoro", "cancelled", "payment", "Chinedu Eze")
    assert {"field": "reason", "old": None, "new": "Typed 3,500 instead of 35,000"} in cancelled["details"]
    assert (recorded["who"], recorded["did"]) == ("Bola Ade", "recorded")
    assert {"field": "amount", "old": None, "new": "₦3,500.00"} in recorded["details"]
    # no ids leak onto the screen
    assert not any(len(str(d["new"])) == 36 and "-" in str(d["new"])
                   for e in (cancelled, recorded) for d in e["details"])


async def test_pages_and_filters(money):  # noqa: F811
    m = await money.start()
    inv = await m.bill()
    for n in range(5):
        await m.pay(inv, f"TLR-{n}{n}", 100)
    first = await _log(m, m.admin, area="money", limit=3)
    second = await _log(m, m.admin, area="money", limit=3, before=first["next"])
    ids = [e["id"] for e in first["entries"] + second["entries"]]
    assert len(ids) == len(set(ids)) == 6

    people = (await m.c.get("/api/audit-logs/people", headers=m.admin)).json()
    bola = next(p["id"] for p in people if p["name"] == "Bola Ade")
    assert {e["who"] for e in (await _log(m, m.admin, user_id=bola))["entries"]} == {"Bola Ade"}
    assert (await _log(m, m.admin, end="2020-01-01"))["entries"] == []


async def test_the_principal_does_not_see_salaries(money):  # noqa: F811
    m = await money.start()
    await m.c.put("/api/finance/salaries", headers=m.bursar, json={
        "staff_user_id": m.ids["teacher_id"], "gross": 90000})
    p = await _principal(m)
    seen = await _log(m, m.admin, area="payroll")
    assert seen["entries"][0]["about"] == "Tunde Bello"
    assert (await _log(m, p, area="payroll"))["entries"] == []
    assert (await _log(m, p, area="money"))["entries"]
    raw = (await m.c.get("/api/audit-logs", headers=p, params={"limit": 200})).json()
    assert "salary_structures" not in {r["table"] for r in raw}
    assert (await m.c.get("/api/audit-logs/activity", headers=m.bursar)).status_code == 403


async def test_owner_actions_say_fiyox_support(money):  # noqa: F811
    m = await money.start()
    owner = await headers(m.c, "owner@fiyox.ng", "owner123")
    token = (await m.c.post(f"/api/schools/{m.ids['school_id']}/impersonate",
                            headers=owner)).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    await m.c.post("/api/fees/categories", headers=h, json={"name": "PTA"})
    assert (await _log(m, m.admin))["entries"][0]["who"] == "Fiyox support"
