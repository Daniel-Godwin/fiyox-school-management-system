"""What happens to a sitting once the student starts: the frozen paper, the
clock, marking, and the road from a marked test to the score sheet.

Three rules live here so that no route can forget them:
  * the server's clock ends a sitting, not the phone;
  * a sitting is marked against the paper as it was at the start;
  * a score reaches the student and the score sheet only after approval.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cbt import (
    ATTEMPT_IN_PROGRESS, ATTEMPT_SUBMITTED, BY_STUDENT, BY_TIME, EXAM_CLOSED,
    Q_BOOLEAN, Q_MULTIPLE, Q_SINGLE, Q_THEORY, SCORES_APPROVED, SCORES_OPEN,
    SCORES_RETURNED, SOURCE_POOL, CBTAttempt, CBTBankQuestion, CBTExam, CBTQuestion,
)
from app.models.results import AssessmentComponent, ScoreEntry
from app.models.school import School
from app.models.student import Student
from app.services.audit import record_audit
from app.services.cbt import grade

GRACE = timedelta(minutes=2)        # a slow connection is not the student's fault
LATE_WINDOW = timedelta(hours=24)   # how long late answers are still taken in
MAX_ANSWER = 500                    # characters in a short answer
MAX_THEORY = 10_000                 # and in a written one: about four pages


def utc(dt: datetime | None) -> datetime | None:
    """SQLite hands back naive UTC times."""
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- the paper
def freeze(questions) -> list[dict]:
    return [{"id": q.id, "type": q.type, "text": q.text, "options": q.options or [],
             "correct": q.correct, "marks": q.marks, "image_id": q.image_id} for q in questions]


async def paper_of(db: AsyncSession, ex: CBTExam, a: CBTAttempt) -> list:
    """The questions this student sat, in their order."""
    if a.paper:
        return [SimpleNamespace(**{"image_id": None, **q}) for q in a.paper]
    order = a.question_order or []
    model = CBTBankQuestion if ex.source == SOURCE_POOL else CBTQuestion
    rows = {q.id: q for q in (await db.execute(select(model).where(
        model.school_id == ex.school_id, model.id.in_(order)))).scalars()}
    return [rows[i] for i in order if i in rows]


def clean_answers(questions: list, answers: dict | None) -> dict:
    """Only answers to this paper's questions, in the shape each one takes."""
    out = {}
    for q in questions:
        if q.id not in (answers or {}):
            continue
        v = answers[q.id]
        if q.type == Q_MULTIPLE:
            if isinstance(v, (list, tuple)):
                known = {str(o.get("id")) for o in q.options or []}
                out[q.id] = [str(x) for x in v if str(x) in known]
        elif v is None or isinstance(v, (str, int, float, bool)):
            most = MAX_THEORY if q.type == Q_THEORY else MAX_ANSWER
            out[q.id] = v[:most] if isinstance(v, str) else v
    return out


def in_words(q, answer) -> str:
    """An answer or a key as the student read it, not as option letters."""
    if answer in (None, "", []):
        return ""
    if q.type == Q_BOOLEAN:
        return "True" if str(answer).lower() == "true" else "False"
    if q.type in (Q_SINGLE, Q_MULTIPLE):
        picked = {str(x) for x in (answer if isinstance(answer, (list, tuple)) else [answer])}
        return ", ".join(str(o.get("text")) for o in q.options or [] if str(o.get("id")) in picked)
    return " or ".join(map(str, answer)) if isinstance(answer, (list, tuple)) else str(answer)


# ------------------------------------------------------------ ending a sitting
def time_is_up(a: CBTAttempt, at: datetime) -> bool:
    return bool(a.deadline_at) and at > utc(a.deadline_at) + GRACE


def mark(a: CBTAttempt, questions: list, keep_teacher: bool = False,
         except_for: set | None = None) -> None:
    """Mark the saved answers. A mark the teacher gave by hand is kept when asked."""
    given = {qid: b for qid, b in (a.breakdown or {}).items()
             if keep_teacher and b.get("by_teacher") and qid not in (except_for or set())}
    _, a.max_score, breakdown = grade(questions, a.answers or {})
    add_up(a, {**breakdown, **given})


def add_up(a: CBTAttempt, breakdown: dict) -> None:
    """Every change of a mark ends here, so the score and what is left to mark
    always agree with the marks."""
    if a.theory_choose:
        breakdown = _choose(breakdown, a.theory_choose)
        a.max_score = sum(b["max"] for b in breakdown.values() if not b.get("skipped"))
    a.breakdown = breakdown
    a.score = round(sum(b["marks"] for b in breakdown.values() if not b.get("skipped")), 2)
    a.to_mark = sum(bool(b.get("pending")) for b in breakdown.values())


def _choose(breakdown: dict, most: int) -> dict:
    """Students answer any `most` theory questions. The rest are skipped: they
    take nothing from the score. If more were written, the best ones count."""
    theory = [k for k, b in breakdown.items() if b.get("theory")]
    # an answer still to be marked may be the best, so it counts until it is marked
    order = sorted(theory, key=lambda k: (not breakdown[k].get("pending"), -breakdown[k]["marks"],
                                          not breakdown[k].get("written"), theory.index(k)))
    skipped = set(order[most:])
    return {k: {**{x: v for x, v in b.items() if x != "skipped"}, **({"skipped": True} if k in skipped else {})}
            for k, b in breakdown.items()}


def give_mark(a: CBTAttempt, qid: str, marks: float, **more) -> None:
    """The teacher's own mark for one answer."""
    all_marks = a.breakdown or {}
    was = {k: v for k, v in all_marks.get(qid, {"max": marks}).items() if k != "pending"}
    add_up(a, {**all_marks, qid: {**was, "marks": marks, "correct": marks >= was["max"],
                                    "by_teacher": True, **more}})


async def finish(db: AsyncSession, ex: CBTExam, a: CBTAttempt, ended_by: str) -> None:
    mark(a, await paper_of(db, ex, a))
    a.status = ATTEMPT_SUBMITTED
    a.submitted_at = min(now(), utc(a.deadline_at)) if ended_by == BY_TIME else now()
    a.ended_by = ended_by
    a.auto_submitted = ended_by != BY_STUDENT


async def settle(db: AsyncSession, school_id: str, exam_id: str | None = None,
                 student_id: str | None = None) -> int:
    """End and mark every sitting whose time ran out while the student was away.
    Called wherever sittings are read, so none is ever left hanging."""
    stmt = select(CBTAttempt).where(
        CBTAttempt.school_id == school_id, CBTAttempt.status == ATTEMPT_IN_PROGRESS,
        CBTAttempt.deadline_at < now() - GRACE)
    if exam_id:
        stmt = stmt.where(CBTAttempt.exam_id == exam_id)
    if student_id:
        stmt = stmt.where(CBTAttempt.student_id == student_id)
    rows = (await db.execute(stmt.with_for_update(skip_locked=True)
                             .execution_options(populate_existing=True))).scalars().all()
    for a in rows:
        await finish(db, await db.get(CBTExam, a.exam_id), a, BY_TIME)
    if rows:
        await db.commit()
    return len(rows)


def take_late(ex: CBTExam, a: CBTAttempt, answers: dict) -> bool:
    """Hold answers that came after time was up. The teacher decides on them."""
    if (a.ended_by != BY_TIME or a.late_accepted is not None
            or ex.scores_status not in (SCORES_OPEN, SCORES_RETURNED)
            or now() > utc(a.deadline_at) + LATE_WINDOW):
        return False
    new = {k: v for k, v in answers.items() if (a.answers or {}).get(k) != v}
    if not new:
        return False
    a.late_answers = {**(a.late_answers or {}), **new}
    a.late_at = now()
    return True


# ------------------------------------------------------------ scores and release
def ratio(a: CBTAttempt) -> float:
    return (a.score / a.max_score) if a.max_score else 0.0


def best_of(attempts) -> dict[str, CBTAttempt]:
    """Each student's best finished sitting: a retake never lowers a score."""
    out: dict[str, CBTAttempt] = {}
    for a in attempts:
        if a.status == ATTEMPT_SUBMITTED and (
                a.student_id not in out or ratio(a) > ratio(out[a.student_id])):
            out[a.student_id] = a
    return out


def final_score(ex: CBTExam, a: CBTAttempt) -> float:
    return round(min(a.score + (ex.extra_marks or 0), a.max_score), 2)


def for_sheet(ex: CBTExam, a: CBTAttempt, comp: AssessmentComponent) -> float:
    return round(final_score(ex, a) / a.max_score * comp.max_score, 2) if a.max_score else 0.0


def score_open(ex: CBTExam) -> bool:
    """May students see their score? After approval; a practice test may show it at once."""
    return ex.scores_status == SCORES_APPROVED or (
        not ex.component_id and ex.show_results_immediately)


def corrections_open(ex: CBTExam) -> bool:
    """Not while classmates may still be writing."""
    over = ex.status == EXAM_CLOSED or (ex.closes_at and now() > utc(ex.closes_at))
    return ex.scores_status == SCORES_APPROVED or (score_open(ex) and bool(over))


async def owes(db: AsyncSession, school_id: str, student_id: str, term_id: str) -> bool:
    """Is this student's result held back for unpaid fees, as a report card is?"""
    from app.services.fees import debts_withholding
    school = await db.get(School, school_id)
    return bool(school and school.withhold_results_on_debt
                and await debts_withholding(db, school_id, student_id, term_id))


async def sheet_entries(db: AsyncSession, ex: CBTExam) -> dict[str, ScoreEntry]:
    if not ex.component_id:
        return {}
    return {e.student_id: e for e in (await db.execute(select(ScoreEntry).where(
        ScoreEntry.school_id == ex.school_id, ScoreEntry.subject_id == ex.subject_id,
        ScoreEntry.term_id == ex.term_id, ScoreEntry.component_id == ex.component_id))).scalars()}


async def to_score_sheet(db: AsyncSession, ex: CBTExam, attempts, actor: str,
                         ip: str | None) -> dict:
    """Write an approved test into the score sheet, each change in the audit log.

    A score a teacher typed stays, unless they chose to replace it. A result
    already sent, approved or published is not touched."""
    from app.services.results import locked_results
    out = {"recorded": 0, "kept_typed": 0, "locked": 0}
    comp = await db.get(AssessmentComponent, ex.component_id) if ex.component_id else None
    if comp is None or comp.school_id != ex.school_id or comp.deleted_at is not None:
        return out
    best = best_of(attempts)
    locked = await locked_results(db, ex.school_id, ex.term_id, best) if best else {}
    entries = await sheet_entries(db, ex)
    arms = {s.id: s.current_arm_id for s in (await db.execute(select(Student).where(
        Student.id.in_(best)))).scalars()}

    async def log(action, entry, old, new):
        await record_audit(db, school_id=ex.school_id, user_id=actor, action=action,
                           table_name="score_entries", record_id=entry.id,
                           changes={"score": {"old": old, "new": new}, "from": f"CBT: {ex.title}"},
                           ip_address=ip)

    # the test may have pointed at another column before; take its scores out of it
    for e in (await db.execute(select(ScoreEntry).where(
            ScoreEntry.cbt_exam_id == ex.id,
            ScoreEntry.component_id != ex.component_id))).scalars():
        if e.student_id not in locked:
            await log("delete", e, e.score, None)
            await db.delete(e)

    for sid, a in best.items():
        new, e = for_sheet(ex, a, comp), entries.get(sid)
        if sid in locked:
            out["locked"] += 1
            continue
        if e is not None and e.cbt_exam_id != ex.id and e.score != new and not ex.replace_typed:
            out["kept_typed"] += 1
            continue
        if e is None:
            e = ScoreEntry(school_id=ex.school_id, student_id=sid, subject_id=ex.subject_id,
                           arm_id=arms.get(sid) or ex.arm_id, term_id=ex.term_id,
                           component_id=ex.component_id, score=new, cbt_exam_id=ex.id,
                           created_by=actor)
            db.add(e)
            await db.flush()
            await log("create", e, None, new)
        elif e.score != new:
            await log("update", e, e.score, new)
            e.score, e.cbt_exam_id, e.updated_by = new, ex.id, actor
        out["recorded"] += 1
    return out
