"""AI report card comments are switched on per school, by the platform owner only.

Drafting a comment with AI sends a pupil's first name and results to an outside
company. The promise to schools is that this never happens without their written
agreement, so with the switch off nothing may leave Fiyox, even when the
server has an API key.
"""
import json

import pytest

from app.services import ai as ai_svc
from tests.conftest import headers
from tests.test_ai import _computed


@pytest.fixture
def ai_calls(monkeypatch):
    """A configured API key and a fake AI company that records what it is sent."""
    calls = []

    class _Response:
        status_code = 200

        def json(self):
            return {"content": [{"type": "text", "text": json.dumps(
                {"form_teacher": "AI teacher comment.", "principal": "AI principal."})}]}

    class _Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            calls.append(kw["json"])
            return _Response()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(ai_svc.httpx, "AsyncClient", _Client)
    return calls


async def _regenerate(client, h, ids):
    return (await client.post("/api/ai/comments/regenerate", headers=h, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()


async def _switch(client, h, school_id, enabled):
    return await client.patch(f"/api/schools/{school_id}/ai-comments",
                              headers=h, json={"enabled": enabled})


async def test_off_by_default_and_nothing_is_sent(ctx, ai_calls):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    await _computed(client, ah, ids)

    status = (await client.get("/api/ai/status", headers=ah)).json()
    assert status["school_enabled"] is False
    assert "off for this school" in status["message"]

    res = await _regenerate(client, ah, ids)
    assert res["ai_written"] == 0 and res["rules_written"] == 3
    assert "off for this school" in res["note"]
    assert ai_calls == []


async def test_owner_switches_it_on_and_off_again(ctx, ai_calls):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    sh = await headers(client, "owner@fiyox.ng", "owner123")
    await _computed(client, ah, ids)

    r = await _switch(client, sh, ids["school_id"], True)
    assert r.status_code == 200 and r.json()["ai_comments_enabled"] is True
    estate = (await client.get("/api/schools", headers=sh)).json()
    assert next(s for s in estate if s["id"] == ids["school_id"])["ai_comments_enabled"] is True
    assert (await client.get("/api/ai/status", headers=ah)).json()["school_enabled"] is True

    assert (await _regenerate(client, ah, ids))["ai_written"] == 3
    assert len(ai_calls) == 3

    # first name only: no surname or admission number leaves Fiyox
    sent = json.dumps(ai_calls)
    assert "Chinedu" in sent
    assert "Eze" not in sent and "GSS/25" not in sent

    await _switch(client, sh, ids["school_id"], False)
    assert (await _regenerate(client, ah, ids))["ai_written"] == 0
    assert len(ai_calls) == 3

    # both changes are on the school's own audit trail
    logs = (await client.get("/api/audit-logs", headers=ah,
                             params={"table_name": "schools"})).json()
    changes = [log["changes"]["ai_comments_enabled"]["new"] for log in logs
               if "ai_comments_enabled" in (log["changes"] or {})]
    assert sorted(changes) == [False, True]


async def test_a_school_cannot_switch_it_on_itself(ctx, ai_calls):
    client, ids = ctx
    ah = await headers(client, "admin@gss-ikeja.ng", "admin123")
    sh = await headers(client, "owner@fiyox.ng", "owner123")

    assert (await _switch(client, ah, ids["school_id"], True)).status_code == 403
    # nor through the ordinary school settings
    await client.patch("/api/schools/me", headers=ah, json={"ai_comments_enabled": True})
    # nor while the owner is using "Open as admin"
    token = (await client.post(f"/api/schools/{ids['school_id']}/impersonate",
                               headers=sh)).json()["access_token"]
    assert (await _switch(client, {"Authorization": f"Bearer {token}"},
                          ids["school_id"], True)).status_code == 403

    assert (await client.get("/api/ai/status", headers=ah)).json()["school_enabled"] is False


async def test_switching_on_one_school_leaves_others_off(ctx):
    client, ids = ctx
    sh = await headers(client, "owner@fiyox.ng", "owner123")
    await client.post("/api/schools", headers=sh, json={
        "name": "Second School", "slug": "second-school",
        "admin_email": "admin@second.ng", "admin_password": "start1234",
        "admin_first_name": "S", "admin_last_name": "S"})
    await _switch(client, sh, ids["school_id"], True)

    estate = {s["slug"]: s["ai_comments_enabled"]
              for s in (await client.get("/api/schools", headers=sh)).json()}
    assert estate == {"gss-ikeja": True, "second-school": False}
    assert (await _switch(client, sh, "no-such-school", True)).status_code == 404
