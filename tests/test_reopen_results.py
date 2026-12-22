"""Reopen-for-revision: the controlled, admin/principal-only unlock of
already-approved or published results.

Approved/published results are immutable to teachers (the score-entry lock);
this is the single audited exception, requiring a reason, that returns them to
an editable state and unpublishes them until re-approved.
"""
from tests.conftest import headers
from tests.test_result_approval import _computed


async def _approve(client, ids, admin):
    await client.post("/api/results/submit", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    await client.post("/api/results/approve", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})


async def _reopen(client, ids, admin, reason="Add Further Maths scores"):
    return await client.post(
        "/api/results/reopen", headers=admin,
        params={"arm_id": ids["arm_id"], "term_id": ids["term_id"]},
        json={"form_teacher_comment": reason})


async def test_locked_teacher_can_save_after_reopen(ctx):
    client, ids = ctx
    admin = await _computed(client, ids)   # gate on, scores entered, computed (draft)
    await _approve(client, ids, admin)     # -> approved (locks teachers)

    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    sid, comp = ids["student_ids"][0], ids["component_ids"][0]
    payload = {"subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
               "term_id": ids["term_id"], "rows": [{"student_id": sid, "scores": {comp: 9}}]}

    locked = (await client.post("/api/scores", headers=th, json=payload)).json()
    assert locked["scores_written"] == 0 and locked.get("locked_skipped", 0) >= 1

    ro = await _reopen(client, ids, admin)
    assert ro.status_code == 200 and ro.json()["reopened"] >= 1

    after = (await client.post("/api/scores", headers=th, json=payload)).json()
    assert after["scores_written"] == 1


async def test_reopen_requires_a_reason(ctx):
    client, ids = ctx
    admin = await _computed(client, ids)
    await _approve(client, ids, admin)
    r = await _reopen(client, ids, admin, reason="   ")
    assert r.status_code == 400


async def test_reopen_nothing_approved_is_a_clean_400(ctx):
    client, ids = ctx
    admin = await _computed(client, ids)   # still draft, never approved
    r = await _reopen(client, ids, admin)
    assert r.status_code == 400


async def test_reopen_unpublishes_from_parents(ctx):
    client, ids = ctx
    admin = await _computed(client, ids)
    await _approve(client, ids, admin)
    await client.post("/api/results/publish", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    rows = (await client.get("/api/results", headers=admin, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert any(r["is_published"] for r in rows)

    await _reopen(client, ids, admin, reason="Correcting a transposed mark")
    rows2 = (await client.get("/api/results", headers=admin, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    assert all(not r["is_published"] for r in rows2)
    assert all(r["approval_status"] == "rejected" for r in rows2)


async def test_teacher_cannot_reopen(ctx):
    client, ids = ctx
    admin = await _computed(client, ids)
    await _approve(client, ids, admin)
    th = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    r = await _reopen(client, ids, th)
    assert r.status_code == 403
