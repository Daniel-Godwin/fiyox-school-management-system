"""Public demo requests from the landing page, and the owner's view of them."""
from app.api.routes import demo
from app.models.notifications import MessageStatus
from app.services import notify
from tests.conftest import headers


async def _super(client, ids):
    # the platform owner is already seeded by the test fixture
    return await headers(client, "owner@fiyox.ng", "owner123")


async def test_anyone_can_submit_a_demo_request(ctx):
    client, ids = ctx
    # no auth header at all — the landing page is public
    r = await client.post("/api/demo-requests", json={
        "school_name": "Hilltop Academy", "contact_name": "Mrs Bello",
        "email": "principal@hilltop.ng", "phone": "08030000000",
        "message": "We have about 300 students."})
    assert r.status_code == 201
    assert r.json()["received"] is True


async def test_bad_submissions_are_rejected(ctx):
    client, ids = ctx
    # missing required fields / bad email
    assert (await client.post("/api/demo-requests", json={
        "school_name": "X", "contact_name": "Y", "email": "not-an-email"})).status_code == 422


async def test_only_the_platform_owner_sees_requests(ctx):
    client, ids = ctx
    sh = await _super(client, ids)
    await client.post("/api/demo-requests", json={
        "school_name": "Hilltop Academy", "contact_name": "Mrs Bello",
        "email": "principal@hilltop.ng"})

    # a school admin cannot see the platform's demo requests
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    assert (await client.get("/api/demo-requests", headers=ah)).status_code == 403

    # the owner sees it, newest first, and the email is normalised
    rows = (await client.get("/api/demo-requests", headers=sh)).json()
    assert len(rows) == 1
    assert rows[0]["school_name"] == "Hilltop Academy"
    assert rows[0]["email"] == "principal@hilltop.ng"
    assert rows[0]["handled"] is False

    # the owner can mark it handled
    rid = rows[0]["id"]
    done = (await client.patch(f"/api/demo-requests/{rid}?handled=true", headers=sh)).json()
    assert done["handled"] is True


# ---------- confirmation email to the school ----------

class _Outbox:
    name = "resend"

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send_email(self, to, subject, body):
        self.sent.append((to, subject, body))
        return (MessageStatus.FAILED, None, "down") if self.fail else (MessageStatus.SENT, "id", None)


def _use(monkeypatch, box):
    monkeypatch.setattr(notify, "get_email_provider", lambda: box)
    return box


def _form(**over):
    return {"school_name": "Hilltop Academy", "contact_name": "Mrs Bello",
            "email": "Principal@Hilltop.ng", **over}


async def test_school_gets_one_confirmation_email(ctx, monkeypatch):
    client, _ = ctx
    box = _use(monkeypatch, _Outbox())
    r = await client.post("/api/demo-requests", json=_form())
    assert r.status_code == 201 and r.json()["confirmation_email"] is True
    to, subject, body = box.sent[0]
    assert to == "principal@hilltop.ng"
    assert "Dear Mrs Bello" in body and "Hilltop Academy" in body

    # asking again the same day is recorded, but does not email them again
    r = await client.post("/api/demo-requests", json=_form())
    assert r.status_code == 201 and r.json()["confirmation_email"] is False
    assert len(box.sent) == 1


async def test_request_survives_a_mail_failure(ctx, monkeypatch):
    client, ids = ctx
    _use(monkeypatch, _Outbox(fail=True))
    assert (await client.post("/api/demo-requests", json=_form())).status_code == 201
    rows = (await client.get("/api/demo-requests", headers=await _super(client, ids))).json()
    assert len(rows) == 1


async def test_no_email_is_promised_when_mail_is_not_set_up(ctx):
    client, _ = ctx
    r = await client.post("/api/demo-requests", json=_form())
    assert r.json()["confirmation_email"] is False


async def test_the_form_cannot_relay_strangers_text(ctx, monkeypatch):
    client, _ = ctx
    box = _use(monkeypatch, _Outbox())
    await client.post("/api/demo-requests", json=_form(
        school_name="Win cash at evil.com now", contact_name="Visit https://evil.com",
        message="Buy now evil.com"))
    body = box.sent[0][2]
    assert "evil" not in body and "Buy" not in body
    assert body.startswith("Hello,") and "your school" in body


async def test_confirmations_are_capped_per_hour(ctx, monkeypatch):
    client, _ = ctx
    box = _use(monkeypatch, _Outbox())
    monkeypatch.setattr(demo, "CONFIRM_MAX_PER_HOUR", 2)
    for i in range(4):
        r = await client.post("/api/demo-requests", json=_form(email=f"head{i}@school.ng"))
        assert r.status_code == 201
    assert len(box.sent) == 2


def test_ordinary_nigerian_names_are_kept():
    for n in ("St. Mary's College, Yola", "Mrs. O. Bello-Ahmed", "Government Day Secondary School (GDSS) 2",
              "Kings & Queens Int'l School", "Adébáyọ̀ Olú"):
        assert demo._safe_name(n) == n, n
    assert demo._safe_name("Dr.Bello") == "Dr. Bello"
