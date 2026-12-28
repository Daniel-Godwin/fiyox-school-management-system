"""Audit-trail endpoints (school admin, and the principal without payroll)."""
from datetime import date
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from app.core.deps import DbDep, require_roles, tenant_scope
from app.models.school import User, Role
from app.models.audit import AuditLog
from app.services.activity import PRIVATE_FROM_PRINCIPAL, activity
from app.services.payments import school_day_bounds

router = APIRouter(prefix="/api/audit-logs", tags=["audit"])


@router.get("")
async def list_audit_logs(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    limit: int = Query(50, le=200),
    table_name: str | None = Query(None),
):
    school_id = tenant_scope(user)
    stmt = select(AuditLog).where(AuditLog.school_id == school_id)
    if user.role == Role.PRINCIPAL:
        stmt = stmt.where(AuditLog.table_name.not_in(PRIVATE_FROM_PRINCIPAL))
    if table_name:
        stmt = stmt.where(AuditLog.table_name == table_name)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return [{"action": r.action, "table": r.table_name, "record_id": r.record_id,
             "changes": r.changes, "user_id": r.user_id, "ip": r.ip_address,
             "at": r.created_at.isoformat()} for r in rows]


@router.get("/activity")
async def list_activity(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
    area: Literal["money", "payroll", "results", "people", "school"] | None = Query(None),
    user_id: str | None = Query(None, description="only what this person did"),
    start: date | None = Query(None), end: date | None = Query(None),
    before: str | None = Query(None, description="id of the last entry already shown"),
    limit: int = Query(100, ge=1, le=200),
):
    """Who did what, in plain words, newest first."""
    return await activity(
        db, tenant_scope(user), viewer=user, area=area, user_id=user_id,
        start=school_day_bounds(start)[0] if start else None,
        end=school_day_bounds(end)[1] if end else None, before=before, limit=limit)


@router.get("/people")
async def people_in_log(
    db: DbDep,
    user: Annotated[User, Depends(require_roles(Role.SCHOOL_ADMIN, Role.PRINCIPAL))],
):
    """Everyone who appears in the log, for the filter."""
    school_id = tenant_scope(user)
    ids = (await db.execute(select(AuditLog.user_id).where(
        AuditLog.school_id == school_id, AuditLog.user_id.is_not(None))
        .distinct())).scalars().all()
    rows = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
    return sorted(({"id": u.id, "name": "Fiyox support" if u.role == Role.SUPER_ADMIN
                    else f"{u.first_name} {u.last_name}"} for u in rows),
                  key=lambda x: x["name"])
