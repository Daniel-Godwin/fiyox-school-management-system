"""The daily cash count: the bursar counts, someone else signs."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.acting import actor_id
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.fees import CashClosing, Payment, PaymentMethod
from app.models.school import Role, User
from app.services.audit import record_audit
from app.services.cash import closing_for, expected_cash, lock_school
from app.services.payments import school_today
from app.services.receipts import person

router = APIRouter(prefix="/api/fees/cash", tags=["cash"])

View = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN, Role.PRINCIPAL))
Count = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))
Sign = Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))
LOOK_BACK = 30


async def _out(db, c: CashClosing, viewer: User) -> dict:
    names = {i: person(await db.get(User, i)) for i in
             (c.created_by, c.signed_by, c.reopened_by) if i}
    return {
        "id": c.id, "day": str(c.day), "expected": c.expected, "counted": c.counted,
        "difference": round(c.counted - c.expected, 2), "entries": c.entries,
        "note": c.note, "closed_by": names.get(c.created_by),
        "signed_by": names.get(c.signed_by),
        "reopened": ({"by": names.get(c.reopened_by), "reason": c.reopen_reason}
                     if c.reopened_at else None),
        "can_sign": (c.signed_at is None and c.reopened_at is None
                     and viewer.role in (Role.SCHOOL_ADMIN, Role.PRINCIPAL)
                     and c.created_by != actor_id(viewer)),
    }


@router.get("")
async def cash_days(db: DbDep, user: Annotated[User, View]):
    """Recent counts, and the days that took cash but were never counted."""
    school_id = tenant_scope(user)
    today = school_today()
    since = today - timedelta(days=LOOK_BACK)
    rows = (await db.execute(select(CashClosing).where(
        CashClosing.school_id == school_id, CashClosing.day >= since)
        .order_by(CashClosing.day.desc(), CashClosing.created_at.desc()))).scalars().all()
    closed = {c.day for c in rows if c.reopened_at is None}
    days = (await db.execute(select(Payment.paid_at).where(
        Payment.school_id == school_id, Payment.method == PaymentMethod.CASH,
        Payment.deleted_at.is_(None), Payment.paid_at >= since,
        Payment.paid_at < today).distinct())).scalars().all()
    return {"closings": [await _out(db, c, user) for c in rows],
            "not_counted": [str(d) for d in sorted(set(days) - closed)]}


@router.get("/day")
async def cash_day(db: DbDep, user: Annotated[User, View], day: date = Query(...)):
    school_id = tenant_scope(user)
    c = await closing_for(db, school_id, day)
    expected, entries = await expected_cash(db, school_id, day)
    return {"day": str(day), "expected": expected, "entries": entries,
            "closing": await _out(db, c, user) if c else None}


class CloseIn(BaseModel):
    day: date
    counted: float = Field(ge=0, le=999_999_999)
    note: str | None = Field(default=None, max_length=300)


async def _log(db, request: Request, user: User, action: str, c: CashClosing,
               changes: dict) -> None:
    await record_audit(db, school_id=c.school_id, user_id=actor_id(user), action=action,
                       table_name="cash_closings", record_id=c.id,
                       changes={"day": {"old": None, "new": str(c.day)}, **changes},
                       ip_address=request.client.host if request.client else None)


@router.post("/close", status_code=201)
async def close_day(payload: CloseIn, request: Request, db: DbDep,
                    user: Annotated[User, Count]):
    """Record the cash counted for a day and lock that day's cash."""
    school_id = tenant_scope(user)
    if payload.day > school_today():
        raise HTTPException(422, "That day has not come yet")
    # no payment can slip in between adding up and closing
    await lock_school(db, school_id)
    if await closing_for(db, school_id, payload.day):
        raise HTTPException(409, "The cash for that day is already counted")
    expected, entries = await expected_cash(db, school_id, payload.day)
    counted = round(payload.counted, 2)
    note = (payload.note or "").strip() or None
    difference = round(counted - expected, 2)
    if difference and not note:
        raise HTTPException(422, f"The count is NGN {abs(difference):,.2f} "
                            f"{'more' if difference > 0 else 'less'} than recorded. "
                            "Say why before closing.")
    c = CashClosing(school_id=school_id, day=payload.day, expected=expected,
                    counted=counted, entries=entries, note=note,
                    created_by=actor_id(user))
    db.add(c)
    await db.flush()
    await _log(db, request, user, "create", c, {
        "expected": {"old": None, "new": expected},
        "counted": {"old": None, "new": counted},
        "difference": {"old": None, "new": difference},
        **({"note": {"old": None, "new": note}} if note else {})})
    await db.commit()
    return await _out(db, c, user)


async def _open_one(db, school_id: str, closing_id: str) -> CashClosing:
    c = (await db.execute(select(CashClosing).where(
        CashClosing.id == closing_id, CashClosing.school_id == school_id)
        .with_for_update())).scalars().first()
    if c is None:
        raise HTTPException(404, "Cash count not found")
    if c.reopened_at:
        raise HTTPException(409, "This day was reopened. Count it again first.")
    return c


@router.post("/{closing_id}/sign")
async def sign_day(closing_id: str, request: Request, db: DbDep,
                   user: Annotated[User, Sign]):
    c = await _open_one(db, tenant_scope(user), closing_id)
    if c.signed_at:
        raise HTTPException(409, "This day is already signed")
    if c.created_by == actor_id(user):
        raise HTTPException(403, "You counted this cash, so someone else must sign it")
    c.signed_by, c.signed_at = actor_id(user), datetime.now(timezone.utc)
    await _log(db, request, user, "sign", c, {
        "counted": {"old": None, "new": c.counted},
        "difference": {"old": None, "new": round(c.counted - c.expected, 2)}})
    await db.commit()
    return await _out(db, c, user)


class ReopenIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


@router.post("/{closing_id}/reopen")
async def reopen_day(
    closing_id: str, payload: ReopenIn, request: Request, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Unlock a day to put something right. The old count stays on record and
    the day must be counted again."""
    c = await _open_one(db, tenant_scope(user), closing_id)
    c.reopened_at, c.reopened_by = datetime.now(timezone.utc), actor_id(user)
    c.reopen_reason = payload.reason.strip()
    await _log(db, request, user, "reopen", c,
               {"reason": {"old": None, "new": c.reopen_reason}})
    await db.commit()
    return await _out(db, c, user)
