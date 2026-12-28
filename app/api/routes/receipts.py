"""Is this receipt real? Open to anyone holding one, with no sign-in.

It confirms only what is already printed on the paper, and shortens the
student's surname, so a code found by chance reveals little.
"""
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.core.deps import DbDep
from app.models.fees import Invoice, Payment
from app.models.school import School
from app.models.student import Student
from app.services.payments import entered_day, refunded_total
from app.services.receipts import receipt_number, tidy_code

router = APIRouter(prefix="/api/receipts", tags=["receipts"])


@router.get("/{code}")
async def check_receipt(code: str, db: DbDep):
    code = tidy_code(code)
    p = (await db.execute(select(Payment).where(
        Payment.receipt_code == code))).scalars().first() if len(code) == 12 else None
    if p is None:
        raise HTTPException(404, "No receipt has this code. Check it and try again.")
    school = await db.get(School, p.school_id)
    if p.receipt_snapshot:
        name = p.receipt_snapshot["student_name"]
        school_name = p.receipt_snapshot["school"]["name"]
    else:
        inv = await db.get(Invoice, p.invoice_id)
        st = await db.get(Student, inv.student_id)
        name, school_name = f"{st.first_name} {st.last_name}", school.name
    first, _, last = name.partition(" ")
    return {
        "school": school_name, "receipt_number": receipt_number(p), "amount": p.amount,
        "paid_on": str(p.paid_at), "method": str(getattr(p.method, "value", p.method)),
        "student": f"{first} {last[:1]}." if last else first,
        "refunded": await refunded_total(db, p.id),
        "cancelled_on": str(entered_day(p.reversed_at)) if p.reversed_at else None,
    }
