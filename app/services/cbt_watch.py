"""Watching a proctored sitting. Three things are counted, each on its own:

  copying  (copy, cut, paste, right-click, print, screenshot): at the limit the
           test is submitted;
  leaving  (another tab, app or window, or closing the page): at the limit the
           sitting is locked until the teacher unlocks it;
  a second device with the same account: at the limit it is refused until the
           teacher allows it. The first device goes on writing.

Everything else is written down for the teacher and never punished. The report
at the end points at pairs and papers worth a look; it proves nothing alone.
"""
import re
from collections import Counter
from datetime import timedelta
from itertools import combinations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cbt import (
    ATTEMPT_IN_PROGRESS, ATTEMPT_SUBMITTED, BY_RULES, Q_THEORY, CBTAttempt, CBTExam, CBTViolation,
)
from app.services import cbt_scores as rules
from app.services.cbt import _norm

COPYING = {"copy", "cut", "paste", "right_click", "print", "screenshot"}
LEAVING = {"tab_switch", "blur", "closed_page"}
NOTES = {"fullscreen_exit", "split_screen", "came_back", "refresh", "internet_lost",
         "internet_back", "network_change", "long_press", "page_tools"}
SECOND_DEVICE = "second_device"
KINDS = COPYING | LEAVING | NOTES
MOST_EVENTS = 1000                  # for one sitting; more than that is a flood


def limit(ex: CBTExam) -> int:
    return ex.max_violations or 3


def standing(ex: CBTExam, a: CBTAttempt) -> dict:
    """What the student's screen needs to know."""
    return {"copies": a.copy_count, "leaves": a.leave_count, "devices": a.device_count,
            "limit": limit(ex), "locked": a.locked_at is not None and a.status == ATTEMPT_IN_PROGRESS,
            "ended": a.status == ATTEMPT_SUBMITTED}


def note(db: AsyncSession, a: CBTAttempt, kind: str, detail: str = "", at=None,
         client_id: str | None = None) -> None:
    db.add(CBTViolation(school_id=a.school_id, attempt_id=a.id, kind=kind, detail=detail[:255],
                        happened_at=at or rules.now(), client_id=client_id))


async def take_events(db: AsyncSession, ex: CBTExam, a: CBTAttempt, events) -> None:
    """Count and keep what the device saw, oldest first. An event sent twice
    counts once; one kept while there was no internet counts when it arrives."""
    known = set((await db.execute(select(CBTViolation.client_id).where(
        CBTViolation.attempt_id == a.id, CBTViolation.client_id.is_not(None)))).scalars())
    room = MOST_EVENTS - (await db.execute(select(func.count()).select_from(CBTViolation).where(
        CBTViolation.attempt_id == a.id))).scalar_one()
    now = rules.now()
    for e in sorted(events, key=lambda e: -e.ago):
        if e.id in known or e.kind not in KINDS:
            continue
        known.add(e.id)
        writing = a.status == ATTEMPT_IN_PROGRESS and not rules.time_is_up(a, now)
        if room > 0:
            room -= 1
            at = max(now - timedelta(seconds=e.ago), rules.utc(a.started_at))
            note(db, a, e.kind, e.detail, at, e.id)
        if e.kind in COPYING:
            a.copy_count += 1
            a.violation_count = (a.violation_count or 0) + 1
            if writing and a.copy_count >= limit(ex):
                await rules.finish(db, ex, a, BY_RULES)
        elif e.kind in LEAVING and not a.locked_at:
            a.leave_count += 1
            a.violation_count = (a.violation_count or 0) + 1
            if writing and a.leave_count >= limit(ex):
                a.locked_at = now


def other_device(ex: CBTExam, a: CBTAttempt, device: str | None) -> bool:
    return bool(ex.proctored and a.status == ATTEMPT_IN_PROGRESS
                and a.device_id and a.device_id != device)


def refuse_device(db: AsyncSession, ex: CBTExam, a: CBTAttempt) -> str:
    """Count a try from a second device and say what happens next."""
    most = limit(ex)
    if a.device_count < most:
        a.device_count += 1
        a.violation_count = (a.violation_count or 0) + 1
        note(db, a, SECOND_DEVICE)
    if a.device_count >= most:
        return ("Your account is blocked on other devices for this test. Go on writing on the "
                "device you started with, or ask your teacher to allow this one.")
    return (f"This test is already open on another device. Warning {a.device_count} of {most}. "
            "Go on writing there. If that device has stopped working, tell your teacher.")


def saw_address(db: AsyncSession, a: CBTAttempt, ip: str | None) -> None:
    if ip and a.last_ip and a.last_ip != ip:
        note(db, a, "network_change")
    if ip:
        a.last_ip = ip[:64]


# ------------------------------------------------------------- after the test
def _said(q, v) -> str | None:
    if v in (None, "", []):
        return None
    if isinstance(v, (list, tuple)):
        return "|".join(sorted(map(str, v)))
    return _norm(v)


def alike(papers: dict[str, list], best: dict[str, CBTAttempt]) -> list[dict]:
    """Pairs that made the same mistakes. Right answers say nothing, and a wrong
    answer that much of the class chose says little, so neither is counted."""
    wrong = {sid: {q.id: s for q in papers[sid]
                   if q.type != Q_THEORY and not (a.breakdown or {}).get(q.id, {}).get("correct")
                   and (s := _said(q, (a.answers or {}).get(q.id))) is not None}
             for sid, a in best.items()}
    chose = Counter(item for w in wrong.values() for item in w.items())
    common = max(3, len(best) * 0.4)
    rare = {sid: {k: v for k, v in w.items() if chose[k, v] < common} for sid, w in wrong.items()}
    out = []
    for one, two in combinations(sorted(rare), 2):
        same = sum(rare[two].get(k) == v for k, v in rare[one].items())
        most = max(len(rare[one]), len(rare[two]))
        if same >= 3 and same / most >= 0.75:
            out.append({"students": [one, two], "same": same, "of": most})
    return sorted(out, key=lambda x: -x["same"])


def _phrases(text: str, asked: str) -> set[tuple[str, ...]]:
    """Every five words in a row, leaving out those copied from the question."""
    def fives(t: str) -> set:
        w = re.findall(r"\w+", t.lower())
        return {tuple(w[i:i + 5]) for i in range(len(w) - 4)}
    return fives(text) - fives(asked)


def same_writing(papers: dict[str, list], best: dict[str, CBTAttempt]) -> list[dict]:
    """Written answers that share most of their sentences. Two students who know
    the same facts still put them differently."""
    wrote: dict[str, dict[str, set]] = {}
    words: dict[str, str] = {}
    for sid, a in best.items():
        for q in papers[sid]:
            said = (a.answers or {}).get(q.id)
            if q.type != Q_THEORY or not isinstance(said, str):
                continue
            p = _phrases(said, q.text)
            if len(p) >= 20:
                wrote.setdefault(q.id, {})[sid] = p
                words[q.id] = q.text
    out = []
    for qid, by in wrote.items():
        for one, two in combinations(sorted(by), 2):
            share = len(by[one] & by[two]) / min(len(by[one]), len(by[two]))
            if share >= 0.5:
                out.append({"students": [one, two], "question": words[qid][:120],
                            "percent": round(share * 100)})
    return sorted(out, key=lambda x: -x["percent"])


def too_fast(best: dict[str, CBTAttempt]) -> list[dict]:
    """Good scores in less time than it takes to read the questions."""
    out = []
    for sid, a in best.items():
        done = sum(v not in (None, "", []) for v in (a.answers or {}).values())
        if done < 5 or not a.submitted_at or rules.ratio(a) < 0.5:
            continue
        took = (rules.utc(a.submitted_at) - rules.utc(a.started_at)).total_seconds()
        if took / done < 6:
            out.append({"student": sid, "seconds": round(took), "answered": done})
    return sorted(out, key=lambda x: x["seconds"])


def one_device(attempts) -> list[list[str]]:
    """Students who wrote this test on one device. Ordinary in a computer room
    where classes take turns; less so on somebody's phone."""
    by: dict[str, set[str]] = {}
    for a in attempts:
        if a.device_id:
            by.setdefault(a.device_id, set()).add(a.student_id)
    return [sorted(s) for s in by.values() if len(s) > 1]
