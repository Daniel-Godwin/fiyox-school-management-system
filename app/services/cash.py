"""Closing the day: the cash counted against the cash recorded.

Once a day is closed, cash can no longer be entered or cancelled under it, so
the figure that was signed is the figure that stays. Only cash is locked:
transfers and online payments have the bank's own record.
"""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fees import CashClosing, Payment, PaymentMethod
from app.models.school import School
from app.services.payments import MoneyRefused


async def lock_school(db: AsyncSession, school_id: str) -> None:
    """Payments and closings of one school take turns on this row."""
    await db.execute(select(School.id).where(School.id == school_id).with_for_update())


async def closing_for(db: AsyncSession, school_id: str, day: date) -> CashClosing | None:
    return (await db.execute(select(CashClosing).where(
        CashClosing.school_id == school_id, CashClosing.day == day,
        CashClosing.reopened_at.is_(None)))).scalars().first()


async def expected_cash(db: AsyncSession, school_id: str, day: date) -> tuple[float, int]:
    total, n = (await db.execute(select(func.sum(Payment.amount), func.count()).where(
        Payment.school_id == school_id, Payment.method == PaymentMethod.CASH,
        Payment.paid_at == day, Payment.deleted_at.is_(None)))).one()
    return round(float(total or 0), 2), n


async def refuse_if_closed(db: AsyncSession, school_id: str, method, day: date,
                           what: str) -> None:
    if str(getattr(method, "value", method)) != PaymentMethod.CASH.value:
        return
    if await closing_for(db, school_id, day):
        raise MoneyRefused(
            409, f"The cash for {day:%d %B %Y} is already counted and closed. {what}",
            "day_closed")
