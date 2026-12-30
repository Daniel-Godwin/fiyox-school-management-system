"""Scholarships: see them, and stop one. Asking goes through /api/approvals."""
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.routes.approvals import Decide, View, _ip, _refused
from app.core.acting import actor_id
from app.core.deps import DbDep, tenant_scope
from app.models.school import User
from app.services import scholarships
from app.services.payments import MoneyRefused

router = APIRouter(prefix="/api/scholarships", tags=["scholarships"])


class StopIn(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


@router.get("")
async def list_scholarships(db: DbDep, user: Annotated[User, View]):
    return await scholarships.listing(db, tenant_scope(user))


@router.post("/{scholarship_id}/stop")
async def stop_scholarship(scholarship_id: str, payload: StopIn, request: Request, db: DbDep,
                           user: Annotated[User, Decide]):
    """New bills are charged in full from now on. Bills already issued stay."""
    school_id = tenant_scope(user)
    try:
        await scholarships.stop(db, school_id=school_id, scholarship_id=scholarship_id,
                                actor=actor_id(user), reason=payload.reason.strip(),
                                ip=_ip(request))
    except MoneyRefused as e:
        raise _refused(e)
    await db.commit()
    return await scholarships.listing(db, school_id)
