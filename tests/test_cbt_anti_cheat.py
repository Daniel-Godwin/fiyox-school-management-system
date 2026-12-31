"""CBT release 3: copying, leaving and a second device, counted by the server."""
import uuid

from sqlalchemy import func, select

from app.models.audit import AuditLog
from app.models.cbt import CBTAttempt, CBTViolation
from tests.test_cbt import _add_questions, _make_exam, _student_login, _teacher


async def _watched(client, ids, hdr, **more):
    exam = await _make_exam(client, ids, hdr, **{"proctored": True, **more})
    q = await _add_questions(client, hdr, exam)
    assert (await client.post(f"/api/cbt/exams/{exam}/publish", headers=hdr)).status_code == 200
    return exam, q


async def saw(client, hdr, aid, kind, n=1, ago=0, ids=None):
    events = [{"id": (ids or [str(uuid.uuid4()) for _ in range(n)])[i], "kind": kind, "ago": ago}
              for i in range(n)]
    r = await client.post(f"/api/cbt/attempts/{aid}/events", headers=hdr, json={"events": events})
    assert r.status_code == 200, r.text
    return r.json()


async def _sitting(client, ids, idx=0, **more):
    th = await _teacher(client)
    exam, q = await _watched(client, ids, th, **more)
    sh = {**await _student_login(client, ids, idx), "X-Fiyox-Device": "phone-one"}
    r = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    return th, exam, q, sh, r["attempt_id"]


async def _row(ids, aid):
    async with ids["session_factory"]() as db:
        return await db.get(CBTAttempt, aid)


async def test_copying_warns_twice_and_submits_on_the_third(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {q["single"]: "b"}})
    r = await saw(client, sh, a, "paste")
    assert (r["copies"], r["limit"], r["ended"]) == (1, 3, False)
    r = await saw(client, sh, a, "screenshot")          # one shared count
    assert r["copies"] == 2 and not r["ended"]
    r = await saw(client, sh, a, "print")
    assert r["copies"] == 3 and r["ended"]
    row = await _row(ids, a)
    assert (row.status, row.ended_by, row.auto_submitted, row.score) == ("submitted", "rules", True, 2)
    assert (await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                              json={"answers": {}})).status_code == 409


async def test_leaving_warns_twice_and_locks_on_the_third(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    for n in (1, 2):
        r = await saw(client, sh, a, "tab_switch")
        assert r["leaves"] == n and not r["locked"]
    r = await saw(client, sh, a, "blur")
    assert r["locked"] and not r["ended"]
    # it stays locked after a refresh, and more leaving is written down, not counted
    again = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()
    assert again["watch"]["locked"] is True
    assert (await saw(client, sh, a, "tab_switch"))["leaves"] == 3
    mon = (await client.get(f"/api/cbt/exams/{exam}/monitor", headers=th)).json()
    assert mon["counts"]["locked"] == 1
    # only the teacher opens it
    assert (await client.post(f"/api/cbt/attempts/{a}/unlock", headers=sh)).status_code == 403
    assert (await client.post(f"/api/cbt/attempts/{a}/unlock", headers=th)).status_code == 200
    beat = (await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {}})).json()
    assert beat["watch"]["locked"] is False and beat["watch"]["leaves"] == 0
    assert (await client.post(f"/api/cbt/attempts/{a}/unlock", headers=th)).status_code == 409
    async with ids["session_factory"]() as db:
        assert (await db.execute(select(func.count()).select_from(CBTViolation))).scalar() == 4
        assert (await db.execute(select(AuditLog).where(
            AuditLog.table_name == "cbt_attempts"))).scalars().first() is not None


async def test_a_second_device_never_opens_the_test(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    other = {**sh, "X-Fiyox-Device": "phone-two"}
    seen = (await client.get(f"/api/cbt/exams/{exam}/briefing", headers=other)).json()
    assert seen["elsewhere"] is True and seen["in_progress"] == a
    for n in range(1, 5):
        r = await client.post(f"/api/cbt/exams/{exam}/start", headers=other)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["code"] == "other_device" and "questions" not in r.text
        assert ("blocked" in d["message"]) is (n >= 3)
    for path in ("answer", "submit"):
        assert (await client.post(f"/api/cbt/attempts/{a}/{path}", headers=other,
                                  json={"answers": {}})).status_code == 409
    # the first device goes on, and is told
    beat = await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh,
                             json={"answers": {q["single"]: "b"}})
    assert beat.status_code == 200 and beat.json()["watch"]["devices"] == 3
    assert not beat.json()["watch"]["locked"]
    # the teacher allows it, for a phone that died: then the first one is out
    assert (await client.post(f"/api/cbt/attempts/{a}/allow-device", headers=th)).status_code == 200
    r = await client.post(f"/api/cbt/exams/{exam}/start", headers=other)
    assert r.status_code == 200 and r.json()["saved_answers"] == {q["single"]: "b"}
    r = await client.post(f"/api/cbt/attempts/{a}/answer", headers=sh, json={"answers": {}})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "other_device"


async def test_what_happened_offline_counts_once_when_it_arrives(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    same = [str(uuid.uuid4()), str(uuid.uuid4())]
    r = await saw(client, sh, a, "tab_switch", n=2, ago=600, ids=same)
    assert r["leaves"] == 2
    assert (await saw(client, sh, a, "tab_switch", n=2, ago=605, ids=same))["leaves"] == 2
    log = (await client.get(f"/api/cbt/attempts/{a}/violations", headers=th)).json()
    assert log["count"] == 2


async def test_notes_are_kept_and_never_punished(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    for kind in ("fullscreen_exit", "split_screen", "internet_lost", "refresh", "long_press"):
        r = await saw(client, sh, a, kind, n=4)
    assert (r["copies"], r["leaves"], r["locked"], r["ended"]) == (0, 0, False, False)
    assert (await saw(client, sh, a, "made_up"))["copies"] == 0
    assert (await client.get(f"/api/cbt/attempts/{a}/violations", headers=th)).json()["count"] == 20


async def test_watching_is_on_for_tests_that_count(ctx):
    client, ids = ctx
    th = await _teacher(client)
    get = lambda e: client.get(f"/api/cbt/exams/{e}", headers=th)  # noqa: E731
    counts = await _make_exam(client, ids, th, component_id=ids["component_ids"][0])
    practice = await _make_exam(client, ids, th)
    off = await _make_exam(client, ids, th, component_id=ids["component_ids"][1], proctored=False)
    assert [(await get(e)).json()["proctored"] for e in (counts, practice, off)] == [True, False, False]
    # an unwatched test may move between devices and counts nothing
    await _add_questions(client, th, practice)
    await client.post(f"/api/cbt/exams/{practice}/publish", headers=th)
    sh = await _student_login(client, ids)
    a = (await client.post(f"/api/cbt/exams/{practice}/start",
                           headers={**sh, "X-Fiyox-Device": "one"})).json()["attempt_id"]
    assert (await client.post(f"/api/cbt/exams/{practice}/start",
                              headers={**sh, "X-Fiyox-Device": "two"})).status_code == 200
    assert (await saw(client, sh, a, "copy"))["copies"] == 0


async def test_an_event_after_the_end_changes_nothing(ctx):
    client, ids = ctx
    th, exam, q, sh, a = await _sitting(client, ids)
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {q["single"]: "b"}})
    r = await saw(client, sh, a, "copy", n=3)
    assert r["ended"] and (await _row(ids, a)).ended_by == "student"


async def test_the_same_mistakes_and_impossible_speed_are_worth_a_look(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam = await _make_exam(client, ids, th)
    qs = []
    for i in range(8):
        qs.append((await client.post(f"/api/cbt/exams/{exam}/questions", headers=th, json={
            "type": "single", "text": f"Q{i}", "marks": 1, "correct": "a",
            "options": [{"id": x, "text": x} for x in "abcd"]})).json()["id"])
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    for idx, said in enumerate(("aaaabbcd", "aaaabbcd", "aaaaacdb")):
        sh = {**await _student_login(client, ids, idx), "X-Fiyox-Device": "lab-1" if idx else "x"}
        a = (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).json()["attempt_id"]
        await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh,
                          json={"answers": dict(zip(qs, said))})
    r = (await client.get(f"/api/cbt/exams/{exam}/worth-a-look", headers=th)).json()
    assert [(x["same"], x["of"]) for x in r["alike"]] == [(4, 4)]
    assert len(r["fast"]) == 3
    assert r["one_device"] == []            # not a watched test, so no device was kept
    assert (await client.get(f"/api/cbt/exams/{exam}/worth-a-look", headers=sh)).status_code == 403
