"""The question bank: writing, finding and importing questions a school uses
again and again, sorted by class, subject, term, topic and difficulty."""
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select

from app.api.routes.cbt import AuthorRoles, ViewRoles, _validate_question
from app.core.deps import DbDep, tenant_scope
from app.models.academics import SchoolClass, Subject
from app.models.cbt import DIFFICULTIES, CBTBankQuestion, CBTImage
from app.models.school import Role, User
from app.schemas import (
    BankBulkIn, BankImportIn, BankQuestionIn, BankQuestionOut, BankQuestionPatch,
    BankSummary, PasteIn,
)
from app.services.cbt_bank import (
    assert_pictures, bank_counts, bank_where, pictures, same_words, to_question_picture,
)
from app.services.cbt_import import MAX_UPLOAD_BYTES, parse_document, parse_text, template_xlsx
from app.services.cbt_scores import now
from app.services.photos import data_uri
from app.services.teaching import assert_teaches_subject, assignments_for

router = APIRouter(prefix="/api/cbt", tags=["cbt"])


async def _bank_question(db, school_id: str, qid: str) -> CBTBankQuestion:
    q = await db.get(CBTBankQuestion, qid)
    if q is None or q.school_id != school_id or q.deleted_at is not None:
        raise HTTPException(404, "Bank question not found")
    return q


async def _assert_subject(db, user: User, school_id: str, subject_id: str) -> None:
    row = await db.get(Subject, subject_id)
    if row is None or row.school_id != school_id:
        raise HTTPException(422, "Unknown subject")
    await assert_teaches_subject(db, user, school_id, subject_id)


async def _assert_class(db, school_id: str, class_id: str | None) -> None:
    if class_id:
        row = await db.get(SchoolClass, class_id)
        if row is None or row.school_id != school_id or row.deleted_at is not None:
            raise HTTPException(422, "Unknown class")


# ------------------------------------------------------------------ pictures
@router.post("/images", status_code=201)
async def add_image(db: DbDep, user: Annotated[User, AuthorRoles], file: UploadFile = File(...)):
    """Keep one picture for a question. Any size is taken and made small."""
    school_id = tenant_scope(user)
    img = CBTImage(school_id=school_id, image=await to_question_picture(file),
                   mime="image/webp", created_by=user.id)
    db.add(img)
    await db.commit()
    return {"id": img.id, "image": data_uri(img.image, img.mime)}


@router.get("/images")
async def get_images(db: DbDep, user: Annotated[User, ViewRoles],
                     ids: str = Query(max_length=4000)):
    return await pictures(db, tenant_scope(user), ids.split(",")[:100])


# ------------------------------------------------------------------ importing
async def _mark_known(db, school_id: str, subject_id: str | None, questions: list[dict]) -> None:
    """Point out questions that are in the bank already, or twice in the file."""
    have = set()
    if subject_id:
        have = {same_words(t) for t in (await db.execute(select(CBTBankQuestion.text).where(
            *bank_where(school_id, subject_id)))).scalars()}
    for q in questions:
        words = same_words(q["text"])
        q["known"] = bool(words) and words in have
        have.add(words)


async def _preview(db, user: User, school_id: str, subject_id: str | None, read) -> dict:
    if subject_id:
        await _assert_subject(db, user, school_id, subject_id)
    try:
        questions = [p.as_dict() for p in read()]
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not questions:
        raise HTTPException(422, "No questions were found. Number each question, put A) B) C) "
                                 "before the options and write an “Answer:” line, or use "
                                 "the Excel template.")
    if len(questions) > 300:
        raise HTTPException(422, f"There are {len(questions)} questions here. Import at most "
                                 "300 at a time.")
    await _mark_known(db, school_id, subject_id, questions)
    return {"count": len(questions), "valid": sum(not q["issues"] for q in questions),
            "questions": questions}


@router.get("/bank/template")
async def bank_template(user: Annotated[User, AuthorRoles]):
    return Response(template_xlsx(), headers={
        "Content-Disposition": 'attachment; filename="fiyox_questions_template.xlsx"'},
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/bank/parse")
async def parse_bank_upload(db: DbDep, user: Annotated[User, AuthorRoles],
                            file: UploadFile = File(...),
                            subject_id: Annotated[str | None, Form()] = None):
    """Read questions from an Excel, CSV, Word or PDF file for review. Nothing
    is saved here: the teacher looks, corrects, then imports."""
    school_id = tenant_scope(user)
    data = await file.read(MAX_UPLOAD_BYTES + 1)     # one byte more is already too much
    return await _preview(db, user, school_id, subject_id,
                          lambda: parse_document(file.filename or "", data))


@router.post("/bank/parse-text")
async def parse_bank_text(payload: PasteIn, db: DbDep, user: Annotated[User, AuthorRoles]):
    """The same for text pasted from Word, WhatsApp or a spreadsheet."""
    return await _preview(db, user, tenant_scope(user), payload.subject_id,
                          lambda: parse_text(payload.text))


@router.post("/bank/import")
async def import_bank_questions(payload: BankImportIn, db: DbDep,
                                user: Annotated[User, AuthorRoles]):
    """Save a reviewed batch to the bank. Invalid items are skipped with a
    reason so the teacher can fix them, rather than failing the whole upload."""
    school_id = tenant_scope(user)
    await _assert_subject(db, user, school_id, payload.subject_id)
    await _assert_class(db, school_id, payload.class_id)
    await assert_pictures(db, school_id, *(i.image_id for i in payload.questions))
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
            school_id=school_id, subject_id=payload.subject_id, class_id=payload.class_id,
            term_name=payload.term_name, created_by=user.id, updated_by=user.id,
            topic=item.topic.strip() or payload.topic.strip(), difficulty=item.difficulty,
            type=item.type, text=item.text, options=item.options, correct=item.correct,
            marks=item.marks, image_id=item.image_id))
        created += 1
    await db.commit()
    return {"created": created, "skipped": len(errors), "errors": errors}


# ------------------------------------------------------------------ the bank
@router.post("/bank", response_model=BankQuestionOut, status_code=201)
async def add_bank_question(payload: BankQuestionIn, db: DbDep,
                            user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    await _assert_subject(db, user, school_id, payload.subject_id)
    await _assert_class(db, school_id, payload.class_id)
    await assert_pictures(db, school_id, payload.image_id)
    if payload.difficulty not in DIFFICULTIES:
        raise HTTPException(422, "Difficulty must be easy, medium or hard")
    _validate_question(payload)  # same per-type option/key checks as exam questions
    q = CBTBankQuestion(school_id=school_id, created_by=user.id, updated_by=user.id,
                        **{**payload.model_dump(), "topic": payload.topic.strip()})
    db.add(q)
    await db.commit()
    await db.refresh(q)
    return q


class Filters:
    """What a teacher chose above the list."""
    def __init__(self, subject_id: str | None = Query(None), class_id: str | None = Query(None),
                 term: str | None = Query(None), topic: list[str] | None = Query(None),
                 difficulty: str | None = Query(None), type: str | None = Query(None),
                 q: str | None = Query(None, max_length=100), only_class: bool = Query(False)):
        self.subject_id, self.class_id, self.term, self.topic = subject_id, class_id, term, topic
        self.difficulty, self.kind, self.q, self.only_class = difficulty, type, q, only_class

    def where(self, school_id: str) -> list:
        return bank_where(school_id, self.subject_id, self.class_id, self.term, self.topic,
                          self.difficulty, self.kind, self.q, self.only_class)


Chosen = Annotated[Filters, Depends()]


@router.get("/bank", response_model=list[BankQuestionOut])
async def list_bank_questions(db: DbDep, user: Annotated[User, AuthorRoles], chosen: Chosen,
                              limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0)):
    """Newest first. /bank/summary counts the same choice."""
    school_id = tenant_scope(user)
    where = chosen.where(school_id)
    # the bank holds the answers: a teacher sees only the subjects they teach
    if chosen.subject_id:
        await assert_teaches_subject(db, user, school_id, chosen.subject_id)
    elif user.role == Role.TEACHER:
        where.append(CBTBankQuestion.subject_id.in_(
            {a.subject_id for a in await assignments_for(db, school_id, user.id)
             if a.subject_id}))
    rows = (await db.execute(select(CBTBankQuestion).where(*where).order_by(
        CBTBankQuestion.created_at.desc(), CBTBankQuestion.id)
        .limit(limit).offset(offset))).scalars().all()
    subjects = {s.id: s.name for s in (await db.execute(select(Subject).where(
        Subject.school_id == school_id))).scalars()}
    out = []
    for q in rows:
        item = BankQuestionOut.model_validate(q)
        item.subject_name = subjects.get(q.subject_id)
        out.append(item)
    return out


@router.get("/bank/summary", response_model=BankSummary)
async def bank_summary(db: DbDep, user: Annotated[User, AuthorRoles], chosen: Chosen):
    """How many questions the choice holds, by difficulty, and the topics there
    are for the subject, class and term."""
    school_id = tenant_scope(user)
    if not chosen.subject_id:
        raise HTTPException(422, "Choose a subject")
    await _assert_subject(db, user, school_id, chosen.subject_id)
    counts = await bank_counts(db, chosen.where(school_id))
    q = CBTBankQuestion
    wide = bank_where(school_id, chosen.subject_id, chosen.class_id, chosen.term,
                      kind=chosen.kind, only_class=chosen.only_class)
    topics = (await db.execute(select(q.topic, func.count(q.id)).where(*wide, q.topic != "")
                               .group_by(q.topic).order_by(q.topic))).all()
    loose = (await db.execute(select(func.count(q.id)).where(
        *bank_where(school_id, chosen.subject_id), q.class_id.is_(None)))).scalar_one()
    return BankSummary(
        subject_id=chosen.subject_id, easy=counts["easy"], medium=counts["medium"],
        hard=counts["hard"], total=counts["easy"] + counts["medium"] + counts["hard"],
        topics=[{"topic": t, "count": n} for t, n in topics], all_classes=loose)


@router.post("/bank/bulk")
async def change_many(payload: BankBulkIn, db: DbDep, user: Annotated[User, AuthorRoles]):
    """Sort or delete several questions at once. Only what is given changes."""
    school_id = tenant_scope(user)
    ids = set(payload.ids)
    rows = (await db.execute(select(CBTBankQuestion).where(
        CBTBankQuestion.id.in_(ids), CBTBankQuestion.school_id == school_id,
        CBTBankQuestion.deleted_at.is_(None)))).scalars().all()
    if len(rows) != len(ids):
        raise HTTPException(404, "Some of these questions are no longer in the bank")
    for subject in {r.subject_id for r in rows}:
        await assert_teaches_subject(db, user, school_id, subject)
    data = payload.model_dump(exclude_unset=True, exclude={"ids", "delete"})
    if "class_id" in data:
        await _assert_class(db, school_id, data["class_id"])
    if "topic" in data:
        data["topic"] = (data["topic"] or "").strip()
    if data.get("difficulty") is None:
        data.pop("difficulty", None)
    if not data and not payload.delete:
        raise HTTPException(422, "Choose what to change")
    for r in rows:
        for k, v in data.items():
            setattr(r, k, v)
        if payload.delete:
            r.deleted_at = now()
        r.updated_by = user.id
    await db.commit()
    return {"changed": len(rows)}


@router.patch("/bank/{qid}", response_model=BankQuestionOut)
async def update_bank_question(qid: str, payload: BankQuestionPatch, db: DbDep,
                               user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    q = await _bank_question(db, school_id, qid)
    await assert_teaches_subject(db, user, school_id, q.subject_id)
    may_be_empty = {"class_id", "term_name", "image_id"}
    data = {k: v for k, v in payload.model_dump(exclude_unset=True).items()
            if v is not None or k in may_be_empty}
    if data.get("difficulty") and data["difficulty"] not in DIFFICULTIES:
        raise HTTPException(422, "Difficulty must be easy, medium or hard")
    await _assert_class(db, school_id, data.get("class_id"))
    await assert_pictures(db, school_id, data.get("image_id"))
    for k, v in data.items():
        setattr(q, k, v)
    _validate_question(q)  # re-check the merged question is well-formed
    q.updated_by = user.id
    await db.commit()
    await db.refresh(q)
    return q


@router.delete("/bank/{qid}", status_code=204)
async def delete_bank_question(qid: str, db: DbDep, user: Annotated[User, AuthorRoles]):
    school_id = tenant_scope(user)
    q = await _bank_question(db, school_id, qid)
    await assert_teaches_subject(db, user, school_id, q.subject_id)
    q.deleted_at = now()
    q.updated_by = user.id
    await db.commit()
