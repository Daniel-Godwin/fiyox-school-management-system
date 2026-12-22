"""Score entry robustness:

- a stale/invalid id from the offline-cached grid fails cleanly (400), never a
  Postgres foreign-key 500 (which SQLite without FK enforcement used to hide);
- a manual score overrides a CBT-written one (same ScoreEntry cell).
"""
from tests.conftest import headers
from app.models.results import ScoreEntry


async def test_fully_stale_sheet_is_a_clean_400(ctx):
    client, ids = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    sid = ids["student_ids"][0]
    r = await client.post("/api/scores", headers=h, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": sid, "scores": {"comp-STALE": 5}}]})
    assert r.status_code == 400
    assert "out of date" in r.json()["detail"].lower()


async def test_stale_class_is_a_clean_400(ctx):
    client, ids = ctx
    h = await headers(client, "admin@gss-ikeja.ng", "admin123")
    sid = ids["student_ids"][0]
    good = ids["component_ids"][0]
    r = await client.post("/api/scores", headers=h, json={
        "subject_id": ids["subject_id"], "arm_id": "arm-GONE",
        "term_id": ids["term_id"],
        "rows": [{"student_id": sid, "scores": {good: 5}}]})
    assert r.status_code == 400


async def test_mixed_stale_and_valid_saves_valid_only(ctx):
    client, ids = ctx
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    sid = ids["student_ids"][0]
    good = ids["component_ids"][0]
    r = await client.post("/api/scores", headers=h, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": sid, "scores": {good: 7, "comp-STALE": 9}}]})
    assert r.status_code == 200
    body = r.json()
    assert body["scores_written"] == 1
    assert body.get("stale_skipped") == 1


async def test_manual_entry_overrides_cbt_score(ctx):
    client, ids = ctx
    sid = ids["student_ids"][0]
    exam = ids["component_ids"][3]  # Exam column
    # simulate a CBT sitting writing the Exam cell
    async with ids["session_factory"]() as s:
        s.add(ScoreEntry(school_id=ids["school_id"], student_id=sid,
                         subject_id=ids["subject_id"], arm_id=ids["arm_id"],
                         term_id=ids["term_id"], component_id=exam, score=50.0))
        await s.commit()
    # teacher manually corrects it -> overrides the same cell
    h = await headers(client, "teacher@gss-ikeja.ng", "teach123")
    r = await client.post("/api/scores", headers=h, json={
        "subject_id": ids["subject_id"], "arm_id": ids["arm_id"],
        "term_id": ids["term_id"],
        "rows": [{"student_id": sid, "scores": {exam: 65}}]})
    assert r.status_code == 200
    g = (await client.get("/api/scores", headers=h, params={
        "arm_id": ids["arm_id"], "subject_id": ids["subject_id"],
        "term_id": ids["term_id"]})).json()
    row = next(x for x in g if x["component_id"] == exam)
    assert row["score"] == 65
