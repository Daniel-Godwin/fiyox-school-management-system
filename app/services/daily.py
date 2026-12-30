"""One day of a school's money, for the person who owns the school.

The same figures feed the proprietor's page and an email each morning about the
day before.
"""
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import Term
from app.models.approvals import APPROVED, DISCOUNT, EXTRA_TIME, PAYROLL, SCHOLARSHIP, Approval
from app.models.fees import Invoice, Payment, PaymentMethod
from app.models.finance import Expense, IncomeEntry, Payslip
from app.models.notifications import MessageStatus
from app.models.school import Role, School, User
from app.services.approvals import view
from app.services.due import overdue_in_term
from app.services.cash import closing_for, expected_cash
from app.services.notify import get_email_provider
from app.services.payments import naira, school_day_bounds
from app.services.receipts import person, site_address

logger = logging.getLogger("fiyox")
SEND_FROM_HOUR = 6          # in Nigeria


async def _sum(db: AsyncSession, column, *where) -> tuple[float, int]:
    total, n = (await db.execute(select(func.sum(column), func.count()).where(*where))).one()
    return round(float(total or 0), 2), n


async def day_figures(db: AsyncSession, school_id: str, day: date) -> dict:
    start, end = school_day_bounds(day)
    # money that came in and stayed. What was cancelled is shown on its own line,
    # never quietly left out; a refund belongs to the day it went back
    entered = (Payment.school_id == school_id, Payment.deleted_at.is_(None),
               Payment.reversal_of.is_(None), Payment.refund_of.is_(None),
               Payment.method != PaymentMethod.CREDIT)
    came_in = (*entered, Payment.reversed_at.is_(None))
    undone, _ = await _sum(db, Payment.amount, *entered, Payment.paid_at == day,
                           Payment.reversed_at.is_not(None))
    by_method = [(str(getattr(m, "value", m)), round(float(t or 0), 2)) for m, t in (
        await db.execute(select(Payment.method, func.sum(Payment.amount)).where(
            *came_in, Payment.paid_at == day).group_by(Payment.method))).all()]
    late, late_n = await _sum(db, Payment.amount, *came_in, Payment.paid_at != day,
                              Payment.created_at >= start, Payment.created_at < end)
    refunded, _ = await _sum(db, Payment.amount, Payment.school_id == school_id,
                             Payment.refund_of.is_not(None), Payment.paid_at == day)
    spent, _ = await _sum(db, Expense.amount, Expense.school_id == school_id,
                          Expense.spent_on == day, Expense.deleted_at.is_(None))
    income, _ = await _sum(db, IncomeEntry.amount, IncomeEntry.school_id == school_id,
                           IncomeEntry.received_on == day, IncomeEntry.deleted_at.is_(None))
    salaries, _ = await _sum(db, Payslip.net, Payslip.school_id == school_id,
                             Payslip.paid.is_(True), Payslip.paid_on == day,
                             Payslip.deleted_at.is_(None))

    expected, entries = await expected_cash(db, school_id, day)
    c = await closing_for(db, school_id, day)
    cash = {"expected": c.expected if c else expected, "entries": entries,
            "counted": c.counted if c else None,
            "difference": round(c.counted - c.expected, 2) if c else None,
            "note": c.note if c else None,
            "signed_by": person(await db.get(User, c.signed_by)) if c and c.signed_by else None}

    decided = (await db.execute(select(Approval).where(
        Approval.school_id == school_id, Approval.decision == APPROVED,
        Approval.kind != PAYROLL, Approval.decided_at >= start, Approval.decided_at < end)
        .order_by(Approval.decided_at))).scalars().all()
    # nobody decides from this list, so no viewer's rights are needed
    seen = [{k: a[k] for k in ("kind", "about", "amount", "label", "reason", "asked_by", "decided_by")}
            for a in [await view(db, d, None, "") for d in decided]]
    waiting = (await db.execute(select(func.count()).select_from(Approval).where(
        Approval.school_id == school_id, Approval.decision.is_(None)))).scalar()

    term = None
    current = (await db.execute(select(Term.id).where(
        Term.school_id == school_id, Term.is_current.is_(True),
        Term.deleted_at.is_(None)))).scalars().first()
    if current:
        bills = (Invoice.school_id == school_id, Invoice.term_id == current,
                 Invoice.deleted_at.is_(None))
        billed, _ = await _sum(db, Invoice.amount - Invoice.discount, *bills)
        paid = round(float((await db.execute(select(func.sum(Payment.amount)).join(
            Invoice, Invoice.id == Payment.invoice_id).where(
                *bills, Payment.deleted_at.is_(None)))).scalar() or 0), 2)
        term = {"billed": billed, "paid": paid, "left": round(billed - paid, 2),
                "overdue": await overdue_in_term(db, school_id, current)}

    return {
        "day": str(day), "collected": round(sum(t for _, t in by_method), 2),
        "by_method": [{"method": m, "total": t} for m, t in sorted(
            by_method, key=lambda x: -x[1])],
        "late": {"total": late, "count": late_n}, "refunded": -refunded, "undone": undone,
        "other_income": income, "spent": spent, "salaries": salaries, "cash": cash,
        "cancelled": [a for a in seen if a["kind"] not in (DISCOUNT, EXTRA_TIME, SCHOLARSHIP)],
        "discounts": [a for a in seen if a["kind"] == DISCOUNT],
        "scholarships": [a for a in seen if a["kind"] == SCHOLARSHIP],
        "extra_time": [a for a in seen if a["kind"] == EXTRA_TIME],
        "waiting": waiting, "term": term,
    }


def quiet(f: dict) -> bool:
    """A day with nothing to say, such as a Sunday."""
    return not (f["collected"] or f["undone"] or f["late"]["count"] or f["refunded"] or f["other_income"]
                or f["spent"] or f["salaries"] or f["cancelled"] or f["discounts"]
                or f["extra_time"] or f["scholarships"]
                or f["waiting"] or f["cash"]["entries"])


def as_email(school: str, f: dict) -> tuple[str, str]:
    day = date.fromisoformat(f["day"])
    lines = [f"{school}, {day:%A} {day.day} {day:%B %Y}", "",
             f"Fees collected: {naira(f['collected'])}"]
    lines += [f"  {m['method']}: {naira(m['total'])}" for m in f["by_method"]]
    if f["late"]["count"]:
        lines.append(f"  Also entered that day for other dates: {f['late']['count']} "
                     f"payment(s), {naira(f['late']['total'])}")
    if f["undone"]:
        lines.append(f"  Recorded, then cancelled: {naira(f['undone'])} (not in the total)")
    for label, key in (("Refunded online", "refunded"), ("Other income", "other_income"),
                       ("Spent", "spent"), ("Salaries paid", "salaries")):
        if f[key] or key == "spent":
            lines.append(f"{label}: {naira(f[key])}")
    c = f["cash"]
    if c["counted"] is not None:
        d = c["difference"]
        lines.append(f"Cash count: {naira(c['counted'])}, " + (
            "exactly right" if not d else
            f"{naira(abs(d))} {'more' if d > 0 else 'LESS'} than recorded"
            + (f" ({c['note']})" if c["note"] else "")))
        if not c["signed_by"]:
            lines.append("  Nobody has signed this count yet")
    elif c["entries"]:
        lines.append(f"Cash count: NOT DONE. {naira(c['expected'])} in cash was recorded")
    for label, key in (("Cancelled", "cancelled"), ("Discounts changed", "discounts"),
                       ("Payment dates changed", "extra_time"),
                       ("Scholarships given", "scholarships")):
        if f[key]:
            lines += ["", f"{label}:"] + [
                f"  {a['label'] or naira(a['amount'])}, {a['about']}: {a['reason']} "
                f"(asked by {a['asked_by']}, approved by {a['decided_by']})" for a in f[key]]
    if f["waiting"]:
        lines += ["", f"Waiting for a decision: {f['waiting']}. "
                      f"{site_address()}/dashboard/approvals"]
    if f["term"]:
        t = f["term"]
        lines += ["", f"This term: {naira(t['paid'])} paid of {naira(t['billed'])} billed, "
                      f"{naira(max(t['left'], 0))} still to come"
                      + (f", {naira(t['overdue'])} of it overdue" if t["overdue"] else "")]
    lines += ["", f"See the day in Fiyox: {site_address()}/dashboard/daily",
              "You can switch this email off on that page."]
    return f"{school}: {naira(f['collected'])} collected on {day.day} {day:%B}", "\n".join(lines)


async def send_summaries(db: AsyncSession, now: datetime | None = None) -> int:
    """Yesterday's figures to every proprietor who has not had them. Safe to
    call as often as you like."""
    local = (now or datetime.now(timezone.utc)) + timedelta(hours=1)
    if local.hour < SEND_FROM_HOUR:
        return 0
    day = local.date() - timedelta(days=1)
    people: dict[str, list[str]] = {}
    for school_id, email in (await db.execute(select(User.school_id, User.email).join(
            School, School.id == User.school_id).where(
            User.role == Role.PROPRIETOR, User.is_active.is_(True), User.deleted_at.is_(None),
            School.deleted_at.is_(None), School.daily_summary_enabled.is_(True),
            or_(School.daily_summary_day.is_(None), School.daily_summary_day < day)))).all():
        people.setdefault(school_id, []).append(email)
    sent = 0
    for school_id, emails in people.items():
        # claimed first, so two servers cannot both send it
        claimed = await db.execute(update(School).where(
            School.id == school_id, or_(School.daily_summary_day.is_(None),
                                        School.daily_summary_day < day))
            .values(daily_summary_day=day).execution_options(synchronize_session=False))
        await db.commit()
        if not claimed.rowcount:
            continue
        figures = await day_figures(db, school_id, day)
        if quiet(figures):
            continue
        name = (await db.execute(select(School.name).where(School.id == school_id))).scalar()
        subject, body = as_email(name, figures)
        for email in emails:
            status, _, error = await get_email_provider().send_email(email, subject, body)
            if status == MessageStatus.FAILED:
                logger.warning("Daily summary to a proprietor failed: %s", error)
            else:
                sent += 1
    return sent


async def run_forever(session_factory, every: float = 600) -> None:
    while True:
        await asyncio.sleep(every)
        try:
            async with session_factory() as db:
                await send_summaries(db)
        except Exception:       # the loop must outlive any one fault
            logger.exception("Daily summaries failed")


