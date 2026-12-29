"""Family portal reads — what a parent (or student) may see about their own wards.

These endpoints are scoped by the Guardian link (or the student's own account),
never by free-form student ids, so a parent can only ever read their own family.
"""
from typing import Annotated
from io import BytesIO
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import User, Role
from app.models.student import Student, Guardian
from app.models.academics import AcademicSession, ClassArm, SchoolClass, Term
from app.models.fees import Invoice, Payment
from app.services.fees import invoice_view
from app.services.online import available
from app.services.payments import entered_day, payment_kind
from app.services.receipts import receipt_number

router = APIRouter(prefix="/api/my", tags=["portal"])

PortalRoles = Depends(require_roles(Role.PARENT, Role.STUDENT))


async def _my_students(db, user: User, school_id: str) -> list[Student]:
    if user.role == Role.STUDENT:
        rows = (await db.execute(select(Student).where(
            Student.school_id == school_id, Student.user_id == user.id,
            Student.deleted_at.is_(None)))).scalars().all()
        return list(rows)
    links = (await db.execute(select(Guardian).where(
        Guardian.school_id == school_id,
        Guardian.parent_user_id == user.id))).scalars().all()
    students = []
    for link in links:
        st = await db.get(Student, link.student_id)
        if st and st.deleted_at is None:
            students.append(st)
    return students


@router.get("/wards")
async def my_wards(db: DbDep, user: Annotated[User, PortalRoles]):
    school_id = tenant_scope(user)
    students = await _my_students(db, user, school_id)

    arms = {a.id: a for a in (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id))).scalars().all()}
    classes = {c.id: c.name for c in (await db.execute(select(SchoolClass).where(
        SchoolClass.school_id == school_id))).scalars().all()}

    from app.models.school import School as _School
    _sch = await db.get(_School, school_id)
    can_pay_online = available(_sch)

    out = []
    for st in students:
        arm = arms.get(st.current_arm_id) if st.current_arm_id else None
        label = f"{classes.get(arm.class_id, '')} {arm.name}".strip() if arm else ""
        out.append({
            "student_id": st.id,
            "name": f"{st.first_name} {st.last_name}",
            "admission_number": st.admission_number,
            "class_label": label,
            "left_on": str(st.left_on) if st.left_on and not st.is_active else None,
        })
    return out


@router.get("/fees")
async def my_fees(db: DbDep, user: Annotated[User, PortalRoles],
                  term_id: str = Query(...)):
    """Read-only invoice position for each of the caller's wards this term."""
    school_id = tenant_scope(user)
    students = await _my_students(db, user, school_id)

    # the Pay online button only exists when the school has switched it on
    from app.models.school import School as _School
    _sch = await db.get(_School, school_id)
    can_pay_online = available(_sch)

    out = []
    for st in students:
        inv = (await db.execute(select(Invoice).where(
            Invoice.school_id == school_id,
            Invoice.student_id == st.id,
            Invoice.term_id == term_id,
            Invoice.deleted_at.is_(None)))).scalars().first()
        if inv:
            view = await invoice_view(db, inv)
            view["student_id"] = st.id
            view["can_pay_online"] = can_pay_online
            out.append(view)
    return out


@router.get("/payments")
async def my_payments(db: DbDep, user: Annotated[User, PortalRoles]):
    """Every bill and every payment for each ward, across all terms."""
    school_id = tenant_scope(user)
    sessions = {s.id: s.name for s in (await db.execute(select(AcademicSession).where(
        AcademicSession.school_id == school_id))).scalars().all()}
    terms = {t.id: t for t in (await db.execute(select(Term).where(
        Term.school_id == school_id))).scalars().all()}

    out = []
    for st in await _my_students(db, user, school_id):
        bills = []
        for inv in (await db.execute(select(Invoice).where(
                Invoice.school_id == school_id, Invoice.student_id == st.id,
                Invoice.deleted_at.is_(None))
                .order_by(Invoice.created_at.desc()))).scalars().all():
            view = await invoice_view(db, inv)
            t = terms.get(inv.term_id)
            pays = (await db.execute(select(Payment).where(
                Payment.invoice_id == inv.id, Payment.deleted_at.is_(None))
                .order_by(Payment.paid_at.desc(), Payment.created_at.desc()))).scalars().all()
            bills.append({
                "term": f"{str(getattr(t.name, 'value', t.name)).title()} term, "
                        f"{sessions.get(t.session_id, '')}" if t else "",
                "invoice_number": inv.invoice_number, "amount": view["amount"],
                "discount": view["discount"], "paid": view["paid"],
                "balance": view["balance"],
                # a cancelled payment is shown as cancelled, so its balancing
                # entry would only confuse
                "payments": [{
                    "id": p.id, "kind": payment_kind(p), "amount": p.amount,
                    "date": str(p.paid_at),
                    "method": str(getattr(p.method, "value", p.method)),
                    "receipt_number": receipt_number(p) if p.receipt_no else None,
                    "cancelled_on": str(entered_day(p.reversed_at)) if p.reversed_at else None,
                } for p in pays if payment_kind(p) != "cancellation"],
            })
        out.append({"student_id": st.id, "bills": bills,
                    "owed": round(sum(max(b["balance"], 0) for b in bills), 2)})
    return out


@router.get("/payments/{payment_id}/receipt")
async def my_receipt(payment_id: str, db: DbDep, user: Annotated[User, PortalRoles]):
    """A ward's own receipt, the same paper the bursar prints."""
    from app.api.routes.fees import _receipt_bytes_for
    school_id = tenant_scope(user)
    p = await db.get(Payment, payment_id)
    inv = await db.get(Invoice, p.invoice_id) if p and p.school_id == school_id else None
    mine = {s.id for s in await _my_students(db, user, school_id)}
    if inv is None or inv.student_id not in mine or payment_kind(p) != "payment":
        raise HTTPException(status_code=404, detail="Receipt not found")
    _, pdf = await _receipt_bytes_for(db, school_id, p)
    return StreamingResponse(BytesIO(pdf), media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{receipt_number(p)}.pdf"'})
