"""Requests waiting for a second person, and the decisions made on them."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.core.acting import actor_id
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.approvals import PAYMENT, Approval
from app.models.school import Role, School, User
from app.services import approvals
from app.services.fees import invoice_view
from app.services.notify import get_email_provider
from app.services.parent_notify import notify_payment_cancelled
from app.services.payments import MoneyRefused, naira
from app.services.receipts import person, site_address

router = APIRouter(prefix="/api/approvals", tags=["approvals"])

View = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN, Role.PRINCIPAL))
Ask = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))
Decide = Depends(require_roles(*approvals.DECIDERS))
Answer = Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN, *approvals.DECIDERS))


def _refused(e: MoneyRefused) -> HTTPException:
    return HTTPException(e.status, {"message": e.message, "code": e.code})


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.get("")
async def list_approvals(db: DbDep, user: Annotated[User, View]):
    """Everything waiting, then what was decided in the last 30 days."""
    school_id = tenant_scope(user)
    since = datetime.now(timezone.utc) - timedelta(days=30)
    rows = (await db.execute(select(Approval).where(
        Approval.school_id == school_id,
        or_(Approval.decision.is_(None), Approval.decided_at >= since))
        .order_by(Approval.created_at.desc()).limit(200))).scalars().all()
    held = await approvals.gather(db, list(rows))      # noqa: F841 (see gather)
    out = [await approvals.view(db, a, user, actor_id(user)) for a in rows]
    return {"waiting": [a for a in out if not a["decision"]][::-1],      # oldest first
            "decided": [a for a in out if a["decision"]]}


@router.get("/count")
async def count(db: DbDep, user: Annotated[User, View]):
    """How many are waiting for this person, for the number in the menu."""
    if user.role not in approvals.DECIDERS:
        return {"count": 0}
    n = (await db.execute(select(func.count()).select_from(Approval).where(
        Approval.school_id == tenant_scope(user), Approval.decision.is_(None),
        Approval.requested_by != actor_id(user)))).scalar()
    return {"count": n}


class PartIn(BaseModel):
    due: date
    amount: float | None = Field(default=None, ge=0, le=999_999_999)     # empty: the rest


class ScholarshipIn(BaseModel):
    percent: int | None = Field(default=None, ge=1, le=100)
    amount: float | None = Field(default=None, gt=0, le=999_999_999)
    ends_on: date
    this_term: bool = False         # also take it off this term's bill


class AskIn(BaseModel):
    kind: Literal["payment_cancel", "expense_cancel", "income_cancel", "discount", "payroll",
                  "extra_time", "scholarship"]
    record_id: str = Field(max_length=36)
    reason: str = Field(min_length=5, max_length=300)
    # a discount only: the bill's whole discount from now on; 0 removes it
    amount: float | None = Field(default=None, ge=0, le=999_999_999)
    # extra time only; none goes back to the school's dates
    dates: list[PartIn] = Field(default=[], max_length=12)
    scholarship: ScholarshipIn | None = None


_ASKS = {"payment_cancel": "cancel a payment of", "expense_cancel": "cancel an expense of",
         "income_cancel": "cancel other income of", "discount": "give a discount of",
         "payroll": "release a payroll of", "extra_time": "change the payment dates for"}



async def _tell(emails: list[str], subject: str, body: str) -> None:
    for email in emails:
        await get_email_provider().send_email(email, subject, body)


@router.post("", status_code=201)
async def ask(payload: AskIn, request: Request, db: DbDep, later: BackgroundTasks,
              user: Annotated[User, Ask]):
    school_id, actor = tenant_scope(user), actor_id(user)
    try:
        a = await approvals.ask(
            db, school_id=school_id, actor=actor, kind=payload.kind,
            record_id=payload.record_id, reason=payload.reason.strip(),
            amount=payload.amount, ip=_ip(request),
            dates=[(p.due, p.amount) for p in payload.dates],
            scholarship=payload.scholarship and payload.scholarship.model_dump())
    except MoneyRefused as e:
        raise _refused(e)
    await db.commit()
    out = await approvals.view(db, a, user, actor)
    school = await db.get(School, school_id)
    later.add_task(
        _tell, [u.email for u in await approvals.deciders(db, school_id, actor) if u.email],
        f"{school.name}: approval needed",
        f"{person(await db.get(User, actor))} asks to "
        + (f"give a scholarship of {out['label']} " if out["label"] else
           f"{_ASKS[a.kind]} {naira(a.amount)} ") +
        f"({out['about']}).\n\nReason: {a.reason}\n\nNothing changes until you decide: "
        f"{site_address()}/dashboard/approvals")
    return out


@router.post("/{approval_id}/approve")
async def approve(approval_id: str, request: Request, db: DbDep,
                  user: Annotated[User, Decide]):
    school_id, actor = tenant_scope(user), actor_id(user)
    try:
        a, changed = await approvals.approve(
            db, school_id=school_id, approval_id=approval_id, actor=actor, ip=_ip(request))
    except MoneyRefused as e:
        await db.rollback()
        raise _refused(e)
    await db.commit()
    if a.kind != PAYMENT:
        return await approvals.view(db, a, user, actor)
    # the parent was told the money arrived, so they are told it was cancelled
    bill = await invoice_view(db, changed)
    told = await notify_payment_cancelled(
        db, school_id=school_id, student_id=changed.student_id, amount=a.amount,
        balance=bill["balance"], invoice_number=changed.invoice_number,
        payment_id=a.record_id, created_by=actor)
    await db.commit()
    return {**await approvals.view(db, a, user, actor), "invoice": bill,
            "parent_notified": bool(told.get("notified"))}


class AnswerIn(BaseModel):
    note: str | None = Field(default=None, min_length=5, max_length=300)


@router.post("/{approval_id}/decline")
async def decline(approval_id: str, payload: AnswerIn, request: Request, db: DbDep,
                  user: Annotated[User, Answer]):
    """The principal or proprietor says no; whoever asked may take it back."""
    actor = actor_id(user)
    a = await db.get(Approval, approval_id)
    if user.role not in approvals.DECIDERS and (a is None or a.requested_by != actor):
        raise HTTPException(403, "Only the principal or proprietor can decide this")
    try:
        a = await approvals.refuse(
            db, school_id=tenant_scope(user), approval_id=approval_id, actor=actor,
            note=(payload.note or "").strip() or None, ip=_ip(request))
    except MoneyRefused as e:
        await db.rollback()
        raise _refused(e)
    await db.commit()
    return await approvals.view(db, a, user, actor)
