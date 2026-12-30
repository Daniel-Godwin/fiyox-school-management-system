"""Changing money already recorded: cancelling a payment and moving credit.

Payments are a ledger. Nothing recorded is edited away or deleted:

* Cancelling adds an opposite entry dated the day it was approved, and marks the
  original as cancelled. Day totals already counted stay as they were, and the
  correction appears on the day it was made.
* Credit (a parent paid more than the bill) moves to another bill as a pair of
  entries, minus on one and plus on the other, so no money appears or vanishes.
"""
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fees import Invoice, Payment, PaymentMethod
from app.services.audit import record_audit

# a payment dated further back than this needs a reason
BACKDATE_DAYS = 7
# references Fiyox writes itself; a person may not type one
RESERVED_PREFIXES = ("PSK-", "REV-", "CR-", "REF-")
_CENT = 0.009


class MoneyRefused(Exception):
    """The entry was not saved. `code` tells the screen what it may offer."""

    def __init__(self, status: int, message: str, code: str = "refused"):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def school_today() -> date:
    """Today in Nigeria (UTC+1, no daylight saving), wherever the server runs."""
    return (datetime.now(timezone.utc) + timedelta(hours=1)).date()


def school_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=1)
    return start, start + timedelta(days=1)


def entered_day(moment: datetime) -> date:
    if moment.tzinfo is None:      # SQLite hands back naive UTC times
        moment = moment.replace(tzinfo=timezone.utc)
    return (moment.astimezone(timezone.utc) + timedelta(hours=1)).date()


def nigeria_time(moment: datetime | None) -> str | None:
    """A stored moment as people at the school read it: 30 Dec 2026, 14:05."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    m = moment.astimezone(timezone.utc) + timedelta(hours=1)
    return f"{m.day} {m:%b %Y, %H:%M}"


def check_not_future(day: date) -> None:
    # +14h is "today" for a device anywhere on earth
    if day > (datetime.now(timezone.utc) + timedelta(hours=14)).date():
        raise MoneyRefused(422, "The date is in the future. Use the day the money moved.",
                           "future_date")


def naira(amount: float) -> str:
    return f"NGN {amount:,.2f}"


def payment_kind(p: Payment) -> str:
    if p.reversal_of:
        return "cancellation"
    if p.refund_of:
        return "refund"
    if str(getattr(p.method, "value", p.method)) == PaymentMethod.CREDIT.value:
        return "credit"
    return "payment"


async def _refresh_status(db: AsyncSession, inv: Invoice, user_id: str | None) -> float:
    from app.services.fees import paid_total, status_for
    await db.flush()
    paid = await paid_total(db, inv.id)
    inv.status = status_for(inv.amount, inv.discount, paid)
    inv.updated_by = user_id
    return paid


async def _add_opposite(db: AsyncSession, p: Payment, *, actor: str | None,
                        note: str) -> Payment:
    now = datetime.now(timezone.utc)
    p.reversed_at, p.reversed_by, p.updated_by = now, actor, actor
    opposite = Payment(
        school_id=p.school_id, invoice_id=p.invoice_id, method=p.method,
        reference=f"REV-{p.id}", amount=-p.amount, paid_at=school_today(),
        received_by=actor, created_by=actor, reversal_of=p.id, note=note[:300])
    db.add(opposite)
    return opposite


async def _take_back_credit(db: AsyncSession, inv: Invoice, actor: str | None) -> None:
    """If credit from this bill was already moved on, bring back enough that the
    bill is not left having received less than nothing."""
    from app.services.fees import paid_total
    await db.flush()
    while round(await paid_total(db, inv.id), 2) < 0:
        out = (await db.execute(select(Payment).where(
            Payment.invoice_id == inv.id, Payment.method == PaymentMethod.CREDIT,
            Payment.amount < 0, Payment.reversal_of.is_(None),
            Payment.reversed_at.is_(None)).order_by(
                Payment.created_at.desc()))).scalars().first()
        if out is None:
            break
        into = (await db.execute(select(Payment).where(
            Payment.school_id == inv.school_id, Payment.reference == out.reference,
            Payment.id != out.id, Payment.reversed_at.is_(None)))).scalars().first()
        note = "Credit returned: the payment it came from was cancelled or refunded"
        await _add_opposite(db, out, actor=actor, note=note)
        if into is not None:
            await _add_opposite(db, into, actor=actor, note=note)
            other = await db.get(Invoice, into.invoice_id)
            await _take_back_credit(db, other, actor)
            await _refresh_status(db, other, actor)
        await db.flush()


async def cancel_payment(db: AsyncSession, p: Payment, *, actor: str, reason: str,
                         ip: str | None) -> Invoice:
    """Cancel a payment. The caller has checked who may, and commits."""
    # both rows are locked so two clicks cannot cancel twice
    inv = (await db.execute(select(Invoice).where(
        Invoice.id == p.invoice_id).with_for_update())).scalar_one()
    p = (await db.execute(select(Payment).where(Payment.id == p.id)
         .with_for_update().execution_options(populate_existing=True))).scalar_one()
    if p.reversed_at is not None:
        raise MoneyRefused(409, "This payment was already cancelled.", "cancelled")

    # the cancellation belongs to today's cash, so today must still be open
    from app.services.cash import lock_school, refuse_if_closed
    await lock_school(db, p.school_id)
    await refuse_if_closed(db, p.school_id, p.method, school_today(),
                           "Cancel this payment tomorrow, or reopen today first.")

    old_status = inv.status
    await _add_opposite(db, p, actor=actor, note=reason)
    await _take_back_credit(db, inv, actor)
    await _refresh_status(db, inv, actor)
    await record_audit(
        db, school_id=p.school_id, user_id=actor, action="cancel",
        table_name="payments", record_id=p.id,
        changes={"amount": {"old": p.amount, "new": 0},
                 "reference": {"old": p.reference, "new": p.reference},
                 "reason": {"old": None, "new": reason},
                 "requested_by": {"old": None, "new": p.cancel_requested_by},
                 "invoice_status": {"old": old_status, "new": inv.status}},
        ip_address=ip)
    return inv


async def move_credit(db: AsyncSession, school_id: str, student_id: str, *,
                      actor: str, ip: str | None = None) -> float:
    """Use what a student overpaid on one bill to pay another. Returns the
    amount moved. The caller commits."""
    invoices = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id, Invoice.student_id == student_id,
        Invoice.deleted_at.is_(None)).order_by(Invoice.created_at)
        .with_for_update())).scalars().all()
    if len(invoices) < 2:
        return 0.0
    await db.flush()
    paid = {i: float(t or 0) for i, t in (await db.execute(
        select(Payment.invoice_id, func.sum(Payment.amount)).where(
            Payment.invoice_id.in_([i.id for i in invoices]),
            Payment.deleted_at.is_(None)).group_by(Payment.invoice_id))).all()}
    owed = {i.id: round(i.amount - i.discount - paid.get(i.id, 0.0), 2) for i in invoices}

    moved = 0.0
    for source in (i for i in invoices if owed[i.id] < -_CENT):
        for target in (i for i in invoices if owed[i.id] > _CENT):
            amount = round(min(-owed[source.id], owed[target.id]), 2)
            if amount <= 0:
                continue
            reference = f"CR-{uuid.uuid4().hex[:12].upper()}"
            note = f"Credit moved from {source.invoice_number} to {target.invoice_number}"
            for inv, value in ((source, -amount), (target, amount)):
                db.add(Payment(school_id=school_id, invoice_id=inv.id,
                               method=PaymentMethod.CREDIT, reference=reference,
                               amount=value, paid_at=school_today(),
                               received_by=actor, created_by=actor, note=note))
            owed[source.id] = round(owed[source.id] + amount, 2)
            owed[target.id] = round(owed[target.id] - amount, 2)
            moved = round(moved + amount, 2)
            await _refresh_status(db, source, actor)
            await _refresh_status(db, target, actor)
            await record_audit(
                db, school_id=school_id, user_id=actor, action="credit",
                table_name="payments", record_id=target.id,
                changes={"amount": {"old": None, "new": amount},
                         "from_invoice": {"old": None, "new": source.invoice_number},
                         "to_invoice": {"old": None, "new": target.invoice_number}},
                ip_address=ip)
    return moved


async def refunded_total(db: AsyncSession, payment_id: str) -> float:
    total = (await db.execute(select(func.sum(Payment.amount)).where(
        Payment.refund_of == payment_id))).scalar()
    return round(-float(total or 0), 2)


async def refund_payment(db: AsyncSession, p: Payment, *, amount: float,
                         key: str) -> tuple[Invoice, Payment] | None:
    """Money Paystack has already sent back, in whole or in part. Returns None
    when this refund is on record. The caller commits."""
    inv = (await db.execute(select(Invoice).where(
        Invoice.id == p.invoice_id).with_for_update())).scalar_one()
    reference = f"REF-{key}"[:80]
    if (await db.execute(select(Payment.id).where(
            Payment.invoice_id == inv.id, Payment.reference == reference))).first():
        return None
    left = round(p.amount - await refunded_total(db, p.id), 2)
    amount = min(round(amount, 2), left)
    if amount <= 0:
        return None
    old_status = inv.status
    entry = Payment(school_id=p.school_id, invoice_id=inv.id, method=p.method,
                    reference=reference, amount=-amount, paid_at=school_today(),
                    refund_of=p.id, note="Refunded to the payer by Paystack")
    db.add(entry)
    await _take_back_credit(db, inv, None)
    await _refresh_status(db, inv, None)
    await record_audit(
        db, school_id=p.school_id, user_id=None, action="refund",
        table_name="payments", record_id=p.id,
        changes={"amount": {"old": None, "new": amount},
                 "reference": {"old": None, "new": p.reference},
                 "invoice_status": {"old": old_status, "new": inv.status}})
    return inv, entry
