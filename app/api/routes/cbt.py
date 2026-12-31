"""Computer-Based Testing endpoints.

Three audiences share this router:

* **Authors** (teacher of the subject+arm, or school admin) create an exam,
  add questions, then publish it. Once published, questions are frozen.
* **Students** in the exam's arm sit it within its open window. A sitting is
  graded automatically on submit; the score waits for approval (see
  `cbt_review` for that road and `services/cbt_scores` for its rules).
* **Oversight** (school admin, principal) read exams and their result tables
  but never author or sit them.

Teachers are held to the same assignment rule as score entry: they may only
author/manage a CBT for a (subject, arm) pair they actually teach.
"""
from datetime import datetime, timedelta
from random import shuffle
from typing import Annotated

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError

from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import User, Role
from app.models.student import Student
from app.models.academics import ClassArm, SchoolClass, Subject, Term
from app.models.results import AssessmentComponent
from app.models.cbt import (
    CBTAllowance, CBTExam, CBTQuestion, CBTAttempt, CBTBankQuestion, CBTViolation,
    EXAM_DRAFT, EXAM_PUBLISHED, EXAM_CLOSED,
    Q_SINGLE, Q_MULTIPLE, Q_BOOLEAN, Q_SHORT, QUESTION_TYPES,
    ATTEMPT_IN_PROGRESS, ATTEMPT_SUBMITTED, BY_STUDENT, BY_TEACHER, BY_TIME,
    SCORES_APPROVED, SCORES_SENT,
    DIFFICULTIES, EXAM_SOURCES, SOURCE_POOL,
)
from app.schemas import (
    QuestionIn, QuestionOut, ExamIn, ExamPatch, ExamOut, ExamDetailOut, SubmitIn,
    BankQuestionIn, BankQuestionPatch, BankQuestionOut, BankSummary, EventsIn,
    AllowanceIn, ExtendIn, BankImportIn, FromBankIn, StartIn,
)
from app.services import cbt_scores as rules, cbt_watch as watch
from app.services.cbt_import import MAX_UPLOAD_BYTES, parse_document
from app.services.cbt import (
    student_view, bank_can_fill, select_balanced,
)
from app.services.teaching import assert_teaches_subject, assignments_for, teaches
from app.services.audit import record_audit

router = APIRouter(prefix="/api/cbt", tags=["cbt"])

AuthorRoles = Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))
ViewRoles = Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))
StudentRole = Depends(require_roles(Role.STUDENT))
# a random name each device gives itself, so one sitting stays on one device
Device = Annotated[str | None, Header(alias="X-Fiyox-Device", max_length=64)]


_utc, _now = rules.utc, rules.now


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _address(request: Request) -> str | None:
    """Where the student is, past the host's own proxy. Only ever a note."""
    seen = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return seen or _ip(request)


async def _log(db, request: Request, user: User, ex: CBTExam, action: str,
               changes: dict, attempt: CBTAttempt | None = None) -> None:
    await record_audit(db, school_id=ex.school_id, user_id=user.id, action=action,
                       table_name="cbt_attempts" if attempt else "cbt_exams",
                       record_id=attempt.id if attempt else ex.id,
                       changes=changes, ip_address=_ip(request))


async def _has_sittings(db, exam_id: str) -> bool:
    return (await db.execute(select(CBTAttempt.id).where(
        CBTAttempt.exam_id == exam_id).limit(1))).first() is not None


async def _assert_paper_open(db, ex: CBTExam) -> None:
    """Questions are fixed once the test is live, and for good once one student
    has sat it: everyone must be marked on the same paper."""
    if ex.status == EXAM_PUBLISHED:
        raise HTTPException(409, "This test is live — close it before changing questions")
    if await _has_sittings(db, ex.id):
        raise HTTPException(409, "Students have already sat this test, so its questions are "
                                 "fixed. If an answer is wrong, correct the marking on the "
                                 "Results page.")


def _assert_times(ex) -> None:
    if ex.opens_at and ex.closes_at and _utc(ex.closes_at) <= _utc(ex.opens_at):
        raise HTTPException(422, "The closing time must be after the opening time")


async def _save(db, component_id: str | None) -> None:
    """Commit; two people linking a test to the same column at the same moment
    are stopped by the database."""
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if not component_id:
            raise
        raise HTTPException(409, "Another test already records into that column for this class.")


async def _exam(db, school_id: str, exam_id: str) -> CBTExam:
    ex = await db.get(CBTExam, exam_id)
    if ex is None or ex.school_id != school_id or ex.deleted_at is not None:
        raise HTTPException(404, "Exam not found")
    return ex


async def _assert_can_manage(db, user: User, school_id: str, ex: CBTExam) -> None:
    """Author/manage rights: admin passes; a teacher must teach this subject+arm."""
    if user.role in (Role.SCHOOL_ADMIN, Role.SUPER_ADMIN):
        return
    if user.role == Role.TEACHER and await teaches(
            db, school_id, user.id, ex.subject_id, ex.arm_id):
        return
    raise HTTPException(403, "You can only manage tests for classes you teach")


async def _questions(db, school_id: str, exam_id: str) -> list[CBTQuestion]:
    rows = (await db.execute(select(CBTQuestion).where(
        CBTQuestion.school_id == school_id,
        CBTQuestion.exam_id == exam_id,
        CBTQuestion.deleted_at.is_(None)).order_by(CBTQuestion.sequence))).scalars().all()
    return list(rows)


def _validate_question(p: QuestionIn) -> None:
    if p.type not in QUESTION_TYPES:
        raise HTTPException(422, f"Unknown question type '{p.type}'")
    if not (p.text or "").strip():
        raise HTTPException(422, "A question needs some text")
    if not p.marks > 0:
        raise HTTPException(422, "Marks must be greater than zero")
    if p.marks > 100:
        raise HTTPException(422, "One question can carry at most 100 marks")

    if p.type in (Q_SINGLE, Q_MULTIPLE):
        ids = [str(o.get("id")) for o in p.options if o.get("id") is not None]
        if len(ids) < 2:
            raise HTTPException(422, "Give at least two options")
        if len(set(ids)) != len(ids):
            raise HTTPException(422, "Option ids must be unique")
        if p.type == Q_SINGLE:
            if str(p.correct) not in ids:
                raise HTTPException(422, "The correct option must be one of the options")
        else:
            chosen = [str(x) for x in (p.correct or [])]
            if not chosen or any(c not in ids for c in chosen):
                raise HTTPException(422, "Correct answers must be among the options")
    elif p.type == Q_BOOLEAN:
        if not isinstance(p.correct, bool):
            raise HTTPException(422, "A true/false question needs a boolean answer")
    elif p.type == Q_SHORT:
        accepted = [str(x).strip() for x in (p.correct or []) if str(x).strip()]
        if not accepted:
            raise HTTPException(422, "Give at least one accepted answer")


# ---------- label helpers ----------
async def _label_maps(db, school_id: str):
    subjects = {s.id: s.name for s in (await db.execute(select(Subject).where(
        Subject.school_id == school_id))).scalars().all()}
    arms = {a.id: a for a in (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id))).scalars().all()}
    classes = {c.id: c.name for c in (await db.execute(select(SchoolClass).where(
        SchoolClass.school_id == school_id))).scalars().all()}
    components = {c.id: c.name for c in (await db.execute(
        select(AssessmentComponent).where(
            AssessmentComponent.school_id == school_id))).scalars().all()}

    def arm_label(arm_id: str) -> str:
        a = arms.get(arm_id)
        if not a:
            return ""
        return f"{classes.get(a.class_id, '')} {a.name}".strip()

    return subjects, arm_label, components


def _exam_out(ex: CBTExam, subjects: dict, arm_label, components: dict) -> ExamOut:
    o = ExamOut.model_validate(ex)
    o.subject_name = subjects.get(ex.subject_id)
    o.class_label = arm_label(ex.arm_id)
    o.component_name = components.get(ex.component_id) if ex.component_id else None
    return o


async def _detail_out(db, ex: CBTExam, questions: list) -> ExamDetailOut:
    out = ExamDetailOut.model_validate(_exam_out(ex, *await _label_maps(db, ex.school_id)))
    out.instructions, out.pin = ex.instructions, ex.pin
    out.has_sittings = await _has_sittings(db, ex.id)
    out.questions = [QuestionOut.model_validate(q) for q in questions]
    return out


async def _validate_component(db, school_id: str, component_id: str | None):
    """A test may only point at one of its own school's result-sheet columns."""
    if not component_id:
        return
    comp = await db.get(AssessmentComponent, component_id)
    if comp is None or comp.school_id != school_id:
        raise HTTPException(422, "Unknown assessment component")


async def _assert_component_free(db, school_id: str, subject_id: str, arm_id: str,
                                 term_id: str, component_id: str | None, exclude_exam_id: str | None):
    """Only one CBT may feed a given result column for a class's subject in a term.

    Two tests both writing into, say, JSS1 A Maths "Test 1" this term would overwrite
    each other's marks, so the second mapping is refused with a message naming
    the test that already holds the column. Null (practice) never clashes.
    """
    if not component_id:
        return
    clash = (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id,
        CBTExam.subject_id == subject_id,
        CBTExam.arm_id == arm_id,
        CBTExam.term_id == term_id,
        CBTExam.component_id == component_id,
        CBTExam.deleted_at.is_(None)))).scalars().first()
    if clash is not None and clash.id != exclude_exam_id:
        comp = await db.get(AssessmentComponent, component_id)
        col = comp.name if comp else "that column"
        raise HTTPException(
            409,
            f"“{clash.title}” already records into {col} for this class this "
            f"term. Pick a different column, or set that test to “practice only” "
            f"first.")


# ==================================================================
# Authoring
# ==================================================================
@router.post("/exams", response_model=ExamDetailOut, status_code=201)
async def create_exam(payload: ExamIn, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    # validate the subject/arm/term belong to this school
    for model, _id, label in ((Subject, payload.subject_id, "subject"),
                              (ClassArm, payload.arm_id, "class"),
                              (Term, payload.term_id, "term")):
        row = await db.get(model, _id)
        if row is None or row.school_id != school_id:
            raise HTTPException(422, f"Unknown {label}")
    # teacher may only create for a subject+arm they teach
    if user.role == Role.TEACHER and not await teaches(
            db, school_id, user.id, payload.subject_id, payload.arm_id):
        raise HTTPException(403, "You can only create tests for classes you teach")
    await _validate_component(db, school_id, payload.component_id)
    await _assert_component_free(db, school_id, payload.subject_id,
                                 payload.arm_id, payload.term_id, payload.component_id, None)
    if payload.source not in EXAM_SOURCES:
        raise HTTPException(422, "Question source must be 'manual' or 'pool'")
    _assert_times(payload)

    ex = CBTExam(school_id=school_id, status=EXAM_DRAFT,
                 created_by=user.id, updated_by=user.id,
                 **{**payload.model_dump(), "proctored": bool(payload.component_id)
                    if payload.proctored is None else payload.proctored})
    db.add(ex)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Another test already records into that column for this class.")
    await _log(db, request, user, ex, "create", {"title": payload.title})
    await db.commit()
    await db.refresh(ex)
    return await _detail_out(db, ex, [])


@router.get("/exams", response_model=list[ExamOut])
async def list_exams(db: DbDep, user: Annotated[User, ViewRoles]):
    """Exams this staff member may see.

    Admin/principal: the whole school. Teacher: exams for the (subject, arm)
    pairs they teach, plus any they created themselves.
    """
    school_id = tenant_scope(user)
    rows = (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id,
        CBTExam.deleted_at.is_(None)).order_by(CBTExam.created_at.desc()))).scalars().all()

    if user.role == Role.TEACHER:
        pairs = {(a.subject_id, a.arm_id)
                 for a in await assignments_for(db, school_id, user.id)}
        rows = [e for e in rows
                if (e.subject_id, e.arm_id) in pairs or e.created_by == user.id]

    subjects, arm_label, components = await _label_maps(db, school_id)
    return [_exam_out(e, subjects, arm_label, components) for e in rows]


@router.get("/exams/{exam_id}", response_model=ExamDetailOut)
async def get_exam(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    # a teacher may only open the detail of exams they manage
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    return await _detail_out(db, ex, await _questions(db, school_id, exam_id))


# what may still change once one student has started, and what fixes the paper
# itself as soon as the test is published
AFTER_START = {"title", "instructions", "closes_at", "pin", "max_attempts",
               "component_id", "show_results_immediately"}
OF_THE_PAPER = {"source", "pool_size", "difficulty_ratio"}


def _same(a, b) -> bool:
    if isinstance(a, datetime) and isinstance(b, datetime):
        return _utc(a) == _utc(b)
    return a == b


async def _move_deadlines(db, ex: CBTExam, old: datetime) -> None:
    """The closing time has moved later: give back the minutes it had cut from
    students who are writing. An earlier one takes nothing from them."""
    given = {x.student_id: x for x in await _allowances(db, ex)}
    for a in (await db.execute(select(CBTAttempt).where(
            CBTAttempt.exam_id == ex.id, CBTAttempt.status == ATTEMPT_IN_PROGRESS)
            .with_for_update().execution_options(populate_existing=True))).scalars():
        al = given.get(a.student_id)
        cut_at = old + timedelta(minutes=al.extra_minutes if al else 0)
        if a.deadline_at and _utc(a.deadline_at) == cut_at:
            a.deadline_at = max(cut_at, _allowed_until(ex, al, _utc(a.started_at)))


@router.patch("/exams/{exam_id}", response_model=ExamOut)
async def update_exam(exam_id: str, payload: ExamPatch, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    data = {k: v for k, v in payload.model_dump(exclude_unset=True).items()
            if v is not None or k in ("opens_at", "closes_at", "component_id", "pin")}
    data = {k: v for k, v in data.items() if not _same(getattr(ex, k), v)}
    if ex.status != EXAM_DRAFT and set(data) & OF_THE_PAPER:
        raise HTTPException(409, "Take the test back to draft before changing its questions")
    if set(data) - AFTER_START and await _has_sittings(db, ex.id):
        raise HTTPException(409, "Students have already started this test, so its length and "
                                 "rules are fixed. To give more time, use extra time.")
    if "component_id" in data and data["component_id"] != ex.component_id:
        if ex.scores_status in (SCORES_SENT, SCORES_APPROVED):
            raise HTTPException(409, "These scores are with the principal or already approved. "
                                     "Ask for them to be returned before changing the column.")
        await _validate_component(db, school_id, data["component_id"])
        await _assert_component_free(db, school_id, ex.subject_id, ex.arm_id,
                                     ex.term_id, data["component_id"], exclude_exam_id=ex.id)
    if data.get("source") and data["source"] not in EXAM_SOURCES:
        raise HTTPException(422, "Question source must be 'manual' or 'pool'")
    if ex.status == EXAM_PUBLISHED and data.get("closes_at") and _utc(data["closes_at"]) <= _now():
        raise HTTPException(422, "That closing time has already passed. To end the test now, "
                                 "press Close test.")
    if ("max_attempts" in data and data["max_attempts"] < ex.max_attempts
            and await _has_sittings(db, ex.id)):
        raise HTTPException(409, "Students have already started, so attempts can only be raised")
    old_close = _utc(ex.closes_at)
    before = {k: getattr(ex, k) for k in data}
    for k, v in data.items():
        setattr(ex, k, v)
    _assert_times(ex)
    if "closes_at" in data and old_close and (not ex.closes_at or _utc(ex.closes_at) > old_close):
        await _move_deadlines(db, ex, old_close)
    ex.updated_by = user.id
    changed = {k: {"old": before[k], "new": v} for k, v in data.items()}
    if "pin" in changed:                # that it changed, never what it is
        changed["pin"] = {w: "set" if v else "none" for w, v in changed["pin"].items()}
    if "component_id" in changed:
        cols = (await _label_maps(db, school_id))[2]
        was = changed.pop("component_id")
        changed["counts_towards"] = {k: cols.get(v, "practice only") for k, v in was.items()}
    if changed:
        await _log(db, request, user, ex, "update", {
            k: {w: x.isoformat() if isinstance(x, datetime) else x for w, x in v.items()}
            for k, v in changed.items()})
    await _save(db, ex.component_id)
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    return _exam_out(ex, subjects, arm_label, components)


@router.delete("/exams/{exam_id}", status_code=204)
async def delete_exam(exam_id: str, request: Request, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.scores_status in (SCORES_SENT, SCORES_APPROVED):
        raise HTTPException(409, "These scores are with the principal or already approved, "
                                 "so the test cannot be deleted.")
    await rules.settle(db, school_id, ex.id)
    if (await db.execute(select(CBTAttempt.id).where(
            CBTAttempt.exam_id == ex.id,
            CBTAttempt.status == ATTEMPT_IN_PROGRESS).limit(1))).first():
        raise HTTPException(409, "A student is writing this test now. Close it first.")
    ex.deleted_at = _now()
    ex.updated_by = user.id
    await _log(db, request, user, ex, "delete", {"title": ex.title, "status": ex.status})
    await db.commit()


# ---------- questions ----------
@router.post("/exams/{exam_id}/questions", response_model=QuestionOut, status_code=201)
async def add_question(exam_id: str, payload: QuestionIn, request: Request, db: DbDep,
                       user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await _assert_paper_open(db, ex)
    _validate_question(payload)
    # default the sequence to the end of the paper
    seq = payload.sequence
    if not seq:
        count = (await db.execute(select(func.count()).select_from(CBTQuestion).where(
            CBTQuestion.exam_id == exam_id,
            CBTQuestion.deleted_at.is_(None)))).scalar() or 0
        seq = count + 1
    q = CBTQuestion(school_id=school_id, exam_id=exam_id, created_by=user.id,
                    updated_by=user.id,
                    type=payload.type, text=payload.text, options=payload.options,
                    correct=payload.correct, marks=payload.marks, sequence=seq)
    db.add(q)
    await db.flush()
    await record_audit(
        db, school_id=school_id, user_id=user.id, action="create",
        table_name="cbt_questions", record_id=q.id,
        changes={"text": {"old": None, "new": q.text},
                 "correct": {"old": None, "new": q.correct},
                 "marks": {"old": None, "new": q.marks}},
        ip_address=_ip(request))
    await db.commit()
    await db.refresh(q)
    return q


@router.patch("/exams/{exam_id}/questions/{qid}", response_model=QuestionOut)
async def update_question(exam_id: str, qid: str, payload: QuestionIn,
                          request: Request, db: DbDep,
                          user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await _assert_paper_open(db, ex)
    q = await db.get(CBTQuestion, qid)
    if q is None or q.exam_id != exam_id or q.school_id != school_id or q.deleted_at:
        raise HTTPException(404, "Question not found")
    _validate_question(payload)
    before = {"text": q.text, "correct": q.correct, "marks": q.marks}
    q.type, q.text, q.options = payload.type, payload.text, payload.options
    q.correct, q.marks = payload.correct, payload.marks
    if payload.sequence:
        q.sequence = payload.sequence
    q.updated_by = user.id
    # exam-integrity change (incl. the answer key) — keep it on the audit trail
    await record_audit(
        db, school_id=school_id, user_id=user.id, action="update",
        table_name="cbt_questions", record_id=q.id,
        changes={"text": {"old": before["text"], "new": q.text},
                 "correct": {"old": before["correct"], "new": q.correct},
                 "marks": {"old": before["marks"], "new": q.marks}},
        ip_address=_ip(request))
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/exams/{exam_id}/questions/{qid}", status_code=204)
async def delete_question(exam_id: str, qid: str, request: Request, db: DbDep,
                          user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await _assert_paper_open(db, ex)
    q = await db.get(CBTQuestion, qid)
    if q is None or q.exam_id != exam_id or q.school_id != school_id or q.deleted_at:
        raise HTTPException(404, "Question not found")
    q.deleted_at = _now()
    await record_audit(
        db, school_id=school_id, user_id=user.id, action="delete",
        table_name="cbt_questions", record_id=q.id,
        changes={"deleted": {"old": False, "new": True}},
        ip_address=_ip(request))
    await db.commit()


@router.post("/exams/{exam_id}/questions/from-bank")
async def add_questions_from_bank(exam_id: str, payload: FromBankIn, db: DbDep,
                                  user: Annotated[User, AuthorRoles]):
    """Copy a balanced set of the subject's bank questions into a draft exam
    as real, attached questions. Lets a teacher fill any test from the bank
    without retyping — the copies are a frozen snapshot, so later bank edits
    don't change a test that's already been filled."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.status != EXAM_DRAFT:
        raise HTTPException(409, "Only a draft test can be filled from the bank")
    await _assert_paper_open(db, ex)
    if payload.count <= 0:
        raise HTTPException(422, "Choose how many questions to add")
    bank = (await db.execute(select(CBTBankQuestion).where(
        CBTBankQuestion.school_id == school_id,
        CBTBankQuestion.subject_id == ex.subject_id,
        CBTBankQuestion.active.is_(True),
        CBTBankQuestion.deleted_at.is_(None)))).scalars().all()
    if not bank:
        raise HTTPException(409, "Your question bank has no questions for this subject yet.")
    chosen = select_balanced(list(bank), payload.count, payload.difficulty_ratio)
    start = (await db.execute(select(func.count()).select_from(CBTQuestion).where(
        CBTQuestion.exam_id == exam_id,
        CBTQuestion.deleted_at.is_(None)))).scalar() or 0
    for i, bq in enumerate(chosen, start=1):
        db.add(CBTQuestion(
            school_id=school_id, exam_id=exam_id, created_by=user.id, updated_by=user.id,
            type=bq.type, text=bq.text, options=bq.options, correct=bq.correct,
            marks=bq.marks, sequence=start + i))
    await db.commit()
    return {"added": len(chosen), "requested": payload.count, "bank_total": len(bank)}


async def _bank_counts(db, school_id: str, subject_id: str) -> dict:
    """Per-difficulty counts (plus overall average marks) of the active bank
    questions for one subject — used to validate and size a pool exam."""
    rows = (await db.execute(select(
        CBTBankQuestion.difficulty, func.count(), func.avg(CBTBankQuestion.marks),
    ).where(
        CBTBankQuestion.school_id == school_id,
        CBTBankQuestion.subject_id == subject_id,
        CBTBankQuestion.active.is_(True),
        CBTBankQuestion.deleted_at.is_(None),
    ).group_by(CBTBankQuestion.difficulty))).all()
    counts = {d: 0 for d in DIFFICULTIES}
    n = 0
    marks_total = 0.0
    for diff, cnt, avg in rows:
        if diff in counts:
            counts[diff] = cnt
        n += cnt
        marks_total += float(avg or 0) * cnt
    counts["avg_marks"] = (marks_total / n) if n else 1.0
    return counts


@router.post("/exams/{exam_id}/publish", response_model=ExamOut)
async def publish_exam(exam_id: str, request: Request, db: DbDep,
                       user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.scores_status in (SCORES_SENT, SCORES_APPROVED):
        raise HTTPException(409, "These scores are with the principal or already approved, "
                                 "so the test cannot be opened again.")
    if ex.closes_at and _utc(ex.closes_at) <= _now():
        raise HTTPException(409, "The closing time has already passed, so no student could "
                                 "start. Change the closing time first.")

    if ex.source == SOURCE_POOL:
        counts = await _bank_counts(db, school_id, ex.subject_id)
        ok, msg = bank_can_fill(counts, ex.pool_size, ex.difficulty_ratio)
        if not ok:
            raise HTTPException(409, msg)
        ex.question_count = ex.pool_size
        ex.total_marks = round(ex.pool_size * counts["avg_marks"], 2)
        audit_changes = {"source": "pool", "pool_size": ex.pool_size}
    else:
        qs = await _questions(db, school_id, exam_id)
        if not qs:
            raise HTTPException(409, "Add at least one question before publishing")
        ex.total_marks = sum(q.marks for q in qs)
        ex.question_count = len(qs)
        audit_changes = {"questions": len(qs), "total_marks": ex.total_marks}

    ex.status = EXAM_PUBLISHED
    ex.updated_by = user.id
    await record_audit(db, school_id=school_id, user_id=user.id, action="publish",
                       table_name="cbt_exams", record_id=ex.id,
                       changes=audit_changes,
                       ip_address=_ip(request))
    await db.commit()
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    return _exam_out(ex, subjects, arm_label, components)


@router.post("/exams/{exam_id}/unpublish", response_model=ExamOut)
async def unpublish_exam(exam_id: str, request: Request, db: DbDep,
                         user: Annotated[User, AuthorRoles]):
    """Back to draft, to change its questions. Only while nobody has started."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.status == EXAM_DRAFT:
        raise HTTPException(409, "This test is already a draft")
    if await _has_sittings(db, ex.id):
        raise HTTPException(409, "Students have already started this test, so it cannot go back "
                                 "to draft.")
    await _log(db, request, user, ex, "update", {"status": {"old": ex.status, "new": EXAM_DRAFT}})
    ex.status, ex.updated_by = EXAM_DRAFT, user.id
    await db.commit()
    return _exam_out(ex, *await _label_maps(db, school_id))


@router.post("/exams/{exam_id}/close", response_model=ExamOut)
async def close_exam(exam_id: str, request: Request, db: DbDep,
                     user: Annotated[User, AuthorRoles]):
    """Close the test. Anyone still writing is ended and marked on what is saved."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await rules.settle(db, school_id, ex.id)
    writing = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.exam_id == ex.id, CBTAttempt.status == ATTEMPT_IN_PROGRESS)
        .with_for_update().execution_options(populate_existing=True))).scalars().all()
    for a in writing:
        await rules.finish(db, ex, a, BY_TEACHER)
    await _log(db, request, user, ex, "end", {
        "status": {"old": ex.status, "new": EXAM_CLOSED}, "ended_while_writing": len(writing)})
    ex.status = EXAM_CLOSED
    ex.updated_by = user.id
    await db.commit()
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    return _exam_out(ex, subjects, arm_label, components)


# ---------- question bank ----------
async def _bank_question(db, school_id: str, qid: str) -> CBTBankQuestion:
    q = await db.get(CBTBankQuestion, qid)
    if q is None or q.school_id != school_id or q.deleted_at is not None:
        raise HTTPException(404, "Bank question not found")
    return q


async def _assert_subject(db, school_id: str, subject_id: str) -> None:
    row = await db.get(Subject, subject_id)
    if row is None or row.school_id != school_id:
        raise HTTPException(422, "Unknown subject")


@router.post("/bank", response_model=BankQuestionOut, status_code=201)
async def add_bank_question(payload: BankQuestionIn, db: DbDep,
                            user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    await _assert_subject(db, school_id, payload.subject_id)
    await assert_teaches_subject(db, user, school_id, payload.subject_id)
    if payload.difficulty not in DIFFICULTIES:
        raise HTTPException(422, "Difficulty must be easy, medium or hard")
    _validate_question(payload)  # same per-type option/key checks as exam questions
    q = CBTBankQuestion(school_id=school_id, created_by=user.id, updated_by=user.id,
                        **payload.model_dump())
    db.add(q)
    await db.commit()
    await db.refresh(q)
    return q


@router.post("/bank/parse")
async def parse_bank_upload(db: DbDep, user: Annotated[User, AuthorRoles],
                            file: UploadFile = File(...)):
    """Extract questions from an uploaded Word/PDF for review before importing.
    Nothing is saved here — the client previews/edits, then calls /bank/import."""
    tenant_scope(user)
    data = await file.read(MAX_UPLOAD_BYTES + 1)     # one byte more is already too much
    try:
        parsed = parse_document(file.filename or "", data)
    except ValueError as e:
        raise HTTPException(422, str(e))
    questions = [p.as_dict() for p in parsed]
    if not questions:
        raise HTTPException(422, "No questions were found. Check the document "
                                 "uses numbered questions with A) B) C) options "
                                 "and an 'Answer:' line.")
    return {
        "count": len(questions),
        "valid": sum(1 for q in questions if not q["issues"]),
        "questions": questions,
    }


@router.post("/bank/import")
async def import_bank_questions(payload: BankImportIn, db: DbDep,
                                user: Annotated[User, AuthorRoles]):
    """Save a reviewed batch to the bank. Invalid items are skipped with a
    reason so the teacher can fix them, rather than failing the whole upload."""
    school_id = tenant_scope(user)
    await _assert_subject(db, school_id, payload.subject_id)
    await assert_teaches_subject(db, user, school_id, payload.subject_id)
    created, errors = 0, []
    for i, item in enumerate(payload.questions):
        if item.difficulty not in DIFFICULTIES:
            errors.append({"index": i, "error": "Difficulty must be easy, medium or hard"})
            continue
        try:
            _validate_question(item)
        except HTTPException as e:
            errors.append({"index": i, "error": e.detail})
            continue
        db.add(CBTBankQuestion(
            school_id=school_id, subject_id=payload.subject_id,
            created_by=user.id, updated_by=user.id,
            topic=item.topic, difficulty=item.difficulty, type=item.type,
            text=item.text, options=item.options, correct=item.correct,
            marks=item.marks))
        created += 1
    await db.commit()
    return {"created": created, "skipped": len(errors), "errors": errors}


@router.get("/bank", response_model=list[BankQuestionOut])
async def list_bank_questions(
    db: DbDep, user: Annotated[User, AuthorRoles],
    subject_id: str | None = Query(None), difficulty: str | None = Query(None),
    topic: str | None = Query(None),
):
    school_id = tenant_scope(user)
    stmt = select(CBTBankQuestion).where(
        CBTBankQuestion.school_id == school_id,
        CBTBankQuestion.deleted_at.is_(None))
    # the bank holds the answers: a teacher sees only the subjects they teach
    if subject_id:
        await assert_teaches_subject(db, user, school_id, subject_id)
        stmt = stmt.where(CBTBankQuestion.subject_id == subject_id)
    elif user.role == Role.TEACHER:
        stmt = stmt.where(CBTBankQuestion.subject_id.in_(
            {a.subject_id for a in await assignments_for(db, school_id, user.id)
             if a.subject_id}))
    if difficulty:
        stmt = stmt.where(CBTBankQuestion.difficulty == difficulty)
    if topic:
        stmt = stmt.where(CBTBankQuestion.topic == topic)
    rows = (await db.execute(stmt.order_by(CBTBankQuestion.created_at.desc()))).scalars().all()
    subjects, _arm, _comp = await _label_maps(db, school_id)
    out = []
    for q in rows:
        item = BankQuestionOut.model_validate(q)
        item.subject_name = subjects.get(q.subject_id)
        out.append(item)
    return out


@router.get("/bank/summary", response_model=BankSummary)
async def bank_summary(subject_id: str, db: DbDep,
                       user: Annotated[User, AuthorRoles]):
    """Difficulty counts for a subject — drives the balancing UI."""
    school_id = tenant_scope(user)
    await _assert_subject(db, school_id, subject_id)
    await assert_teaches_subject(db, user, school_id, subject_id)
    counts = await _bank_counts(db, school_id, subject_id)
    return BankSummary(
        subject_id=subject_id,
        easy=counts["easy"], medium=counts["medium"], hard=counts["hard"],
        total=counts["easy"] + counts["medium"] + counts["hard"])


@router.patch("/bank/{qid}", response_model=BankQuestionOut)
async def update_bank_question(qid: str, payload: BankQuestionPatch, db: DbDep,
                               user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    q = await _bank_question(db, school_id, qid)
    await assert_teaches_subject(db, user, school_id, q.subject_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("difficulty") and data["difficulty"] not in DIFFICULTIES:
        raise HTTPException(422, "Difficulty must be easy, medium or hard")
    for k, v in data.items():
        setattr(q, k, v)
    _validate_question(q)  # re-check the merged question is well-formed
    q.updated_by = user.id
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/bank/{qid}", status_code=204)
async def delete_bank_question(qid: str, db: DbDep,
                               user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    q = await _bank_question(db, school_id, qid)
    await assert_teaches_subject(db, user, school_id, q.subject_id)
    q.deleted_at = _now()
    q.updated_by = user.id
    await db.commit()


# ==================================================================
# Sitting (student)
# ==================================================================
async def _my_student(db, user: User, school_id: str) -> Student:
    st = (await db.execute(select(Student).where(
        Student.school_id == school_id, Student.user_id == user.id,
        Student.deleted_at.is_(None)))).scalars().first()
    if st is None:
        raise HTTPException(403, "No student record is linked to your account")
    return st


def _open_now(ex: CBTExam, now: datetime) -> bool:
    if ex.status != EXAM_PUBLISHED:
        return False
    if ex.opens_at and now < _utc(ex.opens_at):
        return False
    if ex.closes_at and now > _utc(ex.closes_at):
        return False
    return True


async def _what_student_sees(db, ex: CBTExam, a: CBTAttempt, owing: bool | None = None) -> dict:
    """The score, or why there is none yet. `state` is the one thing the screen
    needs: waiting (for approval), withheld (fees) or shown."""
    if a.status != ATTEMPT_SUBMITTED:
        return {"state": "writing"}
    late = bool(a.late_answers) and a.late_accepted is None
    if not rules.score_open(ex):
        return {"state": "waiting", "late_waiting": late}
    if owing is None:
        owing = await rules.owes(db, ex.school_id, a.student_id, ex.term_id)
    if owing:
        return {"state": "withheld"}
    # marks the teacher has only asked for are not the student's yet
    final = rules.final_score(ex, a) if ex.scores_status == SCORES_APPROVED else a.score
    return {"state": "shown", "score": final, "max_score": a.max_score,
            "percent": round(final / a.max_score * 100) if a.max_score else 0,
            "extra_marks": round(final - a.score, 2),
            "corrections": rules.corrections_open(ex)}


@router.get("/available")
async def available_exams(db: DbDep, user: Annotated[User, StudentRole]):
    """Tests the student can take, and the ones they have sat, newest first."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    await rules.settle(db, school_id, student_id=st.id)
    now = _now()
    mine: dict[str, list[CBTAttempt]] = {}
    for a in (await db.execute(select(CBTAttempt).where(
            CBTAttempt.school_id == school_id, CBTAttempt.student_id == st.id)
            .order_by(CBTAttempt.attempt_no))).scalars():
        mine.setdefault(a.exam_id, []).append(a)
    given = {x.exam_id: x for x in (await db.execute(select(CBTAllowance).where(
        CBTAllowance.school_id == school_id, CBTAllowance.student_id == st.id))).scalars()}
    late = [i for i, x in given.items() if x.start_until and now <= _utc(x.start_until)]
    exams = (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id, CBTExam.deleted_at.is_(None),
        ((CBTExam.arm_id == st.current_arm_id) & (
            (CBTExam.status == EXAM_PUBLISHED)
            | (CBTExam.id.in_(late) & (CBTExam.status == EXAM_CLOSED))))
        | CBTExam.id.in_(list(mine)))
        .order_by(CBTExam.created_at.desc()))).scalars().all()
    subjects, _arm, _comp = await _label_maps(db, school_id)
    owing: dict[str, bool] = {}

    out = []
    for ex in exams:
        attempts = mine.get(ex.id, [])
        in_progress = next((a for a in attempts if a.status == ATTEMPT_IN_PROGRESS), None)
        used, last = len(attempts), attempts[-1] if attempts else None
        al = given.get(ex.id)
        most = _attempts_for(ex, al)
        open_now = _open_for(ex, al, now) and ex.arm_id == st.current_arm_id
        can_start = in_progress is not None or (open_now and used < most)
        # nothing is worked out for a score nobody may see yet
        result = {}
        if last is not None:
            if rules.score_open(ex) and ex.term_id not in owing:
                owing[ex.term_id] = await rules.owes(db, school_id, st.id, ex.term_id)
            best = rules.best_of(attempts).get(st.id, last)
            result = await _what_student_sees(db, ex, best, owing.get(ex.term_id))
            result["attempt_id"] = best.id
        out.append({
            "id": ex.id, "title": ex.title,
            "subject_name": subjects.get(ex.subject_id),
            "duration_minutes": ex.duration_minutes + (al.extra_minutes if al else 0),
            "question_count": ex.question_count, "total_marks": ex.total_marks,
            "opens_at": _utc(ex.opens_at), "closes_at": _utc(ex.closes_at),
            "start_until": _utc(al.start_until) if al and _late_start(ex, al, now) else None,
            "open_now": open_now, "closed": ex.status == EXAM_CLOSED,
            "attempts_used": used, "max_attempts": most,
            "can_start": can_start,
            "in_progress_attempt": in_progress.id if in_progress else None,
            "last_attempt_id": last.id if last else None,
            "last_status": last.status if last else None,
            "result": result or None,
        })
    return out


def _build_attempt_order(ex: CBTExam, questions: list) -> tuple[list, dict]:
    """Freeze a unique question + option order for one sitting."""
    qs = list(questions)
    if ex.shuffle_questions:
        shuffle(qs)
    question_order = [q.id for q in qs]
    option_orders: dict = {}
    if ex.shuffle_options:
        for q in qs:
            if q.type in (Q_SINGLE, Q_MULTIPLE) and q.options:
                ids = [str(o.get("id")) for o in q.options if o.get("id") is not None]
                shuffle(ids)
                option_orders[q.id] = ids
    return question_order, option_orders


def _sitting_view(q, option_orders: dict) -> dict:
    """student_view with this attempt's option order applied."""
    v = student_view(q)
    order = (option_orders or {}).get(q.id)
    if order and v["options"]:
        pos = {oid: i for i, oid in enumerate(order)}
        v["options"] = sorted(v["options"], key=lambda o: pos.get(str(o["id"]), 999))
    return v


async def _allowances(db, ex: CBTExam) -> list[CBTAllowance]:
    return [x for x in (await db.execute(select(CBTAllowance).where(
        CBTAllowance.school_id == ex.school_id,
        CBTAllowance.exam_id == ex.id))).scalars() if x.gives]


async def _allowance(db, ex: CBTExam, student_id: str) -> CBTAllowance | None:
    return (await db.execute(select(CBTAllowance).where(
        CBTAllowance.school_id == ex.school_id, CBTAllowance.exam_id == ex.id,
        CBTAllowance.student_id == student_id))).scalars().first()


def _late_start(ex: CBTExam, al: CBTAllowance | None, now: datetime) -> bool:
    """Has the teacher let this student start after the class? It holds after the
    test is closed too, until the scores go for approval."""
    return bool(al and al.start_until and now <= _utc(al.start_until)
                and ex.status in (EXAM_PUBLISHED, EXAM_CLOSED)
                and ex.scores_status not in (SCORES_SENT, SCORES_APPROVED)
                and not (ex.opens_at and now < _utc(ex.opens_at)))


def _open_for(ex: CBTExam, al: CBTAllowance | None, now: datetime) -> bool:
    return _open_now(ex, now) or _late_start(ex, al, now)


def _attempts_for(ex: CBTExam, al: CBTAllowance | None) -> int:
    return ex.max_attempts + (al.extra_attempts if al else 0)


def _allowed_until(ex: CBTExam, al: CBTAllowance | None, start: datetime) -> datetime:
    """When a sitting begun at `start` ends: its full length, or the closing time.
    Extra minutes run past the closing time; a late starter gets the full length."""
    extra = timedelta(minutes=al.extra_minutes if al else 0)
    end = start + timedelta(minutes=ex.duration_minutes) + extra
    if ex.closes_at is None or _late_start(ex, al, start):
        return end
    return min(end, _utc(ex.closes_at) + extra)


PIN_TRIES, PIN_WAIT = 5, timedelta(minutes=5)


async def _check_pin(db, ex: CBTExam, st: Student, al: CBTAllowance | None,
                     given: str | None) -> None:
    """The PIN, with a pause after five wrong ones so it cannot be guessed."""
    if not ex.pin:
        return
    now = _now()
    if al and al.pin_wait_until and now < _utc(al.pin_wait_until):
        raise HTTPException(429, {"code": "pin", "message": "Too many wrong PINs. Wait five "
                                  "minutes, or ask your teacher."})
    if given and given.strip() == ex.pin:
        return
    if not given:
        raise HTTPException(403, {"code": "pin", "message": "Enter the PIN your teacher gives "
                                  "in the room."})
    if al is None:
        al = CBTAllowance(school_id=ex.school_id, exam_id=ex.id, student_id=st.id, pin_tries=0)
        db.add(al)
    al.pin_tries = (al.pin_tries or 0) + 1
    if al.pin_tries >= PIN_TRIES:
        al.pin_tries, al.pin_wait_until = 0, now + PIN_WAIT
    try:
        await db.commit()
    except IntegrityError:              # two wrong tries at once; one of them counts
        await db.rollback()
    raise HTTPException(403, {"code": "pin", "message": "That PIN is not right. Check it with "
                              "your teacher."})


@router.get("/exams/{exam_id}/briefing")
async def briefing(exam_id: str, db: DbDep, user: Annotated[User, StudentRole],
                   device: Device = None):
    """What a student reads before the clock starts. Looking at it starts nothing."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    ex = await _exam(db, school_id, exam_id)
    await rules.settle(db, school_id, ex.id, st.id)
    attempts = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.exam_id == ex.id, CBTAttempt.student_id == st.id)
        .order_by(CBTAttempt.attempt_no))).scalars().all()
    # another class's test is not this student's to read about
    if (ex.arm_id != st.current_arm_id or ex.status == EXAM_DRAFT) and not attempts:
        raise HTTPException(404, "Exam not found")
    now = _now()
    writing = next((a for a in attempts if a.status == ATTEMPT_IN_PROGRESS), None)
    al = await _allowance(db, ex, st.id)
    left = _attempts_for(ex, al) - len(attempts)
    why = None
    if writing is None:
        if ex.opens_at and now < _utc(ex.opens_at) and ex.status == EXAM_PUBLISHED:
            why = "not_yet"
        elif not _open_for(ex, al, now) or ex.arm_id != st.current_arm_id:
            why = "closed"
        elif left <= 0:
            why = "used"
    subject = await db.get(Subject, ex.subject_id)
    return {
        "id": ex.id, "title": ex.title, "subject_name": subject.name if subject else None,
        "instructions": ex.instructions, "question_count": ex.question_count,
        "total_marks": ex.total_marks,
        "duration_minutes": ex.duration_minutes + (al.extra_minutes if al else 0),
        "extra_minutes": al.extra_minutes if al else 0, "needs_pin": bool(ex.pin),
        "minutes_now": max(1, round((_allowed_until(ex, al, now) - now).total_seconds() / 60)),
        "attempts_left": max(0, left), "max_attempts": _attempts_for(ex, al),
        "proctored": ex.proctored, "max_violations": ex.max_violations,
        "shows_score": rules.score_open(ex), "opens_at": _utc(ex.opens_at),
        "closes_at": _utc(ex.closes_at), "server_now": now, "cannot_start": why,
        "in_progress": writing.id if writing else None,
        "elsewhere": bool(writing) and watch.other_device(ex, writing, device),
        "last_attempt_id": attempts[-1].id if attempts else None,
    }


@router.post("/exams/{exam_id}/start")
async def start_exam(exam_id: str, request: Request, db: DbDep,
                     user: Annotated[User, StudentRole], payload: StartIn | None = None,
                     device: Device = None):
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    ex = await _exam(db, school_id, exam_id)
    await rules.settle(db, school_id, ex.id, st.id)
    now = _now()

    async def sittings() -> tuple[list[CBTAttempt], CBTAttempt | None]:
        rows = (await db.execute(select(CBTAttempt).where(
            CBTAttempt.school_id == school_id, CBTAttempt.exam_id == ex.id,
            CBTAttempt.student_id == st.id).order_by(CBTAttempt.attempt_no))).scalars().all()
        return list(rows), next((a for a in rows if a.status == ATTEMPT_IN_PROGRESS), None)

    # a sitting that has begun goes on until its own time is up, whatever the
    # closing time says: the teacher may have given this student longer
    attempts, attempt = await sittings()

    if attempt is None:
        if ex.arm_id != st.current_arm_id:
            raise HTTPException(403, "This test is not for your class")
        al = await _allowance(db, ex, st.id)
        if not _open_for(ex, al, now):
            raise HTTPException(409, "This test is not open right now")
        if len(attempts) >= _attempts_for(ex, al):
            raise HTTPException(409, "You have used all your attempts for this test")
        await _check_pin(db, ex, st, al, payload.pin if payload else None)
        # draw this student's unique question set
        if ex.source == SOURCE_POOL:
            bank = (await db.execute(select(CBTBankQuestion).where(
                CBTBankQuestion.school_id == school_id,
                CBTBankQuestion.subject_id == ex.subject_id,
                CBTBankQuestion.active.is_(True),
                CBTBankQuestion.deleted_at.is_(None)))).scalars().all()
            chosen = select_balanced(bank, ex.pool_size, ex.difficulty_ratio)
        else:
            chosen = await _questions(db, school_id, ex.id)
        if not chosen:
            raise HTTPException(409, "This test has no questions available")
        question_order, option_orders = _build_attempt_order(ex, chosen)
        by_id = {q.id: q for q in chosen}

        deadline = _allowed_until(ex, al, now)
        attempt = CBTAttempt(
            school_id=school_id, exam_id=ex.id, student_id=st.id,
            attempt_no=len(attempts) + 1, started_at=now, deadline_at=deadline,
            status=ATTEMPT_IN_PROGRESS, answers={},
            question_order=question_order, option_orders=option_orders,
            paper=rules.freeze([by_id[i] for i in question_order]))
        db.add(attempt)
        try:
            await db.commit()
        except IntegrityError:
            # two taps at once: the other one opened the sitting, so use that
            await db.rollback()
            ex, st = await _exam(db, school_id, exam_id), await _my_student(db, user, school_id)
            _, attempt = await sittings()
            if attempt is None:
                raise HTTPException(409, "This test could not be opened. Please try again.")

    if ex.proctored:
        # hold the row: two devices may ask at the same moment
        attempt = (await db.execute(select(CBTAttempt).where(CBTAttempt.id == attempt.id)
                   .with_for_update().execution_options(populate_existing=True))).scalar_one()
        if watch.other_device(ex, attempt, device):
            words = watch.refuse_device(db, ex, attempt)
            await db.commit()
            raise HTTPException(409, {"message": words, "code": "other_device"})
        attempt.device_id = attempt.device_id or device
        watch.saw_address(db, attempt, _address(request))
        await db.commit()

    # render from the frozen paper — stable across refresh/resume
    questions = await rules.paper_of(db, ex, attempt)
    view = [_sitting_view(q, attempt.option_orders) for q in questions]
    return {
        "attempt_id": attempt.id,
        # written across a watched test, so a photo of it names its owner
        "student": f"{st.first_name} {st.last_name} {st.admission_number or ''}".strip(),
        "exam": {"id": ex.id, "title": ex.title, "instructions": ex.instructions,
                 "duration_minutes": ex.duration_minutes,
                 "total_marks": attempt.max_score or ex.total_marks,
                 "proctored": ex.proctored, "max_violations": ex.max_violations},
        "deadline_at": _utc(attempt.deadline_at),
        "server_now": _now(),
        "watch": watch.standing(ex, attempt) if ex.proctored else None,
        "saved_answers": attempt.answers or {},
        "questions": view,
    }


async def _my_sitting(db, school_id: str, user: User, attempt_id: str) -> CBTAttempt:
    """The student's own sitting, held so two requests cannot change it at once."""
    st = await _my_student(db, user, school_id)
    a = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.id == attempt_id, CBTAttempt.school_id == school_id,
        CBTAttempt.student_id == st.id).with_for_update()
        .execution_options(populate_existing=True))).scalars().first()
    if a is None:
        raise HTTPException(404, "Attempt not found")
    return a


def _assert_device(ex: CBTExam, a: CBTAttempt, device: str | None) -> None:
    if watch.other_device(ex, a, device):
        raise HTTPException(409, {"message": "This test has moved to another device.",
                                  "code": "other_device"})


async def _time_ended(db, ex: CBTExam, a: CBTAttempt, answers: dict) -> bool:
    """Is it past this sitting's time? If so end it on what was saved, and hold
    these answers for the teacher."""
    if a.status == ATTEMPT_IN_PROGRESS:
        if not rules.time_is_up(a, _now()):
            return False
        await rules.finish(db, ex, a, BY_TIME)
    elif a.ended_by != BY_TIME:
        raise HTTPException(409, "This attempt is already submitted")
    rules.take_late(ex, a, answers)
    return True


@router.post("/attempts/{attempt_id}/answer")
async def save_answers(attempt_id: str, payload: SubmitIn, request: Request, db: DbDep,
                       user: Annotated[User, StudentRole], device: Device = None):
    """Autosave partial answers so a dropped connection never loses work."""
    school_id = tenant_scope(user)
    a = await _my_sitting(db, school_id, user, attempt_id)
    ex = await _exam(db, school_id, a.exam_id)
    answers = rules.clean_answers(await rules.paper_of(db, ex, a), payload.answers)
    _assert_device(ex, a, device)
    late = await _time_ended(db, ex, a, answers)
    if ex.proctored and not late:
        watch.saw_address(db, a, _address(request))
    if not late:
        merged = {**(a.answers or {}), **answers}
        if merged != a.answers:
            a.answers = merged
    await db.commit()
    return {"saved": not late, "late": late, "deadline_at": _utc(a.deadline_at),
            "server_now": _now(), "watch": watch.standing(ex, a) if ex.proctored else None}


@router.post("/attempts/{attempt_id}/events")
async def watch_events(attempt_id: str, payload: EventsIn, db: DbDep,
                       user: Annotated[User, StudentRole], device: Device = None):
    """What a proctored sitting's device saw: copying, leaving, and notes. The
    server counts and decides; the screen only shows it."""
    school_id = tenant_scope(user)
    a = await _my_sitting(db, school_id, user, attempt_id)
    ex = await _exam(db, school_id, a.exam_id)
    _assert_device(ex, a, device)
    if ex.proctored:
        await watch.take_events(db, ex, a, payload.events)
        await db.commit()
    return watch.standing(ex, a)


@router.post("/attempts/{attempt_id}/submit")
async def submit_attempt(attempt_id: str, payload: SubmitIn, db: DbDep,
                         user: Annotated[User, StudentRole], device: Device = None):
    school_id = tenant_scope(user)
    a = await _my_sitting(db, school_id, user, attempt_id)
    ex = await _exam(db, school_id, a.exam_id)
    _assert_device(ex, a, device)
    answers = rules.clean_answers(await rules.paper_of(db, ex, a), payload.answers)
    if not await _time_ended(db, ex, a, answers):
        a.answers = {**(a.answers or {}), **answers}
        # the phone says time is up, but the teacher has just given more (or the
        # phone's clock runs fast): keep the answers and let the student go on
        if payload.auto and _utc(a.deadline_at) > _now() + timedelta(seconds=5):
            await db.commit()
            return {"attempt_id": a.id, "status": a.status, "state": "writing",
                    "deadline_at": _utc(a.deadline_at), "server_now": _now()}
        await rules.finish(db, ex, a, BY_TIME if payload.auto else BY_STUDENT)
    await db.commit()
    return {"attempt_id": a.id, "status": a.status, **await _what_student_sees(db, ex, a)}


@router.get("/attempts/{attempt_id}")
async def my_attempt(attempt_id: str, db: DbDep, user: Annotated[User, StudentRole]):
    """A student looks at their own finished sitting: the score and corrections
    once approved, otherwise only that it was received."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id or a.student_id != st.id:
        raise HTTPException(404, "Attempt not found")
    ex = await _exam(db, school_id, a.exam_id)
    seen = await _what_student_sees(db, ex, a)
    out = {"attempt_id": a.id, "exam_title": ex.title, "status": a.status,
           "submitted_at": a.submitted_at, **seen}
    if seen.get("corrections"):
        marks = a.breakdown or {}
        out["review"] = [{
            "question": q.text, "your_answer": rules.in_words(q, (a.answers or {}).get(q.id)),
            "right_answer": rules.in_words(q, q.correct),
            "correct": marks.get(q.id, {}).get("correct", False),
            "marks": marks.get(q.id, {}).get("marks", 0), "max": q.marks,
        } for q in await rules.paper_of(db, ex, a)]
    return out


# ---------- live proctor dashboard ----------
@router.get("/exams/{exam_id}/monitor")
async def monitor_exam(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """A live snapshot of every assigned student's sitting — status, progress,
    remaining time and violations. The front end polls this every few seconds.
    (One-directional and low-frequency, so polling now, SSE-ready later.)"""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    await rules.settle(db, school_id, ex.id)
    now = _now()

    students = (await db.execute(select(Student).where(
        Student.school_id == school_id,
        Student.current_arm_id == ex.arm_id, Student.is_active.is_(True),
        Student.deleted_at.is_(None)).order_by(Student.last_name, Student.first_name))).scalars().all()
    attempts = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.school_id == school_id,
        CBTAttempt.exam_id == ex.id))).scalars().all()
    latest: dict = {}
    for a in attempts:
        cur = latest.get(a.student_id)
        if cur is None or a.attempt_no > cur.attempt_no:
            latest[a.student_id] = a

    given = {x.student_id: x for x in await _allowances(db, ex)}
    rows = []
    for st in students:
        a = latest.get(st.id)
        name = f"{st.first_name} {st.last_name}".strip()
        extra = {"extra_minutes": given[st.id].extra_minutes if st.id in given else 0}
        if a is None:
            rows.append({"student_id": st.id, "name": name, "attempt_id": None, **extra,
                         "status": "not_started", "answered": 0,
                         "total": ex.question_count, "remaining": None,
                         "violations": 0, "flagged": False})
            continue
        total = len(a.question_order or []) or ex.question_count
        answered = sum(1 for v in (a.answers or {}).values()
                       if v not in (None, "", []))
        remaining = None
        if a.status == ATTEMPT_IN_PROGRESS and a.deadline_at:
            remaining = max(0, int((_utc(a.deadline_at) - now).total_seconds()))
        rows.append({
            "student_id": st.id, "name": name, "attempt_id": a.id, **extra,
            "status": a.status, "answered": answered, "total": total,
            "remaining": remaining, "violations": a.violation_count or 0,
            "copies": a.copy_count, "leaves": a.leave_count, "devices": a.device_count,
            "locked": a.locked_at is not None and a.status == ATTEMPT_IN_PROGRESS,
            "device_blocked": (a.status == ATTEMPT_IN_PROGRESS
                               and a.device_count >= watch.limit(ex)),
            "flagged": (a.violation_count or 0) > 0,
        })

    return {
        "exam": {"id": ex.id, "title": ex.title,
                 "duration_minutes": ex.duration_minutes,
                 "proctored": ex.proctored, "max_violations": watch.limit(ex),
                 "status": ex.status, "pin": ex.pin, "opens_at": _utc(ex.opens_at),
                 "closes_at": _utc(ex.closes_at)},
        "server_now": now,
        "counts": {
            "total": len(students),
            "in_progress": sum(1 for r in rows if r["status"] == "in_progress"),
            "submitted": sum(1 for r in rows if r["status"] == "submitted"),
            "not_started": sum(1 for r in rows if r["status"] == "not_started"),
            "flagged": sum(1 for r in rows if r["flagged"]),
            "locked": sum(1 for r in rows if r.get("locked") or r.get("device_blocked")),
        },
        "students": rows,
    }


async def _managed_attempt(db, school_id: str, user: User, attempt_id: str,
                           hold: bool = False):
    """Load an attempt and assert the caller may manage its exam."""
    stmt = select(CBTAttempt).where(
        CBTAttempt.id == attempt_id, CBTAttempt.school_id == school_id)
    if hold:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    a = (await db.execute(stmt)).scalars().first()
    if a is None:
        raise HTTPException(404, "Attempt not found")
    ex = await _exam(db, school_id, a.exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    return a, ex


@router.get("/exams/{exam_id}/violations")
async def exam_violations(exam_id: str, db: DbDep,
                          user: Annotated[User, ViewRoles]):
    """Every flagged anti-cheat event across the whole test, with the student,
    kind and time — the source for the proctor-log CSV export."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    rows = (await db.execute(
        select(CBTViolation, CBTAttempt, Student)
        .join(CBTAttempt, CBTViolation.attempt_id == CBTAttempt.id)
        .join(Student, CBTAttempt.student_id == Student.id)
        .where(CBTAttempt.exam_id == ex.id,
               CBTViolation.school_id == school_id,
               CBTViolation.deleted_at.is_(None))
        .order_by(func.coalesce(CBTViolation.happened_at, CBTViolation.created_at)))).all()
    out = [{
        "student": f"{st.first_name} {st.last_name}".strip(),
        "admission_number": st.admission_number or "",
        "attempt_no": a.attempt_no,
        "kind": v.kind, "detail": v.detail, "at": _utc(v.happened_at or v.created_at),
    } for v, a, st in rows]
    return {"exam_id": ex.id, "exam_title": ex.title, "count": len(out),
            "violations": out}


@router.get("/attempts/{attempt_id}/violations")
async def attempt_violations(attempt_id: str, db: DbDep,
                             user: Annotated[User, ViewRoles]):
    """The anti-cheat log for one sitting — each flagged action with its time,
    for the proctor to review from the live monitor."""
    school_id = tenant_scope(user)
    a, _ex = await _managed_attempt(db, school_id, user, attempt_id)
    rows = (await db.execute(select(CBTViolation).where(
        CBTViolation.attempt_id == a.id,
        CBTViolation.school_id == school_id,
        CBTViolation.deleted_at.is_(None),
    ).order_by(func.coalesce(CBTViolation.happened_at, CBTViolation.created_at).desc())
    )).scalars().all()
    return {"attempt_id": a.id, "count": len(rows),
            "violations": [{"kind": v.kind, "detail": v.detail,
                            "at": _utc(v.happened_at or v.created_at)}
                           for v in rows]}


@router.post("/exams/{exam_id}/extend")
async def extend_everyone(exam_id: str, payload: ExtendIn, request: Request, db: DbDep,
                          user: Annotated[User, AuthorRoles]):
    """More minutes for everyone who is writing now, as after a power cut."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    await rules.settle(db, school_id, ex.id)
    n = 0
    for a in (await db.execute(select(CBTAttempt).where(
            CBTAttempt.exam_id == ex.id, CBTAttempt.status == ATTEMPT_IN_PROGRESS)
            .with_for_update().execution_options(populate_existing=True))).scalars():
        a.deadline_at = max(_utc(a.deadline_at), _now()) + timedelta(minutes=payload.minutes)
        n += 1
    if not n:
        raise HTTPException(409, "No student is writing this test now")
    await _log(db, request, user, ex, "extend", {"minutes": payload.minutes, "students": n})
    await db.commit()
    return {"students": n}


# ---------- extra time, a later start, another attempt ----------
async def _names(db, ids) -> dict[str, str]:
    return {s.id: f"{s.first_name} {s.last_name}".strip() for s in (await db.execute(
        select(Student).where(Student.id.in_(list(ids))))).scalars()}


@router.get("/exams/{exam_id}/allowances")
async def list_allowances(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """Who has extra time, a later start or another attempt; and the class to
    choose from."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    rows = await _allowances(db, ex)
    names = await _names(db, [x.student_id for x in rows])
    room = (await db.execute(select(Student).where(
        Student.school_id == school_id, Student.current_arm_id == ex.arm_id,
        Student.is_active.is_(True), Student.deleted_at.is_(None))
        .order_by(Student.first_name, Student.last_name))).scalars().all()
    return {
        "given": sorted(({
            "student_id": x.student_id, "name": names.get(x.student_id, "—"),
            "extra_minutes": x.extra_minutes, "extra_attempts": x.extra_attempts,
            "start_until": _utc(x.start_until), "reason": x.reason,
        } for x in rows), key=lambda x: x["name"]),
        "students": [{"id": s.id, "name": f"{s.first_name} {s.last_name}".strip()} for s in room],
    }


def _assert_not_sent(ex: CBTExam) -> None:
    if ex.scores_status in (SCORES_SENT, SCORES_APPROVED):
        raise HTTPException(409, "These scores are with the principal or already approved, so "
                                 "nothing more can be given for this test.")


@router.put("/exams/{exam_id}/allowances")
async def give_allowance(exam_id: str, payload: AllowanceIn, request: Request, db: DbDep,
                         user: Annotated[User, AuthorRoles]):
    """Give these students more than the class. A student who is writing now gets
    the added minutes at once."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    _assert_not_sent(ex)
    if not (payload.extra_minutes or payload.extra_attempts or payload.start_until):
        raise HTTPException(422, "Give extra minutes, a later start or another attempt")
    if payload.start_until and _utc(payload.start_until) <= _now():
        raise HTTPException(422, "The later start has already passed")
    if len(payload.reason.strip()) < 3:
        raise HTTPException(422, "Say why, in a few words")
    ids = set(payload.student_ids)
    room = set((await db.execute(select(Student.id).where(
        Student.id.in_(ids), Student.school_id == school_id,
        Student.current_arm_id == ex.arm_id, Student.deleted_at.is_(None)))).scalars())
    if ids - room:
        raise HTTPException(422, "One of these students is not in this class")
    await rules.settle(db, school_id, ex.id)
    had = {x.student_id: x for x in (await db.execute(select(CBTAllowance).where(
        CBTAllowance.exam_id == ex.id, CBTAllowance.student_id.in_(ids))
        .with_for_update())).scalars()}
    writing = {a.student_id: a for a in (await db.execute(select(CBTAttempt).where(
        CBTAttempt.exam_id == ex.id, CBTAttempt.student_id.in_(ids),
        CBTAttempt.status == ATTEMPT_IN_PROGRESS).with_for_update()
        .execution_options(populate_existing=True))).scalars()}
    for sid in ids:
        al = had.get(sid)
        if al is None:
            al = CBTAllowance(school_id=school_id, exam_id=ex.id, student_id=sid,
                              extra_minutes=0, created_by=user.id)
            db.add(al)
        more, a = payload.extra_minutes - al.extra_minutes, writing.get(sid)
        if a is not None and more < 0:
            raise HTTPException(409, "A student is writing now, so their time can only be added to")
        if a is not None and more:
            a.deadline_at = _utc(a.deadline_at) + timedelta(minutes=more)
        al.extra_minutes, al.extra_attempts = payload.extra_minutes, payload.extra_attempts
        al.start_until, al.reason, al.updated_by = payload.start_until, payload.reason.strip(), user.id
    names = await _names(db, ids)
    await _log(db, request, user, ex, "update", {
        "students": ", ".join(sorted(names.values()))[:500], "extra_minutes": payload.extra_minutes,
        **({"another_attempt": payload.extra_attempts} if payload.extra_attempts else {}),
        **({"may_start_until": _utc(payload.start_until).isoformat()} if payload.start_until else {}),
        "reason": payload.reason.strip()})
    await db.commit()
    return {"students": len(ids)}


@router.delete("/exams/{exam_id}/allowances/{student_id}", status_code=204)
async def remove_allowance(exam_id: str, student_id: str, request: Request, db: DbDep,
                           user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    _assert_not_sent(ex)
    al = await _allowance(db, ex, student_id)
    if al is None or not al.gives:
        raise HTTPException(404, "This student has nothing extra")
    if (await db.execute(select(CBTAttempt.id).where(
            CBTAttempt.exam_id == ex.id, CBTAttempt.student_id == student_id,
            CBTAttempt.status == ATTEMPT_IN_PROGRESS))).first():
        raise HTTPException(409, "This student is writing now. Take it back after they finish.")
    was = {"extra_minutes": al.extra_minutes, "extra_attempts": al.extra_attempts}
    al.extra_minutes = al.extra_attempts = 0
    al.start_until, al.reason, al.updated_by = None, "", user.id
    await _log(db, request, user, ex, "update", {
        "taken_back_from": (await _names(db, [student_id])).get(student_id), **was})
    await db.commit()


@router.post("/attempts/{attempt_id}/extend")
async def extend_attempt(attempt_id: str, payload: ExtendIn, request: Request, db: DbDep,
                         user: Annotated[User, AuthorRoles]):
    """Give one student more time by pushing out their deadline."""
    school_id = tenant_scope(user)
    a, ex = await _managed_attempt(db, school_id, user, attempt_id, hold=True)
    if a.status != ATTEMPT_IN_PROGRESS or rules.time_is_up(a, _now()):
        raise HTTPException(409, "This sitting is already finished")
    a.deadline_at = max(_utc(a.deadline_at) or _now(), _now()) + timedelta(minutes=payload.minutes)
    a.updated_by = user.id
    await _log(db, request, user, ex, "extend", {"minutes": payload.minutes}, a)
    await db.commit()
    return {"deadline_at": a.deadline_at}


@router.post("/attempts/{attempt_id}/unlock")
async def unlock_attempt(attempt_id: str, request: Request, db: DbDep,
                         user: Annotated[User, AuthorRoles]):
    """Let a student who left the test too often go on. The count starts again;
    the record of what happened stays."""
    a, ex = await _managed_attempt(db, tenant_scope(user), user, attempt_id, hold=True)
    if a.status != ATTEMPT_IN_PROGRESS or a.locked_at is None:
        raise HTTPException(409, "This test is not locked")
    a.locked_at, a.leave_count, a.updated_by = None, 0, user.id
    await _log(db, request, user, ex, "update", {"unlocked": {"old": "locked", "new": "open"}}, a)
    await db.commit()
    return {"locked": False}


@router.post("/attempts/{attempt_id}/allow-device")
async def allow_device(attempt_id: str, request: Request, db: DbDep,
                       user: Annotated[User, AuthorRoles]):
    """The next device this student opens the test on takes the sitting over,
    for when the first one has stopped working."""
    a, ex = await _managed_attempt(db, tenant_scope(user), user, attempt_id, hold=True)
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This sitting is already finished")
    a.device_id, a.device_count, a.updated_by = None, 0, user.id
    await _log(db, request, user, ex, "update", {"another_device": {"old": "blocked", "new": "allowed"}}, a)
    await db.commit()
    return {"allowed": True}


@router.post("/attempts/{attempt_id}/force-submit")
async def force_submit_attempt(attempt_id: str, request: Request, db: DbDep,
                               user: Annotated[User, AuthorRoles]):
    """End a student's sitting now and grade what they have."""
    school_id = tenant_scope(user)
    a, ex = await _managed_attempt(db, school_id, user, attempt_id, hold=True)
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This sitting is already finished")
    await rules.finish(db, ex, a, BY_TEACHER)
    await _log(db, request, user, ex, "end", {"score": a.score, "out_of": a.max_score}, a)
    await db.commit()
    return {"status": a.status, "score": a.score, "max_score": a.max_score}
