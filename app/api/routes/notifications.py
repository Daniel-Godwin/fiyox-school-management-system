"""Notification endpoints.

- POST /api/notifications/announcements/{id}/send — SMS an announcement to its
  target group (recipients = active users of that role with a phone number).
- POST /api/notifications/fee-reminders — SMS the guardians of every student
  with an outstanding balance for a term.
- GET  /api/notifications/logs — the delivery trail.
"""
from datetime import datetime, timedelta
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, delete
from pydantic import BaseModel
from app.core.config import settings
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import School, User, Role
from app.models.communication import Announcement
from app.models.fees import Invoice
from app.models.notifications import MessageLog, MessagePurpose, MessageStatus
from app.schemas import FeeReminderIn, MessageLogOut
from app.models.academics import Term
from app.services.due import paid_by_bill, position, position_words
from app.services.notify import (
    send_sms_and_log, recipients_for_target, guardians_of, student_name,
    get_provider, normalize_msisdn,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.post("/announcements/{announcement_id}/send")
async def send_announcement(
    announcement_id: str, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    ann = await db.get(Announcement, announcement_id)
    if not ann or ann.school_id != school_id:
        raise HTTPException(status_code=404, detail="Announcement not found")
    if ann.published_at is None:
        raise HTTPException(status_code=400, detail="Publish the announcement before sending")

    school = await db.get(School, school_id)
    recipients = await recipients_for_target(db, school_id, ann.target)
    body = f"{school.name}: {ann.title} — {ann.message}"

    sent = 0
    for r in recipients:
        await send_sms_and_log(
            db, school_id=school_id, to=r.phone, body=body,
            purpose=MessagePurpose.ANNOUNCEMENT, recipient_user_id=r.id,
            related_id=ann.id, created_by=user.id)
        sent += 1
    await db.commit()
    return {"announcement_id": ann.id, "target": ann.target, "recipients": sent}


@router.post("/fee-reminders")
async def send_fee_reminders(
    payload: FeeReminderIn, db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))],
):
    school_id = tenant_scope(user)
    school = await db.get(School, school_id)

    invoices = (await db.execute(select(Invoice).where(
        Invoice.school_id == school_id,
        Invoice.term_id == payload.term_id,
        Invoice.deleted_at.is_(None)))).scalars().all()

    term = await db.get(Term, payload.term_id)
    plan = term.fee_plan if term and term.school_id == school_id else None
    paid_on = await paid_by_bill(db, school_id, term_id=payload.term_id)
    reminded_students = 0
    messages = 0
    for inv in invoices:
        paid = paid_on.get(inv.id, 0.0)
        balance = round(inv.amount - inv.discount - paid, 2)
        if balance <= 0:
            continue
        parents = await guardians_of(db, school_id, inv.student_id)
        if not parents:
            continue
        name = await student_name(db, inv.student_id)
        body = (f"{school.name}: Fee reminder for {name} "
                f"(invoice {inv.invoice_number}). Outstanding balance: "
                f"NGN {balance:,.2f}. "
                f"{position_words(position(inv, plan, paid)) or 'Kindly complete payment.'}")
        for p in parents:
            await send_sms_and_log(
                db, school_id=school_id, to=p.phone, body=body,
                purpose=MessagePurpose.FEE_REMINDER, recipient_user_id=p.id,
                related_id=inv.id, created_by=user.id)
            messages += 1
        reminded_students += 1

    await db.commit()
    return {"students_with_debt_reminded": reminded_students, "messages": messages}


@router.get("/logs", response_model=list[MessageLogOut])
async def delivery_logs(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.BURSAR, Role.SCHOOL_ADMIN))],
    purpose: MessagePurpose | None = Query(None),
    limit: int = Query(50, le=200),
):
    school_id = tenant_scope(user)
    stmt = select(MessageLog).where(MessageLog.school_id == school_id)
    if purpose:
        stmt = stmt.where(MessageLog.purpose == purpose)
    stmt = stmt.order_by(MessageLog.created_at.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


@router.delete("/logs")
async def clear_delivery_logs(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
    status: MessageStatus | None = Query(None, description="only clear logs with this status"),
    older_than_days: int | None = Query(None, ge=1, description="only clear logs older than N days"),
):
    """Clear the delivery log. Admin-only. By default clears the whole log for
    the school; narrow it with ?status= or ?older_than_days=. This removes only
    the message-delivery trail — it never touches results, fees or any records.
    """
    school_id = tenant_scope(user)
    stmt = delete(MessageLog).where(MessageLog.school_id == school_id)
    if status:
        stmt = stmt.where(MessageLog.status == status)
    if older_than_days:
        cutoff = datetime.utcnow() - timedelta(days=older_than_days)
        stmt = stmt.where(MessageLog.created_at < cutoff)
    res = await db.execute(stmt)
    await db.commit()
    return {"deleted": res.rowcount or 0}


@router.get("/status")
async def notification_status(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.BURSAR))],
):
    """Is SMS actually going out, or only being logged?

    Without this a school cannot tell the difference between 'messages sent' and
    'messages pretended', which is exactly the sort of thing you discover on the
    day fees are due.
    """
    from app.services.notify import get_provider, get_email_provider, sms_state
    from app.services.paystack import gateway_configured
    provider = get_provider()
    live, sms_message = await sms_state(db)
    email_provider = get_email_provider()
    email_live = email_provider.name != "mock"
    return {
        "sms": {
            "provider": provider.name,
            "live": live,
            "message": sms_message,
            "sender_id": settings.TERMII_SENDER_ID if live else None,
        },
        "email": {
            "provider": email_provider.name,
            "live": email_live,
            "message": (f"Email is being delivered via {email_provider.name}."
                        if email_live else
                        "Email is in preview mode: codes are composed and logged, "
                        "but not delivered. Set RESEND_API_KEY (recommended) or the "
                        "SMTP_* values to go live."),
            "sender": (settings.RESEND_FROM if email_provider.name == "resend"
                       else (settings.SMTP_FROM or settings.SMTP_USER)) if email_live else None,
        },
        "online_payments": {
            "live": gateway_configured(),
            "message": ("Parents can pay online with Paystack."
                        if gateway_configured() else
                        "Online payments are off — parents are asked to pay at the "
                        "bursary. Set PAYSTACK_SECRET_KEY to enable."),
        },
    }


class TestSmsIn(BaseModel):
    phone: str


@router.post("/test-sms")
async def send_test_sms(
    payload: TestSmsIn, db: DbDep,
    admin: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN))],
):
    """Send a single real SMS so an admin can confirm Termii is working.

    This is the difference between 'I pasted the key' and 'I watched a message
    arrive on my phone'. It reports back exactly what the provider said, so a
    failure (bad key, unregistered sender ID, no credit) is diagnosable instead
    of silent.
    """
    school_id = tenant_scope(admin)
    provider = get_provider()

    log = await send_sms_and_log(
        db, school_id=school_id, to=payload.phone,
        body="Fiyox test message: your school's SMS is set up correctly.",
        purpose=MessagePurpose.ANNOUNCEMENT, created_by=admin.id)
    await db.commit()

    delivered = log.status.value if hasattr(log.status, "value") else str(log.status)
    return {
        "provider": provider.name,
        "endpoint": (settings.TERMII_BASE_URL if provider.name == "termii" else None),
        "sender_id": (settings.TERMII_SENDER_ID if provider.name == "termii" else None),
        "channel": (settings.TERMII_CHANNEL if provider.name == "termii" else None),
        "sent_to": normalize_msisdn(payload.phone),
        "status": delivered,
        "ok": delivered in ("sent", "mock"),
        "error": log.error,
        "note": ("Live SMS is not configured — this was logged only, not "
                 "delivered. Set TERMII_API_KEY to send real messages."
                 if provider.name == "mock" else
                 "If this reached the phone, SMS is live. If not, check the "
                 "error above — usually the sender ID isn't approved yet, or "
                 "the account is out of credit."),
    }
