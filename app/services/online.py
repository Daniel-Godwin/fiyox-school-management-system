"""Online payment, from checkout to receipt.

One rule: money is recorded only after asking Paystack directly. A message from
Paystack, a parent coming back to the page and the regular sweep all lead to
confirm(), which asks, checks and records once, however many times it runs.

Whatever cannot be settled by itself becomes a `problem` that a person handles.
Money is never dropped in silence.
"""
import logging
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.fees import Invoice, Payment, PaymentMethod
from app.models.online import EXPIRED, FAILED, PAID, STARTED, GatewayCheck, OnlinePayment
from app.models.school import Role, School, User
from app.services import paystack
from app.services.fees import paid_total, record_payment
from app.services.notify import get_email_provider
from app.services.parent_notify import notify_payment_received, notify_refund
from app.services.payments import (
    entered_day, naira, refund_payment, refunded_total,
    school_day_bounds, school_today,
)
from app.services.paystack import GatewayDown, GatewayRefused
from app.services.receipts import receipt_number, site_address

logger = logging.getLogger("fiyox")

PREFIX = "PSK-"                      # every reference Fiyox gives Paystack
MINIMUM = 100                        # naira
REUSE = timedelta(minutes=30)        # an open checkout is offered again
GIVE_UP = timedelta(hours=72)        # how long Paystack itself keeps retrying


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def connected(school: School | None) -> bool:
    """May this school take money online right now? A test connection does not
    count once the live key is in place, nor the other way round."""
    return bool(school and school.paystack_subaccount
                and school.paystack_mode == paystack.gateway_mode())


def available(school: School | None) -> bool:
    return bool(connected(school) and school.online_payments_enabled)


async def start(db: AsyncSession, *, school: School, inv: Invoice, user: User,
                amount: float) -> OnlinePayment:
    """Open a checkout, or hand back the one already open for this amount."""
    now = datetime.now(timezone.utc)
    open_one = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.invoice_id == inv.id, OnlinePayment.status == STARTED,
        OnlinePayment.started_by == user.id, OnlinePayment.amount == amount,
        OnlinePayment.mode == paystack.gateway_mode(),
        OnlinePayment.subaccount == school.paystack_subaccount,
        OnlinePayment.checkout_url.is_not(None))
        .order_by(OnlinePayment.created_at.desc()))).scalars().first()
    if open_one and now - _utc(open_one.created_at) < REUSE:
        return open_one

    o = OnlinePayment(school_id=school.id, invoice_id=inv.id, started_by=user.id,
                      reference=f"{PREFIX}{inv.invoice_number}-{uuid.uuid4().hex[:10]}",
                      mode=paystack.gateway_mode(), amount=amount, status=STARTED,
                      subaccount=school.paystack_subaccount,
                      created_by=user.id)
    db.add(o)
    await db.commit()       # kept even if Paystack then answers badly
    try:
        o.checkout_url = await paystack.start_transaction(
            email=user.email, amount_kobo=int(round(amount * 100)),
            reference=o.reference, subaccount=school.paystack_subaccount,
            bearer=school.paystack_bearer,
            metadata={"invoice_id": inv.id, "school_id": school.id},
            callback_url=f"{site_address()}/dashboard/wards")
    except GatewayRefused:
        o.status = FAILED
        await db.commit()
        raise
    await db.commit()
    return o


def _flag(o: OnlinePayment, text: str) -> None:
    """Put it on the list of things to look at. A new problem reopens an old one."""
    if o.problem != text[:400]:
        o.problem = text[:400]
        o.handled_at = o.handled_by = o.handled_note = o.alerted_at = None


async def confirm(db: AsyncSession, reference: str) -> OnlinePayment | None:
    """Ask Paystack about one checkout and record the money if it was paid.
    Safe to repeat. Raises GatewayDown when there is no answer yet."""
    o = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.reference == reference).with_for_update()
        .execution_options(populate_existing=True))).scalars().first()
    if o is None or o.payment_id or not o.invoice_id:
        return o

    now = datetime.now(timezone.utc)
    old = now - _utc(o.created_at) > GIVE_UP
    try:
        t = await paystack.verify_transaction(reference)
    except GatewayRefused:
        # Paystack does not know it: the checkout page was never opened
        o.last_checked_at = now
        if old:
            o.status = EXPIRED
        await db.commit()
        return o

    o.last_checked_at = now
    o.channel = str(t.get("channel") or "")[:30] or None
    state = t.get("status")
    if state != "success":
        # "abandoned" only means not paid yet; the parent may still be there
        if state in ("failed", "reversed"):
            o.status = FAILED
        elif old:
            o.status = EXPIRED
        else:
            o.status = STARTED
        await db.commit()
        return o

    o.status = PAID
    o.amount_paid = round((t.get("amount") or 0) / 100, 2)
    o.fee = round((t.get("fees") or 0) / 100, 2)
    if t.get("currency") != "NGN":
        _flag(o, f"Paid in {t.get('currency')}, not naira. It is not on the bill.")
        await db.commit()
        return o
    if t.get("reference") != reference:
        _flag(o, "Paystack answered about a different payment. It is not on the bill.")
        await db.commit()
        return o
    if o.amount_paid != o.amount:
        _flag(o, f"The parent was asked for {naira(o.amount)} but Paystack took "
                 f"{naira(o.amount_paid)}. The bill shows what Paystack took.")

    sub = t.get("subaccount") if isinstance(t.get("subaccount"), dict) else {}
    if sub.get("subaccount_code") != o.subaccount:
        _flag(o, f"{naira(o.amount_paid)} did not go to this school's own account. It is on "
                 "the bill, but Kyshlox must send the money on.")

    inv = await db.get(Invoice, o.invoice_id)
    if inv is None or inv.deleted_at:
        _flag(o, f"{naira(o.amount_paid)} was paid for a bill that no longer exists.")
        await db.commit()
        return o
    owed = round(inv.amount - inv.discount - await paid_total(db, inv.id), 2)

    paid_at = _paid_day(t)
    res, err = await record_payment(        # commits, together with the above
        db, o.school_id, None, invoice_id=inv.id, method=PaymentMethod.PAYSTACK,
        reference=reference, amount=o.amount_paid, paid_at=paid_at, online=True,
        note="Paystack test payment. No real money moved." if o.mode == "test" else None)
    if err:
        _flag(o, f"{naira(o.amount_paid)} was paid but could not be put on the bill: {err}.")
        await db.commit()
        return o
    o.payment_id = res["payment_id"]
    if not res["duplicate"] and owed <= 0:
        _flag(o, f"The bill was already paid when this {naira(o.amount_paid)} arrived. "
                 "It is kept as credit. Refund it on Paystack if the parent asks.")
    elif not res["duplicate"] and o.amount_paid > owed:
        _flag(o, f"The bill owed only {naira(owed)} when this {naira(o.amount_paid)} arrived. "
                 f"The extra {naira(o.amount_paid - owed)} is kept as credit. Refund it on "
                 "Paystack if the parent asks.")
    await db.commit()

    if not res["duplicate"]:
        p = await db.get(Payment, o.payment_id)
        await notify_payment_received(
            db, school_id=o.school_id, student_id=inv.student_id, amount=o.amount_paid,
            balance=res["invoice"]["balance"], invoice_number=inv.invoice_number,
            payment_id=p.id, receipt=receipt_number(p))
        await db.commit()
    return o


def _paid_day(t: dict) -> date:
    try:
        when = datetime.fromisoformat(str(t.get("paid_at")).replace("Z", "+00:00"))
        return min(entered_day(when), school_today())
    except ValueError:
        return school_today()


async def unknown_money(db: AsyncSession, t: dict) -> OnlinePayment:
    """A successful Fiyox payment with no checkout on record. Keep it and ask a
    person; guessing which bill it belongs to would be worse."""
    meta = t.get("metadata") if isinstance(t.get("metadata"), dict) else {}
    school = await db.get(School, str(meta.get("school_id") or ""))
    amount = round((t.get("amount") or 0) / 100, 2)
    o = OnlinePayment(
        school_id=school.id if school else None, reference=str(t["reference"])[:80],
        mode=paystack.gateway_mode() or "test", amount=amount, amount_paid=amount,
        status=PAID, last_checked_at=datetime.now(timezone.utc))
    _flag(o, f"Paystack took {naira(amount)} but Fiyox has no record of the checkout. "
             "It is not on any bill.")
    db.add(o)
    try:
        await db.commit()
    except IntegrityError:      # the same message, twice at the same instant
        await db.rollback()
        return await _find(db, str(t["reference"])[:80])
    logger.error("Online payment %s matches no checkout", o.reference)
    return o


async def _find(db: AsyncSession, reference: str) -> OnlinePayment | None:
    return (await db.execute(select(OnlinePayment).where(
        OnlinePayment.reference == reference).with_for_update())).scalars().first()


async def handle_event(db: AsyncSession, event: str, data: dict) -> str:
    """One signed message from Paystack. Returns what was done with it."""
    if event == "charge.success":
        reference = str(data.get("reference") or "")
        # the same Paystack business may take money for other things
        if not reference.startswith(PREFIX):
            return "not ours"
        if await confirm(db, reference) is None:
            t = await paystack.verify_transaction(reference)     # never the message
            if t.get("status") == "success":
                await unknown_money(db, t)
        return "confirmed"

    if event.startswith("refund."):
        reference = str(data.get("transaction_reference") or "")
        o = await _find(db, reference)
        if o is None:
            return "not ours"
        amount = round(float(data.get("amount") or 0) / 100, 2)
        if event == "refund.failed":
            _flag(o, f"A refund of {naira(amount)} to the parent failed. "
                     "Open it on Paystack.")
            await db.commit()
        elif event == "refund.needs-attention":
            _flag(o, f"Paystack cannot finish a refund of {naira(amount)}: it needs the payer's "
                     "bank account number. Open the refund on Paystack.")
            await db.commit()
        elif event == "refund.processed":
            await _refunded(db, o, amount, data)
        return "refund"

    if event.startswith("charge.dispute."):
        t = data.get("transaction") if isinstance(data.get("transaction"), dict) else {}
        o = await _find(db, str(t.get("reference") or ""))
        if o is None:
            return "not ours"
        if event == "charge.dispute.resolve":
            _flag(o, f"The bank dispute is closed: {data.get('resolution') or 'no result given'}. "
                     "Check on Paystack whether the money was taken back.")
        else:
            due = str(data.get("dueAt") or data.get("due_at") or "")[:10]
            _flag(o, "The payer has disputed this payment with their bank. Answer it on "
                     f"Paystack{f' before {due}' if due else ' quickly'}, or the money may be "
                     "taken back.")
        await db.commit()
        return "dispute"
    return "ignored"


async def sync_refunds(db: AsyncSession, o: OnlinePayment) -> list[float] | None:
    """Bring the bill in line with the refunds Paystack lists for one payment.

    Paystack names a refund differently in its messages and in its list, so what
    counts is the total: only what Fiyox has not recorded yet is added, however
    the earlier part was recorded. Returns the amounts Paystack has processed,
    or None if it would not say. `o` must be locked by the caller."""
    try:
        t = await paystack.verify_transaction(o.reference)
        listed = await paystack.list_refunds(transaction=t["id"])
    except (GatewayRefused, KeyError) as e:
        logger.error("Refunds of %s could not be listed: %s", o.reference, e)
        return None
    done = [r for r in listed if r.get("status") == "processed"
            and paystack.refund_transaction(r) == str(t["id"])]
    amounts = [round(float(r.get("amount") or 0) / 100, 2) for r in done]
    for r, amount in zip(done, amounts):
        back = await refunded_total(db, o.payment_id) if o.payment_id else 0
        missing = round(sum(amounts) - back, 2)
        if missing > 0:
            await _record_refund(db, o, min(amount, missing), str(r.get("id")))
    return amounts


async def _refunded(db: AsyncSession, o: OnlinePayment, amount: float, data: dict) -> None:
    """Paystack's message says a refund went through."""
    listed = await sync_refunds(db, o)
    if listed is not None and amount in listed:
        return
    # its own list does not show it yet; the message is signed, so go by that
    named = data.get("refund_reference") or data.get("id")
    if not await _record_refund(db, o, amount, str(named or f"{o.reference}-{amount:.2f}")) \
            and not named and o.payment_id:
        _flag(o, f"Paystack reported a refund of {naira(amount)} twice. If it really was "
                 "refunded twice, the bill shows only one.")
        await db.commit()


async def _record_refund(db: AsyncSession, o: OnlinePayment, amount: float, key: str) -> bool:
    """Put one refund on the bill and tell the parent. False if already there."""
    p = await db.get(Payment, o.payment_id) if o.payment_id else None
    if p is None:
        _flag(o, f"{naira(amount)} was refunded, but the payment is not on any bill.")
        await db.commit()
        return False
    result = await refund_payment(db, p, amount=amount, key=key)
    if result is None:
        await db.commit()
        return False
    inv, entry = result
    given = round(-entry.amount, 2)
    if given != amount:
        _flag(o, f"Paystack refunded {naira(amount)}, more than the {naira(given)} "
                 "left of this payment.")
    await db.commit()
    balance = round(inv.amount - inv.discount - await paid_total(db, inv.id), 2)
    await notify_refund(db, school_id=o.school_id, student_id=inv.student_id,
                        amount=given, balance=balance,
                        invoice_number=inv.invoice_number, payment_id=p.id)
    await db.commit()
    return True


# ---------- Looking again, without being asked ----------
async def sweep(db: AsyncSession) -> int:
    """Checkouts still open: a message from Paystack may have been missed."""
    now = datetime.now(timezone.utc)
    rows = (await db.execute(select(OnlinePayment.reference, OnlinePayment.created_at,
                                    OnlinePayment.last_checked_at).where(
        OnlinePayment.mode == paystack.gateway_mode(),
        OnlinePayment.payment_id.is_(None), OnlinePayment.problem.is_(None),
        or_(OnlinePayment.status == STARTED, OnlinePayment.status == PAID))
        .order_by(OnlinePayment.created_at).limit(200))).all()
    done = 0
    for reference, created, checked in rows:
        age = now - _utc(created)
        if age < timedelta(minutes=5):
            continue            # still typing the card number
        wait = timedelta(minutes=5) if age < timedelta(hours=1) else timedelta(hours=1)
        if checked and now - _utc(checked) < wait:
            continue
        await confirm(db, reference)
        done += 1
    return done


async def check_refunds(db: AsyncSession) -> None:
    """Refunds of the last 45 days, in case a message never arrived. A refund
    can take weeks to go through, so one day is not enough."""
    today = school_today()
    for r in await paystack.list_refunds(**{
            "from": str(today - timedelta(days=45)), "to": str(today + timedelta(days=1))}):
        if r.get("status") != "processed":
            continue
        if (await db.execute(select(Payment.id).where(
                Payment.reference == f"REF-{r.get('id')}"))).first():
            continue
        t = await paystack.fetch_transaction(paystack.refund_transaction(r))
        o = await _find(db, str(t.get("reference") or ""))
        if o is not None and o.payment_id:
            await sync_refunds(db, o)
        await db.commit()           # let go of the row


async def compare_day(db: AsyncSession, day: date) -> GatewayCheck:
    """Set a day's Paystack list beside Fiyox's. Every difference is flagged."""
    start_at, end_at = school_day_bounds(day)
    listed = [t for t in await paystack.successful_transactions(
        start_at.isoformat(), end_at.isoformat())
        if str(t.get("reference") or "").startswith(PREFIX)]
    problems = 0
    for t in listed:
        o = await _find(db, t["reference"])
        if o is None:
            await unknown_money(db, t)
            problems += 1
            continue
        if not o.payment_id:
            o = await confirm(db, o.reference)
        elif o.amount_paid != round((t.get("amount") or 0) / 100, 2):
            _flag(o, f"Fiyox recorded {naira(o.amount_paid or 0)} but Paystack lists "
                     f"{naira((t.get('amount') or 0) / 100)}.")
            await db.commit()
        if o.problem and not o.handled_at:
            problems += 1

    seen = {t["reference"] for t in listed}
    ours = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.mode == paystack.gateway_mode(), OnlinePayment.status == PAID,
        OnlinePayment.created_at >= start_at, OnlinePayment.created_at < end_at))).scalars().all()
    for o in ours:
        if o.reference not in seen:
            t = await paystack.verify_transaction(o.reference)
            if t.get("status") == "reversed" and o.payment_id:
                back = await sync_refunds(db, o)
                if back and await refunded_total(db, o.payment_id) >= min(
                        sum(back), o.amount_paid or 0):
                    continue    # refunded, all or part, and the bill says so
            if t.get("status") != "success":
                _flag(o, f"Fiyox recorded this payment, but Paystack now says "
                         f"{t.get('status')}. Check it on Paystack.")
                problems += 1

    row = (await db.execute(select(GatewayCheck).where(
        GatewayCheck.day == day, GatewayCheck.mode == paystack.gateway_mode()))).scalars().first()
    if row is None:
        row = GatewayCheck(day=day, mode=paystack.gateway_mode(),
                           transactions=0, total=0, problems=0)
        db.add(row)
    row.transactions = len(listed)
    row.total = round(sum((t.get("amount") or 0) for t in listed) / 100, 2)
    row.problems = problems
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return row


async def alert(db: AsyncSession) -> int:
    """Email whoever must act on a problem, once per problem: the school's
    bursars, admins and proprietor, or the platform owner for money with no school."""
    rows = (await db.execute(select(OnlinePayment).where(
        OnlinePayment.problem.is_not(None), OnlinePayment.handled_at.is_(None),
        OnlinePayment.alerted_at.is_(None)).limit(50))).scalars().all()
    for o in rows:
        # marked first: a repeated email is worse than one missed, since the
        # problem stays on the Fees page until someone deals with it
        o.alerted_at = datetime.now(timezone.utc)
        text, reference, school_id = o.problem, o.reference, o.school_id
        await db.commit()
        roles = [Role.BURSAR, Role.SCHOOL_ADMIN, Role.PROPRIETOR] if school_id else [Role.SUPER_ADMIN]
        for email in (await db.execute(select(User.email).where(
                User.school_id == school_id, User.role.in_(roles),
                User.is_active.is_(True), User.deleted_at.is_(None)))).scalars().all():
            await get_email_provider().send_email(
                email, "Fiyox: an online payment needs attention",
                f"{text}\n\nReference: {reference}\n\nSign in to Fiyox and open "
                f"{'Fees, then Online payments' if school_id else 'Schools'}, deal with it, "
                "and write down what you did.")
    return len(rows)


async def housekeeping(db: AsyncSession) -> None:
    """Every few minutes: open checkouts, then any of the last 3 days that has
    not been compared yet (the server may have been asleep)."""
    if not paystack.gateway_configured():
        return
    await sweep(db)
    await alert(db)
    # from 1 am, when yesterday is over and settled
    if (datetime.now(timezone.utc) + timedelta(hours=1)).hour < 1:
        return
    days = [school_today() - timedelta(days=n) for n in (3, 2, 1)]
    done = set((await db.execute(select(GatewayCheck.day).where(
        GatewayCheck.day.in_(days), GatewayCheck.mode == paystack.gateway_mode()))).scalars())
    if set(days) - done:
        try:
            await check_refunds(db)
        except GatewayRefused as e:         # must not hold up the comparison
            logger.error("Refunds could not be checked: %s", e)
    for day in days:
        if day not in done:
            await compare_day(db, day)


async def run_forever(session_factory, every: float = 300) -> None:
    import asyncio
    while True:
        await asyncio.sleep(every)
        try:
            async with session_factory() as db:
                await housekeeping(db)
        except (GatewayDown, GatewayRefused) as e:
            logger.warning("Paystack check postponed: %s", e)
        except Exception:       # the loop must outlive any one fault
            logger.exception("Paystack check failed")
