"""Online payment: connecting a school's account, paying, and watching over it."""
import json
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.core.acting import actor_id
from app.core.deps import CurrentUser, DbDep, require_roles, tenant_scope
from app.models.fees import Invoice, Payment
from app.models.online import PAID, STARTED, GatewayCheck, OnlinePayment
from app.models.school import Role, School, User
from app.models.student import Guardian, Student
from app.services import online, paystack
from app.services.audit import record_audit
from app.services.fees import paid_total
from app.services.payments import naira, school_today
from app.services.paystack import GatewayDown, GatewayRefused
from app.services.receipts import receipt_number

router = APIRouter(prefix="/api/online", tags=["online payments"])

View = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN, Role.PRINCIPAL))
Money = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))
Owner = Depends(require_roles(Role.SUPER_ADMIN))
TRY_LATER = HTTPException(503, "Paystack is not answering just now. Nothing is lost. "
                               "Try again in a few minutes.")


async def _own_bill(db, user: User, inv: Invoice) -> bool:
    """Is this the caller's own child, or the student themself?"""
    if user.role == Role.PARENT:
        return (await db.execute(select(Guardian.id).where(
            Guardian.parent_user_id == user.id,
            Guardian.student_id == inv.student_id))).first() is not None
    if user.role == Role.STUDENT:
        st = await db.get(Student, inv.student_id)
        return bool(st and st.user_id == user.id)
    return False


class PayIn(BaseModel):
    amount: float | None = Field(default=None, gt=0)


@router.post("/pay/{invoice_id}")
async def pay(invoice_id: str, db: DbDep, user: CurrentUser, payload: PayIn | None = None):
    """Open a Paystack checkout for all or part of what a bill still owes."""
    school_id = tenant_scope(user)
    inv = await db.get(Invoice, invoice_id)
    if not inv or inv.school_id != school_id or inv.deleted_at:
        raise HTTPException(404, "Invoice not found")
    if user.role not in (Role.SCHOOL_ADMIN, Role.BURSAR) and not await _own_bill(db, user, inv):
        raise HTTPException(403, "This is not your ward's invoice")

    school = await db.get(School, school_id)
    if not online.available(school):
        raise HTTPException(400, "Online payment is not enabled for this school. "
                                 "Please pay at the school bursary.")
    owed = round(inv.amount - inv.discount - await paid_total(db, inv.id), 2)
    if owed <= 0:
        raise HTTPException(400, "This invoice is fully paid")
    amount = round(payload.amount, 2) if payload and payload.amount else owed
    if amount > owed:
        raise HTTPException(422, f"Only {naira(owed)} is owed on this bill")
    if amount < min(online.MINIMUM, owed):
        raise HTTPException(422, f"The smallest online payment is {naira(online.MINIMUM)}")
    try:
        o = await online.start(db, school=school, inv=inv, user=user, amount=amount)
    except GatewayDown:
        raise TRY_LATER
    except GatewayRefused as e:
        raise HTTPException(502, f"Paystack could not start this payment: {e.message}")
    return {"authorization_url": o.checkout_url, "reference": o.reference, "amount": o.amount}


@router.post("/return/{reference}")
async def came_back(reference: str, db: DbDep, user: CurrentUser):
    """The parent is back from Paystack: did the money arrive?"""
    school_id = tenant_scope(user)
    o = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.reference == reference,
        OnlinePayment.school_id == school_id))).scalars().first()
    inv = await db.get(Invoice, o.invoice_id) if o and o.invoice_id else None
    if inv is None or not (o.started_by == user.id or await _own_bill(db, user, inv)):
        raise HTTPException(404, "Payment not found")
    try:
        o = await online.confirm(db, reference)
    except GatewayDown:
        return {"state": "waiting", "amount": o.amount}
    p = await db.get(Payment, o.payment_id) if o.payment_id else None
    return {
        "state": ("paid" if p else "waiting" if o.status in (STARTED, PAID) else "failed"),
        "amount": o.amount_paid or o.amount,
        "receipt_number": receipt_number(p) if p else None,
        "payment_id": p.id if p else None,
    }


@router.post("/webhook")
async def webhook(request: Request, db: DbDep):
    """Paystack's messages. Signed, and even then only a reason to go and ask."""
    raw = await request.body()
    if not paystack.verify_signature(raw, request.headers.get("x-paystack-signature"),
                                     request.headers.get("paystack-signature")):
        raise HTTPException(401, "Invalid signature")
    try:
        body = json.loads(raw)
        event, data = str(body["event"]), body.get("data")
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, "Unreadable message")
    try:
        return {"received": True, "did": await online.handle_event(db, event, data)}
    except (GatewayDown, GatewayRefused):
        raise TRY_LATER         # Paystack sends it again


# ---------- The school watches its own ----------
async def _row(db, o: OnlinePayment) -> dict:
    inv = await db.get(Invoice, o.invoice_id) if o.invoice_id else None
    st = await db.get(Student, inv.student_id) if inv else None
    p = await db.get(Payment, o.payment_id) if o.payment_id else None
    by = await db.get(User, o.handled_by) if o.handled_by else None
    return {
        "id": o.id, "reference": o.reference, "status": o.status, "mode": o.mode,
        "amount": o.amount_paid if o.amount_paid is not None else o.amount,
        "fee": o.fee, "channel": o.channel, "started_at": online._utc(o.created_at).isoformat(),
        "student": f"{st.first_name} {st.last_name}" if st else None,
        "invoice_number": inv.invoice_number if inv else None,
        "receipt_number": receipt_number(p) if p else None,
        "problem": o.problem,
        "handled": ({"by": f"{by.first_name} {by.last_name}" if by else "", "note": o.handled_note}
                    if o.handled_at else None),
    }


def _account(s: School) -> dict | None:
    return ({"name": s.paystack_name, "bank": s.paystack_bank, "last4": s.paystack_last4,
             "mode": s.paystack_mode, "bearer": s.paystack_bearer,
             "usable": online.connected(s)} if s.paystack_subaccount else None)


async def _last_check(db) -> dict | None:
    c = (await db.execute(select(GatewayCheck).where(
        GatewayCheck.mode == paystack.gateway_mode())
        .order_by(GatewayCheck.day.desc()))).scalars().first()
    return {"day": str(c.day), "transactions": c.transactions, "total": c.total,
            "problems": c.problems} if c else None


@router.get("")
async def school_view(db: DbDep, user: Annotated[User, View]):
    """What this school's parents paid online, and anything needing attention."""
    school_id = tenant_scope(user)
    school = await db.get(School, school_id)
    since = datetime.now(timezone.utc) - timedelta(days=30)
    rows = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.school_id == school_id,
        or_(OnlinePayment.created_at >= since,
            OnlinePayment.problem.is_not(None) & OnlinePayment.handled_at.is_(None)))
        .order_by(OnlinePayment.created_at.desc()).limit(200))).scalars().all()
    last = await _last_check(db)
    return {
        "account": _account(school), "enabled": school.online_payments_enabled,
        "mode": paystack.gateway_mode(),
        "last_compared": last["day"] if last else None,
        "payments": [await _row(db, o) for o in rows],
    }


async def _one(db, o_id: str, user: User) -> OnlinePayment:
    o = await db.get(OnlinePayment, o_id)
    # the owner sees only money that belongs to no school
    if o is None or o.school_id != user.school_id:
        raise HTTPException(404, "Payment not found")
    return o


@router.post("/{online_id}/check")
async def check_again(online_id: str, db: DbDep, user: Annotated[User, Money]):
    o = await _one(db, online_id, user)
    try:
        o = await online.confirm(db, o.reference)
    except GatewayDown:
        raise TRY_LATER
    return await _row(db, o)


class HandledIn(BaseModel):
    note: str = Field(min_length=5, max_length=300)


@router.post("/{online_id}/handled")
async def handled(online_id: str, payload: HandledIn, request: Request, db: DbDep,
                  user: Annotated[User, Money]):
    """Someone looked at the problem. What they did stays beside it."""
    o = await _one(db, online_id, user)
    if not o.problem or o.handled_at:
        raise HTTPException(409, "Nothing is waiting on this payment")
    o.handled_at, o.handled_by = datetime.now(timezone.utc), actor_id(user)
    o.handled_note = payload.note.strip()
    if o.school_id:
        await record_audit(
            db, school_id=o.school_id, user_id=actor_id(user), action="handle",
            table_name="online_payments", record_id=o.id,
            changes={"reference": {"old": None, "new": o.reference},
                     "problem": {"old": None, "new": o.problem},
                     "note": {"old": None, "new": o.handled_note}},
            ip_address=request.client.host if request.client else None)
    await db.commit()
    return await _row(db, o)


# ---------- The platform owner connects schools ----------
@router.get("/platform")
async def platform_view(db: DbDep, owner: Annotated[User, Owner]):
    schools = (await db.execute(select(School).where(
        School.deleted_at.is_(None)).order_by(School.name))).scalars().all()
    lost = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.school_id.is_(None), OnlinePayment.handled_at.is_(None))
        .order_by(OnlinePayment.created_at.desc()))).scalars().all()
    return {"mode": paystack.gateway_mode(), "last_check": await _last_check(db),
            "schools": [{"id": s.id, "name": s.name, "account": _account(s),
                         "enabled": s.online_payments_enabled} for s in schools],
            "unmatched": [await _row(db, o) for o in lost]}


class ConnectIn(BaseModel):
    code: str = Field(pattern=r"^\s*ACCT_[A-Za-z0-9]{6,40}\s*$")
    # who pays Paystack's own fee: the school, or Kyshlox
    bearer: str = Field(default="subaccount", pattern="^(subaccount|account)$")


async def _look_up(code: str) -> dict:
    if not paystack.gateway_configured():
        raise HTTPException(503, "Fiyox has no Paystack key yet. Add PAYSTACK_SECRET_KEY "
                                 "on the server first.")
    try:
        a = await paystack.fetch_subaccount(code.strip())
    except GatewayDown:
        raise TRY_LATER
    except GatewayRefused as e:
        raise HTTPException(404, f"Paystack does not know this account: {e.message}")
    if not a.get("active", True):
        raise HTTPException(409, "This account is switched off on Paystack")
    if (a.get("currency") or "NGN") != "NGN":
        raise HTTPException(409, "This account does not receive naira")
    return {"code": code.strip(),
            "name": str(a.get("account_name") or a.get("business_name") or "")[:200],
            "business": str(a.get("business_name") or "")[:200],
            "bank": str(a.get("settlement_bank") or "")[:120],
            "last4": str(a.get("account_number") or "")[-4:],
            # None when Paystack does not say
            "verified": a.get("is_verified"),
            "kyshlox_percent": float(a.get("percentage_charge") or 0),
            "mode": paystack.gateway_mode()}


@router.post("/platform/look-up")
async def look_up(payload: ConnectIn, owner: Annotated[User, Owner]):
    """Show whose account a code is, before trusting it with fees."""
    return await _look_up(payload.code)


async def _school(db, school_id: str) -> School:
    s = await db.get(School, school_id)
    if s is None or s.deleted_at:
        raise HTTPException(404, "School not found")
    return s


async def _log_account(db, request: Request, owner: User, s: School, old: str | None,
                       new: str | None) -> None:
    await record_audit(db, school_id=s.id, user_id=owner.id, action="connect" if new else "disconnect",
                       table_name="schools", record_id=s.id,
                       changes={"settlement account": {"old": old, "new": new}},
                       ip_address=request.client.host if request.client else None)


def _label(s: School) -> str | None:
    return (f"{s.paystack_name}, {s.paystack_bank}, ending {s.paystack_last4} ({s.paystack_mode})"
            if s.paystack_subaccount else None)


@router.post("/platform/{school_id}/connect")
async def connect(school_id: str, payload: ConnectIn, request: Request, db: DbDep,
                  owner: Annotated[User, Owner]):
    s = await _school(db, school_id)
    a = await _look_up(payload.code)
    other = (await db.execute(select(School).where(
        School.paystack_subaccount == a["code"], School.id != s.id,
        School.deleted_at.is_(None)))).scalars().first()
    if other:
        raise HTTPException(409, f"This account is already used by {other.name}")
    old = _label(s)
    s.paystack_subaccount, s.paystack_mode = a["code"], a["mode"]
    s.paystack_name, s.paystack_bank, s.paystack_last4 = a["name"], a["bank"], a["last4"]
    s.paystack_bearer = payload.bearer
    await _log_account(db, request, owner, s, old, _label(s))
    await db.commit()
    return _account(s)


@router.post("/platform/{school_id}/disconnect")
async def disconnect(school_id: str, request: Request, db: DbDep,
                     owner: Annotated[User, Owner]):
    s = await _school(db, school_id)
    old = _label(s)
    s.paystack_subaccount = s.paystack_mode = None
    s.paystack_name = s.paystack_bank = s.paystack_last4 = None
    s.online_payments_enabled = False
    await _log_account(db, request, owner, s, old, None)
    await db.commit()
    return {"disconnected": True}


@router.post("/platform/compare")
async def compare_now(db: DbDep, owner: Annotated[User, Owner]):
    """Compare yesterday and today with Paystack without waiting for the night."""
    if not paystack.gateway_configured():
        raise HTTPException(503, "Fiyox has no Paystack key yet")
    try:
        await online.sweep(db)
        await online.check_refunds(db)
        for n in (1, 0):
            await online.compare_day(db, school_today() - timedelta(days=n))
    except (GatewayDown, GatewayRefused):
        raise TRY_LATER
    return await _last_check(db)
