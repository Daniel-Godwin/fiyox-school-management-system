"""Money in, money out and what is left, for any period, beside the one before.

Periods never leave a gap: a term runs until the day before the next one begins,
so what comes in during a holiday belongs to the term just ended. While a period
is still running it is compared with the same point in the earlier one.
"""
import calendar
from datetime import date, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import AcademicSession, Term, TermName
from app.models.fees import Invoice, Payment, PaymentMethod
from app.models.finance import Expense, ExpenseCategory, IncomeEntry, Payslip
from app.services.due import nice, paid_by_bill
from app.services.payments import MoneyRefused, school_today

DAY = timedelta(days=1)
LONGEST = 366 * 5
METHODS = {"cash": "Cash", "transfer": "Bank transfer", "pos": "POS",
           "paystack": "Online", "flutterwave": "Online"}


# ---------- Which days ----------
def _month(d: date) -> tuple[date, date]:
    return d.replace(day=1), d.replace(day=calendar.monthrange(d.year, d.month)[1])


async def _terms(db: AsyncSession, school_id: str) -> list[dict]:
    """The school's dated terms in order, each up to the day before the next."""
    sessions = {s.id: s.name for s in (await db.execute(select(AcademicSession).where(
        AcademicSession.school_id == school_id))).scalars()}
    rows = [t for t in (await db.execute(select(Term).where(
        Term.school_id == school_id, Term.deleted_at.is_(None)))).scalars() if t.start_date]
    rows.sort(key=lambda t: t.start_date)
    out = []
    for i, t in enumerate(rows):
        after = rows[i + 1].start_date if i + 1 < len(rows) else t.next_term_begins
        end = after - DAY if after and after > t.start_date else t.end_date
        if end is None or end < t.start_date:
            end = max(school_today(), t.start_date)     # still running, no end set
        out.append({"id": t.id, "session_id": t.session_id, "current": t.is_current,
                    "label": f"{TermName(t.name).value.capitalize()} term "
                             f"{sessions.get(t.session_id, '')}".strip(),
                    "session": sessions.get(t.session_id, ""), "start": t.start_date, "end": end})
    return out


def _sessions(terms: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for t in terms:
        s = out.setdefault(t["session_id"], {
            "id": t["session_id"], "label": f"Session {t['session']}", "start": t["start"],
            "current": False, "terms": []})
        s["end"], s["current"] = t["end"], s["current"] or t["current"]
        s["terms"].append(t["id"])
    return list(out.values())


async def choices(db: AsyncSession, school_id: str) -> list[dict]:
    """What can be picked, newest first. Terms with no start date cannot."""
    terms = await _terms(db, school_id)
    out = [{"key": "this_month", "label": "This month"}, {"key": "last_month", "label": "Last month"}]
    for kind, rows in (("term", terms), ("session", _sessions(terms))):
        now = next((r for r in rows if r["current"]), None)
        if now:
            out.append({"key": f"{kind}:{now['id']}", "label": f"This {kind}"})
    for kind, rows in (("term", terms), ("session", _sessions(terms))):
        out += [{"key": f"{kind}:{r['id']}", "label": r["label"], "earlier": True}
                for r in reversed(rows) if not r["current"]]
    return out


async def resolve(db: AsyncSession, school_id: str, key: str,
                  start: date | None = None, end: date | None = None) -> dict:
    """The period and the one before it, as days."""
    today = school_today()
    before = None               # (label, start, end)
    terms: list[str] = []
    kind, _, row_id = key.partition(":")
    if key in ("this_month", "last_month"):
        first, last = _month(today if key == "this_month" else today.replace(day=1) - DAY)
        label = f"{first:%B %Y}"
        s, e = _month(first - DAY)
        before = (f"{s:%B %Y}", s, e)
    elif kind in ("term", "session") and row_id:
        rows = await _terms(db, school_id)
        rows = rows if kind == "term" else _sessions(rows)
        i = next((i for i, r in enumerate(rows) if r["id"] == row_id), None)
        if i is None:
            raise MoneyRefused(404, "Set the start date of this term in School setup first.")
        first, last, label = rows[i]["start"], rows[i]["end"], rows[i]["label"]
        terms = [row_id] if kind == "term" else rows[i]["terms"]
        if i:
            before = (rows[i - 1]["label"], rows[i - 1]["start"], rows[i - 1]["end"])
    elif key == "dates":
        if not start or not end:
            raise MoneyRefused(422, "Choose both dates.")
        if end < start:
            raise MoneyRefused(422, "The last day is before the first.")
        if (end - start).days > LONGEST:
            raise MoneyRefused(422, "Choose at most five years.")
        if start > today:
            raise MoneyRefused(422, "The first day is in the future.")
        first, last = start, end
        label = nice(first) if first == last else f"{nice(first)} to {nice(last)}"
        shown = min(last, today)
        s = first - (shown - first) - DAY
        before = (f"{nice(s)} to {nice(first - DAY)}" if s < first - DAY else nice(s), s, first - DAY)
    else:
        raise MoneyRefused(422, "Choose a period.")

    running = first <= today < last
    until = min(last, today) if first <= today else last
    if before and running and key != "dates":
        name, s, e = before
        same = min(e, s + (until - first))
        before = (f"{name}, to the same point" if same < e else name, s, same)
    return {"key": key, "label": label, "start": first, "end": until, "running": running,
            "terms": terms,
            "before": {"label": before[0], "start": before[1], "end": before[2]} if before else None}


# ---------- The figures ----------
def _ranked(rows: dict[str, float]) -> list[dict]:
    return [{"name": k, "amount": round(v, 2)}
            for k, v in sorted(rows.items(), key=lambda x: (-x[1], x[0])) if round(v, 2)]


async def figures(db: AsyncSession, school_id: str, start: date, end: date) -> dict:
    """Each entry counts on its own day. A payment cancelled later comes off on the
    day it was cancelled, so a period already reported never changes."""
    months: dict[str, list[float]] = {}

    def add(day: date, came: float = 0.0, went: float = 0.0) -> None:
        m = months.setdefault(f"{day:%Y-%m}", [0.0, 0.0])
        m[0] += came
        m[1] += went

    fees: dict[str, float] = {}
    taken_back = 0.0
    for day, method, total, back in (await db.execute(
            select(Payment.paid_at, Payment.method, func.sum(Payment.amount),
                   func.sum(case((Payment.amount < 0, Payment.amount), else_=0))).where(
                Payment.school_id == school_id, Payment.deleted_at.is_(None),
                Payment.method != PaymentMethod.CREDIT,     # only moves between a student's bills
                Payment.paid_at >= start, Payment.paid_at <= end)
            .group_by(Payment.paid_at, Payment.method))).all():
        name = METHODS.get(str(getattr(method, "value", method)), "Other")
        fees[name] = fees.get(name, 0.0) + float(total)
        taken_back -= float(back or 0)
        add(day, came=float(total))

    income: dict[str, float] = {}
    for day, source, total in (await db.execute(
            select(IncomeEntry.received_on, IncomeEntry.source, func.sum(IncomeEntry.amount)).where(
                IncomeEntry.school_id == school_id, IncomeEntry.deleted_at.is_(None),
                IncomeEntry.received_on >= start, IncomeEntry.received_on <= end)
            .group_by(IncomeEntry.received_on, IncomeEntry.source))).all():
        income[source] = income.get(source, 0.0) + float(total)
        add(day, came=float(total))

    names = {c.id: c.name for c in (await db.execute(select(ExpenseCategory).where(
        ExpenseCategory.school_id == school_id))).scalars()}
    spent: dict[str, float] = {}
    for day, cat, total in (await db.execute(
            select(Expense.spent_on, Expense.category_id, func.sum(Expense.amount)).where(
                Expense.school_id == school_id, Expense.deleted_at.is_(None),
                Expense.spent_on >= start, Expense.spent_on <= end)
            .group_by(Expense.spent_on, Expense.category_id))).all():
        name = names.get(cat, "Uncategorised")
        spent[name] = spent.get(name, 0.0) + float(total)
        add(day, went=float(total))

    salaries = 0.0              # the total only: what each person earns is private
    for day, total in (await db.execute(
            select(Payslip.paid_on, func.sum(Payslip.net)).where(
                Payslip.school_id == school_id, Payslip.deleted_at.is_(None),
                Payslip.paid.is_(True), Payslip.paid_on >= start, Payslip.paid_on <= end)
            .group_by(Payslip.paid_on))).all():
        salaries += float(total)
        add(day, went=float(total))

    money_in = round(sum(fees.values()) + sum(income.values()), 2)
    money_out = round(sum(spent.values()) + salaries, 2)
    return {
        "fees": round(sum(fees.values()), 2), "fees_by_method": _ranked(fees),
        "taken_back": round(taken_back, 2),
        "other_income": round(sum(income.values()), 2), "income_by_source": _ranked(income),
        "expenses": round(sum(spent.values()), 2), "expenses_by_category": _ranked(spent),
        "salaries": round(salaries, 2),
        "money_in": money_in, "money_out": money_out, "left": round(money_in - money_out, 2),
        "months": [{"month": m, "in": round(v[0], 2), "out": round(v[1], 2)}
                   for m, v in sorted(months.items())],
    }


async def _bills(db: AsyncSession, school_id: str, terms: list[str]) -> dict:
    """What was billed for these terms and has been paid on it, whenever it came."""
    paid = await paid_by_bill(db, school_id)
    billed = discount = got = owed = 0.0
    for i, amount, off in (await db.execute(select(
            Invoice.id, Invoice.amount, Invoice.discount).where(
                Invoice.school_id == school_id, Invoice.term_id.in_(terms),
                Invoice.deleted_at.is_(None)))).all():
        due, p = float(amount) - float(off), paid.get(i, 0.0)
        billed, discount = billed + float(amount), discount + float(off)
        got += min(p, due)
        owed += max(0.0, due - p)
    return {"billed": round(billed, 2), "discounts": round(discount, 2),
            "paid": round(got, 2), "owed": round(owed, 2)}


async def report(db: AsyncSession, school_id: str, key: str,
                 start: date | None = None, end: date | None = None) -> dict:
    p = await resolve(db, school_id, key, start, end)
    b = p["before"]
    then = await figures(db, school_id, b["start"], b["end"]) if b else None
    # a school new to Fiyox has no earlier figures; zeros would mislead
    nothing = b["label"] if b and not then["months"] else None
    return {
        "key": p["key"], "label": p["label"], "start": str(p["start"]), "end": str(p["end"]),
        "running": p["running"], **await figures(db, school_id, p["start"], p["end"]),
        "bills": await _bills(db, school_id, p["terms"]) if p["terms"] else None,
        "before": {"label": b["label"], "start": str(b["start"]), "end": str(b["end"]),
                   **then} if b and not nothing else None,
        "nothing_before": nothing,
    }


async def entries(db: AsyncSession, school_id: str, start: date, end: date) -> dict:
    """Every entry behind the totals, for the workbook. Salaries are left out."""
    from app.models.student import Student
    from app.services.payments import payment_kind
    from app.services.receipts import receipt_number
    what = {"payment": "Payment", "cancellation": "Cancelled payment", "refund": "Refund"}
    payments = [[p.paid_at, receipt_number(p) if p.receipt_no else "",
                 f"{st.first_name} {st.last_name}", st.admission_number, inv.invoice_number,
                 METHODS.get(str(getattr(p.method, "value", p.method)), "Other"), p.reference,
                 what.get(payment_kind(p), ""), p.amount]
                for p, inv, st in (await db.execute(select(Payment, Invoice, Student)
                    .join(Invoice, Invoice.id == Payment.invoice_id)
                    .join(Student, Student.id == Invoice.student_id).where(
                        Payment.school_id == school_id, Payment.deleted_at.is_(None),
                        Payment.method != PaymentMethod.CREDIT,
                        Payment.paid_at >= start, Payment.paid_at <= end)
                    .order_by(Payment.paid_at, Payment.created_at))).all()]
    income = [[i.received_on, i.source, i.description or "", i.method, i.amount]
              for i in (await db.execute(select(IncomeEntry).where(
                  IncomeEntry.school_id == school_id, IncomeEntry.deleted_at.is_(None),
                  IncomeEntry.received_on >= start, IncomeEntry.received_on <= end)
                  .order_by(IncomeEntry.received_on, IncomeEntry.created_at))).scalars()]
    names = {c.id: c.name for c in (await db.execute(select(ExpenseCategory).where(
        ExpenseCategory.school_id == school_id))).scalars()}
    expenses = [[e.spent_on, names.get(e.category_id, "Uncategorised"), e.description,
                 e.payee or "", e.method, e.amount]
                for e in (await db.execute(select(Expense).where(
                    Expense.school_id == school_id, Expense.deleted_at.is_(None),
                    Expense.spent_on >= start, Expense.spent_on <= end)
                    .order_by(Expense.spent_on, Expense.created_at))).scalars()]
    return {"payments": payments, "income": income, "expenses": expenses}
