"""Student endpoints (tenant-scoped, audited, soft-delete aware)."""
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from app.core.acting import actor_id
from app.core.deps import DbDep, CurrentUser, require_roles, tenant_scope
from app.models.school import User, Role, School
from app.models.academics import ClassArm
from app.models.fees import Invoice
from app.models.student import Student
from app.services.audit import record_audit
from app.services.admissions import admission_prefix
from app.services.due import paid_by_bill
from app.services.payments import school_today
from app.schemas import LeaveIn, RenumberIn, ReturnIn, StudentCreate, StudentOut

router = APIRouter(prefix="/api/students", tags=["students"])


@router.post("", response_model=StudentOut, status_code=status.HTTP_201_CREATED)
async def create_student(
    payload: StudentCreate,
    request: Request,
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.TEACHER))],
):
    school_id = tenant_scope(user)
    student = Student(school_id=school_id, created_by=user.id, **payload.model_dump())
    db.add(student)
    await db.flush()
    await record_audit(db, school_id=school_id, user_id=user.id, action="create",
                       table_name="students", record_id=student.id,
                       changes={"admission_number": {"old": None, "new": student.admission_number}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(student)
    return student


@router.get("", response_model=list[StudentOut])
async def list_students(db: DbDep, user: Annotated[User, Depends(require_roles(
        Role.SCHOOL_ADMIN, Role.PRINCIPAL, Role.TEACHER, Role.BURSAR))]):
    # staff only: students and parents must not be able to enumerate the whole
    # roster. (Per-teacher class scoping follows in phase 2 with the central
    # authorize() helper, which is form-master aware.)
    school_id = tenant_scope(user)
    # tenant isolation + soft-delete: only this school's non-deleted students
    result = await db.execute(select(Student).where(
        Student.school_id == school_id, Student.deleted_at.is_(None)))
    return list(result.scalars().all())


Admin = Depends(require_roles(Role.SCHOOL_ADMIN))


@router.post("/leave")
async def mark_as_left(payload: LeaveIn, request: Request, db: DbDep,
                       user: Annotated[User, Admin]):
    """Take students off the roll. Nothing is deleted: their results and
    receipts still open, and what they owe stays on the debtors list."""
    school_id = tenant_scope(user)
    if payload.left_on > school_today():
        raise HTTPException(422, "The day they left cannot be in the future.")
    ids = set(payload.student_ids)
    students = (await db.execute(select(Student).where(
        Student.school_id == school_id, Student.id.in_(ids),
        Student.deleted_at.is_(None)))).scalars().all()
    if len(students) != len(ids):
        raise HTTPException(404, "Student not found")
    if any(not s.is_active for s in students):
        raise HTTPException(409, "One of these students has already left.")
    reason = payload.reason.strip()
    for s in students:
        s.is_active, s.left_on, s.left_reason, s.updated_by = (
            False, payload.left_on, reason, user.id)
        await record_audit(db, school_id=school_id, user_id=actor_id(user), action="leave",
                           table_name="students", record_id=s.id,
                           changes={"left_on": {"old": None, "new": str(payload.left_on)},
                                    "reason": {"old": None, "new": reason}},
                           ip_address=request.client.host if request.client else None)
    await db.commit()

    paid = await paid_by_bill(db, school_id)
    owed: dict[str, float] = {}
    for inv in (await db.execute(select(Invoice).where(
            Invoice.school_id == school_id, Invoice.student_id.in_(ids),
            Invoice.deleted_at.is_(None)))).scalars():
        left = round(inv.amount - inv.discount - paid.get(inv.id, 0.0), 2)
        if left > 0:
            owed[inv.student_id] = owed.get(inv.student_id, 0.0) + left
    return {"left": len(students), "owing": len(owed), "owed": round(sum(owed.values()), 2)}


@router.post("/{student_id}/return", response_model=StudentOut)
async def bring_back(student_id: str, payload: ReturnIn, request: Request, db: DbDep,
                     user: Annotated[User, Admin]):
    """Put a student who left back on the roll, in the class they return to."""
    school_id = tenant_scope(user)
    s = await db.get(Student, student_id)
    if not s or s.school_id != school_id or s.deleted_at:
        raise HTTPException(404, "Student not found")
    if s.is_active:
        raise HTTPException(409, "This student is already in school.")
    arm = await db.get(ClassArm, payload.arm_id)
    if not arm or arm.school_id != school_id or arm.deleted_at:
        raise HTTPException(404, "Class not found")
    await record_audit(db, school_id=school_id, user_id=actor_id(user), action="return",
                       table_name="students", record_id=s.id,
                       changes={"left_on": {"old": str(s.left_on) if s.left_on else None, "new": None}},
                       ip_address=request.client.host if request.client else None)
    s.is_active, s.left_on, s.left_reason = True, None, None
    s.current_arm_id, s.updated_by = arm.id, user.id
    await db.commit()
    await db.refresh(s)
    return s


@router.post("/renumber")
async def renumber_class(
    payload: RenumberIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.SUPER_ADMIN))],
):
    """Re-sequence a class's admission numbers into the school's format.

    Preview first (apply=false): returns each student's old -> new number and
    flags any new number that would clash with a student outside this class.
    Nothing changes until apply=true, and then only if there are no clashes.
    """
    school_id = tenant_scope(user)
    school = await db.get(School, school_id)

    # the class roster, in a stable order (surname, then first name)
    students = (await db.execute(select(Student).where(
        Student.school_id == school_id,
        Student.current_arm_id == payload.arm_id, Student.is_active.is_(True),
        Student.deleted_at.is_(None)))).scalars().all()
    students = sorted(students, key=lambda s: (s.last_name.lower(), s.first_name.lower()))
    if not students:
        raise HTTPException(404, "No students in that class")

    prefix = payload.prefix or admission_prefix(school)
    pad = payload.pad or school.admission_pad or 3
    batch_ids = {s.id for s in students}

    # every admission number already used by a student NOT in this batch
    others = (await db.execute(select(Student.admission_number).where(
        Student.school_id == school_id,
        Student.deleted_at.is_(None),
        Student.id.notin_(batch_ids)))).scalars().all()
    taken = set(others)

    rows, conflicts = [], 0
    for i, s in enumerate(students):
        new_no = f"{prefix}/{payload.year}/{payload.start + i:0{pad}d}"
        clash = new_no in taken
        if clash:
            conflicts += 1
        rows.append({
            "student_id": s.id, "name": f"{s.first_name} {s.last_name}",
            "old": s.admission_number, "new": new_no, "conflict": clash,
        })

    if not payload.apply:
        return {"preview": rows, "count": len(rows), "conflicts": conflicts, "applied": False}

    if conflicts:
        raise HTTPException(409, "Some new numbers clash with students in other classes — resolve them first")

    by_id = {s.id: s for s in students}
    for r in rows:
        by_id[r["student_id"]].admission_number = r["new"]
        by_id[r["student_id"]].updated_by = user.id
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="students", record_id="renumber",
                       changes={"arm_id": {"new": payload.arm_id},
                                "count": {"new": len(rows)}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"preview": rows, "count": len(rows), "conflicts": 0, "applied": True}
