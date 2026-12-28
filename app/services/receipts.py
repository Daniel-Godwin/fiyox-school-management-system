"""Receipts as evidence.

Each payment gets the school's next receipt number, so a missing one is
noticed; a code anyone can check on fiyox.app; and a copy of the bill as it
stood at that moment, so a reprint next year says what the first one said.
"""
import secrets

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.fees import Invoice, Payment
from app.models.school import Role, School, User
from app.models.student import Student

# no 0/O, 1/I/L or U: easy to read off paper and type
ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(12))


def tidy_code(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch in ALPHABET)[:16]


def show_code(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


def receipt_number(p: Payment) -> str:
    return f"RCT-{p.receipt_no:06d}" if p.receipt_no else f"RCP-{p.reference}"


def site_address() -> str:
    # printed on paper for years, so never a preview or old address
    origin = (settings.FRONTEND_ORIGIN or "").split(",")[0].strip().rstrip("/")
    if settings.ENV == "prod" or not origin or origin == "*":
        origin = "https://fiyox.app"
    return origin


def check_url(code: str) -> str:
    return f"{site_address()}/receipt/{code}"


async def next_receipt_no(db: AsyncSession, school_id: str) -> int:
    """The school's next number. The row stays locked until the payment is
    saved, so numbers never repeat, and a refused payment leaves no gap."""
    return (await db.execute(update(School).where(School.id == school_id)
            .values(receipt_count=School.receipt_count + 1)
            .returning(School.receipt_count)
            .execution_options(synchronize_session=False))).scalar_one()


def person(u: User | None) -> str | None:
    if u is None:
        return None
    return "Fiyox support" if u.role == Role.SUPER_ADMIN else f"{u.first_name} {u.last_name}"


async def snapshot(db: AsyncSession, p: Payment, inv: Invoice, paid: float) -> dict:
    from app.services.fees import invoice_breakdown
    school = await db.get(School, inv.school_id)
    st = await db.get(Student, inv.student_id)
    receiver = await db.get(User, p.received_by) if p.received_by else None
    return {
        "school": {"name": school.name, "address": school.address, "state": school.state},
        "student_name": f"{st.first_name} {st.last_name}",
        "admission_number": st.admission_number,
        "invoice_number": inv.invoice_number,
        "invoice": {"amount": inv.amount, "discount": inv.discount,
                    "paid": round(paid, 2),
                    "balance": round(inv.amount - inv.discount - paid, 2),
                    "status": str(getattr(inv.status, "value", inv.status))},
        "items": await invoice_breakdown(db, inv),
        "received_by": person(receiver),
    }
