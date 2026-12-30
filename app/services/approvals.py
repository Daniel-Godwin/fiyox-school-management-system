"""Two people for every change that takes money off the books.

The bursar or admin asks and says why; the principal or proprietor decides.
Nothing changes until then. The database refuses an approval by whoever asked.

  payment_cancel, expense_cancel, income_cancel   take a recorded entry back
  discount                                         reduce what a bill asks for
  extra_time                                       let one family pay later
  scholarship                                      reduce every bill of one student
  payroll                                          release a month's salaries
"""
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approvals import (
    APPROVED, DECLINED, DISCOUNT, EXPENSE, EXTRA_TIME, INCOME, PAYMENT, PAYROLL, SCHOLARSHIP,
    WITHDRAWN, Approval,
)
from app.models.finance import (
    RUN_APPROVED, RUN_DRAFT, Expense, IncomeEntry, PayrollRun, Payslip,
)
from app.models.fees import Invoice, Payment
from app.models.school import Role, User
from app.models.student import Student
from app.models.academics import Term
from app.services import due, scholarships
from app.services.audit import record_audit
from app.services.fees import paid_total
from app.services.payments import (
    MoneyRefused, _refresh_status, cancel_payment, entered_day, naira, payment_kind,
)
from app.services.receipts import person

# the final word on money in a school. The admin runs its daily work and may ask
DECIDERS = (Role.PROPRIETOR, Role.PRINCIPAL)
_MODEL = {PAYMENT: Payment, EXPENSE: Expense, INCOME: IncomeEntry,
          DISCOUNT: Invoice, EXTRA_TIME: Invoice, SCHOLARSHIP: Student, PAYROLL: PayrollRun}
# (asked, declined): how the activity log names each step
_LOG = {PAYMENT: ("cancel_request", "cancel_decline"),
        EXPENSE: ("cancel_request", "cancel_decline"),
        INCOME: ("cancel_request", "cancel_decline"),
        DISCOUNT: ("discount_request", "discount_decline"),
        EXTRA_TIME: ("time_request", "time_decline"),
        SCHOLARSHIP: ("approve_request", "decline"),
        PAYROLL: ("approve_request", "decline")}


async def waiting_for(db: AsyncSession, kind: str, record_id: str) -> Approval | None:
    return (await db.execute(select(Approval).where(
        Approval.kind == kind, Approval.record_id == record_id,
        Approval.decision.is_(None)))).scalars().first()


async def deciders(db: AsyncSession, school_id: str, asker: str) -> list[User]:
    return list((await db.execute(select(User).where(
        User.school_id == school_id, User.role.in_(DECIDERS), User.is_active.is_(True),
        User.deleted_at.is_(None), User.id != asker))).scalars().all())


async def _target(db: AsyncSession, school_id: str, kind: str, record_id: str):
    """The entry a request is about, locked, and fit to be changed."""
    model = _MODEL[kind]
    r = (await db.execute(select(model).where(
        model.id == record_id, model.school_id == school_id).with_for_update()
        .execution_options(populate_existing=True))).scalars().first()
    if r is None:
        raise MoneyRefused(404, "Fiyox cannot find this entry.", "missing")
    if kind == PAYMENT:
        if r.reversed_at:
            raise MoneyRefused(409, "This payment was already cancelled.", "cancelled")
        if payment_kind(r) != "payment":
            raise MoneyRefused(409, "Fiyox made this entry itself. Cancel the payment it "
                                    "came from instead.")
        if r.received_by is None:
            raise MoneyRefused(409, "This money was paid online. It must be refunded through "
                                    "Paystack, not cancelled here.")
    if kind == SCHOLARSHIP and (r.deleted_at or not r.is_active):
        raise MoneyRefused(409, "This student has left the school.")
    if r.deleted_at:
        raise MoneyRefused(409, "This entry was already cancelled.", "cancelled")
    if kind == PAYROLL and r.status != RUN_DRAFT:
        raise MoneyRefused(409, "This payroll is already approved.")
    return r


async def ask(db: AsyncSession, *, school_id: str, actor: str, kind: str, record_id: str,
              reason: str, amount: float | None, ip: str | None,
              dates: list[tuple[date, float | None]] | None = None,
              scholarship: dict | None = None) -> Approval:
    """File a request. The caller commits."""
    r = await _target(db, school_id, kind, record_id)
    plan = None
    if kind == SCHOLARSHIP:
        wanted = scholarship or {}
        plan = scholarships.check(wanted.get("percent"), wanted.get("amount"),
                                  wanted.get("ends_on"))
        plan["this_term"] = bool(wanted.get("this_term"))
        amount = plan["amount"] or 0
    elif kind == EXTRA_TIME:
        paid = await paid_total(db, r.id)
        if dates:
            plan = due.check_agreement(r, paid, dates)
        elif not r.agreement:
            raise MoneyRefused(422, "Choose at least one date.")
        amount = round(r.amount - r.discount - paid, 2)
    elif kind == DISCOUNT:
        if amount is None:
            raise MoneyRefused(422, "Enter the discount.")
        amount = round(amount, 2)
        if amount > r.amount:
            raise MoneyRefused(422, f"The bill is only {naira(r.amount)}.")
        if amount == round(r.discount, 2):
            raise MoneyRefused(422, "That is the discount this bill already has.")
    else:
        amount = r.total_net if kind == PAYROLL else r.amount
    if not await deciders(db, school_id, actor):
        raise MoneyRefused(
            409, "The principal or proprietor must approve this, and the school has neither "
                 "on Fiyox yet. Ask Fiyox support to add one.", "no_second_person")
    a = Approval(school_id=school_id, kind=kind, record_id=record_id, amount=amount, plan=plan,
                 reason=reason, requested_by=actor, created_by=actor)
    if await waiting_for(db, kind, record_id):
        raise MoneyRefused(409, "This is already waiting for a decision.", "waiting")
    db.add(a)
    try:
        await db.flush()
    except IntegrityError:          # two clicks at the same instant
        await db.rollback()
        raise MoneyRefused(409, "This is already waiting for a decision.", "waiting")
    if kind == PAYMENT:
        r.cancel_requested_at, r.cancel_requested_by = datetime.now(timezone.utc), actor
        r.cancel_reason = reason
    await _log(db, a, actor, _LOG[kind][0], ip)
    return a


async def _log(db: AsyncSession, a: Approval, actor: str, action: str, ip: str | None,
               **more) -> None:
    field = {DISCOUNT: "discount", PAYROLL: "total_net"}.get(a.kind, "amount")
    if a.kind == EXTRA_TIME:
        more["dates"] = due.agreement_words(a.plan)
    if a.kind == SCHOLARSHIP:
        more["scholarship"] = label(a)
        more["ends_on"] = a.plan["ends_on"]
    await record_audit(
        db, school_id=a.school_id, user_id=actor, action=action,
        table_name=("scholarships" if a.kind == SCHOLARSHIP
                    else _MODEL[a.kind].__tablename__), record_id=a.record_id,
        changes={**({} if a.kind == SCHOLARSHIP else {field: {"old": None, "new": a.amount}}),
                 "reason": {"old": None, "new": a.reason},
                 **{k: {"old": None, "new": v} for k, v in more.items()}},
        ip_address=ip)


def label(a: Approval) -> str | None:
    """What is asked for, when an amount alone does not say it."""
    if a.kind != SCHOLARSHIP:
        return None
    return scholarships.words(a.plan["percent"], a.plan["amount"])


async def _open(db: AsyncSession, school_id: str, approval_id: str) -> Approval:
    a = (await db.execute(select(Approval).where(
        Approval.id == approval_id, Approval.school_id == school_id).with_for_update()
        .execution_options(populate_existing=True))).scalars().first()
    if a is None:
        raise MoneyRefused(404, "Request not found")
    if a.decision:
        raise MoneyRefused(409, f"This request was already {a.decision}.", "decided")
    return a


def _decide(a: Approval, decision: str, actor: str, note: str | None = None) -> None:
    a.decision, a.decided_by, a.updated_by = decision, actor, actor
    a.decided_at, a.decision_note = datetime.now(timezone.utc), note


async def approve(db: AsyncSession, *, school_id: str, approval_id: str, actor: str,
                  ip: str | None) -> tuple[Approval, object]:
    """Say yes and make the change, together or not at all. Returns the request
    and the bill or entry it changed. The caller commits."""
    a = await _open(db, school_id, approval_id)
    if a.requested_by == actor:
        raise MoneyRefused(403, "You asked for this, so someone else must approve it.",
                           "same_person")
    r = await _target(db, school_id, a.kind, a.record_id)
    _decide(a, APPROVED, actor)
    asked = {"requested_by": a.requested_by}

    if a.kind == PAYMENT:
        r = await cancel_payment(db, r, actor=actor, reason=a.reason, ip=ip)
    elif a.kind in (EXPENSE, INCOME):
        r.deleted_at, r.updated_by, r.cancel_reason = a.decided_at, actor, a.reason
        await _log(db, a, actor, "cancel", ip, **asked)
    elif a.kind == DISCOUNT:
        if a.amount > r.amount:
            raise MoneyRefused(409, f"The bill has changed and is now only {naira(r.amount)}. "
                                    "Decline this request and ask again.")
        # agreed for this bill by itself, so a scholarship no longer sets it
        old, r.discount, r.scholarship_id = r.discount, a.amount, None
        await _refresh_status(db, r, actor)
        await record_audit(
            db, school_id=school_id, user_id=actor, action="discount",
            table_name="invoices", record_id=r.id,
            changes={"discount": {"old": old, "new": a.amount},
                     "reason": {"old": None, "new": a.reason},
                     "requested_by": {"old": None, "new": a.requested_by}}, ip_address=ip)
    elif a.kind == SCHOLARSHIP:
        s, bill, old = await scholarships.give(
            db, school_id=school_id, student_id=r.id, plan=a.plan, reason=a.reason,
            asked_by=a.requested_by, actor=actor)
        await _log(db, a, actor, "approve", ip, **asked)
        if bill:
            await _refresh_status(db, bill, actor)
            await record_audit(
                db, school_id=school_id, user_id=actor, action="discount",
                table_name="invoices", record_id=bill.id,
                changes={"discount": {"old": old, "new": bill.discount},
                         "reason": {"old": None, "new": f"Scholarship: {a.reason}"}},
                ip_address=ip)
    elif a.kind == EXTRA_TIME:
        if a.plan and r.amount - r.discount - await paid_total(db, r.id) < 0.01:
            raise MoneyRefused(409, "This bill has been paid since. Decline the request.")
        r.agreement, r.updated_by = a.plan, actor
        await _log(db, a, actor, "extra_time", ip, **asked)
    elif a.kind == PAYROLL:
        if round(r.total_net, 2) != round(a.amount, 2):
            raise MoneyRefused(409, "The payroll total has changed since this was asked. "
                                    "Decline it and ask again.")
        r.status, r.updated_by = RUN_APPROVED, actor
        await _log(db, a, actor, "approve", ip, **asked)
    return a, r


async def refuse(db: AsyncSession, *, school_id: str, approval_id: str, actor: str,
                 note: str | None, ip: str | None) -> Approval:
    """Say no, or, for the person who asked, take the request back."""
    a = await _open(db, school_id, approval_id)
    mine = a.requested_by == actor
    if not mine and not note:
        raise MoneyRefused(422, "Say why, so the person who asked knows what to do.")
    _decide(a, WITHDRAWN if mine else DECLINED, actor, note)
    if a.kind == PAYMENT:
        p = await db.get(Payment, a.record_id)
        p.cancel_requested_at = p.cancel_requested_by = p.cancel_reason = None
    await _log(db, a, actor, "withdraw" if mine else _LOG[a.kind][1], ip,
               **({"answer": note} if note else {}),
               **({} if mine else {"requested_by": a.requested_by}))
    return a


# ---------- What a person sees before deciding ----------
async def _facts(db: AsyncSession, a: Approval) -> tuple[str, list[str]]:
    """What the request is about, and what is worth knowing before saying yes."""
    r = await db.get(_MODEL[a.kind], a.record_id)
    if a.kind == SCHOLARSHIP:
        facts = [f"For every new bill until {due.nice(a.plan['ends_on'])}"]
        if a.decision is None:
            now = await scholarships.for_student(db, r.id)
            if now and now.ends_on >= scholarships.school_today():
                facts.append(f"It replaces {scholarships.words(now.percent, now.amount)}, "
                             f"which ends on {due.nice(now.ends_on)}")
            bill = await scholarships.this_terms_bill(db, a.school_id, r.id)
            if bill and a.plan["this_term"]:
                s = scholarships.Scholarship(percent=a.plan["percent"], amount=a.plan["amount"])
                off = max(scholarships.worth(s, bill.amount), bill.discount)
                left = round(bill.amount - off - await paid_total(db, bill.id), 2)
                facts.append(f"This term's bill of {naira(bill.amount)} is included: "
                             f"{naira(off)} comes off, " + (
                                 f"{naira(left)} is left to pay" if left > 0 else
                                 "nothing is left to pay" if left == 0 else
                                 f"and {naira(-left)} already paid is kept as credit"))
            elif bill:
                facts.append("This term's bill does not change")
            elif a.plan["this_term"]:
                facts.append("There is no bill for this term yet")
        return f"{r.first_name} {r.last_name} ({r.admission_number})", facts
    if a.kind in (PAYMENT, DISCOUNT, EXTRA_TIME):
        inv = r if a.kind != PAYMENT else await db.get(Invoice, r.invoice_id)
        st = await db.get(Student, inv.student_id)
        about = f"{st.first_name} {st.last_name} ({st.admission_number})"
        if a.kind == PAYMENT:
            by = await db.get(User, r.received_by) if r.received_by else None
            return about, [
                f"{str(getattr(r.method, 'value', r.method)).capitalize()}, paid {due.nice(r.paid_at) if r.paid_at else 'on no recorded day'}, "
                f"reference {r.reference}",
                f"Recorded by {person(by)} on {due.nice(entered_day(r.created_at))}"]
        if a.kind == EXTRA_TIME:
            facts = [f"Asked for: {due.agreement_words(a.plan)}"]
            if a.decision is None:
                term = await db.get(Term, inv.term_id)
                pos = due.position(inv, term.fee_plan, await paid_total(db, inv.id))
                now = [f"{naira(p['left'])} by {due.nice(p['due'])}"
                       for p in pos["schedule"] if p["left"]]
                facts += [f"Bill {inv.invoice_number}. Now due: "
                          + (", ".join(now) or "no date set")]
                if pos["overdue"]:
                    facts.append(f"{naira(pos['overdue'])} is already overdue, "
                                 f"by {pos['days_overdue']} days")
            return about, facts
        facts = [f"Bill {inv.invoice_number} is {naira(inv.amount)}"
                 + (f", discount now {naira(inv.discount)}" if inv.discount else "")]
        if a.decision is None:
            left = round(inv.amount - a.amount - await paid_total(db, inv.id), 2)
            facts.append(f"After this, {naira(left)} is left to pay" if left > 0
                         else "After this, nothing is left to pay" if left == 0
                         else f"The parent has paid {naira(-left)} more than the reduced bill. "
                              "It is kept as credit")
        return about, facts
    if a.kind == EXPENSE:
        return r.description, [f"Spent on {r.spent_on}" + (f", paid to {r.payee}" if r.payee else "")]
    if a.kind == INCOME:
        return r.source, [f"Received on {r.received_on}"]

    slips = (await db.execute(select(Payslip).where(
        Payslip.run_id == r.id, Payslip.deleted_at.is_(None)))).scalars().all()
    facts = [f"{len(slips)} staff"]
    last = (await db.execute(select(PayrollRun).where(
        PayrollRun.school_id == a.school_id, PayrollRun.month < r.month,
        PayrollRun.deleted_at.is_(None)).order_by(PayrollRun.month.desc()))).scalars().first()
    if last:
        # the total only: what each person earns is not the principal's to see
        n = len((await db.execute(select(Payslip.id).where(
            Payslip.run_id == last.id, Payslip.deleted_at.is_(None)))).all())
        diff = round(a.amount - last.total_net, 2)
        facts.append(f"{last.label} was {naira(last.total_net)} for {n} staff"
                     + (f", so this is {naira(abs(diff))} {'more' if diff > 0 else 'less'}"
                        if diff else ", the same total"))
    else:
        facts.append("This is the first payroll, so there is no earlier month to compare")
    return r.label, facts


async def gather(db: AsyncSession, rows: list[Approval]) -> list:
    """Load what `view` looks up, one trip per kind of record instead of several
    per request. Keep the result while the views are made: the session forgets
    records nobody holds."""
    held: list = []

    async def fetch(model, ids: set[str]) -> list:
        got = list((await db.execute(select(model).where(
            model.id.in_(ids)))).scalars()) if ids else []
        held.extend(got)
        return got

    by_model: dict = {}
    for a in rows:
        by_model.setdefault(_MODEL[a.kind], set()).add(a.record_id)
    payments = await fetch(Payment, by_model.pop(Payment, set()))
    bills = await fetch(Invoice, by_model.pop(Invoice, set()) | {p.invoice_id for p in payments})
    await fetch(Student, by_model.pop(Student, set()) | {i.student_id for i in bills})
    for model, ids in by_model.items():
        await fetch(model, ids)
    await fetch(User, {x for a in rows for x in (a.requested_by, a.decided_by) if x}
                | {p.received_by for p in payments if p.received_by})
    return held


async def view(db: AsyncSession, a: Approval, viewer: User | None, actor: str) -> dict:
    about, facts = await _facts(db, a)
    return {
        "id": a.id, "kind": a.kind, "record_id": a.record_id, "about": about,
        "facts": facts, "amount": a.amount, "label": label(a),
        "reason": a.reason,
        "asked_by": person(await db.get(User, a.requested_by)),
        "asked_on": str(entered_day(a.created_at)),
        "decision": a.decision, "note": a.decision_note,
        "decided_by": person(await db.get(User, a.decided_by)) if a.decided_by else None,
        "decided_on": str(entered_day(a.decided_at)) if a.decided_at else None,
        "can_decide": (a.decision is None and viewer is not None and viewer.role in DECIDERS
                       and a.requested_by != actor),
        "can_withdraw": a.decision is None and a.requested_by == actor,
    }
