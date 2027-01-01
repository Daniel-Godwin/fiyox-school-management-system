"""What a test says about the class, and the same test on paper."""
import random
import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import select

from app.api.routes.cbt import (
    ViewRoles, _assert_can_manage, _exam, _label_maps, _log, _questions,
)
from app.api.routes.cbt_review import _attempts
from app.core.deps import DbDep, tenant_scope
from app.models.academics import Term
from app.models.cbt import (
    SCORES_APPROVED, SOURCE_POOL, CBTBankQuestion, CBTExam, CBTImage, CBTQuestion,
)
from app.models.school import Role, School, User
from app.models.student import Student
from app.services import cbt_insights, cbt_print, cbt_scores as rules
from app.services.analytics import PASS_MARK
from app.services.cbt import bank_can_fill, select_balanced
from app.services.cbt_bank import bank_counts, exam_bank, pictures

router = APIRouter(prefix="/api/cbt", tags=["cbt"])


async def _mine(db, user: User, exam_id: str) -> CBTExam:
    school_id = tenant_scope(user)
    ex = await _exam(db, school_id, exam_id)
    if user.role == Role.TEACHER:
        await _assert_can_manage(db, user, school_id, ex)
    return ex


@router.get("/exams/{exam_id}/insights")
async def insights(exam_id: str, db: DbDep, user: Annotated[User, ViewRoles]):
    """The spread of scores, and the questions and topics most students missed.
    Each student counts once, with their best sitting."""
    ex = await _mine(db, user, exam_id)
    await rules.settle(db, ex.school_id, ex.id)
    best = rules.best_of(await _attempts(db, ex))
    names = {s.id: f"{s.first_name} {s.last_name}".strip() for s in (await db.execute(
        select(Student).where(Student.id.in_(list(best))))).scalars()}
    final = ex.scores_status == SCORES_APPROVED
    scores = [((rules.final_score(ex, a) if final else a.score) / a.max_score * 100, names.get(sid, "—"))
              for sid, a in best.items() if a.max_score and not a.to_mark]
    papers = [(a, await rules.paper_of(db, ex, a)) for a in best.values()]
    model = CBTBankQuestion if ex.source == SOURCE_POOL else CBTQuestion
    topics = {i: t for i, t in (await db.execute(select(model.id, model.topic).where(
        model.school_id == ex.school_id, model.id.in_({q.id for _, p in papers for q in p})))).all()}
    rows = cbt_insights.by_question(papers, topics)
    return {
        "exam_id": ex.id, "title": ex.title, "pass_mark": PASS_MARK, "status": ex.status,
        "extra_marks": (ex.extra_marks or 0) if final else 0,
        "waiting": sum(bool(a.to_mark) for a in best.values()),
        "scores": cbt_insights.spread(scores, PASS_MARK),
        "questions": rows, "topics": cbt_insights.by_topic(rows),
        "images": await pictures(db, ex.school_id, [q["image_id"] for q in rows]),
    }


async def _on_paper(db, ex: CBTExam, version: str) -> tuple[dict, dict, list]:
    """The same letter always gives the same paper, until its questions change."""
    if ex.source == SOURCE_POOL:
        where = await exam_bank(db, ex)
        ok, why = bank_can_fill(await bank_counts(db, where), ex.pool_size, ex.difficulty_ratio)
        if not ok:
            raise HTTPException(409, why)
        bank = list((await db.execute(select(CBTBankQuestion).where(*where)
                                      .order_by(CBTBankQuestion.id))).scalars())
        # one set for every version, so the papers of one class are alike
        questions = select_balanced(bank, ex.pool_size, ex.difficulty_ratio,
                                    random.Random(ex.id))
    else:
        questions = await _questions(db, ex.school_id, ex.id)
    if not questions:
        raise HTTPException(409, "Add at least one question first")
    paper = cbt_print.arrange(questions, ex.id, version)
    subjects, arm_label, _ = await _label_maps(db, ex.school_id)
    term, s = await db.get(Term, ex.term_id), await db.get(School, ex.school_id)
    name = getattr(term.name, "value", term.name) if term else ""
    about = {"title": ex.title, "subject": subjects.get(ex.subject_id, ""), "class": arm_label(ex.arm_id),
             "term": f"{str(name).capitalize()} term" if name else "", "minutes": ex.duration_minutes,
             "instructions": ex.instructions or "", "choose": ex.theory_choose or 0, "version": version, "code": cbt_print.code_of(paper)}
    return about, {"name": s.name, "color": s.primary_color, "logo_url": s.logo_url}, paper


Version = Annotated[Literal["A", "B", "C", "D"], Query()]


def _file(content: bytes, ex: CBTExam, what: str) -> Response:
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", ex.title).strip()[:60] or "Test"
    return Response(content, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{name} - {what}.pdf"',
        "Cache-Control": "no-store"})


@router.get("/exams/{exam_id}/paper.pdf")
async def paper_pdf(exam_id: str, request: Request, db: DbDep, user: Annotated[User, ViewRoles],
                    version: Version = "A", space: bool = True):
    """The question paper, without any answer on it."""
    ex = await _mine(db, user, exam_id)
    about, school, paper = await _on_paper(db, ex, version)
    images = {i.id: i.image for i in (await db.execute(select(CBTImage).where(
        CBTImage.school_id == ex.school_id,
        CBTImage.id.in_([q.image_id for q, _ in paper if q.image_id])))).scalars()}
    out = cbt_print.question_paper(about, school, paper, images, space)
    await _log(db, request, user, ex, "export", {"file": f"question paper {version}"})
    await db.commit()
    return _file(out, ex, f"paper {version}")


@router.get("/exams/{exam_id}/answers.pdf")
async def answers_pdf(exam_id: str, request: Request, db: DbDep, user: Annotated[User, ViewRoles],
                      version: Version = "A"):
    """The answers to one version, on a sheet of their own."""
    ex = await _mine(db, user, exam_id)
    about, school, paper = await _on_paper(db, ex, version)
    out = cbt_print.answer_sheet(about, school, paper)
    await _log(db, request, user, ex, "export", {"file": f"answers to paper {version}"})
    await db.commit()
    return _file(out, ex, f"answers {version}")
