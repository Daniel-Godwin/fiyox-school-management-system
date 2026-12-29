"""The day's money at a glance, for the proprietor and the principal."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import Role, School, User
from app.services.daily import day_figures
from app.services.payments import school_today

router = APIRouter(prefix="/api/daily", tags=["daily"])


@router.get("")
async def one_day(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.PROPRIETOR, Role.PRINCIPAL))],
    day: date | None = Query(None),
):
    school_id, today = tenant_scope(user), school_today()
    day = day or today
    if day > today:
        raise HTTPException(422, "That day has not come yet")
    school = await db.get(School, school_id)
    return {**await day_figures(db, school_id, day), "today": str(today),
            "school": school.name, "email_on": school.daily_summary_enabled}


class EmailIn(BaseModel):
    enabled: bool


@router.put("/email")
async def set_email(payload: EmailIn, db: DbDep,
                    user: Annotated[User, Depends(require_roles(Role.PROPRIETOR))]):
    school = await db.get(School, tenant_scope(user))
    school.daily_summary_enabled = payload.enabled
    await db.commit()
    return {"email_on": school.daily_summary_enabled}
