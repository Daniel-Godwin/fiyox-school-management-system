"""Scholarships: the principal or proprietor agrees once, and every new bill
carries the discount until the scholarship ends or is stopped.

Bills already issued never change by themselves. The one exception is agreed to
in the request: this term's bill, if the school asks for it.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import Term
from app.models.fees import Invoice
from app.models.scholarships import Scholarship
from app.models.school import User
from app.models.student import Student
from app.services.audit import record_audit
from app.services.due import nice
from app.services.payments import MoneyRefused, entered_day, naira, school_today
from app.services.receipts import person

LONGEST = timedelta(days=366 * 7)       # a whole secondary school, and a year


def worth(s, bill: float) -> float:
    """What it takes off a bill of this size; never more than the bill."""
    return round(min(bill, bill * s.percent / 100 if s.percent else s.amount), 2)


def words(percent: int | None, amount: float | None) -> str:
    return f"{percent}% off each bill" if percent else f"{naira(amount or 0)} off each bill"


def check(percent: int | None, amount: float | None, ends_on: date | None) -> dict:
    if (percent is None) == (amount is None):
        raise MoneyRefused(422, "Enter a share of the bill or an amount, not both.")
    if ends_on is None:
        raise MoneyRefused(422, "Choose the day the scholarship ends.")
    if ends_on < school_today():
        raise MoneyRefused(422, "The end date must be today or later.")
    if ends_on > school_today() + LONGEST:
        raise MoneyRefused(422, "A scholarship can last at most seven years. Check the year.")
    return {"percent": percent, "amount": round(amount, 2) if amount else None,
            "ends_on": str(ends_on)}


async def standing(db: AsyncSession, school_id: str) -> dict[str, Scholarship]:
    """student id -> the scholarship a bill issued today carries."""
    return {s.student_id: s for s in (await db.execute(select(Scholarship).where(
        Scholarship.school_id == school_id, Scholarship.stopped_at.is_(None),
        Scholarship.ends_on >= school_today(), Scholarship.deleted_at.is_(None)))).scalars()}


async def for_student(db: AsyncSession, student_id: str) -> Scholarship | None:
    return (await db.execute(select(Scholarship).where(
        Scholarship.student_id == student_id,
        Scholarship.stopped_at.is_(None)))).scalars().first()


async def this_terms_bill(db: AsyncSession, school_id: str, student_id: str,
                          lock: bool = False) -> Invoice | None:
    stmt = select(Invoice).join(Term, Term.id == Invoice.term_id).where(
        Invoice.school_id == school_id, Invoice.student_id == student_id,
        Invoice.deleted_at.is_(None), Term.is_current.is_(True), Term.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update(of=Invoice).execution_options(populate_existing=True)
    return (await db.execute(stmt)).scalars().first()


def _stop(s: Scholarship, actor: str, reason: str) -> None:
    s.stopped_at, s.stopped_by, s.updated_by = datetime.now(timezone.utc), actor, actor
    s.stop_reason = reason


async def give(db: AsyncSession, *, school_id: str, student_id: str, plan: dict, reason: str,
               asked_by: str, actor: str) -> tuple[Scholarship, Invoice | None, float]:
    """Start it, in place of any earlier one. Returns it with the bill it changed
    and that bill's old discount. The caller commits."""
    before = await for_student(db, student_id)
    if before:
        _stop(before, actor, "Replaced by a new scholarship")
        await db.flush()
    s = Scholarship(school_id=school_id, student_id=student_id, percent=plan["percent"],
                    amount=plan["amount"], ends_on=date.fromisoformat(plan["ends_on"]),
                    reason=reason, requested_by=asked_by, approved_by=actor, created_by=actor)
    db.add(s)
    await db.flush()
    if not plan.get("this_term"):
        return s, None, 0.0
    inv = await this_terms_bill(db, school_id, student_id, lock=True)
    # a bigger discount already agreed for this bill is not taken away
    if inv is None or worth(s, inv.amount) <= inv.discount:
        return s, None, 0.0
    old, inv.discount, inv.scholarship_id = inv.discount, worth(s, inv.amount), s.id
    return s, inv, old


async def stop(db: AsyncSession, *, school_id: str, scholarship_id: str, actor: str,
               reason: str, ip: str | None) -> None:
    s = (await db.execute(select(Scholarship).where(
        Scholarship.id == scholarship_id, Scholarship.school_id == school_id)
        .with_for_update())).scalars().first()
    if s is None:
        raise MoneyRefused(404, "Scholarship not found")
    if s.stopped_at:
        raise MoneyRefused(409, "This scholarship was already stopped.")
    _stop(s, actor, reason)
    await record_audit(db, school_id=school_id, user_id=actor, action="stop",
                       table_name="scholarships", record_id=s.student_id,
                       changes={"scholarship": {"old": words(s.percent, s.amount), "new": None},
                                "reason": {"old": None, "new": reason}}, ip_address=ip)


async def listing(db: AsyncSession, school_id: str) -> dict:
    rows = (await db.execute(select(Scholarship, Student).join(
        Student, Student.id == Scholarship.student_id).where(
            Scholarship.school_id == school_id, Scholarship.deleted_at.is_(None))
        .order_by(Scholarship.created_at.desc()))).all()
    bills = (Invoice.school_id == school_id, Invoice.scholarship_id.is_not(None),
             Invoice.deleted_at.is_(None))
    given = {i: (round(float(t or 0), 2), n) for i, t, n in (await db.execute(
        select(Invoice.scholarship_id, func.sum(Invoice.discount), func.count())
        .where(*bills).group_by(Invoice.scholarship_id))).all()}
    this_term = (await db.execute(select(func.sum(Invoice.discount)).join(
        Term, Term.id == Invoice.term_id).where(*bills, Term.is_current.is_(True)))).scalar()
    ids = {x for s, _ in rows for x in (s.requested_by, s.approved_by, s.stopped_by) if x}
    people = {u.id: person(u) for u in (await db.execute(select(User).where(
        User.id.in_(ids)))).scalars()} if ids else {}

    now, past = [], []
    for s, st in rows:
        ended = s.ends_on < school_today()
        total, count = given.get(s.id, (0.0, 0))
        (past if s.stopped_at or ended or not st.is_active else now).append({
            "id": s.id, "student_id": st.id, "name": f"{st.first_name} {st.last_name}",
            "admission_number": st.admission_number, "worth": words(s.percent, s.amount),
            "ends_on": str(s.ends_on), "reason": s.reason, "given": total, "bills": count,
            "asked_by": people.get(s.requested_by), "approved_by": people.get(s.approved_by),
            "started_on": str(entered_day(s.created_at)),
            "ended": (None if not (s.stopped_at or ended or not st.is_active) else
                      f"Stopped by {people.get(s.stopped_by)} on {nice(entered_day(s.stopped_at))}: "
                      f"{s.stop_reason}" if s.stopped_at else
                      f"Ended on {nice(s.ends_on)}" if ended else "The student left"),
        })
    return {"current": now, "past": past, "this_term": round(float(this_term or 0), 2)}
