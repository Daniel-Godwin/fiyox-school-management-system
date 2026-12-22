"""Character (affective) and skills (psychomotor) ratings survive a recompute.

They are entered by hand and not derived from scores, so recomputing a term's
results must carry them over — otherwise the report card silently loses them
until they are re-rated.
"""
from tests.conftest import headers
from tests.test_result_approval import _computed


async def _set_traits(ids):
    async with ids["session_factory"]() as db:
        from app.models.school import School
        s = await db.get(School, ids["school_id"])
        s.affective_traits = ["Punctuality", "Neatness"]
        s.psychomotor_traits = ["Handwriting", "Sports"]
        await db.commit()


async def test_ratings_persist_across_recompute(ctx):
    client, ids = ctx
    await _set_traits(ids)
    admin = await _computed(client, ids, gate=False)   # scores entered + computed
    sid = ids["student_ids"][0]

    await client.post("/api/results/affective", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "ratings": {sid: {"Punctuality": 5, "Neatness": 4}}})
    await client.post("/api/results/psychomotor", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"],
        "ratings": {sid: {"Handwriting": 4, "Sports": 5}}})

    # "some changes" -> recompute the whole arm
    r = await client.post("/api/results/compute", headers=admin, json={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})
    assert r.status_code == 200

    aff = (await client.get("/api/results/affective", headers=admin, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()
    psy = (await client.get("/api/results/psychomotor", headers=admin, params={
        "arm_id": ids["arm_id"], "term_id": ids["term_id"]})).json()

    a_row = next(x for x in aff["students"] if x["student_id"] == sid)
    p_row = next(x for x in psy["students"] if x["student_id"] == sid)
    assert a_row["ratings"] == {"Punctuality": 5, "Neatness": 4}
    assert p_row["ratings"] == {"Handwriting": 4, "Sports": 5}
