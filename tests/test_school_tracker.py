"""The owner's record of each school: progress, notes, checklist and deletion."""
from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import AuditLog, DemoRequest
from tests.conftest import headers

URL = "/api/demo-requests"
DAY = date.today() - timedelta(days=2)
iso = lambda days: (DAY + timedelta(days=days)).isoformat()


async def _start(ctx, **over):
    client, ids = ctx
    sh = await headers(client, "owner@fiyox.ng", "owner123")
    r = await client.post(f"{URL}/add", headers=sh, json={
        "school_name": "Hilltop Academy", "contact_name": "Mrs Bello", **over})
    assert r.status_code == 201
    return client, ids, sh, r.json()


async def test_a_school_moves_from_new_to_permanent(ctx):
    client, _, sh, row = await _start(ctx)
    assert row["stage"] == "new" and row["email"] == "" and row["checklist"] == []
    url = f"{URL}/{row['id']}/progress"

    body = {"handled": True, "contacted_on": iso(-30)}
    steps = [({}, "contacted"), ({"training_on": iso(20)}, "training"),
             ({"training_done_on": iso(-9)}, "training"),
             ({"pilot_started_on": iso(-8), "pilot_ends_on": iso(60)}, "pilot"),
             ({"terms_agreed_on": iso(-1), "permanent_on": iso(0)}, "permanent")]
    for more, stage in steps:
        body |= more
        r = await client.put(url, headers=sh, json=body)
        assert r.status_code == 200 and r.json()["stage"] == stage, r.text
    saved = (await client.get(URL, headers=sh)).json()[0]
    assert saved["pilot_ends_on"] == iso(60) and saved["training_done_on"] == iso(-9)


async def test_dates_that_cannot_be_right_are_refused(ctx):
    client, _, sh, row = await _start(ctx)
    url = f"{URL}/{row['id']}/progress"
    for body, word in (
        ({"contacted_on": iso(9)}, "future"),
        ({"pilot_ends_on": iso(9)}, "starts first"),
        ({"pilot_started_on": iso(9), "pilot_ends_on": iso(1)}, "before it starts"),
        ({"permanent_on": iso(0), "terms_agreed_on": iso(0)}, "after its pilot"),
        ({"permanent_on": iso(0), "pilot_started_on": iso(-9)}, "terms"),
        ({"permanent_on": iso(-9), "pilot_started_on": iso(-3), "terms_agreed_on": iso(-3)}, "before the pilot"),
    ):
        r = await client.put(url, headers=sh, json=body)
        assert r.status_code == 400 and word in r.json()["detail"], r.text
    assert (await client.get(URL, headers=sh)).json()[0]["stage"] == "new"


async def test_a_later_step_counts_as_contacted(ctx):
    client, _, sh, row = await _start(ctx)
    r = await client.put(f"{URL}/{row['id']}/progress", headers=sh, json={"training_on": iso(9)})
    assert r.json()["handled"] is True
    # and the quick button cannot undo it
    assert (await client.patch(f"{URL}/{row['id']}?handled=false", headers=sh)).status_code == 409


async def test_quick_button_records_the_day(ctx):
    client, _, sh, row = await _start(ctx)
    done = (await client.patch(f"{URL}/{row['id']}?handled=true", headers=sh)).json()
    assert done["stage"] == "contacted" and done["contacted_on"]
    back = (await client.patch(f"{URL}/{row['id']}?handled=false", headers=sh)).json()
    assert back["stage"] == "new" and back["contacted_on"] is None


async def test_notes_and_checklist_are_kept(ctx):
    client, _, sh, row = await _start(ctx)
    r = await client.put(f"{URL}/{row['id']}/progress", headers=sh, json={
        "notes": "  Wants fees in three parts.  ",
        "checklist": [{"text": "Agreement signed", "done": True}, {"text": "   "}, {"text": "Crest received"}]})
    assert r.json()["notes"] == "Wants fees in three parts."
    assert r.json()["checklist"] == [{"text": "Agreement signed", "done": True},
                                     {"text": "Crest received", "done": False}]
    assert r.json()["stage"] == "new"       # writing a note is not contact


async def test_one_fiyox_account_links_to_one_school(ctx):
    client, ids, sh, row = await _start(ctx)
    link = {"school_id": ids["school_id"]}
    assert (await client.put(f"{URL}/{row['id']}/progress", headers=sh, json=link)).status_code == 200
    # saving it again is fine; a second school cannot take it
    assert (await client.put(f"{URL}/{row['id']}/progress", headers=sh, json=link)).status_code == 200
    _, _, _, other = await _start(ctx, school_name="Other")
    r = await client.put(f"{URL}/{other['id']}/progress", headers=sh, json=link)
    assert r.status_code == 409 and "Hilltop" in r.json()["detail"]
    assert (await client.put(f"{URL}/{other['id']}/progress", headers=sh,
                             json={"school_id": "nope"})).status_code == 404


async def test_deleting_removes_only_what_was_chosen(ctx):
    client, ids, sh, a = await _start(ctx)
    _, _, _, b = await _start(ctx, school_name="Keep This", email="keep@school.ng")
    await client.put(f"{URL}/{a['id']}/progress", headers=sh, json={"school_id": ids["school_id"]})
    r = await client.post(f"{URL}/delete", headers=sh, json={"ids": [a["id"], "not-there"]})
    assert r.json() == {"deleted": 1}
    assert [x["id"] for x in (await client.get(URL, headers=sh)).json()] == [b["id"]]
    async with ids["session_factory"]() as db:
        assert (await db.execute(select(func.count()).select_from(DemoRequest))).scalar_one() == 1
        log = (await db.execute(select(AuditLog).where(
            AuditLog.table_name == "demo_requests"))).scalars().one()
        assert log.changes == {"school": "Hilltop Academy", "stage": "new"}   # no person in it
    # the school's own account is untouched
    assert ids["school_id"] in [s["id"] for s in (await client.get("/api/schools", headers=sh)).json()]


async def test_nobody_else_can_touch_the_tracker(ctx):
    client, _, sh, row = await _start(ctx)
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    for h, code in ((ah, 403), ({}, 401)):
        assert (await client.post(f"{URL}/add", headers=h, json={"school_name": "Ab", "contact_name": "Cd"})).status_code == code
        assert (await client.put(f"{URL}/{row['id']}/progress", headers=h, json={})).status_code == code
        assert (await client.post(f"{URL}/delete", headers=h, json={"ids": [row["id"]]})).status_code == code
        assert (await client.patch(f"{URL}/{row['id']}", headers=h)).status_code == code
    assert len((await client.get(URL, headers=sh)).json()) == 1
