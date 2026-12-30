"""Finance business logic.

Balance is always derived (amount - discount - payments); status follows from
balance. Payments are idempotent by reference on a bill.
"""
from datetime import date, timedelta
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.academics import AcademicSession, ClassArm, Term, TermName
from app.models.student import Student
from app.models.fees import (
    FeeStructure, Invoice, Payment, InvoiceStatus,
)
from app.services.audit import record_audit
from app.services.due import position
from app.services.scholarships import standing, words, worth
from app.services.payments import (
    BACKDATE_DAYS, RESERVED_PREFIXES, MoneyRefused, check_not_future, move_credit,
    naira, school_today,
)


from app.services.cash import refuse_if_closed  # noqa: E402  (needs payments)
from app.services.receipts import new_code, next_receipt_no, snapshot  # noqa: E402


async def paid_total(db: AsyncSession, invoice_id: str) -> float:
    total = (await db.execute(select(func.coalesce(func.sum(Payment.amount), 0.0))
                              .where(Payment.invoice_id == invoice_id,
                                     Payment.deleted_at.is_(None)))).scalar()
    return float(total or 0.0)


def status_for(amount: float, discount: float, paid: float) -> InvoiceStatus:
    if paid >= round(amount - discount, 2):     # also a bill fully covered by a discount
        return InvoiceStatus.PAID
    return InvoiceStatus.UNPAID if paid <= 0 else InvoiceStatus.PART_PAID


async def invoice_breakdown(db: AsyncSession, inv: Invoice) -> list[dict]:
    """What an invoice's total is made up of, shown by default.

    Order of trust:

    1. **Stored lines** (`invoice_items`) — snapshotted when the invoice was
       issued. Authoritative: exactly what the parent was billed.
    2. **Derived from the class's fee categories** — for invoices issued before
       Fiyox stored lines. The categories and amounts set up for the student's
       class and term ARE the breakdown.

    A parent should always see what the fees are for. So when the categories do
    not add up to the exact invoice total — because of a discount, a rounding,
    or a fee edited after billing — we do not throw the whole breakdown away.
    We show the categories AND reconcile the gap as one honest line
    ("Discount applied" when the bill is lower, "Other / adjustment" when it is
    higher), so the lines always sum to the amount actually billed.
    """
    from app.models.fees import FeeCategory, FeeStructure, InvoiceItem

    stored = (await db.execute(select(InvoiceItem).where(
        InvoiceItem.invoice_id == inv.id,
        InvoiceItem.deleted_at.is_(None)))).scalars().all()
    if stored:
        return [{"name": r.category_name, "amount": r.amount}
                for r in sorted(stored, key=lambda x: (-x.amount, x.category_name))]

    student = await db.get(Student, inv.student_id)
    arm = (await db.get(ClassArm, student.current_arm_id)
           if student and student.current_arm_id else None)
    if not arm:
        return []

    structures = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == inv.school_id,
        FeeStructure.class_id == arm.class_id,
        FeeStructure.term_id == inv.term_id))).scalars().all()
    if not structures:
        return []

    names = {c.id: c.name for c in (await db.execute(select(FeeCategory).where(
        FeeCategory.school_id == inv.school_id))).scalars().all()}
    lines = [{"name": names.get(s.category_id, "Fee"), "amount": float(s.amount)}
             for s in structures if float(s.amount) != 0]
    lines.sort(key=lambda x: (-x["amount"], x["name"]))

    # reconcile the categories to the amount actually billed, so the breakdown
    # always adds up — a discount or a later fee tweak becomes its own line
    billed = round(float(inv.amount), 2)
    cat_total = round(sum(l["amount"] for l in lines), 2)
    diff = round(billed - cat_total, 2)
    if diff < 0:
        lines.append({"name": "Discount applied", "amount": diff})
    elif diff > 0:
        lines.append({"name": "Other / adjustment", "amount": diff})

    return lines


async def invoice_view(db: AsyncSession, inv: Invoice) -> dict:
    paid = await paid_total(db, inv.id)

    # what the total is made up of — stored lines, or safely derived
    lines = await invoice_breakdown(db, inv)

    return {
        "id": inv.id, "student_id": inv.student_id, "term_id": inv.term_id,
        "invoice_number": inv.invoice_number, "amount": inv.amount,
        "discount": inv.discount, "scholarship": bool(inv.scholarship_id), "paid": round(paid, 2),
        "balance": round(inv.amount - inv.discount - paid, 2),
        "status": inv.status, "due_date": inv.due_date,
        "items": lines,
        **position(inv, (await db.get(Term, inv.term_id)).fee_plan, paid),
    }


async def replace_invoice_lines(db: AsyncSession, inv: Invoice,
                                lines: list[tuple[str | None, str, float]],
                                user_id: str) -> None:
    """Swap an invoice's stored lines for new ones that sum to inv.amount.

    The old lines are retired, not erased. When the bill was held at what the
    parent had already paid, the difference is shown as its own line."""
    from datetime import datetime, timezone
    from app.models.fees import InvoiceItem

    now = datetime.now(timezone.utc)
    for old in (await db.execute(select(InvoiceItem).where(
            InvoiceItem.invoice_id == inv.id,
            InvoiceItem.deleted_at.is_(None)))).scalars().all():
        old.deleted_at = now
        old.updated_by = user_id

    rows = [ln for ln in lines if ln[2] != 0]
    diff = round(inv.amount - sum(ln[2] for ln in rows), 2)
    if diff:
        rows.append((None, "Other / adjustment", diff))
    for category_id, name, amount in rows:
        db.add(InvoiceItem(school_id=inv.school_id, invoice_id=inv.id,
                           category_id=category_id, category_name=name,
                           amount=amount, created_by=user_id))


async def generate_invoices(db: AsyncSession, school_id: str, user_id: str,
                            arm_id: str, term_id: str,
                            due_date: date | None = None,
                            ip: str | None = None) -> dict:
    """Create one invoice per student in the arm, totalling the class's fee
    structures for the term. Students already invoiced for the term are skipped."""
    arm = await db.get(ClassArm, arm_id)
    if not arm or arm.school_id != school_id:
        return {"error": "arm not found"}

    structures = (await db.execute(select(FeeStructure).where(
        FeeStructure.school_id == school_id,
        FeeStructure.class_id == arm.class_id,
        FeeStructure.term_id == term_id,
        FeeStructure.deleted_at.is_(None)))).scalars().all()
    total = float(sum(s.amount for s in structures))
    if total <= 0:
        return {"error": "no fee structure defined for this class and term"}

    # category names are copied onto each invoice line, so a later rename or
    # deletion cannot rewrite what a parent was billed
    from app.models.fees import FeeCategory as _Cat, InvoiceItem as _Item
    cat_names = {c.id: c.name for c in (await db.execute(select(_Cat).where(
        _Cat.school_id == school_id))).scalars().all()}

    students = (await db.execute(select(Student).where(
        Student.school_id == school_id, Student.current_arm_id == arm_id,
        Student.deleted_at.is_(None),
        Student.is_active == True))).scalars().all()  # noqa: E712

    existing = set((await db.execute(select(Invoice.student_id).where(
        Invoice.school_id == school_id, Invoice.term_id == term_id))).scalars().all())

    seq = (await db.execute(select(func.count(Invoice.id)).where(
        Invoice.school_id == school_id))).scalar() or 0

    awards = await standing(db, school_id)
    created = skipped = on_scholarship = 0
    for st in students:
        if st.id in existing:
            skipped += 1
            continue
        seq += 1
        inv = Invoice(school_id=school_id, student_id=st.id, term_id=term_id,
                      invoice_number=f"INV-{seq:05d}", amount=float(total),
                      due_date=due_date, created_by=user_id)
        award = awards.get(st.id)
        if award:
            inv.discount, inv.scholarship_id = worth(award, inv.amount), award.id
            inv.status = status_for(inv.amount, inv.discount, 0)
            on_scholarship += 1
        db.add(inv)
        await db.flush()

        for s in structures:
            db.add(_Item(school_id=school_id, invoice_id=inv.id,
                         category_id=s.category_id,
                         category_name=cat_names.get(s.category_id, "Fee"),
                         amount=float(s.amount), created_by=user_id))

        await record_audit(db, school_id=school_id, user_id=user_id, action="create",
                           table_name="invoices", record_id=inv.id,
                           changes={"amount": {"old": None, "new": float(total)},
                                    "student_id": {"old": None, "new": st.id},
                                    **({"discount": {"old": None, "new": inv.discount},
                                        "scholarship": {"old": None, "new": (
                                            f"{words(award.percent, award.amount)}: "
                                            f"{award.reason}")}} if award else {})},
                           ip_address=ip)
        created += 1

    # what a parent overpaid before now pays part of the new bill
    credit_used = 0.0
    if created:
        await db.flush()
        paid = (select(Payment.invoice_id, func.sum(Payment.amount).label("paid"))
                .where(Payment.school_id == school_id, Payment.deleted_at.is_(None))
                .group_by(Payment.invoice_id).subquery())
        in_credit = (await db.execute(select(Invoice.student_id).join(
            paid, paid.c.invoice_id == Invoice.id).where(
                Invoice.school_id == school_id, Invoice.deleted_at.is_(None),
                Invoice.student_id.in_([s.id for s in students]),
                paid.c.paid > Invoice.amount - Invoice.discount + 0.009)
            .distinct())).scalars().all()
        for student_id in in_credit:
            credit_used += await move_credit(db, school_id, student_id,
                                             actor=user_id, ip=ip)

    await db.commit()
    return {"created": created, "skipped_already_invoiced": skipped,
            "amount_per_student": float(total), "credit_used": round(credit_used, 2),
            "on_scholarship": on_scholarship}


async def record_payment(db: AsyncSession, school_id: str, user_id: str | None,
                         *, invoice_id: str, method, reference: str,
                         amount: float, paid_at: date | None = None,
                         ip: str | None = None, note: str | None = None,
                         entered_on: date | None = None,
                         allow_credit: bool = False, shared_reference: bool = False,
                         online: bool = False) -> tuple[dict | None, str | None]:
    """Record money received. Raises MoneyRefused when a person must decide.

    `online` money has already left the parent's account, so it is always
    recorded; anything above the bill is kept as the student's credit."""
    # the lock makes two payments on one bill take turns
    inv = (await db.execute(select(Invoice).where(
        Invoice.id == invoice_id, Invoice.school_id == school_id,
        Invoice.deleted_at.is_(None)).with_for_update())).scalars().first()
    if not inv:
        return None, "invoice not found"

    reference = reference.strip()
    amount = round(float(amount), 2)
    if not online:
        if len(reference) < 3:
            raise MoneyRefused(422, "Enter the teller or transfer number.")
        if reference.upper().startswith(RESERVED_PREFIXES):
            raise MoneyRefused(422, "That reference belongs to a payment Fiyox records "
                                    "by itself. Enter the teller or transfer number.",
                               "reserved_reference")

    # the same reference: a replay, one transfer for several children, or a slip
    same = (await db.execute(select(Payment).where(
        Payment.school_id == school_id,
        func.lower(Payment.reference) == reference.lower(),
        Payment.reversed_at.is_(None), Payment.deleted_at.is_(None))
        .order_by(Payment.created_at))).scalars().all()
    here = next((p for p in same if p.invoice_id == inv.id), None)
    if here:
        if online or abs(here.amount - amount) < 0.01:
            return {"payment_id": here.id, "duplicate": True,
                    "invoice": await invoice_view(db, inv)}, None
        raise MoneyRefused(
            409, f"{reference} is already recorded on this bill for {naira(here.amount)}. "
                 "Another payment needs its own reference.", "reference_used")
    if same and not online and not shared_reference:
        first = same[0]
        other = await db.get(Invoice, first.invoice_id)
        st = await db.get(Student, other.student_id) if other else None
        who = f"{st.first_name} {st.last_name}" if st else "another student"
        raise MoneyRefused(
            409, f"{reference} was already used for {who}: {naira(first.amount)} on "
                 f"{first.paid_at}. Nothing was saved.", "shared_reference")

    if not online:
        day = paid_at or school_today()
        check_not_future(day)
        if (entered_on or school_today()) - day > timedelta(days=BACKDATE_DAYS) and not (
                note or "").strip():
            raise MoneyRefused(
                422, f"This payment is dated more than {BACKDATE_DAYS} days ago. "
                     "Say why it is being entered late.", "late_reason")

    owed = round(inv.amount - inv.discount - await paid_total(db, inv.id), 2)
    extra = round(amount - max(owed, 0), 2)
    if extra >= 0.01 and not online and not allow_credit:
        raise MoneyRefused(
            409, f"{naira(amount)} is {naira(extra)} more than this bill "
                 f"({naira(max(owed, 0))} owed). Nothing was saved.", "overpayment")

    pay = Payment(school_id=school_id, invoice_id=invoice_id, method=method,
                  reference=reference, amount=amount,
                  paid_at=paid_at or school_today(), received_by=user_id,
                  created_by=user_id, note=(note or "").strip() or None)
    try:
        async with db.begin_nested():
            pay.receipt_no = await next_receipt_no(db, school_id)
            # checked under the lock just taken, so a day cannot close meanwhile
            await refuse_if_closed(
                db, school_id, method, pay.paid_at,
                "Enter it under today's date, or ask the admin to reopen that day.")
            pay.receipt_code = new_code()
            db.add(pay)
    except IntegrityError:
        # the same message arrived twice at the same instant
        here = (await db.execute(select(Payment).where(
            Payment.invoice_id == invoice_id, Payment.reference == reference,
            Payment.reversed_at.is_(None)))).scalars().one()
        inv = await db.get(Invoice, invoice_id, populate_existing=True)
        return {"payment_id": here.id, "duplicate": True,
                "invoice": await invoice_view(db, inv)}, None

    paid = await paid_total(db, invoice_id)
    old_status = inv.status
    inv.status = status_for(inv.amount, inv.discount, paid)
    inv.updated_by = user_id
    pay.receipt_snapshot = await snapshot(db, pay, inv, paid)

    changes = {"amount": {"old": None, "new": amount},
               "reference": {"old": None, "new": reference},
               "paid_at": {"old": None, "new": str(pay.paid_at)},
               "invoice_status": {"old": old_status, "new": inv.status}}
    if pay.note:
        changes["note"] = {"old": None, "new": pay.note}
    if extra >= 0.01:
        changes["credit"] = {"old": None, "new": extra}
    await record_audit(db, school_id=school_id, user_id=user_id, action="create",
                       table_name="payments", record_id=pay.id,
                       changes=changes, ip_address=ip)
    moved = 0.0
    if extra >= 0.01:
        moved = await move_credit(db, school_id, inv.student_id, actor=user_id, ip=ip)
    await db.commit()
    return {"payment_id": pay.id, "duplicate": False,
            "credit": max(extra, 0.0), "credit_moved": moved,
            "invoice": await invoice_view(db, inv)}, None


async def debts_withholding(db: AsyncSession, school_id: str, student_id: str,
                            term_id: str) -> list[tuple[str, float]]:
    """The unpaid bills that hold back one term's result: that term's and any
    before it. A later bill does not hide a result already earned and paid for.

    A family given extra time is not held back while it keeps to its dates."""
    sessions = {s.id: s.name for s in (await db.execute(select(AcademicSession).where(
        AcademicSession.school_id == school_id))).scalars()}
    terms = {t.id: t for t in (await db.execute(select(Term).where(
        Term.school_id == school_id))).scalars()}
    in_year = list(TermName)

    def when(t: Term) -> tuple[str, int]:
        return sessions.get(t.session_id, ""), in_year.index(TermName(t.name))

    if term_id not in terms:
        return []
    this = when(terms[term_id])
    owed = []
    for inv in (await db.execute(select(Invoice).where(
            Invoice.school_id == school_id, Invoice.student_id == student_id,
            Invoice.deleted_at.is_(None)))).scalars():
        t = terms.get(inv.term_id)
        if t is None or when(t) > this:
            continue
        paid = await paid_total(db, inv.id)
        left = round(inv.amount - inv.discount - paid, 2)
        if left <= 0 or (inv.agreement
                         and not position(inv, t.fee_plan, paid)["overdue"]):
            continue
        year, n = when(t)
        owed.append((year, n, f"{in_year[n].value} term {year}".strip(), left))
    return [(label, left) for _, _, label, left in sorted(owed)]
