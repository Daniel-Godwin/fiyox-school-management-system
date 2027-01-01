"""From a marked test to the student: the teacher inspects and sends, a second
person approves or returns, and only then do the score sheet and the student
get the score. The rules themselves are in `services/cbt_scores`."""
from datetime import timedelta
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import and_, func, or_, select

from app.api.routes.cbt import (
    AuthorRoles, ViewRoles, _assert_can_manage, _exam, _ip, _log, _managed_attempt,
    _validate_question,
)
from app.core.acting import actor_id
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.cbt import (
    Q_THEORY,
    ATTEMPT_IN_PROGRESS, ATTEMPT_SUBMITTED, EXAM_CLOSED, SCORES_APPROVED,
    SCORES_OPEN, SCORES_RETURNED, SCORES_SENT, SOURCE_POOL, CBTAttempt,
    CBTAllowance, CBTBankQuestion, CBTExam, CBTQuestion,
)
from app.models.results import AssessmentComponent
from app.models.school import Role, User
from app.models.student import Student
from app.schemas import ApproveScoresIn, KeyIn, LateIn, MarkIn, ReturnScoresIn, SendScoresIn, TheoryMarkIn
from app.services import cbt_scores as rules, cbt_watch as watch
from app.services.analytics import PASS_MARK
from app.services.cbt_bank import pictures

router = APIRouter(prefix="/api/cbt", tags=["cbt"])

APPROVERS = (Role.SCHOOL_ADMIN, Role.PRINCIPAL)
Approver = Depends(require_roles(*APPROVERS))


def _own_test(user: User, ex: CBTExam) -> bool:
    """Did this person set the test or send its scores? Then someone else approves."""
    return bool({user.id, actor_id(user)} & {ex.created_by, ex.scores_sent_by})


async def _held(db, school_id: str, exam_id: str) -> CBTExam:
    """The test, held so that two decisions on it cannot cross."""
    ex = (await db.execute(select(CBTExam).where(
        CBTExam.id == exam_id, CBTExam.school_id == school_id,
        CBTExam.deleted_at.is_(None)).with_for_update()
        .execution_options(populate_existing=True))).scalars().first()
    if ex is None:
        raise HTTPException(404, "Exam not found")
    return ex


def _assert_marks_open(ex: CBTExam) -> None:
    if ex.scores_status == SCORES_SENT:
        raise HTTPException(409, "These scores are waiting for approval. Take them back first.")
    if ex.scores_status == SCORES_APPROVED:
        raise HTTPException(409, "These scores are approved. Ask the principal to return them first.")


async def _attempts(db, ex: CBTExam, hold: bool = False) -> list[CBTAttempt]:
    stmt = select(CBTAttempt).where(CBTAttempt.school_id == ex.school_id,
                                    CBTAttempt.exam_id == ex.id).order_by(CBTAttempt.started_at)
    if hold:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list((await db.execute(stmt)).scalars())


def _late_waiting(a: CBTAttempt) -> bool:
    return bool(a.late_answers) and a.late_accepted is None


@router.get("/waiting")
async def waiting(db: DbDep, user: Annotated[User, ViewRoles]):
    """How many tests need this person: scores to approve, returned to them, or
    written answers of their own test to mark."""
    school_id = tenant_scope(user)
    stmt = select(func.count()).select_from(CBTExam).where(
        CBTExam.school_id == school_id, CBTExam.deleted_at.is_(None))
    me = user.id
    mine = or_(CBTExam.created_by == me, CBTExam.scores_sent_by == me)
    # written answers to mark, once the class has finished
    marking = and_(mine, CBTExam.status == EXAM_CLOSED, CBTExam.id.in_(select(
        CBTAttempt.exam_id).where(CBTAttempt.school_id == school_id, CBTAttempt.to_mark > 0)))
    if user.role in APPROVERS:
        stmt = stmt.where(or_(marking, and_(
            CBTExam.scores_status == SCORES_SENT, func.coalesce(CBTExam.created_by, "") != me,
            func.coalesce(CBTExam.scores_sent_by, "") != me)))
    elif user.role == Role.TEACHER:
        stmt = stmt.where(or_(marking, and_(CBTExam.scores_status == SCORES_RETURNED, mine)))
    else:
        return {"count": 0}
    return {"count": (await db.execute(stmt)).scalar_one()}


@router.get("/exams/{exam_id}/results")
async def exam_results(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """Every sitting with its score, what the score sheet holds now, and where
    the scores are on the road to the student."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    await rules.settle(db, school_id, ex.id)
    attempts = await _attempts(db, ex)
    best = {a.id for a in rules.best_of(attempts).values()}
    students = {s.id: s for s in (await db.execute(select(Student).where(
        Student.school_id == school_id,
        or_(Student.id.in_({a.student_id for a in attempts}),
            Student.current_arm_id == ex.arm_id)))).scalars()}
    comp = await db.get(AssessmentComponent, ex.component_id) if ex.component_id else None
    sheet = await rules.sheet_entries(db, ex)
    people = {u.id: f"{u.first_name} {u.last_name}".strip() for u in (await db.execute(
        select(User).where(User.id.in_([i for i in (ex.scores_sent_by, ex.scores_decided_by)
                                        if i])))).scalars()}

    def name(s: Student | None) -> str:
        return f"{s.first_name} {s.last_name}".strip() if s else "—"

    rows = []
    for a in attempts:
        done, entry = a.status == ATTEMPT_SUBMITTED, sheet.get(a.student_id)
        goes_in = rules.for_sheet(ex, a, comp) if comp and done else None
        final = rules.final_score(ex, a) if done else 0
        rows.append({
            "attempt_id": a.id, "student_id": a.student_id,
            "student_name": name(students.get(a.student_id)),
            "attempt_no": a.attempt_no, "status": a.status,
            "score": a.score, "max_score": a.max_score, "final": final,
            "percent": round(a.score / a.max_score * 100) if a.max_score else 0,
            "submitted_at": a.submitted_at, "auto_submitted": a.auto_submitted,
            "ended_by": a.ended_by, "violations": a.violation_count or 0,
            "late_waiting": _late_waiting(a),
            "corrected": any(b.get("by_teacher") and not b.get("theory")
                             for b in (a.breakdown or {}).values()),
            "to_mark": a.to_mark or 0,
            "counts": a.id in best,
            "for_sheet": goes_in,
            # a score already in that column which this test did not put there
            "typed": (entry.score if entry and a.id in best and entry.cbt_exam_id != ex.id
                      and entry.score != goes_in else None),
        })
    finished = [r for r in rows if r["status"] == ATTEMPT_SUBMITTED]
    sat = {a.student_id for a in attempts}
    manages = user.role != Role.PRINCIPAL and user.role != Role.PROPRIETOR
    is_sent = ex.scores_status == SCORES_SENT
    return {
        "exam_id": ex.id, "title": ex.title, "total_marks": ex.total_marks,
        "to_mark": sum(a.to_mark or 0 for a in attempts),
        "has_theory": any(b.get("theory") for a in attempts for b in (a.breakdown or {}).values()),
        "status": ex.status, "sittings": len(rows), "submitted": len(finished),
        "average_percent": (round(sum(r["percent"] for r in finished) / len(finished), 1)
                            if finished else None),
        "pass_mark": PASS_MARK, "rows": rows, "component_id": ex.component_id,
        "component": {"name": comp.name, "max_score": comp.max_score} if comp else None,
        "not_sat": sorted(name(s) for s in students.values()
                          if s.id not in sat and s.current_arm_id == ex.arm_id
                          and s.is_active and s.deleted_at is None),
        "scores": {
            "status": ex.scores_status, "extra_marks": ex.extra_marks or 0,
            "extra_reason": ex.extra_reason or "", "replace_typed": ex.replace_typed,
            "note": ex.scores_note or "",
            "sent_by": people.get(ex.scores_sent_by), "sent_at": rules.utc(ex.scores_sent_at),
            "decided_by": people.get(ex.scores_decided_by),
            "decided_at": rules.utc(ex.scores_decided_at),
            "can_edit": manages and ex.scores_status in (SCORES_OPEN, SCORES_RETURNED),
            "can_take_back": is_sent and ex.scores_sent_by == user.id,
            "can_decide": is_sent and user.role in APPROVERS and not _own_test(user, ex),
            "own_test": is_sent and user.role in APPROVERS and _own_test(user, ex),
            "can_reopen": ex.scores_status == SCORES_APPROVED and user.role in APPROVERS,
            "shown_at_once": rules.score_open(ex) and ex.scores_status != SCORES_APPROVED,
        },
    }


@router.get("/exams/{exam_id}/worth-a-look")
async def worth_a_look(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """Papers that are too alike, too fast, or written on one device. Reasons to
    look and to ask, never a verdict."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    attempts = [a for a in await _attempts(db, ex) if a.status == ATTEMPT_SUBMITTED]
    best = rules.best_of(attempts)
    papers = {sid: await rules.paper_of(db, ex, a) for sid, a in best.items()}
    names = {s.id: f"{s.first_name} {s.last_name}".strip() for s in (await db.execute(
        select(Student).where(Student.id.in_(list(best))))).scalars()}
    return {
        "alike": [{**x, "students": [names.get(i, "—") for i in x["students"]]}
                  for x in watch.alike(papers, best)],
        "writing": [{**x, "students": [names.get(i, "—") for i in x["students"]]}
                    for x in watch.same_writing(papers, best)],
        "fast": [{**x, "student": names.get(x["student"], "—")} for x in watch.too_fast(best)],
        "one_device": [sorted(names.get(i, "—") for i in s) for s in watch.one_device(attempts)],
    }


# ------------------------------------------------------------------ inspecting
@router.get("/attempts/{attempt_id}/paper")
async def attempt_paper(attempt_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """One student's paper as marked: each question, what they answered, the key."""
    school_id = tenant_scope(user)
    a, ex = await _managed_attempt(db, school_id, user, attempt_id)
    st = await db.get(Student, a.student_id)
    late, marks = a.late_answers or {}, a.breakdown or {}
    questions = await rules.paper_of(db, ex, a)
    return {
        "images": await pictures(db, school_id, [q.image_id for q in questions]),
        "attempt_id": a.id, "student_name": f"{st.first_name} {st.last_name}".strip(),
        "status": a.status, "score": a.score, "max_score": a.max_score,
        "late": {"waiting": _late_waiting(a), "accepted": a.late_accepted,
                 "minutes": max(1, round((rules.utc(a.late_at) - rules.utc(a.deadline_at))
                                         / timedelta(minutes=1)))} if late else None,
        "questions": [{
            "id": q.id, "image_id": q.image_id, "type": q.type, "text": q.text, "options": q.options or [],
            "key": q.correct, "max": q.marks,
            "right_answer": rules.in_words(q, q.correct),
            "answer": rules.in_words(q, (a.answers or {}).get(q.id)),
            "late_answer": rules.in_words(q, late[q.id]) if q.id in late else None,
            "correct": marks.get(q.id, {}).get("correct", False),
            "marks": marks.get(q.id, {}).get("marks", 0),
            "by_teacher": marks.get(q.id, {}).get("by_teacher", False),
            "pending": marks.get(q.id, {}).get("pending", False),
            "comment": marks.get(q.id, {}).get("comment", ""),
            "skipped": marks.get(q.id, {}).get("skipped", False),
        } for q in questions],
    }


async def _to_mark(db, school_id: str, user: User, attempt_id: str):
    a, ex = await _managed_attempt(db, school_id, user, attempt_id)
    ex = await _held(db, school_id, ex.id)
    _assert_marks_open(ex)
    a, _ = await _managed_attempt(db, school_id, user, attempt_id, hold=True)
    if a.status != ATTEMPT_SUBMITTED:
        raise HTTPException(409, "This student is still writing")
    return a, ex


@router.post("/attempts/{attempt_id}/late")
async def decide_late(attempt_id: str, payload: LateIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    """Accept or refuse answers that came after time was up."""
    a, ex = await _to_mark(db, tenant_scope(user), user, attempt_id)
    if not _late_waiting(a):
        raise HTTPException(409, "No late answers are waiting for this student")
    before, a.late_accepted = a.score, payload.accept
    if payload.accept:
        paper = await rules.paper_of(db, ex, a)
        # a written answer that has changed is read again
        again = {q.id for q in paper if q.type == Q_THEORY and q.id in a.late_answers}
        a.answers = {**(a.answers or {}), **a.late_answers}
        rules.mark(a, paper, keep_teacher=True, except_for=again)
    await _log(db, request, user, ex, "update", {
        "late_answers": {"old": "waiting", "new": "accepted" if payload.accept else "refused"},
        "score": {"old": before, "new": a.score}}, a)
    await db.commit()
    return {"score": a.score, "max_score": a.max_score}


@router.post("/attempts/{attempt_id}/mark")
async def mark_answer(attempt_id: str, payload: MarkIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    """Change the mark one student got for one question."""
    a, ex = await _to_mark(db, tenant_scope(user), user, attempt_id)
    was = (a.breakdown or {}).get(payload.question_id)
    if was is None:
        raise HTTPException(404, "That question is not on this student's paper")
    if payload.marks > was["max"]:
        raise HTTPException(422, f"This question carries {was['max']:g} marks at most")
    before = a.score
    rules.give_mark(a, payload.question_id, payload.marks)
    await _log(db, request, user, ex, "update", {
        "mark": {"old": was["marks"], "new": payload.marks},
        "score": {"old": before, "new": a.score}, "reason": payload.reason}, a)
    await db.commit()
    return {"score": a.score, "max_score": a.max_score}


# ------------------------------------------------------------ written answers
@router.get("/exams/{exam_id}/marking")
async def marking(exam_id: str, db: DbDep, user: Annotated[User, AuthorRoles],
                  question_id: str | None = None):
    """The theory questions with how many answers are left on each, and every
    answer to one of them: the one asked for, or the first that needs marking."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await rules.settle(db, school_id, ex.id)
    questions: dict[str, dict] = {}
    answers: dict[str, list] = {}
    attempts = [a for a in await _attempts(db, ex) if a.status == ATTEMPT_SUBMITTED]
    names = {s.id: f"{s.first_name} {s.last_name}".strip() for s in (await db.execute(
        select(Student).where(Student.id.in_({a.student_id for a in attempts})))).scalars()}
    for a in attempts:
        for q in await rules.paper_of(db, ex, a):
            if q.type != Q_THEORY:
                continue
            m = (a.breakdown or {}).get(q.id, {})
            x = questions.setdefault(q.id, {
                "id": q.id, "text": q.text, "image_id": q.image_id, "max": q.marks,
                "guide": q.correct or "", "left": 0, "answered": 0, "empty": 0})
            said = str((a.answers or {}).get(q.id) or "")
            if not said.strip():
                x["empty"] += not m.get("skipped")
                continue
            x["answered"] += 1
            x["left"] += bool(m.get("pending"))
            answers.setdefault(q.id, []).append({
                "attempt_id": a.id, "student": names.get(a.student_id, "—"),
                "attempt_no": a.attempt_no, "answer": said,
                "marks": None if m.get("pending") else m.get("marks", 0),
                "comment": m.get("comment", "")})
    shown = questions.get(question_id or "") or next(
        (q for q in questions.values() if q["left"]), next(iter(questions.values()), None))
    return {
        "exam_id": ex.id, "title": ex.title, "questions": list(questions.values()),
        "left": sum(q["left"] for q in questions.values()),
        "can_edit": ex.scores_status in (SCORES_OPEN, SCORES_RETURNED),
        "writing": ex.status != EXAM_CLOSED,
        "question_id": shown["id"] if shown else None,
        "answers": answers.get(shown["id"], []) if shown else [],
        "images": await pictures(db, school_id, [shown["image_id"]] if shown else []),
    }


@router.post("/attempts/{attempt_id}/theory")
async def mark_theory(attempt_id: str, payload: TheoryMarkIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    """Mark one written answer, or change its mark."""
    a, ex = await _to_mark(db, tenant_scope(user), user, attempt_id)
    was = (a.breakdown or {}).get(payload.question_id)
    if was is None or not was.get("theory"):
        raise HTTPException(404, "That question is not on this student's paper")
    if payload.marks > was["max"]:
        raise HTTPException(422, f"This question carries {was['max']:g} marks at most")
    old = None if was.get("pending") else was["marks"]
    words = payload.comment.strip()
    if old != payload.marks or words != was.get("comment", ""):
        rules.give_mark(a, payload.question_id, payload.marks, comment=words)
        await _log(db, request, user, ex, "update", {
            "written_answer": {"old": old, "new": payload.marks},
            **({"comment": words[:200]} if words else {})}, a)
    await db.commit()
    return {"score": a.score, "max_score": a.max_score, "to_mark": a.to_mark}


@router.post("/exams/{exam_id}/correct-key")
async def correct_key(exam_id: str, payload: KeyIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    """Put a wrong answer key right and mark every paper that carries the
    question again, or give everyone its marks when the question itself is bad."""
    school_id = tenant_scope(user)
    ex = await _held(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    _assert_marks_open(ex)
    qid, changed, sample = payload.question_id, 0, None
    for a in await _attempts(db, ex, hold=True):
        paper = a.paper or rules.freeze(await rules.paper_of(db, ex, a))
        mine = next((q for q in paper if q["id"] == qid), None)
        if mine is None:
            continue
        if sample is None:
            sample = SimpleNamespace(**mine)
            if sample.type == Q_THEORY and not payload.everyone:
                raise HTTPException(422, "Written answers are marked one by one")
            if not payload.everyone:
                _validate_question(SimpleNamespace(**{**mine, "correct": payload.correct}))
        if not payload.everyone:
            a.paper = [{**q, "correct": payload.correct} if q["id"] == qid else q for q in paper]
        if a.status != ATTEMPT_SUBMITTED:
            continue
        before = a.score
        if payload.everyone:
            rules.give_mark(a, qid, mine["marks"])
        else:
            rules.mark(a, await rules.paper_of(db, ex, a), keep_teacher=True, except_for={qid})
        changed += a.score != before
    if sample is None:
        raise HTTPException(404, "No student has that question")
    new = "marks given to everyone"
    if not payload.everyone:
        new = rules.in_words(SimpleNamespace(**{**vars(sample), "correct": payload.correct}),
                             payload.correct)
        # the question it came from had the same wrong key, so put that right too
        source = await db.get(CBTBankQuestion if ex.source == SOURCE_POOL else CBTQuestion, qid)
        if (source is not None and source.school_id == school_id
                and source.type == sample.type and (source.options or []) == sample.options):
            source.correct, source.updated_by = payload.correct, user.id
    await _log(db, request, user, ex, "update", {
        "question": sample.text[:200],
        "answer": {"old": rules.in_words(sample, sample.correct), "new": new},
        "scores_changed": changed, "reason": payload.reason})
    await db.commit()
    return {"changed": changed}


# ------------------------------------------------------- sending and approving
@router.post("/exams/{exam_id}/scores/send")
async def send_scores(exam_id: str, payload: SendScoresIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    """The teacher has inspected the marking and asks for approval."""
    school_id = tenant_scope(user)
    await rules.settle(db, school_id, exam_id)
    ex = await _held(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    _assert_marks_open(ex)
    attempts = await _attempts(db, ex)
    if any(a.status == ATTEMPT_IN_PROGRESS for a in attempts):
        raise HTTPException(409, "Some students are still writing. Close the test first.")
    if ex.status != EXAM_CLOSED and ex.closes_at and rules.now() > rules.utc(ex.closes_at):
        ex.status = EXAM_CLOSED
    if ex.status != EXAM_CLOSED:
        raise HTTPException(409, "Close the test first, so that no more students can start.")
    if not attempts:
        raise HTTPException(409, "No student has sat this test yet.")
    waiting = [x for x in (await db.execute(select(CBTAllowance).where(
        CBTAllowance.exam_id == ex.id, CBTAllowance.start_until > rules.now()))).scalars()
        if x.student_id not in {a.student_id for a in attempts}]
    if waiting:
        st = await db.get(Student, waiting[0].student_id)
        raise HTTPException(409, f"{st.first_name} {st.last_name} may still start this test "
                                 "later. Wait, or take back the later start first.")
    if any(_late_waiting(a) for a in attempts):
        raise HTTPException(409, "Some late answers are waiting. Accept or refuse them first.")
    if left := sum(a.to_mark or 0 for a in attempts):
        raise HTTPException(409, f"{left} written answer{'s are' if left > 1 else ' is'} not "
                                 "marked yet. Mark them first.")
    extra, why = round(payload.extra_marks, 2), payload.extra_reason.strip()
    if extra and extra >= max(a.max_score for a in attempts):
        raise HTTPException(422, "The extra marks cannot be as much as the whole test.")
    if extra and len(why) < 3:
        raise HTTPException(422, "Give the reason for the extra marks.")
    ex.extra_marks, ex.extra_reason = extra, why if extra else None
    ex.replace_typed = payload.replace_typed
    ex.scores_status, ex.scores_note = SCORES_SENT, None
    ex.scores_sent_by, ex.scores_sent_at = user.id, rules.now()
    ex.scores_decided_by = ex.scores_decided_at = None
    await _log(db, request, user, ex, "send", {
        "students": len({a.student_id for a in attempts}), "extra_marks": extra,
        **({"reason": why} if extra else {}),
        **({"replaces_typed_scores": True} if payload.replace_typed else {})})
    await db.commit()
    return {"status": ex.scores_status}


@router.post("/exams/{exam_id}/scores/take-back")
async def take_back_scores(exam_id: str, request: Request, db: DbDep,
                           user: Annotated[User, AuthorRoles]):
    ex = await _held(db, tenant_scope(user), exam_id)
    if ex.scores_status != SCORES_SENT or ex.scores_sent_by != user.id:
        raise HTTPException(409, "There is nothing of yours waiting for approval here.")
    ex.scores_status = SCORES_OPEN
    await _log(db, request, user, ex, "withdraw", {})
    await db.commit()
    return {"status": ex.scores_status}


@router.post("/exams/{exam_id}/scores/approve")
async def approve_scores(exam_id: str, payload: ApproveScoresIn, request: Request, db: DbDep,
                         user: Annotated[User, Approver]):
    """A second person agrees: the scores go on the score sheet and the
    students may see them, unless they owe fees."""
    school_id = tenant_scope(user)
    ex = await _held(db, school_id, exam_id)
    if ex.scores_status != SCORES_SENT:
        raise HTTPException(409, "These scores are not waiting for approval.")
    if _own_test(user, ex):
        raise HTTPException(403, "You set this test or sent its scores, so another person "
                                 "must approve them.")
    if payload.seen_sent_at and rules.utc(payload.seen_sent_at) != rules.utc(ex.scores_sent_at):
        raise HTTPException(409, "These scores were sent again after you opened this page. "
                                 "Reload it and look once more.")
    attempts = await _attempts(db, ex)
    asked = ex.extra_marks or 0
    if payload.extra_marks is not None:
        ex.extra_marks = round(payload.extra_marks, 2)
        if ex.extra_marks and ex.extra_marks >= max(a.max_score for a in attempts):
            raise HTTPException(422, "The extra marks cannot be as much as the whole test.")
        if ex.extra_marks > asked and len(payload.note.strip()) < 3:
            raise HTTPException(422, "You are giving more than the teacher asked for. Say why.")
    ex.scores_status = SCORES_APPROVED
    ex.scores_decided_by, ex.scores_decided_at = user.id, rules.now()
    ex.scores_note = payload.note.strip() or None
    out = await rules.to_score_sheet(db, ex, attempts, user.id, _ip(request))
    await _log(db, request, user, ex, "approve", {
        "extra_marks": {"old": asked, "new": ex.extra_marks} if asked != ex.extra_marks
        else ex.extra_marks,
        "scores_recorded": out["recorded"],
        **({"note": ex.scores_note} if ex.scores_note else {})})
    await db.commit()
    return {"status": ex.scores_status, **out}


@router.post("/exams/{exam_id}/scores/return")
async def return_scores(exam_id: str, payload: ReturnScoresIn, request: Request, db: DbDep,
                        user: Annotated[User, Approver]):
    """Send the scores back to the teacher with a reason. Approved ones too: the
    students stop seeing them until they are approved again."""
    ex = await _held(db, tenant_scope(user), exam_id)
    if ex.scores_status not in (SCORES_SENT, SCORES_APPROVED):
        raise HTTPException(409, "There is nothing here to return.")
    was = ex.scores_status
    ex.scores_status, ex.scores_note = SCORES_RETURNED, payload.note.strip()
    ex.scores_decided_by, ex.scores_decided_at = user.id, rules.now()
    await _log(db, request, user, ex, "reopen" if was == SCORES_APPROVED else "decline",
               {"reason": ex.scores_note})
    await db.commit()
    return {"status": ex.scores_status}


@router.post("/exams/{exam_id}/sync-scores")
async def sync_exam_scores(exam_id: str, request: Request, db: DbDep,
                           user: Annotated[User, Depends(require_roles(
                               Role.TEACHER, *APPROVERS))]):
    """Write approved scores to the score sheet again, for students whose
    results were locked at the time. Running it twice changes nothing."""
    school_id = tenant_scope(user)
    ex = await _held(db, school_id, exam_id)
    if user.role != Role.PRINCIPAL:
        await _assert_can_manage(db, user, school_id, ex)
    if not ex.component_id:
        raise HTTPException(409, "Link this test to a result column first "
                                 "(set “Counts towards”).")
    if ex.scores_status != SCORES_APPROVED:
        raise HTTPException(409, "These scores must be approved before they go on the score sheet.")
    attempts = await _attempts(db, ex)
    out = await rules.to_score_sheet(db, ex, attempts, user.id, _ip(request))
    await db.commit()
    return {"submitted": sum(a.status == ATTEMPT_SUBMITTED for a in attempts),
            "students": len(rules.best_of(attempts)), **out}
