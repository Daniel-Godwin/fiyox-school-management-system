"""Finance endpoints — managed by bursar or school admin, tenant-scoped, audited."""
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from datetime import datetime, timezone
from io import BytesIO
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from app.core.acting import actor_id
from app.core.config import settings
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.academics import SchoolClass, Term
from app.models.school import School, User, Role
from app.models.notifications import MessagePurpose
from app.models.student import Student
from app.services.notify import send_email_and_log
from app.services.parent_notify import (
    notify_payment_cancelled, notify_payment_received,
)
from app.models.fees import (
    FeeCategory, FeeStructure, Invoice, Payment, InvoiceStatus, PaymentMethod,
)
from app.schemas import (
    CategoryIn, CategoryOut, StructureIn, StructureOut,
    GenerateInvoicesIn, InvoiceOut, PaymentIn,
)
from app.services.audit import record_audit
from app.services.fees import (
    generate_invoices, record_payment, invoice_view, paid_total,
    replace_invoice_lines,
)
from app.services.payments import (
    MoneyRefused, cancel_payment, entered_day, naira, payment_kind, school_day_bounds,
)
from app.services.receipt_pdf import build_receipt_pdf
from app.services.receipts import check_url, person, receipt_number, show_code

router = APIRouter(prefix="/api/fees", tags=["fees"])

FinanceRoles = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))
# read-only finance view also open to the principal (oversight)
FinanceView = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN, Role.PRINCIPAL))


# ---------- Categories ----------
@router.post("/categories", response_model=CategoryOut,
             status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: CategoryIn, request: Request, db: DbDep,
    user: Annotated[User, FinanceRoles],
):
    school_id = tenant_scope(user)
    cat = FeeCategory(school_id=school_id, name=payload.name, created_by=user.id)
    db.add(cat)
    await db.flush()
    await record_audit(db, school_id=school_id, user_id=user.id, action="create",
                       table_name="fee_categories", record_id=cat.id,
                       changes={"name": {"old": None, "new": cat.name}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(cat)
    return cat


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(db: DbDep, user: Annotated[User, FinanceView]):
    school_id = tenant_scope(user)
    rows = await db.execute(select(FeeCategory).where(
        FeeCategory.school_id == school_id, FeeCategory.deleted_at.is_(None)))
    return list(rows.scalars().all())


# ---------- Fee structures ----------
@router.post("/structures", response_model=StructureOut,
             status_code=status.HTTP_201_CREATED)
async def create_structure(
    payload: StructureIn, request: Request, db: DbDep,
    user: Annotated[User, FinanceRoles],
):
    school_id = tenant_scope(user)
    # every id must be this school's own: a foreign key only proves the row
    # exists somewhere, not that it belongs here
    for model, row_id, label in ((SchoolClass, payload.class_id, "Class"),
                                 (Term, payload.term_id, "Term"),
                                 (FeeCategory, payload.category_id, "Category")):
        row = await db.get(model, row_id)
        if not row or row.school_id != school_id or row.deleted_at:
            raise HTTPException(status_code=404, detail=f"{label} not found")

    exists = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == school_id,
        FeeStructure.class_id == payload.class_id,
        FeeStructure.term_id == payload.term_id,
        FeeStructure.category_id == payload.category_id))).scalars().first()
    if exists and exists.deleted_at is None:
        raise HTTPException(status_code=409,
                            detail="Structure already exists for this class/term/category")
    if exists:
        # a removed fee added back: the same row returns at the new amount
        fs = exists
        fs.deleted_at = None
        fs.amount = payload.amount
        fs.updated_by = user.id
    else:
        fs = FeeStructure(school_id=school_id, created_by=user.id, **payload.model_dump())
        db.add(fs)
    await db.flush()
    await record_audit(db, school_id=school_id, user_id=user.id, action="create",
                       table_name="fee_structures", record_id=fs.id,
                       changes={"amount": {"old": None, "new": fs.amount}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(fs)
    return fs


@router.get("/structures", response_model=list[StructureOut])
async def list_structures(
    db: DbDep, user: Annotated[User, FinanceView],
    term_id: str | None = Query(None), class_id: str | None = Query(None),
):
    school_id = tenant_scope(user)
    stmt = select(FeeStructure).where(FeeStructure.school_id == school_id,
                                      FeeStructure.deleted_at.is_(None))
    if term_id:
        stmt = stmt.where(FeeStructure.term_id == term_id)
    if class_id:
        stmt = stmt.where(FeeStructure.class_id == class_id)
    return list((await db.execute(stmt)).scalars().all())


# ---------- Invoices ----------
@router.post("/invoices/generate")
async def generate(
    payload: GenerateInvoicesIn, request: Request, db: DbDep,
    user: Annotated[User, FinanceRoles],
):
    school_id = tenant_scope(user)
    res = await generate_invoices(
        db, school_id, actor_id(user), payload.arm_id, payload.term_id,
        due_date=payload.due_date,
        ip=request.client.host if request.client else None)
    if "error" in res:
        raise HTTPException(status_code=400, detail=res["error"])
    return res


@router.get("/invoices", response_model=list[InvoiceOut])
async def list_invoices(
    db: DbDep, user: Annotated[User, FinanceView],
    term_id: str | None = Query(None),
    student_id: str | None = Query(None),
    status_filter: InvoiceStatus | None = Query(None, alias="status"),
):
    school_id = tenant_scope(user)
    stmt = select(Invoice).where(Invoice.school_id == school_id,
                                 Invoice.deleted_at.is_(None))
    if term_id:
        stmt = stmt.where(Invoice.term_id == term_id)
    if student_id:
        stmt = stmt.where(Invoice.student_id == student_id)
    if status_filter:
        stmt = stmt.where(Invoice.status == status_filter)
    invoices = (await db.execute(stmt)).scalars().all()
    return [await invoice_view(db, inv) for inv in invoices]


# ---------- Payments ----------
def _refused(e: MoneyRefused) -> HTTPException:
    return HTTPException(status_code=e.status,
                         detail={"message": e.message, "code": e.code})


def _name_of(u: User | None, missing: str) -> str:
    """Who handled the money, for people to read. The platform owner working
    inside a school is never shown as one of its staff."""
    return person(u) or missing


@router.post("/payments")
async def pay(
    payload: PaymentIn, request: Request, db: DbDep,
    user: Annotated[User, FinanceRoles],
):
    school_id = tenant_scope(user)
    if payload.method == PaymentMethod.CREDIT:
        raise HTTPException(status_code=422, detail="Fiyox moves credit by itself")
    try:
        res, err = await record_payment(
            db, school_id, actor_id(user),
            invoice_id=payload.invoice_id, method=payload.method,
            reference=payload.reference, amount=payload.amount,
            paid_at=payload.paid_at, entered_on=payload.entered_on, note=payload.note,
            allow_credit=payload.allow_credit,
            shared_reference=payload.shared_reference,
            ip=request.client.host if request.client else None)
    except MoneyRefused as e:
        raise _refused(e)
    if err:
        raise HTTPException(status_code=404, detail=err)

    # confirm the payment to the student's parent (best-effort; the payment is
    # already committed inside record_payment)
    inv = res.get("invoice") or {}
    if inv.get("student_id") and not res.get("duplicate"):
        notice = await notify_payment_received(
            db, school_id=school_id, student_id=inv["student_id"],
            amount=float(payload.amount), balance=float(inv.get("balance", 0) or 0),
            invoice_number=inv.get("invoice_number", ""),
            payment_id=res.get("payment_id"), created_by=user.id)
        await db.commit()
        res["parent_notified"] = bool(notice.get("notified"))
    return res


# ---------- Cancelling a payment ----------
class CancelIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


async def _cancellable(db, school_id: str, payment_id: str) -> Payment:
    p = await db.get(Payment, payment_id)
    if not p or p.school_id != school_id or p.deleted_at:
        raise HTTPException(status_code=404, detail="Payment not found")
    if p.reversed_at:
        raise HTTPException(status_code=409, detail="This payment was already cancelled.")
    if payment_kind(p) != "payment":
        raise HTTPException(status_code=409, detail="Fiyox made this entry itself. "
                            "Cancel the payment it came from instead.")
    if p.received_by is None:
        raise HTTPException(status_code=409, detail="This money was paid online. "
                            "It must be refunded through Paystack, not cancelled here.")
    return p


@router.get("/payments/cancel-requests")
async def cancel_requests(db: DbDep, user: Annotated[User, FinanceView]):
    """Payments a bursar has asked to cancel, waiting for the admin."""
    school_id = tenant_scope(user)
    pays = (await db.execute(select(Payment).where(
        Payment.school_id == school_id, Payment.deleted_at.is_(None),
        Payment.cancel_requested_at.is_not(None), Payment.reversed_at.is_(None))
        .order_by(Payment.cancel_requested_at))).scalars().all()
    out = []
    for p in pays:
        inv = await db.get(Invoice, p.invoice_id)
        st = await db.get(Student, inv.student_id)
        out.append({
            "payment_id": p.id, "invoice_id": inv.id,
            "invoice_number": inv.invoice_number,
            "student": f"{st.first_name} {st.last_name}",
            "admission_number": st.admission_number,
            "amount": p.amount, "reference": p.reference,
            "method": str(getattr(p.method, "value", p.method)),
            "paid_at": str(p.paid_at), "reason": p.cancel_reason,
            "recorded_by": _name_of(await db.get(User, p.received_by), ""),
            "requested_by": _name_of(await db.get(User, p.cancel_requested_by), ""),
            "requested_on": str(entered_day(p.cancel_requested_at)),
        })
    return out


@router.post("/payments/{payment_id}/cancel-request")
async def request_cancel(payment_id: str, payload: CancelIn, request: Request,
                         db: DbDep, user: Annotated[User, FinanceRoles]):
    """The bursar asks for a payment to be cancelled. Nothing changes until the
    school admin approves."""
    school_id = tenant_scope(user)
    p = await _cancellable(db, school_id, payment_id)
    if p.cancel_requested_at:
        raise HTTPException(status_code=409,
                            detail="The admin has already been asked to cancel this payment.")
    p.cancel_requested_at = datetime.now(timezone.utc)
    p.cancel_requested_by = actor_id(user)
    p.cancel_reason = payload.reason.strip()
    await record_audit(db, school_id=school_id, user_id=actor_id(user),
                       action="cancel_request", table_name="payments", record_id=p.id,
                       changes={"amount": p.amount, "reference": p.reference,
                                "reason": p.cancel_reason},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"requested": True}


@router.post("/payments/{payment_id}/cancel-decline")
async def decline_cancel(
    payment_id: str, request: Request, db: DbDep,
    admin: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(admin)
    p = await _cancellable(db, school_id, payment_id)
    if not p.cancel_requested_at:
        raise HTTPException(status_code=409, detail="Nobody has asked to cancel this payment.")
    await record_audit(db, school_id=school_id, user_id=actor_id(admin),
                       action="cancel_decline", table_name="payments", record_id=p.id,
                       changes={"amount": p.amount, "reference": p.reference,
                                "reason": p.cancel_reason,
                                "requested_by": p.cancel_requested_by},
                       ip_address=request.client.host if request.client else None)
    p.cancel_requested_at = p.cancel_requested_by = p.cancel_reason = None
    await db.commit()
    return {"declined": True}


@router.post("/payments/{payment_id}/cancel")
async def approve_cancel(
    payment_id: str, payload: CancelIn, request: Request, db: DbDep,
    admin: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Cancel a payment, whether a bursar asked or the admin saw the mistake.
    The original stays on record beside an opposite entry, and the parent, who
    was told the money arrived, is told it was cancelled."""
    school_id = tenant_scope(admin)
    p = await _cancellable(db, school_id, payment_id)
    amount, reason = p.amount, payload.reason.strip()
    try:
        inv = await cancel_payment(
            db, p, actor=actor_id(admin), reason=reason,
            ip=request.client.host if request.client else None)
    except MoneyRefused as e:
        raise _refused(e)
    p.cancel_reason = reason
    await db.commit()
    view = await invoice_view(db, inv)
    notice = await notify_payment_cancelled(
        db, school_id=school_id, student_id=inv.student_id, amount=amount,
        balance=view["balance"], invoice_number=inv.invoice_number,
        payment_id=payment_id, created_by=actor_id(admin))
    await db.commit()
    return {"cancelled": True, "invoice": view,
            "note": f"{naira(amount)} cancelled.",
            "parent_notified": bool(notice.get("notified"))}


# ---------- Receipt PDF ----------
async def _invoice_items(db, school_id: str, invoice_id: str) -> list[dict]:
    """The billed breakdown for a receipt — stored lines, or safely derived."""
    from app.services.fees import invoice_breakdown
    inv = await db.get(Invoice, invoice_id)
    if not inv or inv.school_id != school_id:
        return []
    return await invoice_breakdown(db, inv)


@router.get("/payments/{payment_id}/receipt")
async def payment_receipt(
    payment_id: str, db: DbDep, user: Annotated[User, FinanceView],
    download: bool = Query(False, description="save the file instead of opening it"),
):
    school_id = tenant_scope(user)
    pay = await db.get(Payment, payment_id)
    if not pay or pay.school_id != school_id:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment_kind(pay) != "payment":
        raise HTTPException(status_code=409, detail="This entry moves money already "
                            "receipted, so it has no receipt of its own.")
    _, pdf = await _receipt_bytes_for(db, school_id, pay)
    safe_ref = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_"
                       for ch in str(pay.reference))
    fname = f"receipt_{safe_ref}.pdf"
    disposition = "attachment" if download else "inline"
    return StreamingResponse(
        BytesIO(pdf), media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{fname}"'})


# ---------- Bursar summary ----------
@router.get("/summary")
async def fees_summary(
    db: DbDep, user: Annotated[User, FinanceView],
    term_id: str = Query(...),
):
    """One-look dashboard numbers for a term: expected vs collected vs outstanding,
    plus invoice counts by status."""
    school_id = tenant_scope(user)
    invoices = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id, Invoice.term_id == term_id,
        Invoice.deleted_at.is_(None)))).scalars().all()

    expected = collected = 0.0
    counts = {s.value: 0 for s in InvoiceStatus}
    debtors = []
    for inv in invoices:
        due = inv.amount - inv.discount
        paid = await paid_total(db, inv.id)
        expected += due
        collected += min(paid, due) if due > 0 else paid
        counts[str(inv.status)] = counts.get(str(inv.status), 0) + 1
        balance = round(due - paid, 2)
        if balance > 0:
            debtors.append({"student_id": inv.student_id,
                            "invoice_number": inv.invoice_number,
                            "balance": balance})

    return {
        "term_id": term_id,
        "invoices": len(invoices),
        "expected": round(expected, 2),
        "collected": round(collected, 2),
        "outstanding": round(expected - collected, 2),
        "collection_rate": round(collected / expected * 100, 1) if expected else 0.0,
        "by_status": counts,
        "debtors": sorted(debtors, key=lambda d: -d["balance"]),
    }


# ---------- Online payment (Paystack) ----------
import json as _json
import uuid as _uuid
from app.core.deps import CurrentUser
from app.models.student import Guardian
from app.services.paystack import (
    gateway_configured, initialize_payment, verify_signature,
)
from app.services.fees import record_payment, paid_total as _paid_total


@router.post("/invoices/{invoice_id}/pay/init")
async def init_online_payment(invoice_id: str, db: DbDep, user: CurrentUser):
    """Start a Paystack checkout for an invoice's outstanding balance.
    Parents may pay for their own wards; bursar/admin may initiate for anyone."""
    school_id = tenant_scope(user)
    inv = await db.get(Invoice, invoice_id)
    if not inv or inv.school_id != school_id:
        raise HTTPException(status_code=404, detail="Invoice not found")

    if user.role == Role.PARENT:
        link = (await db.execute(select(Guardian).where(
            Guardian.parent_user_id == user.id,
            Guardian.student_id == inv.student_id))).scalars().first()
        if not link:
            raise HTTPException(status_code=403, detail="Not your ward's invoice")
    elif user.role not in (Role.SCHOOL_ADMIN, Role.BURSAR, Role.SUPER_ADMIN, Role.STUDENT):
        raise HTTPException(status_code=403, detail="Not allowed")

    paid = await _paid_total(db, inv.id)
    balance = round(inv.amount - inv.discount - paid, 2)
    if balance <= 0:
        raise HTTPException(status_code=400, detail="This invoice is fully paid")

    # the school's own decision comes first: if online payment is switched off
    # for this school, that is the answer regardless of platform configuration
    from app.models.school import School as _School
    school = await db.get(_School, school_id)
    if not school or not school.online_payments_enabled:
        raise HTTPException(
            status_code=400,
            detail="Online payment is not enabled for this school — please pay "
                   "at the school bursary")

    if not gateway_configured():
        raise HTTPException(
            status_code=503,
            detail="Online payments are not enabled yet — please pay at the school bursary")

    reference = f"PSK-{inv.invoice_number}-{_uuid.uuid4().hex[:8]}"
    # bring the parent back to their wards page after paying; the money itself
    # is recorded by the signed webhook, not by this redirect
    origin = (settings.FRONTEND_ORIGIN or "").split(",")[0].strip().rstrip("/")
    callback = f"{origin}/dashboard/wards?paid=1" if origin and origin != "*" else None

    url, err = await initialize_payment(
        email=user.email, amount_kobo=int(round(balance * 100)),
        reference=reference,
        metadata={"invoice_id": inv.id, "school_id": school_id},
        callback_url=callback)
    if err:
        raise HTTPException(status_code=502, detail=f"Payment gateway error: {err}")
    return {"authorization_url": url, "reference": reference, "amount": balance}


@router.post("/paystack/webhook")
async def paystack_webhook(request: Request, db: DbDep):
    """Paystack calls this after a charge. Trust nothing until the HMAC-SHA512
    signature of the raw body verifies; then record the payment idempotently."""
    raw = await request.body()
    signature = request.headers.get("x-paystack-signature")
    if not verify_signature(raw, signature):
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        event = _json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid payload")

    if event.get("event") != "charge.success":
        return {"received": True, "ignored": event.get("event")}

    data = event.get("data") or {}
    meta = data.get("metadata") or {}
    invoice_id = meta.get("invoice_id")
    school_id = meta.get("school_id")
    reference = data.get("reference")
    amount_naira = round((data.get("amount") or 0) / 100, 2)
    if not (invoice_id and school_id and reference and amount_naira > 0):
        raise HTTPException(status_code=400, detail="Missing payment details")

    res, err = await record_payment(
        db, school_id, None,
        invoice_id=invoice_id, method=PaymentMethod.PAYSTACK,
        reference=reference, amount=amount_naira, online=True,
        ip=request.client.host if request.client else None)
    if err:
        raise HTTPException(status_code=400, detail=err)
    return {"received": True, "duplicate": res["duplicate"]}


# ---------- Fee maintenance: schools change their minds ----------
"""A school raises its fees, drops a category, or corrects a mistake.

The rule throughout: **money already collected is never rewritten.** An invoice
snapshots its amount when generated, so editing a fee structure changes what
*future* invoices will say, not what a parent already owes or paid. To push a
change onto existing bills the admin must ask for it explicitly (re-issue), and
even then an invoice can never be reduced below what has already been paid.
"""
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from app.models.academics import ClassArm
from app.models.fees import FeeCategory, FeeStructure, Invoice, InvoiceStatus
from app.services.fees import paid_total, status_for
from app.services.audit import record_audit


class CategoryUpdate(BaseModel):
    name: str


class StructureUpdate(BaseModel):
    amount: float = Field(gt=0)


class ReissueIn(BaseModel):
    term_id: str
    class_id: str


@router.patch("/categories/{category_id}", response_model=CategoryOut)
async def rename_category(
    category_id: str, payload: CategoryUpdate, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.BURSAR))],
):
    school_id = tenant_scope(user)
    cat = await db.get(FeeCategory, category_id)
    if not cat or cat.school_id != school_id or cat.deleted_at:
        raise HTTPException(status_code=404, detail="Category not found")
    old = cat.name
    cat.name = payload.name
    cat.updated_by = user.id
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="fee_categories", record_id=cat.id,
                       changes={"name": {"old": old, "new": payload.name}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(cat)
    return cat


@router.delete("/categories/{category_id}")
async def retire_category(
    category_id: str, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Retire a category (soft delete). Fees already charged under it stay on
    the invoices that carry them — history is not rewritten."""
    school_id = tenant_scope(user)
    cat = await db.get(FeeCategory, category_id)
    if not cat or cat.school_id != school_id or cat.deleted_at:
        raise HTTPException(status_code=404, detail="Category not found")

    # soft-delete the category and any live fee structures using it
    live = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == school_id,
        FeeStructure.category_id == category_id,
        FeeStructure.deleted_at.is_(None)))).scalars().all()
    now = datetime.now(timezone.utc)
    for s in live:
        s.deleted_at = now
        s.updated_by = user.id
    cat.deleted_at = now
    cat.updated_by = user.id

    await record_audit(db, school_id=school_id, user_id=user.id, action="delete",
                       table_name="fee_categories", record_id=cat.id,
                       changes={"name": {"old": cat.name, "new": None},
                                "structures_removed": {"old": len(live), "new": 0}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"retired": True, "structures_removed": len(live),
            "note": "Existing invoices are unchanged. Re-issue to apply the new total."}


@router.patch("/structures/{structure_id}", response_model=StructureOut)
async def change_fee_amount(
    structure_id: str, payload: StructureUpdate, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Change what a class pays for a category this term (e.g. a fee increment).
    Existing invoices keep their snapshotted amount until you re-issue."""
    school_id = tenant_scope(user)
    st = await db.get(FeeStructure, structure_id)
    if not st or st.school_id != school_id or st.deleted_at:
        raise HTTPException(status_code=404, detail="Fee not found")
    old = st.amount
    st.amount = payload.amount
    st.updated_by = user.id
    await record_audit(db, school_id=school_id, user_id=user.id, action="update",
                       table_name="fee_structures", record_id=st.id,
                       changes={"amount": {"old": old, "new": payload.amount}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    await db.refresh(st)
    return st


@router.delete("/structures/{structure_id}")
async def remove_fee(
    structure_id: str, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Remove a fee from a class for this term (soft delete)."""
    school_id = tenant_scope(user)
    st = await db.get(FeeStructure, structure_id)
    if not st or st.school_id != school_id or st.deleted_at:
        raise HTTPException(status_code=404, detail="Fee not found")
    st.deleted_at = datetime.now(timezone.utc)
    st.updated_by = user.id
    await record_audit(db, school_id=school_id, user_id=user.id, action="delete",
                       table_name="fee_structures", record_id=st.id,
                       changes={"amount": {"old": st.amount, "new": None}},
                       ip_address=request.client.host if request.client else None)
    await db.commit()
    return {"removed": True,
            "note": "Existing invoices are unchanged. Re-issue to apply the new total."}


@router.post("/invoices/reissue")
async def reissue_invoices(
    payload: ReissueIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Apply the *current* fee structure to invoices already issued for a class.

    Safety rules, in order:
      - fully paid invoices are left alone (a settled bill stays settled);
      - an invoice is never reduced below what has already been paid;
      - every change is audited old -> new.
    """
    school_id = tenant_scope(user)
    ip = request.client.host if request.client else None

    structures = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == school_id,
        FeeStructure.class_id == payload.class_id,
        FeeStructure.term_id == payload.term_id,
        FeeStructure.deleted_at.is_(None)))).scalars().all()
    new_total = round(float(sum(s.amount for s in structures)), 2)
    cat_names = {c.id: c.name for c in (await db.execute(select(FeeCategory).where(
        FeeCategory.school_id == school_id))).scalars().all()}
    lines = [(s.category_id, cat_names.get(s.category_id, "Fee"), float(s.amount))
             for s in structures]

    arms = (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id,
        ClassArm.class_id == payload.class_id,
        ClassArm.deleted_at.is_(None)))).scalars().all()
    arm_ids = [a.id for a in arms]
    if not arm_ids:
        raise HTTPException(status_code=404, detail="No arms in this class")

    students = (await db.execute(select(Student).where(
        Student.school_id == school_id,
        Student.current_arm_id.in_(arm_ids),
        Student.deleted_at.is_(None)))).scalars().all()
    student_ids = [s.id for s in students]
    if not student_ids:
        return {"updated": 0, "skipped_paid": 0, "clamped": 0, "new_total": new_total}

    invoices = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id,
        Invoice.term_id == payload.term_id,
        Invoice.student_id.in_(student_ids),
        Invoice.deleted_at.is_(None)))).scalars().all()

    updated = skipped_paid = clamped = unchanged = 0
    for inv in invoices:
        paid = await paid_total(db, inv.id)
        if inv.status == InvoiceStatus.PAID and paid >= inv.amount - inv.discount:
            skipped_paid += 1
            continue

        target = new_total
        # never bill a parent for less than they have already handed over
        floor = round(paid + inv.discount, 2)
        if target < floor:
            target = floor
            clamped += 1

        if round(target, 2) == round(inv.amount, 2):
            unchanged += 1
            continue

        old_amount = inv.amount
        inv.amount = round(target, 2)
        inv.updated_by = user.id
        inv.status = status_for(inv.amount, inv.discount, paid)
        # the lines follow the bill, so a parent's breakdown always adds up
        await replace_invoice_lines(db, inv, lines, user.id)
        await record_audit(db, school_id=school_id, user_id=user.id,
                           action="update", table_name="invoices",
                           record_id=inv.id,
                           changes={"amount": {"old": old_amount, "new": inv.amount}},
                           ip_address=ip)
        updated += 1

    await db.commit()
    return {"new_total": new_total, "updated": updated, "unchanged": unchanged,
            "skipped_paid": skipped_paid, "clamped_to_amount_paid": clamped}


# ---------- Daily reconciliation: paper vs system ----------
@router.get("/reconciliation")
async def reconciliation(
    db: DbDep, user: Annotated[User, FinanceView],
    date: str = Query(..., description="YYYY-MM-DD"),
):
    """The end-of-day count: every payment recorded on a date, grouped by
    method and by who recorded it.

    Both the admin and the bursar can record payments, which is exactly how
    cash goes missing between two honest people. This view makes the paper
    ledger and the system agree: each cash payment carries its teller/receipt
    reference and the name of whoever recorded it, so the money in the drawer
    can be counted against a named, referenced list — not a vague total.
    """
    from datetime import date as _date
    try:
        day = _date.fromisoformat(date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Date must look like 2026-07-17")

    school_id = tenant_scope(user)
    # also what was typed in that day under another date, so nothing can be
    # kept out of the day's count by changing its date
    opened, closed = school_day_bounds(day)
    pays = (await db.execute(select(Payment).where(
        Payment.school_id == school_id,
        or_(Payment.paid_at == day,
            and_(Payment.created_at >= opened, Payment.created_at < closed)),
        Payment.deleted_at.is_(None)))).scalars().all()
    other_dates = []

    students = {}
    rows = []
    by_method: dict[str, dict] = {}
    by_recorder: dict[str, dict] = {}
    for p in pays:
        inv = await db.get(Invoice, p.invoice_id)
        st = students.get(inv.student_id) if inv else None
        if inv and not st:
            st = await db.get(Student, inv.student_id)
            students[inv.student_id] = st
        rec = await db.get(User, p.received_by) if p.received_by else None
        method = str(getattr(p.method, "value", p.method))
        rec_name = _name_of(rec, "system (webhook)")

        row = {
            "reference": p.reference,
            "student": f"{st.first_name} {st.last_name}" if st else "?",
            "admission_number": st.admission_number if st else "",
            "invoice_number": inv.invoice_number if inv else "",
            "amount": p.amount,
            "method": method,
            "recorded_by": rec_name,
            "payment_id": p.id,
            "receipt_number": receipt_number(p) if p.receipt_no else None,
            "kind": payment_kind(p),
            "cancelled": p.reversed_at is not None,
            "note": p.note,
            "paid_at": str(p.paid_at),
            "entered_on": str(entered_day(p.created_at)),
        }
        if p.paid_at != day:
            other_dates.append(row)     # typed in today, dated another day
            continue
        rows.append(row)
        m = by_method.setdefault(method, {"method": method, "count": 0, "total": 0.0})
        m["count"] += 1
        m["total"] = round(m["total"] + p.amount, 2)
        key = f"{rec_name}|{method}"
        r = by_recorder.setdefault(key, {"recorded_by": rec_name, "method": method,
                                         "count": 0, "total": 0.0})
        r["count"] += 1
        r["total"] = round(r["total"] + p.amount, 2)

    rows.sort(key=lambda r: (r["method"], r["recorded_by"], r["reference"]))
    return {
        "date": date,
        "payments": rows,
        "by_method": sorted(by_method.values(), key=lambda m: -m["total"]),
        "by_recorder": sorted(by_recorder.values(),
                              key=lambda r: (r["recorded_by"], r["method"])),
        "grand_total": round(sum(r["amount"] for r in rows), 2),
        "count": len(rows),
        "entered_under_other_dates": sorted(other_dates, key=lambda r: r["paid_at"]),
    }


# ---------- Daily cash reconciliation ----------


@router.get("/invoices/{invoice_id}/payments")
async def invoice_payments(
    invoice_id: str, db: DbDep, user: Annotated[User, FinanceView],
):
    """Every payment recorded against one invoice, newest first.

    This is what makes a receipt reprintable at any time: a parent who paid in
    three instalments can be handed evidence for any one of them, long after
    the session in which it was recorded. Part payments and full payments are
    treated identically — each is a real transaction deserving its own receipt.
    """
    school_id = tenant_scope(user)
    inv = await db.get(Invoice, invoice_id)
    if not inv or inv.school_id != school_id or inv.deleted_at:
        raise HTTPException(status_code=404, detail="Invoice not found")

    rows = (await db.execute(select(Payment).where(
        Payment.school_id == school_id,
        Payment.invoice_id == invoice_id,
        Payment.deleted_at.is_(None)))).scalars().all()

    ids = {x for p in rows for x in (p.received_by, p.cancel_requested_by, p.reversed_by) if x}
    users = {u.id: u for u in (await db.execute(select(User).where(
        User.id.in_(ids)))).scalars().all()} if ids else {}

    out = [{
        "payment_id": p.id,
        "reference": p.reference,
        "receipt_number": receipt_number(p),
        "amount": p.amount,
        "method": str(getattr(p.method, "value", p.method)),
        "paid_at": str(p.paid_at) if p.paid_at else None,
        "entered_on": str(entered_day(p.created_at)),
        "recorded_by": _name_of(users.get(p.received_by), "system (online payment)"),
        "note": p.note,
        "kind": payment_kind(p),
        "cancelled": ({"on": str(entered_day(p.reversed_at)),
                       "by": _name_of(users.get(p.reversed_by), "")}
                      if p.reversed_at else None),
        "cancel_request": ({"by": _name_of(users.get(p.cancel_requested_by), ""),
                            "on": str(entered_day(p.cancel_requested_at)),
                            "reason": p.cancel_reason}
                           if p.cancel_requested_at and not p.reversed_at else None),
        "cancel_reason": p.cancel_reason if p.reversed_at else None,
    } for p in rows]
    out.sort(key=lambda r: (r["paid_at"] or "", r["reference"]), reverse=True)
    return out


async def _receipt_bytes_for(db, school_id: str, pay: Payment) -> tuple[str, bytes]:
    """Render one payment's receipt, returning (filename, pdf bytes)."""
    inv = await db.get(Invoice, pay.invoice_id)
    student = await db.get(Student, inv.student_id)
    school = await db.get(School, school_id)
    branding = {"color": school.primary_color, "logo_url": school.logo_url,
                "signature_url": school.signature_url, "stamp_url": school.stamp_url,
                "principal_name": school.principal_name}
    snap = pay.receipt_snapshot
    if snap:
        body = {**snap, "school": {**snap["school"], **branding}}
    else:
        # recorded before Fiyox kept a copy: the bill can only be shown as it is now
        receiver = await db.get(User, pay.received_by) if pay.received_by else None
        body = {
            "school": {"name": school.name, "address": school.address,
                       "state": school.state, **branding},
            "student_name": f"{student.first_name} {student.last_name}",
            "admission_number": student.admission_number,
            "invoice_number": inv.invoice_number,
            "invoice": await invoice_view(db, inv),
            "items": await _invoice_items(db, school_id, inv.id),
            "received_by": person(receiver),
            "as_of_today": True,
        }
    pdf = build_receipt_pdf({
        **body,
        "receipt_number": receipt_number(pay),
        "method": pay.method, "reference": pay.reference,
        "amount": pay.amount, "paid_at": pay.paid_at,
        "check_url": check_url(pay.receipt_code) if pay.receipt_code else None,
        "check_code": show_code(pay.receipt_code) if pay.receipt_code else None,
        "cancelled": (f"{entered_day(pay.reversed_at)}: {pay.cancel_reason or ''}"
                      if pay.reversed_at else None),
    })
    safe_ref = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                       for ch in str(pay.reference))
    adm = (student.admission_number if student else "unknown").replace("/", "-")
    return f"{adm}_{safe_ref}.pdf", pdf


@router.get("/receipts.zip")
async def bulk_receipts(
    db: DbDep, user: Annotated[User, FinanceView],
    date: str | None = Query(None, description="all receipts for one day, YYYY-MM-DD"),
    invoice_id: str | None = Query(None, description="all receipts on one invoice"),
    term_id: str | None = Query(None, description="all receipts for a whole term"),
):
    """Download many receipts at once as a single ZIP.

    Opening a dozen browser tabs is not a filing system. One zip, named per
    student and teller reference, is what a bursar can actually keep: it prints
    in order, files in a folder, and survives an audit.

    Pick exactly one scope: a day (the end-of-day pack), an invoice (one
    family's instalments), or a term.
    """
    import zipfile
    from datetime import date as _date

    school_id = tenant_scope(user)
    scopes = [s for s in (date, invoice_id, term_id) if s]
    if len(scopes) != 1:
        raise HTTPException(
            status_code=400,
            detail="Choose one of: date, invoice_id or term_id")

    stmt = select(Payment).where(Payment.school_id == school_id,
                                 Payment.deleted_at.is_(None))
    label = "receipts"

    if date:
        try:
            day = _date.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400,
                                detail="date must look like 2026-07-17")
        stmt = stmt.where(Payment.paid_at == day)
        label = f"receipts-{date}"
    elif invoice_id:
        inv = await db.get(Invoice, invoice_id)
        if not inv or inv.school_id != school_id or inv.deleted_at:
            raise HTTPException(status_code=404, detail="Invoice not found")
        stmt = stmt.where(Payment.invoice_id == invoice_id)
        label = f"receipts-{inv.invoice_number}"
    else:
        invoice_ids = (await db.execute(select(Invoice.id).where(
            Invoice.school_id == school_id,
            Invoice.term_id == term_id,
            Invoice.deleted_at.is_(None)))).scalars().all()
        if not invoice_ids:
            raise HTTPException(status_code=404,
                                detail="No invoices for that term")
        stmt = stmt.where(Payment.invoice_id.in_(invoice_ids))
        label = "receipts-term"

    # standing payments only: not cancelled ones, nor Fiyox's own balancing entries
    payments = [p for p in (await db.execute(stmt)).scalars().all()
                if payment_kind(p) == "payment" and p.reversed_at is None]
    if not payments:
        raise HTTPException(status_code=404,
                            detail="No payments found for that selection")

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        seen: set[str] = set()
        for pay in sorted(payments, key=lambda p: str(p.reference)):
            fname, pdf = await _receipt_bytes_for(db, school_id, pay)
            # two payments could share an admission+reference shape; keep both
            base, n = fname, 2
            while fname in seen:
                fname = base.replace(".pdf", f"_{n}.pdf")
                n += 1
            seen.add(fname)
            z.writestr(fname, pdf)

    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{label}.zip"'})


@router.post("/invoices/backfill-items")
async def backfill_invoice_items(
    request: Request, db: DbDep,
    admin: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
    term_id: str = Query(...),
    commit: bool = Query(False, description="false previews, true writes"),
):
    """Reconstruct the fee breakdown for invoices issued before Fiyox stored it.

    Invoices created earlier hold only a total, so their receipts print without
    the itemised list. This rebuilds the lines from the fee structures of each
    invoice's own class and term.

    The safety rule: a breakdown is only written when the structures add up to
    *exactly* the amount already billed on that invoice. If the school has
    since changed its fees, the sums disagree — and inventing a breakdown that
    contradicts what a parent actually paid would be worse than showing none.
    Those invoices are reported as skipped, and left exactly as they are.

    Preview first (commit=false); nothing is written until you say so.
    """
    from app.models.academics import ClassArm
    from app.models.fees import FeeCategory, FeeStructure, InvoiceItem

    school_id = tenant_scope(admin)

    invoices = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id,
        Invoice.term_id == term_id,
        Invoice.deleted_at.is_(None)))).scalars().all()
    if not invoices:
        raise HTTPException(status_code=404, detail="No invoices for that term")

    already = set((await db.execute(select(InvoiceItem.invoice_id).where(
        InvoiceItem.school_id == school_id,
        InvoiceItem.deleted_at.is_(None)))).scalars().all())

    cat_names = {c.id: c.name for c in (await db.execute(select(FeeCategory).where(
        FeeCategory.school_id == school_id))).scalars().all()}
    structures = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == school_id,
        FeeStructure.term_id == term_id))).scalars().all()

    by_class: dict[str, list] = {}
    for s in structures:
        by_class.setdefault(s.class_id, []).append(s)

    students = {s.id: s for s in (await db.execute(select(Student).where(
        Student.school_id == school_id))).scalars().all()}
    arms = {a.id: a for a in (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id))).scalars().all()}

    filled, skipped_existing, mismatched = 0, 0, []
    for inv in invoices:
        if inv.id in already:
            skipped_existing += 1
            continue

        st = students.get(inv.student_id)
        arm = arms.get(st.current_arm_id) if st and st.current_arm_id else None
        lines = by_class.get(arm.class_id, []) if arm else []
        total = round(float(sum(s.amount for s in lines)), 2)

        if not lines or total != round(float(inv.amount), 2):
            mismatched.append({
                "invoice_number": inv.invoice_number,
                "billed": float(inv.amount),
                "structures_total": total,
                "reason": ("no fee structure found for this student's class"
                           if not lines else
                           "the fee structure has changed since this invoice was issued"),
            })
            continue

        if commit:
            for s in lines:
                db.add(InvoiceItem(
                    school_id=school_id, invoice_id=inv.id,
                    category_id=s.category_id,
                    category_name=cat_names.get(s.category_id, "Fee"),
                    amount=float(s.amount), created_by=admin.id))
        filled += 1

    if commit and filled:
        await record_audit(
            db, school_id=school_id, user_id=admin.id, action="update",
            table_name="invoice_items", record_id=None,
            changes={"backfilled": {"old": None, "new": filled}},
            ip_address=request.client.host if request.client else None)
        await db.commit()

    return {
        "committed": commit,
        "invoices_seen": len(invoices),
        "breakdown_added": filled,
        "already_had_breakdown": skipped_existing,
        "left_alone": mismatched,
        "note": ("Breakdowns written." if commit and filled else
                 "Preview only — nothing was written." if not commit else
                 "Nothing to do."),
    }


# ---------- Debtors (who owes, how much, how long) ----------
async def _debtor_rows(db, school_id: str, term_id: str | None, arm_id: str | None):
    """Per-student outstanding balance, summed across every unpaid invoice in
    scope. Balances are added up live from invoices and payments — nothing is
    copied onto a new invoice, so issued receipts never change."""
    from datetime import date as _date
    from app.models.academics import ClassArm, SchoolClass, Term
    from app.models.student import Guardian

    stmt = select(Invoice).where(Invoice.school_id == school_id,
                                 Invoice.deleted_at.is_(None))
    if term_id:
        stmt = stmt.where(Invoice.term_id == term_id)
    invoices = (await db.execute(stmt)).scalars().all()

    students = {s.id: s for s in (await db.execute(select(Student).where(
        Student.school_id == school_id,
        Student.deleted_at.is_(None)))).scalars().all()}
    arms = {a.id: a for a in (await db.execute(select(ClassArm).where(
        ClassArm.school_id == school_id))).scalars().all()}
    classes = {c.id: c.name for c in (await db.execute(select(SchoolClass).where(
        SchoolClass.school_id == school_id))).scalars().all()}
    terms = {t.id: t for t in (await db.execute(select(Term).where(
        Term.school_id == school_id))).scalars().all()}

    # first guardian (with a phone, if any) per student
    guardians = (await db.execute(select(Guardian).where(
        Guardian.school_id == school_id))).scalars().all()
    parent_ids = {g.parent_user_id for g in guardians}
    parents = {u.id: u for u in (await db.execute(select(User).where(
        User.id.in_(parent_ids)))).scalars().all()} if parent_ids else {}
    by_student_guardian: dict[str, User] = {}
    for g in guardians:
        p = parents.get(g.parent_user_id)
        if not p:
            continue
        cur = by_student_guardian.get(g.student_id)
        if cur is None or (not cur.phone and p.phone):
            by_student_guardian[g.student_id] = p

    def term_label(tid):
        t = terms.get(tid)
        return f"{str(t.name).split('.')[-1].title()} term" if t else ""

    agg: dict[str, dict] = {}
    for inv in invoices:
        st = students.get(inv.student_id)
        if not st:
            continue
        if arm_id and st.current_arm_id != arm_id:
            continue
        due = round(inv.amount - inv.discount, 2)
        paid = await paid_total(db, inv.id)
        balance = round(due - paid, 2)
        if balance <= 0:
            continue
        row = agg.setdefault(st.id, {
            "student_id": st.id,
            "admission_number": st.admission_number,
            "name": f"{st.first_name} {st.last_name}",
            "class": (lambda a: f"{classes.get(a.class_id, '')} {a.name}".strip()
                      if a else "")(arms.get(st.current_arm_id)),
            "outstanding": 0.0,
            "terms": [],
            "oldest_due": None,
        })
        row["outstanding"] = round(row["outstanding"] + balance, 2)
        row["terms"].append({"term": term_label(inv.term_id),
                             "invoice_number": inv.invoice_number,
                             "balance": balance,
                             "due_date": str(inv.due_date) if inv.due_date else None})
        if inv.due_date:
            if row["oldest_due"] is None or str(inv.due_date) < row["oldest_due"]:
                row["oldest_due"] = str(inv.due_date)

    today = _date.today()
    rows = []
    for r in agg.values():
        if r["oldest_due"]:
            try:
                r["days_overdue"] = max(0, (today - _date.fromisoformat(r["oldest_due"])).days)
            except ValueError:
                r["days_overdue"] = None
        else:
            r["days_overdue"] = None
        g = by_student_guardian.get(r["student_id"])
        r["guardian_name"] = f"{g.first_name} {g.last_name}" if g else ""
        r["guardian_phone"] = (g.phone if g else "") or ""
        r["guardian_email"] = (g.email if g else "") or ""
        r["guardian_user_id"] = g.id if g else None
        r["terms_owing"] = len(r["terms"])
        rows.append(r)

    rows.sort(key=lambda r: -r["outstanding"])
    return rows


@router.get("/debtors")
async def list_debtors(
    db: DbDep, user: Annotated[User, FinanceView],
    term_id: str | None = Query(None, description="one term, or all terms if omitted"),
    arm_id: str | None = Query(None, description="restrict to one class arm"),
):
    """Every student who owes fees, most owed first — with the guardian's phone
    and how long the oldest debt has been due. Totals are summed live across
    all terms in scope."""
    school_id = tenant_scope(user)
    rows = await _debtor_rows(db, school_id, term_id, arm_id)
    return {
        "count": len(rows),
        "total_outstanding": round(sum(r["outstanding"] for r in rows), 2),
        "debtors": rows,
    }


class RemindDebtorsIn(BaseModel):
    term_id: str | None = None
    arm_id: str | None = None


@router.post("/debtors/remind")
async def remind_debtors(
    payload: RemindDebtorsIn, request: Request, db: DbDep,
    user: Annotated[User, FinanceRoles],
):
    """Email every debtor's parent/guardian a fees reminder. Each message is
    logged in the delivery log. Debtors whose parent has no email on file are
    skipped and reported back, never silently dropped."""
    school_id = tenant_scope(user)
    school = await db.get(School, school_id)
    rows = await _debtor_rows(db, school_id, payload.term_id, payload.arm_id)

    sent = skipped = 0
    for r in rows:
        email = r.get("guardian_email")
        if not email:
            skipped += 1
            continue
        who = r.get("guardian_name") or "Parent/Guardian"
        body = (
            f"Dear {who},\n\n"
            f"This is a reminder from {school.name if school else 'the school'} "
            f"that {r['name']} (Admission No. {r['admission_number']}) has an "
            f"outstanding school fees balance of NGN {r['outstanding']:,.2f}.\n\n"
            f"Kindly arrange payment at your earliest convenience. If you have "
            f"already paid, please disregard this message.\n\nThank you."
        )
        await send_email_and_log(
            db, school_id=school_id, to=email,
            subject=f"School fees reminder — {r['name']}",
            body=body, purpose=MessagePurpose.ANNOUNCEMENT,
            recipient_user_id=r.get("guardian_user_id"), created_by=user.id)
        sent += 1

    await db.commit()
    note = f"Sent {sent} reminder(s) by email."
    if skipped:
        note += f" {skipped} debtor(s) have no parent email on file and were skipped."
    return {"sent": sent, "skipped_no_email": skipped,
            "debtors": len(rows), "note": note}


@router.get("/debtors.xlsx")
async def export_debtors(
    db: DbDep, user: Annotated[User, FinanceView],
    term_id: str | None = Query(None), arm_id: str | None = Query(None),
):
    """The debtors list as an Excel file the bursar can print or send."""
    from datetime import datetime, timezone
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    school_id = tenant_scope(user)
    rows = await _debtor_rows(db, school_id, term_id, arm_id)

    wb = Workbook()
    ws = wb.active
    ws.title = "Debtors"
    headers = ["Admission No", "Student", "Class", "Guardian", "Phone",
               "Terms owing", "Oldest due", "Days overdue", "Outstanding (NGN)"]
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="1D3557")
        cell.font = Font(color="FFFFFF", bold=True)
    for r in rows:
        ws.append([r["admission_number"], r["name"], r["class"],
                   r["guardian_name"], r["guardian_phone"], r["terms_owing"],
                   r["oldest_due"] or "", r["days_overdue"] if r["days_overdue"] is not None else "",
                   r["outstanding"]])
    ws.append([])
    ws.append(["", "", "", "", "", "", "", "TOTAL",
               round(sum(r["outstanding"] for r in rows), 2)])
    for idx, h in enumerate(headers, 1):
        longest = max([len(h)] + [len(str(r.get(k, ""))) for r in rows
                      for k in ["admission_number", "name"]][:1] + [14])
        ws.column_dimensions[chr(64 + idx)].width = min(max(longest + 2, 12), 32)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return StreamingResponse(
        buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="debtors-{stamp}.xlsx"'})
