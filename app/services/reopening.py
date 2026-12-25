"""Undo closing a school, for as long as its records have not been deleted.

Closing retires every live account and stamps it with the same moment as the
school. That stamp is how reopening knows which accounts to bring back: one the
school had already deleted itself carries an earlier date and stays deleted, and
one it had only deactivated comes back deactivated.
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, School, User
from app.services.audit import record_audit


class ReopenError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


async def reopen_school(
    db: AsyncSession, *, school_id: str, owner_id: str, ip_address: str | None,
) -> dict:
    # the same lock as deletion takes, so the two can never overlap
    school = (await db.execute(select(School).where(
        School.id == school_id).with_for_update())).scalars().first()
    if not school:
        raise ReopenError(404, "School not found. Its records may already be deleted.")
    if school.deleted_at is None:
        raise ReopenError(409, "This school is already open.")

    closing = (await db.execute(select(AuditLog).where(
        AuditLog.school_id == school_id, AuditLog.action == "offboard",
    ).order_by(AuditLog.created_at.desc()).limit(1))).scalars().first()
    noted = (closing.changes or {}).get("already_inactive") if closing else None
    inactive_before = set((noted or {}).get("old") or [])

    retired = (await db.execute(select(User).where(
        User.school_id == school_id,
        User.deleted_at == school.deleted_at))).scalars().all()

    restored, still_inactive, email_taken = 0, 0, []
    for u in retired:
        # one email is one account: closing freed the address, and it may since
        # have been given to somebody in another school
        taken = (await db.execute(select(User.id).where(
            func.lower(User.email) == u.email.lower(), User.id != u.id,
            User.deleted_at.is_(None)).limit(1))).first()
        if taken:
            email_taken.append({"name": f"{u.first_name} {u.last_name}", "email": u.email})
            continue
        u.deleted_at = None
        if u.id in inactive_before:
            still_inactive += 1
        else:
            u.is_active = True
            restored += 1

    closed_at = school.deleted_at.isoformat()
    school.deleted_at = None
    await record_audit(
        db, school_id=school_id, user_id=owner_id, action="reopen",
        table_name="schools", record_id=school_id,
        changes={"closed_at": {"old": closed_at, "new": None},
                 "accounts_restored": {"old": 0, "new": restored},
                 "accounts_left_out": {"old": 0, "new": len(email_taken)}},
        ip_address=ip_address)
    await db.commit()
    return {"id": school_id, "name": school.name, "accounts_restored": restored,
            "accounts_still_inactive": still_inactive, "email_taken": email_taken,
            # schools closed before this was recorded: the owner should look
            "check_accounts": noted is None}
