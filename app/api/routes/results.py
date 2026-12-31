"""Result-engine endpoints: configure components, enter scores, compute, view/print."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from io import BytesIO
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from app.core.deps import DbDep, CurrentUser, require_roles, tenant_scope
from app.models.audit import AuditLog
from app.models.school import School, User, Role
from app.models.student import Student, Guardian, TeachingAssignment
from app.models.results import (
    AssessmentComponent, ScoreEntry, StudentRating, TermResult, CommentBankEntry,
)
from pydantic import BaseModel, Field
from app.schemas import (
    ComponentIn, ComponentOut, BulkScoresIn, ComputeIn, TermResultUpdate,
)
from app.services.results import compute_term, locked_results, marks_changed
from app.services.report import build_report_data
from app.services.report_pdf import build_report_pdf
from app.services.annual import build_annual_broadsheet, build_annual_report_data
from app.services.annual_pdf import build_annual_pdf
from app.services.broadsheet import build_term_broadsheet
from app.services.broadsheet_pdf import build_broadsheet_pdf
from app.services.parent_notify import notify_result_published
from app.models.academics import Term, Subject, ClassArm
from app.services.audit import record_audit
from app.services.teaching import assert_may_touch_scores, may_access_arm

router = APIRouter(prefix="/api")


# ---------- Assessment components (school admin) ----------
@router.post("/assessment-components", response_model=ComponentOut,
             status_code=status.HTTP_201_CREATED, tags=["results"])
async def add_component(
    payload: ComponentIn, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    comp = AssessmentComponent(school_id=school_id, **payload.model_dump())
    db.add(comp)
    await db.commit()
    await db.refresh(comp)
    return comp


@router.get("/assessment-components", response_model=list[ComponentOut], tags=["results"])
async def list_components(db: DbDep, user: CurrentUser):
    school_id = tenant_scope(user)
    res = await db.execute(select(AssessmentComponent).where(
        AssessmentComponent.school_id == school_id).order_by(AssessmentComponent.sequence))
    return list(res.scalars().all())


# ---------- Score entry (teacher / admin) ----------
@router.get("/scores", tags=["results"])
async def get_scores(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))],
    arm_id: str = Query(...),
    subject_id: str = Query(...),
    term_id: str = Query(...),
):
    """Existing raw scores for one arm+subject+term — used to prefill the entry grid.

    Scores are looked up by the students *currently* in the arm, never by the
    arm_id stamped on the score row. A student who moves class keeps their marks:
    filtering on the stored arm_id would strand them (they would silently vanish
    from the sheet while still sitting in the database).
    """
    school_id = tenant_scope(user)
    # a teacher may only see the sheets they actually teach
    await assert_may_touch_scores(db, user, school_id, subject_id, arm_id)

    student_ids = [s.id for s in (await db.execute(select(Student).where(
        Student.school_id == school_id,
        Student.current_arm_id == arm_id, Student.is_active.is_(True),
        Student.deleted_at.is_(None)))).scalars().all()]
    if not student_ids:
        return []

    rows = (await db.execute(select(ScoreEntry).where(
        ScoreEntry.school_id == school_id,
        ScoreEntry.student_id.in_(student_ids),
        ScoreEntry.subject_id == subject_id,
        ScoreEntry.term_id == term_id))).scalars().all()
    return [{"student_id": r.student_id, "component_id": r.component_id,
             "score": r.score} for r in rows]


@router.get("/scores/preview", tags=["results"])
async def preview_scores(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    arm_id: str = Query(...),
    subject_id: str = Query(...),
    term_id: str = Query(...),
):
    """Read-only verification sheet for one subject before results are submitted.

    Shows every student with their mark in each assessment category, the running
    subject total, which categories are auto-filled from a CBT test, and which
    marks are still missing — so the teacher can verify CBT scores and spot gaps
    before sending results for approval.
    """
    from app.models.cbt import CBTExam
    school_id = tenant_scope(user)
    if user.role not in (Role.PRINCIPAL, Role.PROPRIETOR):
        await assert_may_touch_scores(db, user, school_id, subject_id, arm_id)

    comps = sorted((await db.execute(select(AssessmentComponent).where(
        AssessmentComponent.school_id == school_id,
        AssessmentComponent.deleted_at.is_(None)))).scalars().all(),
        key=lambda c: c.sequence)
    # which categories are fed by a CBT test for this subject + term
    cbt_backed = {e.component_id for e in (await db.execute(select(CBTExam).where(
        CBTExam.school_id == school_id, CBTExam.subject_id == subject_id,
        CBTExam.arm_id == arm_id,
        CBTExam.term_id == term_id, CBTExam.component_id.isnot(None),
        CBTExam.deleted_at.is_(None)))).scalars().all()}

    students = sorted((await db.execute(select(Student).where(
        Student.school_id == school_id, Student.current_arm_id == arm_id,
        Student.is_active.is_(True), Student.deleted_at.is_(None)))).scalars().all(),
        key=lambda s: s.admission_number)
    sids = [s.id for s in students]
    by_student: dict[str, dict[str, float]] = {}
    if sids:
        for r in (await db.execute(select(ScoreEntry).where(
                ScoreEntry.school_id == school_id, ScoreEntry.student_id.in_(sids),
                ScoreEntry.subject_id == subject_id,
                ScoreEntry.term_id == term_id))).scalars().all():
            by_student.setdefault(r.student_id, {})[r.component_id] = r.score

    return {
        "components": [{"id": c.id, "name": c.name, "max_score": c.max_score,
                        "is_exam": c.is_exam, "cbt_backed": c.id in cbt_backed}
                       for c in comps],
        "students": [{
            "student_id": s.id, "admission_number": s.admission_number,
            "name": f"{s.first_name} {s.last_name}",
            "scores": by_student.get(s.id, {}),
            "total": round(sum(by_student.get(s.id, {}).values()), 2),
            "missing": [c.id for c in comps if c.id not in by_student.get(s.id, {})],
        } for s in students],
    }


@router.post("/scores", tags=["results"])
async def enter_scores(
    payload: BulkScoresIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    # THE GUARD: a teacher may only write scores for a subject+arm they teach.
    # Without this, any teacher could alter any other teacher's marks.
    await assert_may_touch_scores(db, user, school_id,
                                  payload.subject_id, payload.arm_id)
    ip = request.client.host if request.client else None

    # STALE-CLIENT GUARD. The entry grid is served from an offline cache, so it
    # can carry IDs that no longer exist — most often component_ids from before
    # the school's assessment components were (re)created during setup. In
    # Postgres a stale id raises a foreign-key error on insert (surfacing as an
    # opaque 500), while SELECTs never touch it, so the grid still loads. Fail
    # fast with an actionable message, and only write rows whose ids are real.
    subject = await db.get(Subject, payload.subject_id)
    arm = await db.get(ClassArm, payload.arm_id)
    term = await db.get(Term, payload.term_id)
    if (not subject or subject.school_id != school_id
            or not arm or arm.school_id != school_id
            or not term or term.school_id != school_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=("This class, subject or term is out of date on your device. "
                    "Please reload the page and try again."))
    valid_components = set((await db.execute(select(AssessmentComponent.id).where(
        AssessmentComponent.school_id == school_id,
        AssessmentComponent.deleted_at.is_(None)))).scalars().all())
    valid_students = set((await db.execute(select(Student.id).where(
        Student.school_id == school_id,
        Student.deleted_at.is_(None)))).scalars().all())
    sent_components = {cid for row in payload.rows for cid in row.scores}
    if sent_components and not (sent_components & valid_components):
        # every column the grid sent is unknown here → the grid itself is stale
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=("Your score sheet is out of date on this device. "
                    "Please reload the page and try again."))

    # LOCK: where the school approves results, a teacher may not change a mark
    # once that student's result is sent for approval, approved or published.
    # Otherwise the principal approves one set of marks and the sheet holds
    # another. The admin can still correct, then compute again.
    locked: dict[str, str] = {}
    if user.role == Role.TEACHER:
        locked = await locked_results(db, school_id, payload.term_id,
                                      [r.student_id for r in payload.rows])

    sheet = {(e.student_id, e.component_id): e for e in (await db.execute(
        select(ScoreEntry).where(
            ScoreEntry.school_id == school_id,
            ScoreEntry.student_id.in_([r.student_id for r in payload.rows]),
            ScoreEntry.subject_id == payload.subject_id,
            ScoreEntry.term_id == payload.term_id))).scalars()}
    written = locked_skipped = stale_skipped = 0
    for row in payload.rows:
        if row.student_id in locked:
            locked_skipped += 1
            continue
        if row.student_id not in valid_students:
            stale_skipped += 1
            continue
        for component_id, score in row.scores.items():
            if component_id not in valid_components:
                stale_skipped += 1
                continue
            existing = sheet.get((row.student_id, component_id))
            if existing:
                # the student may have changed arm since this row was written;
                # keep the stamp current so reports and exports stay coherent
                if existing.arm_id != payload.arm_id:
                    existing.arm_id = payload.arm_id
                if existing.score != score:
                    # capture old -> new for the audit trail
                    await record_audit(
                        db, school_id=school_id, user_id=user.id, action="update",
                        table_name="score_entries", record_id=existing.id,
                        changes={"score": {"old": existing.score, "new": score}},
                        ip_address=ip)
                    existing.score = score
                    existing.cbt_exam_id = None     # typed over the test's score
                    existing.updated_by = user.id
            else:
                entry = sheet[row.student_id, component_id] = ScoreEntry(
                    id=str(uuid.uuid4()), school_id=school_id, student_id=row.student_id,
                    subject_id=payload.subject_id, arm_id=payload.arm_id,
                    term_id=payload.term_id, component_id=component_id, score=score,
                    created_by=user.id)
                db.add(entry)
                await record_audit(
                    db, school_id=school_id, user_id=user.id, action="create",
                    table_name="score_entries", record_id=entry.id,
                    changes={"score": {"old": None, "new": score}}, ip_address=ip)
            written += 1
    try:
        await db.commit()
    except IntegrityError:
        # last-resort safety net: a referenced row vanished between validation and
        # commit (or some other stale reference). Never surface this as a 500.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=("Couldn't save — some of the selected data is out of date on "
                    "your device. Please reload the page and try again."))
    received = sum(len(row.scores) for row in payload.rows)
    out = {"scores_written": written, "received": received}
    if locked_skipped:
        out["locked_skipped"] = locked_skipped
        out["note"] = (
            "These results are waiting for approval, so the marks are locked. "
            "Ask the principal to return them for revision first."
            if "submitted" in locked.values() else
            "Some results are already approved and were not changed. "
            "Ask the principal or admin to reopen them for revision first.")
    if stale_skipped:
        out["stale_skipped"] = stale_skipped
        out["note"] = ("Some rows on your sheet are out of date on this device "
                       "(the class or columns were changed since). Reload the page "
                       "and try again.")
    return out


async def _refuse_stale(db, user: User, school_id: str, arm_id: str, term_id: str) -> None:
    """A result must match the marks it came from before it moves forward."""
    n = await marks_changed(db, school_id, arm_id, term_id)
    if n:
        who = f"Marks of {n} student{'' if n == 1 else 's'} changed after the results were computed. "
        raise HTTPException(409, who + ("Press Compute results, then try again."
                                        if user.role == Role.SCHOOL_ADMIN else
                                        "Ask the admin to compute the results again first."))


# ---------- Compute (school admin) ----------
@router.post("/results/compute", tags=["results"])
async def compute(
    payload: ComputeIn, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    return await compute_term(db, school_id, payload.arm_id, payload.term_id)


# ---------- Class results listing (broadsheet-lite) ----------
@router.get("/results", tags=["results"])
async def list_results(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    arm_id: str = Query(...),
    term_id: str = Query(...),
):
    """Results for one arm — the current class roster, each with their computed
    term result if one exists.

    The roster is the students who *currently* sit in the arm, so a freshly
    promoted class shows up immediately (marked "not computed yet") instead of
    appearing empty until results are computed. Any historical result for a
    student who has since left the arm (promoted, transferred, graduated) is
    still listed, so past report cards remain reachable here.
    """
    school_id = tenant_scope(user)
    results = (await db.execute(select(TermResult).where(
        TermResult.school_id == school_id,
        TermResult.arm_id == arm_id,
        TermResult.term_id == term_id))).scalars().all()
    by_student = {tr.student_id: tr for tr in results}

    students = {s.id: s for s in (await db.execute(select(Student).where(
        Student.school_id == school_id))).scalars().all()}

    # current roster + anyone with a historical result for this arm+term
    roster_ids = [s.id for s in students.values()
                  if s.current_arm_id == arm_id and s.is_active and s.deleted_at is None]
    student_ids = list(dict.fromkeys(roster_ids + list(by_student.keys())))

    # shown on the page, so a teacher can see at a glance that ratings are kept
    school = await db.get(School, school_id)
    ratings = await _ratings_of(db, term_id, student_ids)

    def rated(sid: str, kind: str) -> bool:
        have = getattr(ratings[sid], kind) or {} if sid in ratings else {}
        return all(t in have for t in getattr(school, f"{kind}_traits") or [])

    rows = []
    for sid in student_ids:
        st = students.get(sid)
        tr = by_student.get(sid)
        if tr is not None:
            rows.append({
                "term_result_id": tr.id,
                "student_id": sid,
                "admission_number": st.admission_number if st else "",
                "name": f"{st.first_name} {st.last_name}" if st else "Unknown",
                "subjects_count": tr.subjects_count,
                "grand_total": tr.grand_total,
                "average": tr.average,
                "position": tr.overall_position,
                "class_size": tr.class_size,
                "is_published": tr.is_published,
                "approval_status": tr.approval_status,
                "approval_note": tr.approval_note,
                "form_teacher_comment": tr.form_teacher_comment,
                "principal_comment": tr.principal_comment,
                "computed": True,
            })
        else:
            # on the roster but no result computed for this term yet
            rows.append({
                "term_result_id": None,
                "student_id": sid,
                "admission_number": st.admission_number if st else "",
                "name": f"{st.first_name} {st.last_name}" if st else "Unknown",
                "subjects_count": 0,
                "grand_total": 0.0,
                "average": None,
                "position": 0,
                "class_size": 0,
                "is_published": False,
                "approval_status": "not_computed",
                "approval_note": "",
                "form_teacher_comment": "",
                "principal_comment": "",
                "computed": False,
            })

    for r in rows:
        r["character_rated"] = rated(r["student_id"], "affective")
        r["skills_rated"] = rated(r["student_id"], "psychomotor")

    # computed results first (ranked by position), then the not-yet-computed
    # students alphabetically, so the class reads sensibly.
    rows.sort(key=lambda r: (not r["computed"],
                             r["position"] if r["computed"] else 0,
                             r["name"]))
    return rows


async def _arm_term_results(db, school_id: str, arm_id: str, term_id: str):
    return (await db.execute(select(TermResult).where(
        TermResult.school_id == school_id,
        TermResult.arm_id == arm_id,
        TermResult.term_id == term_id))).scalars().all()


# ---------- Approval workflow ----------
# The release of a report card now passes through an explicit gate:
#   draft  --submit-->  submitted  --approve-->  approved  --publish-->  parents
# A form teacher prepares and submits; the principal approves (or returns with a
# reason); only approved results can be published. Recomputing a term rewrites
# these rows, so changed marks always return the result to draft.

@router.post("/results/submit", tags=["results"])
async def submit_results(
    payload: ComputeIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))],
):
    """Form teacher (or admin) submits an arm's computed results for approval."""
    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None
    results = await _arm_term_results(db, school_id, payload.arm_id, payload.term_id)
    if not results:
        raise HTTPException(status_code=404, detail="No computed results to submit")
    await _refuse_stale(db, user, school_id, payload.arm_id, payload.term_id)
    submitted = 0
    for tr in results:
        # a fresh draft, or one that was rejected and has now been corrected
        if tr.approval_status in ("draft", "rejected"):
            tr.approval_status = "submitted"
            tr.approval_note = ""
            tr.updated_by = user.id
            submitted += 1
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="term_results", record_id=payload.arm_id,
                       changes={"submitted_for_approval": {"old": None, "new": submitted}},
                       ip_address=ip)
    await db.commit()
    return {"submitted": submitted, "note": "Results sent to the principal for approval."}


@router.post("/results/approve", tags=["results"])
async def approve_results(
    payload: ComputeIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
):
    """Principal approves submitted results; they become publishable."""
    from datetime import datetime, timezone

    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None
    results = await _arm_term_results(db, school_id, payload.arm_id, payload.term_id)
    if any(tr.approval_status == "submitted" for tr in results):
        await _refuse_stale(db, user, school_id, payload.arm_id, payload.term_id)
    now = datetime.now(timezone.utc)
    approved = 0
    for tr in results:
        if tr.approval_status == "submitted":
            tr.approval_status = "approved"
            tr.approved_by = user.id
            tr.approved_at = now
            tr.approval_note = ""
            tr.updated_by = user.id
            approved += 1
    if not approved:
        raise HTTPException(
            status_code=400,
            detail="Nothing to approve — results must be submitted for approval first")
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="term_results", record_id=payload.arm_id,
                       changes={"approved": {"old": None, "new": approved}},
                       ip_address=ip)
    await db.commit()
    return {"approved": approved, "note": "Approved. These results can now be published."}


@router.post("/results/return", tags=["results"])
async def return_results(
    payload: TermResultUpdate, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    arm_id: str = Query(...), term_id: str = Query(...),
):
    """Principal returns submitted results to the form teacher, with a reason."""
    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None
    note = (payload.form_teacher_comment or "").strip()[:300]
    results = await _arm_term_results(db, school_id, arm_id, term_id)
    returned = 0
    for tr in results:
        if tr.approval_status == "submitted":
            tr.approval_status = "rejected"
            tr.approval_note = note
            tr.updated_by = user.id
            returned += 1
    if not returned:
        raise HTTPException(
            status_code=400, detail="Nothing to return — no results are awaiting approval")
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="term_results", record_id=arm_id,
                       changes={"returned_for_revision": {"old": None, "new": note or returned}},
                       ip_address=ip)
    await db.commit()
    return {"returned": returned, "note": "Returned to the form teacher for revision."}


@router.post("/results/reopen", tags=["results"])
async def reopen_results(
    payload: TermResultUpdate, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    arm_id: str = Query(...), term_id: str = Query(...),
):
    """Admin/principal reopens already-approved or published results for revision.

    Approved and published results are otherwise locked against score changes, so
    a parent-visible result can never shift under them. This is the single,
    audited exception: a reason is required, the results return to an editable
    state (so the teacher can correct scores), and they are unpublished from
    parents until they are re-approved and re-published.
    """
    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None
    reason = (payload.form_teacher_comment or "").strip()[:300]
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please give a reason for reopening these results.")
    results = await _arm_term_results(db, school_id, arm_id, term_id)
    reopened = 0
    for tr in results:
        if tr.approval_status == "approved" or tr.is_published:
            tr.approval_status = "rejected"   # editable again; teacher resubmits
            tr.is_published = False           # pull from parents until re-approved
            tr.approval_note = f"Reopened for revision: {reason}"
            tr.updated_by = user.id
            reopened += 1
    if not reopened:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=("Nothing to reopen — no approved or published results for this "
                    "class and term."))
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="term_results", record_id=arm_id,
                       changes={"reopened_for_revision": {"old": None, "new": reason}},
                       ip_address=ip)
    await db.commit()
    return {"reopened": reopened,
            "note": ("Reopened for revision. The teacher can now correct scores; "
                     "these results are hidden from parents until they are "
                     "re-approved and re-published.")}


# ---------- Bulk publish (school admin) — only approved results ----------
@router.post("/results/publish", tags=["results"])
async def publish_results(
    payload: ComputeIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
):
    """Publish an arm+term's results to parents — only those that are approved.

    A result that has not been approved is left unpublished and reported back,
    so nothing reaches parents without passing the approval gate.
    """
    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None
    # the approval gate only applies when the school has switched it on;
    # otherwise an admin publishes directly, exactly as before
    from app.models.school import School as _School
    school = await db.get(_School, school_id)
    gate_on = bool(school and school.result_approval_required)

    results = await _arm_term_results(db, school_id, payload.arm_id, payload.term_id)
    if any(not tr.is_published and (not gate_on or tr.approval_status == "approved") for tr in results):
        await _refuse_stale(db, user, school_id, payload.arm_id, payload.term_id)
    published = already = blocked = 0
    published_ids: list[str] = []
    for tr in results:
        if tr.is_published:
            already += 1
            continue
        if gate_on and tr.approval_status != "approved":
            blocked += 1
            continue
        await record_audit(db, school_id=school_id, user_id=user.id,
                           action="publish", table_name="term_results",
                           record_id=tr.id,
                           changes={"is_published": {"old": False, "new": True}},
                           ip_address=ip)
        tr.is_published = True
        tr.updated_by = user.id
        published += 1
        published_ids.append(tr.student_id)
    await db.commit()

    result = {"published": published, "already_published": already,
              "blocked_unapproved": blocked}

    # tell each newly-published student's parent their result is out
    if published_ids:
        term = await db.get(Term, payload.term_id)
        term_label = f"{str(term.name).split('.')[-1].title()} term" if term else ""
        names = {s.id: f"{s.first_name} {s.last_name}" for s in (await db.execute(
            select(Student).where(Student.id.in_(published_ids)))).scalars().all()}
        notice = await notify_result_published(
            db, school_id=school_id, students=names, term_label=term_label,
            created_by=user.id)
        await db.commit()
        result["parents_notified"] = notice["notified"]

    if blocked and not published:
        result["note"] = ("These results are not approved yet. The principal must "
                          "approve them before they can be published.")
    return result


# ---------- Edit term result: affective, comments, publish ----------
@router.patch("/term-results/{term_result_id}", tags=["results"])
async def update_term_result(
    term_result_id: str, payload: TermResultUpdate, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
):
    school_id = tenant_scope(user)
    tr = await db.get(TermResult, term_result_id)
    if not tr or tr.school_id != school_id:
        raise HTTPException(status_code=404, detail="Term result not found")
    fields = payload.model_dump(exclude_none=True)
    # when the school requires approval, a single result cannot be published
    # here unless it has been approved — the gate is not bypassable via edit
    if fields.get("is_published") and tr.approval_status != "approved":
        from app.models.school import School as _School
        school = await db.get(_School, school_id)
        if school and school.result_approval_required:
            raise HTTPException(
                status_code=400,
                detail="This result must be approved before it can be published")
    changes = {}
    for field, value in fields.items():
        old = getattr(tr, field)
        if old != value:
            changes[field] = {"old": old, "new": value}
            setattr(tr, field, value)
    # a human has spoken: recomputing the term must not overwrite their words
    if changes.keys() & {"form_teacher_comment", "principal_comment"}:
        tr.comments_edited = True
    tr.updated_by = user.id
    action = "publish" if fields.get("is_published") else "update"
    await record_audit(db, school_id=school_id, user_id=user.id, action=action,
                       table_name="term_results", record_id=tr.id, changes=changes,
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"updated": True, "published": tr.is_published}


# ---------- View a report card (scoped by who's asking) ----------
async def _can_view(db, user: User, student: Student) -> bool:
    # admin/principal: full oversight within the tenant
    if user.role in (Role.SUPER_ADMIN, Role.SCHOOL_ADMIN, Role.PRINCIPAL, Role.PROPRIETOR):
        return True
    # teacher: only for a student in a class they teach (any subject) or are the
    # form master of — not every student in the school
    if user.role == Role.TEACHER:
        arm_id = student.current_arm_id
        if not arm_id:
            return False
        teaches_arm = (await db.execute(select(TeachingAssignment).where(
            TeachingAssignment.school_id == student.school_id,
            TeachingAssignment.teacher_id == user.id,
            TeachingAssignment.arm_id == arm_id,
            TeachingAssignment.deleted_at.is_(None)))).scalars().first()
        if teaches_arm:
            return True
        arm = await db.get(ClassArm, arm_id)
        return bool(arm and arm.form_teacher_id == user.id)
    # bursar has no academic-report access
    if user.role == Role.STUDENT:
        return student.user_id == user.id
    if user.role == Role.PARENT:
        link = (await db.execute(select(Guardian).where(
            Guardian.parent_user_id == user.id,
            Guardian.student_id == student.id))).scalars().first()
        return link is not None
    return False


@router.get("/report/{student_id}", tags=["results"])
async def report_json(student_id: str, db: DbDep, user: CurrentUser,
                      term_id: str = Query(...)):
    school_id = tenant_scope(user)
    student = await db.get(Student, student_id)
    if not student or student.school_id != school_id:
        raise HTTPException(status_code=404, detail="Student not found")
    if not await _can_view(db, user, student):
        raise HTTPException(status_code=403, detail="Not allowed to view this report")
    data = await build_report_data(db, school_id, student_id, term_id)
    if not data:
        raise HTTPException(status_code=404, detail="No computed result for this term")
    # parents/students only see published results
    if user.role in (Role.PARENT, Role.STUDENT) and not data["published"]:
        raise HTTPException(status_code=403, detail="Result not yet published")
    await _enforce_debt_gate(db, user, school_id, student_id, term_id)
    return data


async def _enforce_debt_gate(db, user: User, school_id: str,
                             student_id: str, term_id: str) -> None:
    """If the school withholds results on debt, block parents/students who owe
    for this term or an earlier one. Staff are never blocked."""
    if user.role not in (Role.PARENT, Role.STUDENT):
        return
    from app.models.school import School
    from app.services.fees import debts_withholding
    from app.services.payments import naira
    school = await db.get(School, school_id)
    if school and school.withhold_results_on_debt:
        owed = await debts_withholding(db, school_id, student_id, term_id)
        if owed:
            raise HTTPException(
                status_code=402,
                detail="Result withheld for unpaid fees: " + ", ".join(
                    f"{naira(left)} for {term}" for term, left in owed) + ".")


@router.get("/report-cards.pdf", tags=["results"])
async def class_report_cards_pdf(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    arm_id: str = Query(...),
    term_id: str = Query(...),
):
    """Every computed report card in one class, merged into a single PDF — so a
    school prints a whole class at term end instead of one child at a time."""
    from pypdf import PdfReader, PdfWriter
    school_id = tenant_scope(user)
    students = sorted((await db.execute(select(Student).where(
        Student.school_id == school_id, Student.current_arm_id == arm_id,
        Student.deleted_at.is_(None)))).scalars().all(),
        key=lambda s: s.admission_number)

    writer = PdfWriter()
    included = 0
    for st in students:
        data = await build_report_data(db, school_id, st.id, term_id)
        if not data:
            continue                      # no computed result for this child — skip
        reader = PdfReader(BytesIO(build_report_pdf(data)))
        for page in reader.pages:
            writer.add_page(page)
        included += 1
    if included == 0:
        raise HTTPException(status_code=404,
                            detail="No computed results in this class for the term yet.")
    out = BytesIO()
    writer.write(out)
    out.seek(0)
    return StreamingResponse(out, media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="report_cards_{included}.pdf"'})


@router.get("/score-sheet.pdf", tags=["results"])
async def class_score_sheet_pdf(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL, Role.TEACHER))],
    arm_id: str = Query(...),
    term_id: str = Query(...),
):
    """One term's class score sheet — every student against every subject, with
    totals, average, grade and position — as a single landscape PDF for the
    staff room wall or the records file."""
    school_id = tenant_scope(user)
    data = await build_term_broadsheet(db, school_id, arm_id, term_id)
    if not data["subjects"]:
        raise HTTPException(status_code=404,
                            detail="No computed results in this class for the term yet.")
    pdf = build_broadsheet_pdf(data)
    cls = (data["class"] or "class").replace(" ", "_")
    fname = f"score_sheet_{cls}_{data['term'] or 'term'}.pdf".lower()
    return StreamingResponse(BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{fname}"'})


@router.get("/report/{student_id}/pdf", tags=["results"])
async def report_pdf(student_id: str, db: DbDep, user: CurrentUser,
                     term_id: str = Query(...)):
    school_id = tenant_scope(user)
    student = await db.get(Student, student_id)
    if not student or student.school_id != school_id:
        raise HTTPException(status_code=404, detail="Student not found")
    if not await _can_view(db, user, student):
        raise HTTPException(status_code=403, detail="Not allowed to view this report")
    data = await build_report_data(db, school_id, student_id, term_id)
    if not data:
        raise HTTPException(status_code=404, detail="No computed result for this term")
    if user.role in (Role.PARENT, Role.STUDENT) and not data["published"]:
        raise HTTPException(status_code=403, detail="Result not yet published")
    await _enforce_debt_gate(db, user, school_id, student_id, term_id)
    pdf = build_report_pdf(data)
    fname = f"report_{student.admission_number.replace('/', '-')}_{data['term']['name']}.pdf"
    return StreamingResponse(BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{fname}"'})


# ---------- Cumulative annual (end-of-session) report ----------
AnnualRoles = Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL, Role.TEACHER))


@router.get("/results/annual", tags=["results"])
async def annual_broadsheet(db: DbDep, user: Annotated[User, AnnualRoles],
                            arm_id: str = Query(...), session_id: str = Query(...)):
    school_id = tenant_scope(user)
    return await build_annual_broadsheet(db, school_id, arm_id, session_id)


@router.get("/results/annual/{student_id}", tags=["results"])
async def annual_report_json(student_id: str, db: DbDep, user: Annotated[User, AnnualRoles],
                             session_id: str = Query(...)):
    school_id = tenant_scope(user)
    data = await build_annual_report_data(db, school_id, student_id, session_id)
    if not data:
        raise HTTPException(status_code=404, detail="No results for this student this session")
    return data


@router.get("/results/annual/{student_id}/pdf", tags=["results"])
async def annual_report_pdf(student_id: str, db: DbDep, user: Annotated[User, AnnualRoles],
                            session_id: str = Query(...)):
    school_id = tenant_scope(user)
    student = await db.get(Student, student_id)
    if not student or student.school_id != school_id:
        raise HTTPException(status_code=404, detail="Student not found")
    data = await build_annual_report_data(db, school_id, student_id, session_id)
    if not data:
        raise HTTPException(status_code=404, detail="No results for this student this session")
    pdf = build_annual_pdf(data)
    fname = f"annual_{student.admission_number.replace('/', '-')}_{data['session'].replace('/', '-')}.pdf"
    return StreamingResponse(BytesIO(pdf), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{fname}"'})


# ============================ Comment bank ============================
# Reusable, average-banded report-card comments. When a teacher writes a
# comment, the UI calls /suggest to offer the ones that fit the student.

class CommentBankIn(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    min_average: float = Field(default=0.0, ge=0, le=100)
    max_average: float = Field(default=100.0, ge=0, le=100)
    audience: str = Field(default="form_teacher", pattern="^(form_teacher|principal)$")


@router.get("/comment-bank", tags=["results"])
async def list_comment_bank(
    db: DbDep, user: Annotated[User, Depends(require_roles(
        Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    audience: str | None = Query(None),
):
    school_id = tenant_scope(user)
    stmt = select(CommentBankEntry).where(
        CommentBankEntry.school_id == school_id,
        CommentBankEntry.deleted_at.is_(None))
    if audience:
        stmt = stmt.where(CommentBankEntry.audience == audience)
    rows = (await db.execute(stmt)).scalars().all()
    rows.sort(key=lambda r: (r.audience, r.min_average))
    return [{"id": r.id, "text": r.text, "min_average": r.min_average,
             "max_average": r.max_average, "audience": r.audience} for r in rows]


@router.get("/comment-bank/suggest", tags=["results"])
async def suggest_comments(
    db: DbDep, user: Annotated[User, Depends(require_roles(
        Role.TEACHER, Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    average: float = Query(...), audience: str = Query("form_teacher"),
):
    """Bank entries whose band contains this average — what the UI offers a
    teacher as they write. Band is [min, max], inclusive both ends."""
    school_id = tenant_scope(user)
    rows = (await db.execute(select(CommentBankEntry).where(
        CommentBankEntry.school_id == school_id,
        CommentBankEntry.audience == audience,
        CommentBankEntry.deleted_at.is_(None),
        CommentBankEntry.min_average <= average,
        CommentBankEntry.max_average >= average))).scalars().all()
    return [{"id": r.id, "text": r.text} for r in rows]


@router.post("/comment-bank", tags=["results"], status_code=status.HTTP_201_CREATED)
async def add_comment_bank(
    payload: CommentBankIn, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.TEACHER))],
):
    school_id = tenant_scope(user)
    lo, hi = sorted((payload.min_average, payload.max_average))
    entry = CommentBankEntry(school_id=school_id, text=payload.text.strip(),
                             min_average=lo, max_average=hi,
                             audience=payload.audience, created_by=user.id)
    db.add(entry)
    await db.commit()
    return {"id": entry.id}


@router.delete("/comment-bank/{entry_id}", tags=["results"])
async def delete_comment_bank(
    entry_id: str, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.TEACHER))],
):
    from datetime import datetime, timezone
    school_id = tenant_scope(user)
    entry = await db.get(CommentBankEntry, entry_id)
    if not entry or entry.school_id != school_id or entry.deleted_at:
        raise HTTPException(status_code=404, detail="Comment not found")
    entry.deleted_at = datetime.now(timezone.utc)
    entry.updated_by = user.id
    await db.commit()
    return {"removed": True}


# ====================== Character and skill ratings ======================
# The school lists its traits and skills under settings. A class's teacher rates
# its students here, before or after results are computed. Each rating is kept in
# student_ratings until someone changes it.

class RatingsIn(BaseModel):
    arm_id: str
    term_id: str
    # {student_id: {trait: rating(1-5)}}; only the students named are changed
    ratings: dict[str, dict[str, int]]


async def _may_rate(db, user: User, school_id: str, arm_id: str) -> None:
    arm = await db.get(ClassArm, arm_id)
    if not arm or arm.school_id != school_id:
        raise HTTPException(404, "Class not found")
    if not await may_access_arm(db, user, school_id, arm_id):
        raise HTTPException(403, "You can only rate a class you teach or are the form master of. "
                                 "Ask the school admin if this is a mistake.")


async def _class_of(db, school_id: str, arm_id: str, term_id: str) -> list[Student]:
    """Who sits in the class now, and whoever has a result from it this term."""
    had = select(TermResult.student_id).where(
        TermResult.school_id == school_id, TermResult.arm_id == arm_id,
        TermResult.term_id == term_id)
    return list((await db.execute(select(Student).where(
        Student.school_id == school_id, or_(
            and_(Student.current_arm_id == arm_id, Student.is_active.is_(True),
                 Student.deleted_at.is_(None)),
            Student.id.in_(had))).order_by(Student.first_name, Student.last_name))).scalars())


async def _ratings_of(db, term_id: str, student_ids) -> dict[str, StudentRating]:
    return {r.student_id: r for r in (await db.execute(select(StudentRating).where(
        StudentRating.term_id == term_id,
        StudentRating.student_id.in_(list(student_ids))))).scalars()}


async def _ratings_grid(db, user: User, kind: str, arm_id: str, term_id: str) -> dict:
    school_id = tenant_scope(user)
    await _may_rate(db, user, school_id, arm_id)
    school = await db.get(School, school_id)
    students = await _class_of(db, school_id, arm_id, term_id)
    ids = [s.id for s in students]
    have = await _ratings_of(db, term_id, ids)
    locked = (await locked_results(db, school_id, term_id, ids)
              if user.role == Role.TEACHER else {})
    return {"traits": getattr(school, f"{kind}_traits") or [], "students": [{
        "student_id": s.id, "admission_number": s.admission_number,
        "name": f"{s.first_name} {s.last_name}",
        "ratings": getattr(have[s.id], kind) or {} if s.id in have else {},
        "locked": s.id in locked} for s in students]}


async def _logged_lately(db, user: User, arm_id: str, marker: str) -> bool:
    lately = (await db.execute(select(AuditLog.changes).where(
        AuditLog.record_id == arm_id, AuditLog.user_id == user.id,
        AuditLog.created_at > datetime.now(timezone.utc) - timedelta(hours=1)))).scalars()
    return any(marker in (c or {}) for c in lately)


async def _save_ratings(db, user: User, request: Request, kind: str, payload: RatingsIn) -> dict:
    school_id = tenant_scope(user)
    await _may_rate(db, user, school_id, payload.arm_id)
    term = await db.get(Term, payload.term_id)
    if not term or term.school_id != school_id:
        raise HTTPException(404, "Term not found")
    school = await db.get(School, school_id)
    traits = getattr(school, f"{kind}_traits") or []
    students = await _class_of(db, school_id, payload.arm_id, payload.term_id)
    ids = {s.id for s in students}
    wanted = {sid: {t: v for t, v in r.items() if t in traits and 1 <= v <= 5}
              for sid, r in payload.ratings.items() if sid in ids}
    # what the principal reads is what the parent gets, ratings included
    if user.role == Role.TEACHER and await locked_results(db, school_id, payload.term_id, wanted):
        raise HTTPException(409, "These results were already sent for approval, so the ratings are "
                                 "locked. Ask the principal or admin to return them for revision first.")
    if wanted:
        # two people rating the same new student at once must both succeed
        insert = (pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert)(StudentRating)
        await db.execute(insert.values([{
            "id": str(uuid.uuid4()), "school_id": school_id, "student_id": sid,
            "term_id": payload.term_id, "affective": {}, "psychomotor": {},
            "created_by": user.id} for sid in wanted]).on_conflict_do_nothing(
                index_elements=["student_id", "term_id"]))
    people = {s.id: f"{s.first_name} {s.last_name}" for s in students}
    given, corrected = 0, {}
    for sid, row in (await _ratings_of(db, payload.term_id, wanted)).items():
        had, now = getattr(row, kind) or {}, wanted[sid]
        if had == now:
            continue
        given += 1
        corrected |= {f"{people[sid]}, {t}": {"old": v, "new": now.get(t) or "none"}
                      for t, v in had.items() if now.get(t) != v}
        setattr(row, kind, now)
        row.updated_by = user.id
    # Every choice arrives by itself. A mark that was changed is always written
    # down, old and new; giving first marks is one line an hour, or a class of 50
    # would bury the rest of the log.
    marker = "character_ratings" if kind == "affective" else "skill_ratings"
    if given and (corrected or not await _logged_lately(db, user, payload.arm_id, marker)):
        await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                           table_name="term_results", record_id=payload.arm_id,
                           changes=corrected or {marker: {"old": None, "new": "started"}},
                           ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"saved": len(wanted)}


RATER = Depends(require_roles(Role.TEACHER, Role.SCHOOL_ADMIN))


@router.get("/results/affective", tags=["results"])
async def get_affective_grid(db: DbDep, user: Annotated[User, RATER],
                             arm_id: str = Query(...), term_id: str = Query(...)):
    """The school's character traits and each student's ratings."""
    return await _ratings_grid(db, user, "affective", arm_id, term_id)


@router.post("/results/affective", tags=["results"])
async def save_affective_grid(payload: RatingsIn, request: Request, db: DbDep,
                              user: Annotated[User, RATER]):
    """Save character ratings. A trait left out for a named student is cleared."""
    return await _save_ratings(db, user, request, "affective", payload)


@router.get("/results/psychomotor", tags=["results"])
async def get_psychomotor_grid(db: DbDep, user: Annotated[User, RATER],
                               arm_id: str = Query(...), term_id: str = Query(...)):
    """The school's skills and each student's ratings."""
    return await _ratings_grid(db, user, "psychomotor", arm_id, term_id)


@router.post("/results/psychomotor", tags=["results"])
async def save_psychomotor_grid(payload: RatingsIn, request: Request, db: DbDep,
                                user: Annotated[User, RATER]):
    """Save skill ratings. A skill left out for a named student is cleared."""
    return await _save_ratings(db, user, request, "psychomotor", payload)


@router.get("/results/approval-queue", tags=["results"])
async def results_approval_queue(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(
        Role.SCHOOL_ADMIN, Role.PRINCIPAL, Role.SUPER_ADMIN))],
    term_id: str | None = Query(None),
):
    """Arms whose results are submitted and waiting for the principal to approve."""
    from app.models.academics import ClassArm, SchoolClass, Term
    school_id = tenant_scope(user)
    stmt = select(TermResult).where(
        TermResult.school_id == school_id,
        TermResult.approval_status == "submitted")
    if term_id:
        stmt = stmt.where(TermResult.term_id == term_id)
    rows = (await db.execute(stmt)).scalars().all()

    arms = {a.id: a for a in (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id))).scalars().all()}
    classes = {c.id: c.name for c in (await db.execute(select(SchoolClass).where(
        SchoolClass.school_id == school_id))).scalars().all()}
    terms = {t.id: t for t in (await db.execute(select(Term).where(
        Term.school_id == school_id))).scalars().all()}

    agg: dict[tuple, int] = {}
    for tr in rows:
        agg[(tr.arm_id, tr.term_id)] = agg.get((tr.arm_id, tr.term_id), 0) + 1

    out = []
    for (arm_id, t_id), count in agg.items():
        a = arms.get(arm_id)
        t = terms.get(t_id)
        out.append({
            "arm_id": arm_id, "term_id": t_id,
            "arm_label": (f"{classes.get(a.class_id, '')} {a.name}".strip() if a else ""),
            "term_label": (f"{str(t.name).split('.')[-1].title()} term" if t else ""),
            "count": count,
        })
    out.sort(key=lambda r: r["arm_label"])
    return {"count": len(out), "arms": out}
