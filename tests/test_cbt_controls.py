"""CBT release 4: when a test opens and closes, its PIN, extra time for chosen
students, and what may still change after it is published."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.cbt import CBTAllowance, CBTAttempt, CBTExam
from tests.test_cbt import _admin, _make_exam, _student_login, _teacher
from tests.test_cbt_fairness import _get, _live, _set, _start


def at(**k):
    return datetime.now(timezone.utc) + timedelta(**k)


def iso(**k):
    return at(**k).isoformat()


async def _give(client, hdr, exam, who, **more):
    return await client.put(f"/api/cbt/exams/{exam}/allowances", headers=hdr, json={
        "student_ids": who, "reason": "Doctor's note", **more})


async def _minutes(ids, aid):
    a = await _get(ids, CBTAttempt, aid)
    return round((a.deadline_at - a.started_at).total_seconds() / 60)


# ---------------------------------------------------------------------- the PIN
async def test_a_test_with_a_pin_starts_only_with_it(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th, pin="4821")
    sh = await _student_login(client, ids)
    url = f"/api/cbt/exams/{exam}/start"
    seen = await client.get(f"/api/cbt/exams/{exam}/briefing", headers=sh)
    assert seen.json()["needs_pin"] is True and "4821" not in seen.text
    assert "4821" not in (await client.get("/api/cbt/available", headers=sh)).text
    r = await client.post(url, headers=sh)                      # none, as an old page would send
    assert r.status_code == 403 and r.json()["detail"]["code"] == "pin"
    assert (await client.post(url, headers=sh, json={"pin": "1111"})).status_code == 403
    r = await client.post(url, headers=sh, json={"pin": " 4821 "})
    assert r.status_code == 200 and "4821" not in r.text
    assert (await client.post(url, headers=sh)).status_code == 200      # resuming needs none
    assert (await client.get(f"/api/cbt/exams/{exam}", headers=th)).json()["pin"] == "4821"


async def test_a_pin_cannot_be_guessed(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th, pin="4821")
    sh, other = await _student_login(client, ids), await _student_login(client, ids, 1)
    url = f"/api/cbt/exams/{exam}/start"
    for n in range(5):
        assert (await client.post(url, headers=sh, json={"pin": f"000{n}"})).status_code == 403
    assert (await client.post(url, headers=sh, json={"pin": "4821"})).status_code == 429
    assert (await client.post(url, headers=other, json={"pin": "4821"})).status_code == 200
    # wrong tries are not shown to the teacher as something given
    r = (await client.get(f"/api/cbt/exams/{exam}/allowances", headers=th)).json()
    assert r["given"] == [] and len(r["students"]) == len(ids["student_ids"])
    async with ids["session_factory"]() as db:
        al = (await db.execute(select(CBTAllowance))).scalars().one()
        al.pin_wait_until = at(seconds=-1)
        await db.commit()
    assert (await client.post(url, headers=sh, json={"pin": "4821"})).status_code == 200


async def test_the_pin_is_changed_without_being_written_down(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}"
    assert (await client.patch(url, headers=th, json={"pin": "12"})).status_code == 422
    assert (await client.patch(url, headers=th, json={"pin": "9035"})).status_code == 200
    assert (await client.patch(url, headers=th, json={"pin": None})).status_code == 200
    assert (await client.get(url, headers=th)).json()["pin"] is None
    async with ids["session_factory"]() as db:
        said = [str(x.changes) for x in (await db.execute(select(AuditLog).where(
            AuditLog.table_name == "cbt_exams", AuditLog.action == "update"))).scalars()]
    assert len(said) == 2 and not any("9035" in x for x in said)


# ---------------------------------------------------------- opening and closing
async def test_changing_settings_after_publishing(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}"
    # nobody has started: the rules may change, the questions may not
    assert (await client.patch(url, headers=th, json={
        "duration_minutes": 45, "opens_at": iso(minutes=-1), "proctored": True})).status_code == 200
    assert (await client.patch(url, headers=th, json={"source": "pool"})).status_code == 409
    assert (await client.patch(url, headers=th, json={"closes_at": iso(minutes=-1)})).status_code == 422
    sh = await _student_login(client, ids)
    await _start(client, {**sh, "X-Fiyox-Device": "one"}, exam)
    assert (await client.get(url, headers=th)).json()["has_sittings"] is True
    r = await client.patch(url, headers=th, json={"duration_minutes": 60})
    assert r.status_code == 409 and "extra time" in r.json()["detail"]
    # a whole form sent back with only the title changed is fine
    assert (await client.patch(url, headers=th, json={
        "title": "Second CA", "duration_minutes": 45, "proctored": True,
        "max_attempts": 1})).status_code == 200
    assert (await client.patch(url, headers=th, json={"max_attempts": 2})).status_code == 200
    assert (await client.patch(url, headers=th, json={"max_attempts": 1})).status_code == 409


async def test_a_later_closing_time_gives_back_what_it_had_cut(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)                      # 20 minutes long
    url = f"/api/cbt/exams/{exam}"
    await client.patch(url, headers=th, json={"closes_at": iso(minutes=8)})
    a = await _start(client, await _student_login(client, ids), exam)
    assert await _minutes(ids, a) == 8
    await client.patch(url, headers=th, json={"closes_at": iso(minutes=12)})
    assert await _minutes(ids, a) == 12
    await client.patch(url, headers=th, json={"closes_at": iso(minutes=5)})     # takes nothing
    assert await _minutes(ids, a) == 12
    await client.patch(url, headers=th, json={"closes_at": None})
    assert await _minutes(ids, a) == 12


async def test_back_to_draft_only_before_anyone_starts(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, q = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}"
    assert (await client.post(f"{url}/unpublish", headers=th)).json()["status"] == "draft"
    assert (await client.delete(f"{url}/questions/{q['short']}", headers=th)).status_code == 204
    await client.post(f"{url}/publish", headers=th)
    await _start(client, await _student_login(client, ids), exam)
    assert (await client.post(f"{url}/unpublish", headers=th)).status_code == 409


# ------------------------------------------------------------------- extra time
async def test_extra_time_before_and_during_the_test(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    one, two = ids["student_ids"][:2]
    assert (await _give(client, th, exam, [one], extra_minutes=10, reason="")).status_code == 422
    assert (await _give(client, th, exam, [one])).status_code == 422            # gives nothing
    assert (await _give(client, th, exam, [one], extra_minutes=10)).status_code == 200
    sh = await _student_login(client, ids)
    b = (await client.get(f"/api/cbt/exams/{exam}/briefing", headers=sh)).json()
    assert (b["duration_minutes"], b["extra_minutes"], b["minutes_now"]) == (30, 10, 30)
    a = await _start(client, sh, exam)
    c = await _start(client, await _student_login(client, ids, 1), exam)
    assert (await _minutes(ids, a), await _minutes(ids, c)) == (30, 20)
    # while writing: added at once, once; never taken away
    for _ in range(2):
        assert (await _give(client, th, exam, [one, two], extra_minutes=15)).status_code == 200
    assert (await _minutes(ids, a), await _minutes(ids, c)) == (35, 35)
    assert (await _give(client, th, exam, [one], extra_minutes=5)).status_code == 409
    assert (await client.delete(f"/api/cbt/exams/{exam}/allowances/{one}", headers=th)).status_code == 409
    seen = (await client.get(f"/api/cbt/exams/{exam}/monitor", headers=th)).json()["students"]
    assert {x["extra_minutes"] for x in seen if x["student_id"] in (one, two)} == {15}


async def test_extra_minutes_run_past_the_closing_time(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    await client.patch(f"/api/cbt/exams/{exam}", headers=th, json={"closes_at": iso(minutes=10)})
    await _give(client, th, exam, [ids["student_ids"][0]], extra_minutes=7)
    a = await _start(client, await _student_login(client, ids), exam)
    assert await _minutes(ids, a) == 17


async def test_a_student_who_was_absent_starts_after_the_class(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th, component_id=ids["component_ids"][0], proctored=False)
    one, two = ids["student_ids"][:2]
    second = await _student_login(client, ids, 1)
    a = await _start(client, second, exam)
    await client.post(f"/api/cbt/attempts/{a}/submit", headers=second, json={"answers": {}})
    await client.post(f"/api/cbt/exams/{exam}/close", headers=th)
    sh = await _student_login(client, ids)
    assert (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).status_code == 409
    assert (await _give(client, th, exam, [one], start_until=iso(hours=-1))).status_code == 422
    assert (await _give(client, th, exam, [one], start_until=iso(hours=2))).status_code == 200
    seen = (await client.get("/api/cbt/available", headers=sh)).json()
    assert seen[0]["can_start"] is True and seen[0]["start_until"]
    # the class's scores wait for that student
    r = await client.post(f"/api/cbt/exams/{exam}/scores/send", headers=th, json={})
    assert r.status_code == 409 and "may still start" in r.json()["detail"]
    b = await _start(client, sh, exam)
    assert await _minutes(ids, b) == 20                         # the full time
    await client.post(f"/api/cbt/attempts/{b}/submit", headers=sh, json={"answers": {}})
    assert (await client.post(f"/api/cbt/exams/{exam}/scores/send", headers=th, json={})).status_code == 200
    # once sent, nobody gets in and nothing more is given
    third = await _student_login(client, ids, 2)
    assert (await client.post(f"/api/cbt/exams/{exam}/start", headers=third)).status_code == 409
    assert (await _give(client, th, exam, [two], extra_minutes=5)).status_code == 409


async def test_one_more_attempt_for_one_student(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    both = [await _student_login(client, ids, i) for i in (0, 1)]
    for sh in both:
        a = await _start(client, sh, exam)
        await client.post(f"/api/cbt/attempts/{a}/submit", headers=sh, json={"answers": {}})
    await _give(client, th, exam, [ids["student_ids"][0]], extra_attempts=1)
    url = f"/api/cbt/exams/{exam}/start"
    assert (await client.post(url, headers=both[0])).status_code == 200
    assert (await client.post(url, headers=both[1])).status_code == 409


async def test_more_minutes_for_everyone_writing(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam, _ = await _live(client, ids, th)
    url = f"/api/cbt/exams/{exam}/extend"
    assert (await client.post(url, headers=th, json={"minutes": 5})).status_code == 409
    rows = [await _start(client, await _student_login(client, ids, i), exam) for i in (0, 1)]
    assert (await client.post(url, headers=th, json={"minutes": 5})).json() == {"students": 2}
    assert [await _minutes(ids, a) for a in rows] == [25, 25]


async def test_only_the_class_and_only_its_teachers(ctx):
    client, ids = ctx
    th, ah = await _teacher(client), await _admin(client)
    exam, _ = await _live(client, ids, th)
    assert (await _give(client, th, exam, ["nobody"], extra_minutes=5)).status_code == 422
    sh = await _student_login(client, ids)
    e = f"/api/cbt/exams/{exam}"
    for r in (await _give(client, sh, exam, ids["student_ids"][:1], extra_minutes=5),
              await client.get(f"{e}/allowances", headers=sh),
              await client.post(f"{e}/unpublish", headers=sh),
              await client.post(f"{e}/extend", headers=sh, json={"minutes": 5})):
        assert r.status_code == 403
    assert (await _give(client, ah, exam, ids["student_ids"][:1], extra_minutes=5)).status_code == 200
    r = await client.delete(f"{e}/allowances/{ids['student_ids'][0]}", headers=ah)
    assert r.status_code == 204
    assert (await client.get(f"{e}/allowances", headers=ah)).json()["given"] == []


async def test_a_test_opens_by_itself_at_its_time(ctx):
    client, ids = ctx
    th = await _teacher(client)
    exam = await _make_exam(client, ids, th, opens_at=iso(minutes=30), closes_at=iso(hours=2))
    from tests.test_cbt import _add_questions
    await _add_questions(client, th, exam)
    await client.post(f"/api/cbt/exams/{exam}/publish", headers=th)
    sh = await _student_login(client, ids)
    assert (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).status_code == 409
    await _set(ids, CBTExam, exam, opens_at=at(minutes=-1))
    assert (await client.post(f"/api/cbt/exams/{exam}/start", headers=sh)).status_code == 200
