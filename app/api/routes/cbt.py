"""Computer-Based Testing endpoints.

Three audiences share this router:

* **Authors** (teacher of the subject+arm, or school admin) create an exam,
  add questions, then publish it. Once published, questions are frozen.
* **Students** in the exam's arm sit it within its open window. A sitting is
  graded automatically on submit.
* **Oversight** (school admin, principal) read exams and their result tables
  but never author or sit them.

Teachers are held to the same assignment rule as score entry: they may only
author/manage a CBT for a (subject, arm) pair they actually teach.
"""
from datetime import datetime, timedelta, timezone
from random import shuffle
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import select, func

from app.core.deps import DbDep, CurrentUser, require_roles, tenant_scope
from app.models.school import User, Role
from app.models.student import Student
from app.models.academics import ClassArm, SchoolClass, Subject
from app.models.results import AssessmentComponent, ScoreEntry
from app.models.cbt import (
    CBTExam, CBTQuestion, CBTAttempt, CBTBankQuestion, CBTViolation,
    EXAM_DRAFT, EXAM_PUBLISHED, EXAM_CLOSED,
    Q_SINGLE, Q_MULTIPLE, Q_BOOLEAN, Q_SHORT, QUESTION_TYPES,
    ATTEMPT_IN_PROGRESS, ATTEMPT_SUBMITTED,
    DIFFICULTIES, EXAM_SOURCES, SOURCE_MANUAL, SOURCE_POOL,
)
from app.schemas import (
    QuestionIn, QuestionOut, ExamIn, ExamPatch, ExamOut, ExamDetailOut, SubmitIn,
    BankQuestionIn, BankQuestionPatch, BankQuestionOut, BankSummary, ViolationIn,
    ExtendIn, BankImportIn, FromBankIn,
)
from app.services.cbt_import import parse_document
from app.services.cbt import (
    grade, student_view, bank_can_fill, difficulty_counts, select_balanced,
)
from app.services.teaching import teaches, assert_teaches_subject
from app.services.audit import record_audit

router = APIRouter(prefix="/api/cbt", tags=["cbt"])

AuthorRoles = Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))
ViewRoles = Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))
StudentRole = Depends(require_roles(Role.STUDENT))


def _utc(dt: datetime | None) -> datetime | None:
    """Coerce a possibly-naive DB datetime to an aware UTC one for comparison."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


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
    if p.marks <= 0:
        raise HTTPException(422, "Marks must be greater than zero")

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


async def _validate_component(db, school_id: str, component_id: str | None):
    """A test may only point at one of its own school's result-sheet columns."""
    if not component_id:
        return
    comp = await db.get(AssessmentComponent, component_id)
    if comp is None or comp.school_id != school_id:
        raise HTTPException(422, "Unknown assessment component")


async def _assert_component_free(db, school_id: str, subject_id: str, term_id: str,
                                 component_id: str | None, exclude_exam_id: str | None):
    """Only one CBT may feed a given result column for a subject in a term.

    Two tests both writing into, say, Maths "Test 1" this term would overwrite
    each other's marks, so the second mapping is refused with a message naming
    the test that already holds the column. Null (practice) never clashes.
    """
    if not component_id:
        return
    clash = (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id,
        CBTExam.subject_id == subject_id,
        CBTExam.term_id == term_id,
        CBTExam.component_id == component_id,
        CBTExam.deleted_at.is_(None)))).scalars().first()
    if clash is not None and clash.id != exclude_exam_id:
        comp = await db.get(AssessmentComponent, component_id)
        col = comp.name if comp else "that column"
        raise HTTPException(
            409,
            f"“{clash.title}” already records into {col} for this subject this "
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
                              (ClassArm, payload.arm_id, "class"),):
        row = await db.get(model, _id)
        if row is None or row.school_id != school_id:
            raise HTTPException(422, f"Unknown {label}")
    # teacher may only create for a subject+arm they teach
    if user.role == Role.TEACHER and not await teaches(
            db, school_id, user.id, payload.subject_id, payload.arm_id):
        raise HTTPException(403, "You can only create tests for classes you teach")
    await _validate_component(db, school_id, payload.component_id)
    await _assert_component_free(db, school_id, payload.subject_id,
                                 payload.term_id, payload.component_id, None)
    if payload.source not in EXAM_SOURCES:
        raise HTTPException(422, "Question source must be 'manual' or 'pool'")

    ex = CBTExam(school_id=school_id, status=EXAM_DRAFT,
                 created_by=user.id, updated_by=user.id,
                 **payload.model_dump())
    db.add(ex)
    await record_audit(db, school_id=school_id, user_id=user.id, action="create",
                       table_name="cbt_exams", record_id=None,
                       changes={"title": payload.title},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    out = ExamDetailOut.model_validate(_exam_out(ex, subjects, arm_label, components))
    out.instructions = ex.instructions
    out.questions = []
    return out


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
        from app.services.teaching import assignments_for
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
    subjects, arm_label, components = await _label_maps(db, school_id)
    out = ExamDetailOut.model_validate(_exam_out(ex, subjects, arm_label, components))
    out.instructions = ex.instructions
    out.questions = [QuestionOut.model_validate(q)
                     for q in await _questions(db, school_id, exam_id)]
    return out


@router.patch("/exams/{exam_id}", response_model=ExamOut)
async def update_exam(exam_id: str, payload: ExamPatch, db: DbDep,
                      user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    data = payload.model_dump(exclude_unset=True)
    # A published/closed test is locked, EXCEPT the result column it counts
    # towards — that's a results-side mapping, not exam integrity, and teachers
    # must be able to link or correct it after students have sat (then re-sync).
    if ex.status in (EXAM_PUBLISHED, EXAM_CLOSED) and set(data) - {"component_id"}:
        raise HTTPException(409, "Close or unpublish the test before editing its settings")
    if "component_id" in data:
        await _validate_component(db, school_id, data["component_id"])
        await _assert_component_free(db, school_id, ex.subject_id, ex.term_id,
                                     data["component_id"], exclude_exam_id=ex.id)
    if data.get("source") and data["source"] not in EXAM_SOURCES:
        raise HTTPException(422, "Question source must be 'manual' or 'pool'")
    for k, v in data.items():
        setattr(ex, k, v)
    ex.updated_by = user.id
    await db.commit()
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    return _exam_out(ex, subjects, arm_label, components)


@router.delete("/exams/{exam_id}", status_code=204)
async def delete_exam(exam_id: str, db: DbDep, user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    ex.deleted_at = _now()
    ex.updated_by = user.id
    await db.commit()


# ---------- questions ----------
@router.post("/exams/{exam_id}/questions", response_model=QuestionOut, status_code=201)
async def add_question(exam_id: str, payload: QuestionIn, request: Request, db: DbDep,
                       user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.status == EXAM_PUBLISHED:
        raise HTTPException(409, "This test is live — close it before changing questions")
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
        ip_address=request.client.host if request.client else None)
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
    if ex.status == EXAM_PUBLISHED:
        raise HTTPException(409, "This test is live — close it before changing questions")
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
        ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/exams/{exam_id}/questions/{qid}", status_code=204)
async def delete_question(exam_id: str, qid: str, request: Request, db: DbDep,
                          user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if ex.status == EXAM_PUBLISHED:
        raise HTTPException(409, "This test is live — close it before changing questions")
    q = await db.get(CBTQuestion, qid)
    if q is None or q.exam_id != exam_id or q.school_id != school_id or q.deleted_at:
        raise HTTPException(404, "Question not found")
    q.deleted_at = _now()
    await record_audit(
        db, school_id=school_id, user_id=user.id, action="delete",
        table_name="cbt_questions", record_id=q.id,
        changes={"deleted": {"old": False, "new": True}},
        ip_address=request.client.host if request.client else None)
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
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(ex)
    subjects, arm_label, components = await _label_maps(db, school_id)
    return _exam_out(ex, subjects, arm_label, components)


@router.post("/exams/{exam_id}/close", response_model=ExamOut)
async def close_exam(exam_id: str, db: DbDep, user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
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
    data = await file.read()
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
    if subject_id:
        stmt = stmt.where(CBTBankQuestion.subject_id == subject_id)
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


@router.get("/exams/{exam_id}/results")
async def exam_results(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """Every sitting of this exam, with student name and score. Oversight view."""
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    attempts = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.school_id == school_id,
        CBTAttempt.exam_id == exam_id).order_by(CBTAttempt.started_at))).scalars().all()
    names = {s.id: f"{s.first_name} {s.last_name}" for s in (await db.execute(
        select(Student).where(Student.school_id == school_id))).scalars().all()}
    rows = [{
        "attempt_id": a.id,
        "student_id": a.student_id,
        "student_name": names.get(a.student_id, "—"),
        "attempt_no": a.attempt_no,
        "status": a.status,
        "score": a.score,
        "max_score": a.max_score,
        "percent": round((a.score / a.max_score) * 100) if a.max_score else 0,
        "submitted_at": a.submitted_at,
        "auto_submitted": a.auto_submitted,
    } for a in attempts]
    submitted = [r for r in rows if r["status"] == ATTEMPT_SUBMITTED]
    avg = round(sum(r["percent"] for r in submitted) / len(submitted), 1) if submitted else None
    return {
        "exam_id": ex.id, "title": ex.title, "total_marks": ex.total_marks,
        "status": ex.status, "sittings": len(rows), "submitted": len(submitted),
        "average_percent": avg, "rows": rows,
        "component_id": ex.component_id,
    }


@router.post("/exams/{exam_id}/sync-scores")
async def sync_exam_scores(exam_id: str, db: DbDep,
                           user: Annotated[User, AuthorRoles]):
    """Push every already-submitted sitting of this test into the result sheet.

    Scores are normally written at submit time, but only if the test is tied to
    a result column. When a test is linked to a column *after* students have sat
    it (or was fixed later), those earlier sittings were never recorded. This
    re-runs the transfer for all submitted attempts so nothing is left at 0.
    Idempotent: it upserts, so running it twice changes nothing.
    """
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    await _assert_can_manage(db, user, school_id, ex)
    if not ex.component_id:
        raise HTTPException(409, "Link this test to a result column first "
                                 "(set “Counts towards”), then sync.")
    attempts = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.school_id == school_id,
        CBTAttempt.exam_id == exam_id,
        CBTAttempt.status == ATTEMPT_SUBMITTED))).scalars().all()
    students = {s.id: s for s in (await db.execute(select(Student).where(
        Student.school_id == school_id))).scalars().all()}
    # one score per student = their BEST submitted attempt (so a retake or a
    # 0-scoring auto-submit can't overwrite a higher earlier mark)
    best_by_student: dict[str, CBTAttempt] = {}
    for a in attempts:
        cur = best_by_student.get(a.student_id)
        if cur is None or _attempt_ratio(a) > _attempt_ratio(cur):
            best_by_student[a.student_id] = a
    recorded = 0
    for sid, a in best_by_student.items():
        st = students.get(sid)
        if st is None:
            continue
        if await _record_to_scoresheet(db, ex, st, a.score, a.max_score, user.id):
            recorded += 1
    await db.commit()
    return {"submitted": len(attempts), "students": len(best_by_student),
            "recorded": recorded}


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


@router.get("/available")
async def available_exams(db: DbDep, user: Annotated[User, StudentRole]):
    """Published exams for the student's current arm, with their attempt status."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    now = _now()
    exams = (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id,
        CBTExam.arm_id == st.current_arm_id,
        CBTExam.status == EXAM_PUBLISHED,
        CBTExam.deleted_at.is_(None)).order_by(CBTExam.created_at.desc()))).scalars().all()
    subjects, _arm, _comp = await _label_maps(db, school_id)

    out = []
    for ex in exams:
        attempts = (await db.execute(select(CBTAttempt).where(
            CBTAttempt.school_id == school_id, CBTAttempt.exam_id == ex.id,
            CBTAttempt.student_id == st.id).order_by(CBTAttempt.attempt_no))).scalars().all()
        in_progress = next((a for a in attempts if a.status == ATTEMPT_IN_PROGRESS), None)
        used = len(attempts)
        last = attempts[-1] if attempts else None
        out.append({
            "id": ex.id, "title": ex.title,
            "subject_name": subjects.get(ex.subject_id),
            "duration_minutes": ex.duration_minutes,
            "question_count": ex.question_count, "total_marks": ex.total_marks,
            "opens_at": ex.opens_at, "closes_at": ex.closes_at,
            "open_now": _open_now(ex, now),
            "attempts_used": used, "max_attempts": ex.max_attempts,
            "can_start": _open_now(ex, now) and (in_progress is not None or used < ex.max_attempts),
            "in_progress_attempt": in_progress.id if in_progress else None,
            "last_attempt_id": last.id if last else None,
            "last_status": last.status if last else None,
            "show_results": ex.show_results_immediately,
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


async def _resolve_questions(db, school_id: str, ex: CBTExam, attempt: CBTAttempt) -> list:
    """The question objects this attempt is sitting, in its frozen order, loaded
    from the exam's own questions (manual) or the bank (pool)."""
    order = attempt.question_order or []
    if not order:
        return []
    model = CBTBankQuestion if ex.source == SOURCE_POOL else CBTQuestion
    rows = (await db.execute(select(model).where(
        model.school_id == school_id, model.id.in_(order)))).scalars().all()
    by_id = {q.id: q for q in rows}
    return [by_id[qid] for qid in order if qid in by_id]


def _sitting_view(q, option_orders: dict) -> dict:
    """student_view with this attempt's option order applied."""
    v = student_view(q)
    order = (option_orders or {}).get(q.id)
    if order and v["options"]:
        pos = {oid: i for i, oid in enumerate(order)}
        v["options"] = sorted(v["options"], key=lambda o: pos.get(str(o["id"]), 999))
    return v


@router.post("/exams/{exam_id}/start")
async def start_exam(exam_id: str, db: DbDep, user: Annotated[User, StudentRole]):
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    ex = await _exam(db, school_id, exam_id)
    now = _now()
    if ex.arm_id != st.current_arm_id:
        raise HTTPException(403, "This test is not for your class")
    if not _open_now(ex, now):
        raise HTTPException(409, "This test is not open right now")

    attempts = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.school_id == school_id, CBTAttempt.exam_id == ex.id,
        CBTAttempt.student_id == st.id).order_by(CBTAttempt.attempt_no))).scalars().all()
    attempt = next((a for a in attempts if a.status == ATTEMPT_IN_PROGRESS), None)

    if attempt is None:
        if len(attempts) >= ex.max_attempts:
            raise HTTPException(409, "You have used all your attempts for this test")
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

        deadline = now + timedelta(minutes=ex.duration_minutes)
        if ex.closes_at and _utc(ex.closes_at) < deadline:
            deadline = _utc(ex.closes_at)
        attempt = CBTAttempt(
            school_id=school_id, exam_id=ex.id, student_id=st.id,
            attempt_no=len(attempts) + 1, started_at=now, deadline_at=deadline,
            status=ATTEMPT_IN_PROGRESS, answers={},
            question_order=question_order, option_orders=option_orders)
        db.add(attempt)
        await db.commit()
        await db.refresh(attempt)

    # render from the frozen per-attempt order — stable across refresh/resume
    questions = await _resolve_questions(db, school_id, ex, attempt)
    view = [_sitting_view(q, attempt.option_orders) for q in questions]
    return {
        "attempt_id": attempt.id,
        "exam": {"id": ex.id, "title": ex.title, "instructions": ex.instructions,
                 "duration_minutes": ex.duration_minutes,
                 "total_marks": attempt.max_score or ex.total_marks,
                 "proctored": ex.proctored, "max_violations": ex.max_violations},
        "deadline_at": attempt.deadline_at,
        "server_now": now,
        "violation_count": attempt.violation_count or 0,
        "saved_answers": attempt.answers or {},
        "questions": view,
    }


@router.post("/attempts/{attempt_id}/answer")
async def save_answers(attempt_id: str, payload: SubmitIn, db: DbDep,
                       user: Annotated[User, StudentRole]):
    """Autosave partial answers so a dropped connection never loses work."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id or a.student_id != st.id:
        raise HTTPException(404, "Attempt not found")
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This attempt is already submitted")
    merged = dict(a.answers or {})
    merged.update(payload.answers or {})
    a.answers = merged
    await db.commit()
    return {"saved": True}


def _attempt_ratio(a: CBTAttempt) -> float:
    """Fraction scored on a sitting (0..1); a blank/zero sitting ranks lowest."""
    return (a.score / a.max_score) if a.max_score else 0.0


async def _record_to_scoresheet(db, ex: CBTExam, st: Student,
                                score: float, max_score: float,
                                actor_id: str) -> bool:
    """Write a CBT sitting into the result sheet, if the test is tied to a column.

    The CBT percentage is scaled to the component's maximum (e.g. 80% of a
    10-mark "Test 1" -> 8) and upserted into the student's ScoreEntry for this
    subject + term + component. Returns True if a score was recorded.
    """
    if not ex.component_id:
        return False
    comp = await db.get(AssessmentComponent, ex.component_id)
    if comp is None or comp.school_id != ex.school_id or comp.deleted_at is not None:
        return False

    # the result is already with the principal, approved or published: the marks
    # behind it stay as they are. "Sync scores" picks this one up once it is returned.
    from app.services.results import locked_results
    if await locked_results(db, ex.school_id, ex.term_id, [st.id]):
        return False

    fraction = (score / max_score) if max_score else 0.0
    scaled = round(fraction * comp.max_score, 2)

    existing = (await db.execute(select(ScoreEntry).where(
        ScoreEntry.school_id == ex.school_id,
        ScoreEntry.student_id == st.id,
        ScoreEntry.subject_id == ex.subject_id,
        ScoreEntry.term_id == ex.term_id,
        ScoreEntry.component_id == ex.component_id))).scalars().first()
    if existing:
        existing.score = scaled
        existing.arm_id = st.current_arm_id or existing.arm_id
        existing.updated_by = actor_id
    else:
        db.add(ScoreEntry(
            school_id=ex.school_id, student_id=st.id, subject_id=ex.subject_id,
            arm_id=st.current_arm_id, term_id=ex.term_id,
            component_id=ex.component_id, score=scaled, created_by=actor_id))
    return True


async def _grade_and_close(db, school_id: str, ex: CBTExam, st: Student,
                           a: CBTAttempt, extra_answers: dict, auto: bool,
                           actor_id: str):
    """Grade a sitting against its frozen question set, close it, and (if the
    test counts towards results) write the scaled score into the report card.
    Shared by the student's own submit and the server-enforced auto-submit."""
    qs = await _resolve_questions(db, school_id, ex, a)
    answers = dict(a.answers or {})
    answers.update(extra_answers or {})
    score, max_score, breakdown = grade(qs, answers)
    a.answers = answers
    a.breakdown = breakdown
    a.score = score
    a.max_score = max_score
    a.submitted_at = _now()
    a.status = ATTEMPT_SUBMITTED
    a.auto_submitted = bool(auto)
    # Record the student's BEST submitted attempt, not just this one — a retake
    # (or a 0-scoring auto-submit after a good sitting) must never wipe a higher
    # earlier mark on the result sheet.
    prior = (await db.execute(select(CBTAttempt).where(
        CBTAttempt.school_id == school_id, CBTAttempt.exam_id == ex.id,
        CBTAttempt.student_id == a.student_id,
        CBTAttempt.status == ATTEMPT_SUBMITTED,
        CBTAttempt.id != a.id))).scalars().all()
    best = max([a, *prior], key=_attempt_ratio)
    recorded = await _record_to_scoresheet(db, ex, st, best.score, best.max_score, actor_id)
    return score, max_score, recorded


@router.post("/attempts/{attempt_id}/violation")
async def log_violation(attempt_id: str, payload: ViolationIn, db: DbDep,
                        user: Annotated[User, StudentRole]):
    """Record an anti-cheat event. On reaching the exam's limit, the server
    itself ends the sitting — the client is never trusted to enforce it."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id or a.student_id != st.id:
        raise HTTPException(404, "Attempt not found")
    if a.status != ATTEMPT_IN_PROGRESS:
        return {"count": a.violation_count or 0, "max": 0, "auto_submit": False}

    ex = await _exam(db, school_id, a.exam_id)
    a.violation_count = (a.violation_count or 0) + 1
    db.add(CBTViolation(school_id=school_id, attempt_id=a.id,
                        kind=(payload.kind or "tab_switch")[:24],
                        detail=(payload.detail or "")[:255]))
    limit = ex.max_violations or 3
    auto = a.violation_count >= limit
    if auto:
        await _grade_and_close(db, school_id, ex, st, a, {}, True, user.id)
    await db.commit()
    return {"count": a.violation_count, "max": limit, "auto_submit": auto}


@router.post("/attempts/{attempt_id}/submit")
async def submit_attempt(attempt_id: str, payload: SubmitIn, db: DbDep,
                         user: Annotated[User, StudentRole]):
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id or a.student_id != st.id:
        raise HTTPException(404, "Attempt not found")
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This attempt is already submitted")

    ex = await _exam(db, school_id, a.exam_id)
    score, max_score, recorded = await _grade_and_close(
        db, school_id, ex, st, a, payload.answers, bool(payload.auto), user.id)
    await db.commit()

    result = {"attempt_id": a.id, "status": a.status,
              "show_results": ex.show_results_immediately,
              "recorded_to_results": recorded}
    if ex.show_results_immediately:
        result.update({"score": score, "max_score": max_score,
                       "percent": round((score / max_score) * 100) if max_score else 0})
    return result


@router.get("/attempts/{attempt_id}")
async def my_attempt(attempt_id: str, db: DbDep, user: Annotated[User, StudentRole]):
    """A student reviews their own finished sitting."""
    school_id = tenant_scope(user)
    st = await _my_student(db, user, school_id)
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id or a.student_id != st.id:
        raise HTTPException(404, "Attempt not found")
    ex = await _exam(db, school_id, a.exam_id)
    out = {"attempt_id": a.id, "exam_title": ex.title, "status": a.status,
           "submitted_at": a.submitted_at,
           "show_results": ex.show_results_immediately}
    if a.status == ATTEMPT_SUBMITTED and ex.show_results_immediately:
        qs = {q.id: q for q in await _resolve_questions(db, school_id, ex, a)}
        out.update({
            "score": a.score, "max_score": a.max_score,
            "percent": round((a.score / a.max_score) * 100) if a.max_score else 0,
            "review": [{
                "question": qs[qid].text if qid in qs else "",
                "your_answer": a.answers.get(qid),
                "correct": info.get("correct"),
                "marks": info.get("marks"), "max": info.get("max"),
            } for qid, info in (a.breakdown or {}).items()],
        })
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

    rows = []
    for st in students:
        a = latest.get(st.id)
        name = f"{st.first_name} {st.last_name}".strip()
        if a is None:
            rows.append({"student_id": st.id, "name": name, "attempt_id": None,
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
            "student_id": st.id, "name": name, "attempt_id": a.id,
            "status": a.status, "answered": answered, "total": total,
            "remaining": remaining, "violations": a.violation_count or 0,
            "flagged": (a.violation_count or 0) > 0,
        })

    return {
        "exam": {"id": ex.id, "title": ex.title,
                 "duration_minutes": ex.duration_minutes,
                 "proctored": ex.proctored},
        "server_now": now,
        "counts": {
            "total": len(students),
            "in_progress": sum(1 for r in rows if r["status"] == "in_progress"),
            "submitted": sum(1 for r in rows if r["status"] == "submitted"),
            "not_started": sum(1 for r in rows if r["status"] == "not_started"),
            "flagged": sum(1 for r in rows if r["flagged"]),
        },
        "students": rows,
    }


async def _managed_attempt(db, school_id: str, user: User, attempt_id: str):
    """Load an attempt and assert the caller may manage its exam."""
    a = await db.get(CBTAttempt, attempt_id)
    if a is None or a.school_id != school_id:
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
        .order_by(CBTViolation.created_at))).all()
    out = [{
        "student": f"{st.first_name} {st.last_name}".strip(),
        "admission_number": st.admission_number or "",
        "attempt_no": a.attempt_no,
        "kind": v.kind, "detail": v.detail, "at": v.created_at,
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
    ).order_by(CBTViolation.created_at.desc()))).scalars().all()
    return {"attempt_id": a.id, "count": len(rows),
            "violations": [{"kind": v.kind, "detail": v.detail, "at": v.created_at}
                           for v in rows]}


@router.post("/attempts/{attempt_id}/extend")
async def extend_attempt(attempt_id: str, payload: ExtendIn, db: DbDep,
                         user: Annotated[User, AuthorRoles]):
    """Give one student more time by pushing out their deadline."""
    school_id = tenant_scope(user)
    a, ex = await _managed_attempt(db, school_id, user, attempt_id)
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This sitting is already finished")
    mins = max(1, int(payload.minutes))
    base = _utc(a.deadline_at) or _now()
    a.deadline_at = base + timedelta(minutes=mins)
    a.updated_by = user.id
    await db.commit()
    return {"deadline_at": a.deadline_at}


@router.post("/attempts/{attempt_id}/force-submit")
async def force_submit_attempt(attempt_id: str, db: DbDep,
                               user: Annotated[User, AuthorRoles]):
    """End a student's sitting now and grade what they have."""
    school_id = tenant_scope(user)
    a, ex = await _managed_attempt(db, school_id, user, attempt_id)
    if a.status != ATTEMPT_IN_PROGRESS:
        raise HTTPException(409, "This sitting is already finished")
    st = await db.get(Student, a.student_id)
    score, max_score, _ = await _grade_and_close(db, school_id, ex, st, a, {}, True, user.id)
    await db.commit()
    return {"status": a.status, "score": score, "max_score": max_score}
