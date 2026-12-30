"""When fees are due, and how late they are.

A school sets dates for a term as shares of the bill: 50% by one day, the rest by
another. A family given extra time has its own dates instead. Only the dates are
stored. What is overdue is worked out from the bill and its payments each time,
so a discount or a cancelled payment is always taken into account.
"""
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.academics import Term
from app.models.fees import Invoice, Payment
from app.services.payments import MoneyRefused, naira, school_today

MAX_PARTS = 6
AGES = ("not_due", "days_1_30", "days_31_60", "days_61_90", "over_90", "no_date")


def nice(d: date | str) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {d:%b %Y}"


def _steps(inv: Invoice, plan: list | None) -> tuple[str | None, float, list[tuple[date, float]]]:
    """(whose dates, paid before they began, [(day, total to have paid by then)])"""
    total = round(inv.amount - inv.discount, 2)
    if inv.agreement:
        before = running = inv.agreement["paid_before"]
        out = []
        for p in inv.agreement["parts"]:
            running = total if p["amount"] is None else min(total, running + p["amount"])
            out.append((date.fromisoformat(p["due"]), round(running, 2)))
        return "agreement", before, out
    if plan:
        share, out = 0, []
        for p in plan:
            share += p["percent"]
            out.append((date.fromisoformat(p["due"]), round(total * share / 100, 2)))
        return "school", 0.0, out
    if inv.due_date:            # given when the bill was issued; the term's dates replace it
        return "bill", 0.0, [(inv.due_date, total)]
    return None, 0.0, []


def position(inv: Invoice, plan: list | None, paid: float, today: date | None = None) -> dict:
    """Where one bill stands against its dates."""
    today = today or school_today()
    source, before, steps = _steps(inv, plan)
    parts, floor, shown_from = [], 0.0, before
    for day, by_then in steps:
        amount = round(by_then - shown_from, 2)
        left = round(max(0.0, by_then - max(paid, floor)), 2)
        shown_from = max(shown_from, by_then)
        floor = max(floor, by_then)
        if amount <= 0 and not left:
            continue            # a discount has covered it
        parts.append({"due": str(day), "amount": max(amount, left), "left": left,
                      "state": "paid" if not left else "overdue" if day < today else "coming"})
    late = [p for p in parts if p["state"] == "overdue"]
    coming = next((p for p in parts if p["state"] == "coming"), None)
    open_ = next((p for p in parts if p["left"]), None)
    return {
        "dates_from": source, "schedule": parts,
        "overdue": round(sum(p["left"] for p in late), 2),
        "days_overdue": ((today - date.fromisoformat(late[0]["due"])).days if late
                         else 0 if source else None),
        "oldest_due": open_["due"] if open_ else None,
        "next_due": coming["due"] if coming else None,
        "next_amount": coming["left"] if coming else 0.0,
    }


def ages(pos: dict, balance: float, today: date | None = None) -> dict[str, float]:
    """How old each naira still owed is."""
    today = today or school_today()
    out = dict.fromkeys(AGES, 0.0)
    if not pos["dates_from"]:
        out["no_date"] = balance
        return out
    for p in pos["schedule"]:
        late = (today - date.fromisoformat(p["due"])).days
        key = ("not_due" if late <= 0 else "days_1_30" if late <= 30 else
               "days_31_60" if late <= 60 else "days_61_90" if late <= 90 else "over_90")
        out[key] = round(out[key] + p["left"], 2)
    return out


# ---------- Reading many bills at once ----------
async def plans(db: AsyncSession, school_id: str) -> dict[str, list]:
    return {tid: plan for tid, plan in (await db.execute(select(
        Term.id, Term.fee_plan).where(Term.school_id == school_id))).all() if plan}


async def paid_by_bill(db: AsyncSession, school_id: str, *, term_id: str | None = None,
                       ids: list[str] | None = None) -> dict[str, float]:
    """bill id -> paid so far, for the school, one term or some bills. One trip."""
    stmt = select(Payment.invoice_id, func.sum(Payment.amount)).where(
        Payment.school_id == school_id, Payment.deleted_at.is_(None))
    if term_id:
        stmt = stmt.join(Invoice, Invoice.id == Payment.invoice_id).where(
            Invoice.term_id == term_id)
    if ids is not None:
        stmt = stmt.where(Payment.invoice_id.in_(ids))
    return {i: round(float(t or 0), 2) for i, t in (await db.execute(
        stmt.group_by(Payment.invoice_id))).all()}


async def overdue_in_term(db: AsyncSession, school_id: str, term_id: str) -> float:
    plan = (await plans(db, school_id)).get(term_id)
    paid = await paid_by_bill(db, school_id, term_id=term_id)
    bills = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id, Invoice.term_id == term_id,
        Invoice.deleted_at.is_(None)))).scalars().all()
    return round(sum(position(i, plan, paid.get(i.id, 0.0))["overdue"] for i in bills), 2)


# ---------- Checking what a person typed ----------
def _in_order(days: list[date]) -> None:
    if len(days) > MAX_PARTS:
        raise MoneyRefused(422, f"Use at most {MAX_PARTS} dates.")
    if any(b <= a for a, b in zip(days, days[1:])):
        raise MoneyRefused(422, "Put the dates in order, each one later than the last.")
    if any(abs((d - school_today()).days) > 730 for d in days):
        raise MoneyRefused(422, "One of the dates is more than two years away. Check the year.")


def check_plan(parts: list[tuple[date, int]]) -> list[dict]:
    _in_order([d for d, _ in parts])
    if parts and sum(p for _, p in parts) != 100:
        raise MoneyRefused(422, "The shares must add up to 100%.")
    return [{"due": str(d), "percent": p} for d, p in parts]


def check_agreement(inv: Invoice, paid: float, parts: list[tuple[date, float | None]]) -> dict:
    """Dates for one family. The last part is whatever is left on the bill."""
    left = round(inv.amount - inv.discount - paid, 2)
    if left <= 0:
        raise MoneyRefused(409, "Nothing is owed on this bill.")
    days = [d for d, _ in parts]
    _in_order(days)
    if days[0] < school_today():
        raise MoneyRefused(422, "Extra time must end today or later.")
    if days[-1] > school_today() + timedelta(days=366):
        raise MoneyRefused(422, "Extra time can be at most one year.")
    amounts = [round(a or 0, 2) for _, a in parts[:-1]]
    if any(a <= 0 for a in amounts):
        raise MoneyRefused(422, "Enter an amount for each date before the last.")
    if sum(amounts) >= left:
        raise MoneyRefused(422, f"Only {naira(left)} is owed, so the last date would have "
                                "nothing left to pay.")
    return {"paid_before": round(paid, 2),
            "parts": [{"due": str(d), "amount": a} for d, a in zip(days, [*amounts, None])]}


# ---------- In words ----------
def plan_words(plan: list | None) -> str:
    return ", ".join(f"{p['percent']}% by {nice(p['due'])}" for p in plan or []) or "no dates"


def agreement_words(a: dict | None) -> str:
    if not a:
        return "the school's own dates"
    only = len(a["parts"]) == 1
    return ", ".join(
        f"{'all of it' if only else 'the rest' if p['amount'] is None else naira(p['amount'])}"
        f" by {nice(p['due'])}" for p in a["parts"])


def position_words(pos: dict) -> str:
    """For a message to a parent; empty when the school has set no dates."""
    said = []
    if pos["overdue"]:
        said.append(f"{naira(pos['overdue'])} was due by {nice(pos['oldest_due'])}.")
    if pos["next_due"]:
        said.append(f"{naira(pos['next_amount'])} is due by {nice(pos['next_due'])}.")
    return " ".join(said)
