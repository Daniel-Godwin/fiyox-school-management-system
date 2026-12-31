"""Public pilot requests from the landing page, and the owner's record of each
school from first contact to permanent use."""
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DbDep, require_roles
from app.models.demo import DemoRequest
from app.models.notifications import MessageStatus
from app.models.school import Role, School, User
from app.services import notify
from app.services.audit import record_audit
from app.services.payments import entered_day, nigeria_time

logger = logging.getLogger("fiyox")

router = APIRouter(prefix="/api/demo-requests", tags=["demo"])

OwnerOnly = Depends(require_roles(Role.SUPER_ADMIN))

DATES = ("contacted_on", "training_on", "training_done_on", "pilot_started_on",
         "pilot_ends_on", "terms_agreed_on", "permanent_on")


# The form is public, so anyone can type someone else's address into it. These
# limits stop it being used to flood a stranger's inbox or burn the email quota.
CONFIRM_EVERY = timedelta(hours=24)     # one confirmation per address
CONFIRM_MAX_PER_HOUR = 30               # across all addresses


def _safe_name(raw: str) -> str | None:
    """A typed-in name, fit to appear in an email we send — or None.

    Without this a stranger could put a web address or a sales pitch in the name
    field and have Fiyox deliver it to anybody.
    """
    name = " ".join(raw.split())
    # "Dr.Bello" is a name, not a web address — give the title its space back
    name = re.sub(r"\b(Dr|Mr|Mrs|Ms|St|Prof|Rev|Engr|Barr|Alh|Hon|Pst)\.(?=\w)", r"\1. ",
                  name, flags=re.IGNORECASE)
    # \u0300-\u036f are the tone marks and dots of Yoruba, Igbo and Hausa names
    if len(name) > 80 or not re.fullmatch(r"[^\W_][\w\s\u0300-\u036f.,'’&()-]*", name):
        return None
    if re.search(r"www|https?|\w\.\w{2,}|\d{5,}", name, re.IGNORECASE):
        return None
    return name


def confirmation_email(school_name: str, contact_name: str) -> tuple[str, str]:
    """Subject and body of the acknowledgement sent to the school."""
    who = _safe_name(contact_name)
    school = _safe_name(school_name) or "your school"
    return "We have received your Fiyox demo request", (
        f"{f'Dear {who}' if who else 'Hello'},\n\n"
        f"Thank you for your interest in Fiyox. We have received the demo "
        f"request for {school}.\n\n"
        f"We will contact you shortly to arrange a time that suits you. The "
        f"demo is free, and there is no obligation.\n\n"
        f"This is an automatic message, so please do not reply to it. If you "
        f"did not ask for a demo, you can ignore this email.\n\n"
        f"The Fiyox team\n"
        f"fiyox.app\n"
        f"Fiyox is a product of Kyshlox")


async def _send_confirmation(to: str, subject: str, body: str) -> None:
    status, _, error = await notify.get_email_provider().send_email(to, subject, body)
    if status == MessageStatus.FAILED:
        logger.warning("Demo confirmation email failed: %s", error)


class DemoRequestIn(BaseModel):
    school_name: str = Field(min_length=2, max_length=200)
    contact_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    message: str | None = Field(default=None, max_length=2000)


@router.post("", status_code=201)
async def create_demo_request(payload: DemoRequestIn, db: DbDep,
                              background: BackgroundTasks):
    """Public — anyone on the landing page can ask for a demo."""
    email = str(payload.email).strip().lower()
    now = datetime.now(timezone.utc)
    to_address = (await db.execute(select(func.count()).select_from(DemoRequest).where(
        DemoRequest.email == email,
        DemoRequest.created_at >= now - CONFIRM_EVERY))).scalar_one()
    last_hour = (await db.execute(select(func.count()).select_from(DemoRequest).where(
        DemoRequest.created_at >= now - timedelta(hours=1)))).scalar_one()

    req = DemoRequest(
        school_name=payload.school_name.strip(),
        contact_name=payload.contact_name.strip(),
        email=email,
        phone=(payload.phone or "").strip() or None,
        message=(payload.message or "").strip() or None)
    db.add(req)
    await db.commit()

    # The request is saved first and the email goes out after the response, so
    # a slow or failing mail service can never lose a school's request.
    confirm = (to_address == 0 and last_hour < CONFIRM_MAX_PER_HOUR
               and notify.get_email_provider().name != "mock")
    if confirm:
        background.add_task(_send_confirmation, email,
                            *confirmation_email(req.school_name, req.contact_name))
    return {"received": True,
            "confirmation_email": confirm,
            "note": "Thank you — we will be in touch shortly."}


def _today() -> date:
    return entered_day(datetime.now(timezone.utc))


def _row(r: DemoRequest) -> dict:
    return {
        "id": r.id, "school_name": r.school_name, "contact_name": r.contact_name,
        "email": r.email, "phone": r.phone, "message": r.message,
        "handled": r.handled, "created_at": nigeria_time(r.created_at),
        "stage": r.stage, "notes": r.notes, "checklist": r.checklist or [],
        "school_id": r.school_id, **{name: getattr(r, name) for name in DATES},
    }


async def _find(db: AsyncSession, request_id: str) -> DemoRequest:
    req = await db.get(DemoRequest, request_id)
    if not req or req.deleted_at:
        raise HTTPException(status_code=404, detail="Request not found")
    return req


@router.get("")
async def list_demo_requests(db: DbDep, owner: Annotated[User, OwnerOnly]):
    """Platform owner sees every demo request, newest first."""
    rows = (await db.execute(select(DemoRequest).where(
        DemoRequest.deleted_at.is_(None)))).scalars().all()
    rows.sort(key=lambda r: str(r.created_at), reverse=True)
    return [_row(r) for r in rows]


class SchoolIn(BaseModel):
    school_name: str = Field(min_length=2, max_length=200)
    contact_name: str = Field(min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)


@router.post("/add", status_code=201)
async def add_school(payload: SchoolIn, db: DbDep, owner: Annotated[User, OwnerOnly]):
    """A school the owner met another way. It gets no email."""
    req = DemoRequest(
        school_name=payload.school_name.strip(), contact_name=payload.contact_name.strip(),
        email=str(payload.email or "").strip().lower(),
        phone=(payload.phone or "").strip() or None, created_by=owner.id)
    db.add(req)
    await db.commit()
    return _row(req)


class ChecklistItem(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    done: bool = False


class ProgressIn(BaseModel):
    handled: bool = False
    contacted_on: date | None = None
    training_on: date | None = None
    training_done_on: date | None = None
    pilot_started_on: date | None = None
    pilot_ends_on: date | None = None
    terms_agreed_on: date | None = None
    permanent_on: date | None = None
    notes: str | None = Field(default=None, max_length=5000)
    checklist: list[ChecklistItem] = Field(default_factory=list, max_length=50)
    school_id: str | None = None


def _check(p: ProgressIn) -> None:
    def refuse(message: str):
        raise HTTPException(status_code=400, detail=message)

    for name, what in (("contacted_on", "first contact"), ("training_done_on", "finished training"),
                       ("terms_agreed_on", "agreement"), ("permanent_on", "permanent use")):
        day = getattr(p, name)
        if day and day > _today():
            refuse(f"The date of {what} is in the future.")
    if p.pilot_ends_on and not p.pilot_started_on:
        refuse("Add the day the pilot starts first.")
    if p.pilot_ends_on and p.pilot_ends_on < p.pilot_started_on:
        refuse("The pilot cannot end before it starts.")
    if p.permanent_on:
        if not p.pilot_started_on:
            refuse("A school becomes permanent after its pilot. Add the day the pilot started.")
        if not p.terms_agreed_on:
            refuse("Add the day the school agreed to Fiyox's terms first.")
        if p.permanent_on < p.pilot_started_on:
            refuse("Permanent use cannot start before the pilot.")


@router.put("/{request_id}/progress")
async def save_progress(request_id: str, payload: ProgressIn, db: DbDep,
                        owner: Annotated[User, OwnerOnly]):
    """How far the school has come, with the owner's notes and checklist."""
    req = await _find(db, request_id)
    _check(payload)
    if payload.school_id and payload.school_id != req.school_id:
        if not await db.get(School, payload.school_id):
            raise HTTPException(status_code=404, detail="School not found")
        other = (await db.execute(select(DemoRequest.school_name).where(
            DemoRequest.school_id == payload.school_id,
            DemoRequest.id != req.id))).scalar()
        if other:
            raise HTTPException(status_code=409,
                                detail=f"That Fiyox account is already linked to {other}.")
    for name in (*DATES, "school_id"):
        setattr(req, name, getattr(payload, name) or None)
    req.notes = (payload.notes or "").strip() or None
    req.checklist = [{"text": i.text.strip(), "done": i.done}
                     for i in payload.checklist if i.text.strip()]
    # nobody is trained or piloted without having been contacted
    req.handled = payload.handled or any(getattr(payload, name) for name in DATES)
    req.updated_by = owner.id
    await db.commit()
    return _row(req)


class DeleteIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


@router.post("/delete")
async def delete_requests(payload: DeleteIn, db: DbDep, owner: Annotated[User, OwnerOnly]):
    """Delete requests for good, with the contact details in them. An account
    the school already has in Fiyox is not touched."""
    rows = (await db.execute(select(DemoRequest).where(
        DemoRequest.id.in_(payload.ids)))).scalars().all()
    for r in rows:
        # the school's name only: the point is that the person's details go
        await record_audit(db, school_id=None, user_id=owner.id, action="delete",
                           table_name="demo_requests", record_id=r.id,
                           changes={"school": r.school_name, "stage": r.stage})
        await db.delete(r)
    await db.commit()
    return {"deleted": len(rows)}


@router.patch("/{request_id}")
async def mark_handled(request_id: str, db: DbDep,
                       owner: Annotated[User, OwnerOnly], handled: bool = True):
    """The quick button: contacted today, or put back as new."""
    req = await _find(db, request_id)
    if not handled and req.stage not in ("new", "contacted"):
        raise HTTPException(status_code=409, detail="This school is already further along.")
    if handled and not req.handled:
        req.contacted_on = _today()
    if not handled:
        req.contacted_on = None
    req.handled = handled
    await db.commit()
    return _row(req)
