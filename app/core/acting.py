"""Who is really behind this request?

When the platform owner opens a school "as its admin", the session belongs to
the admin, so without this every entry would carry the admin's name. The token
names the owner; get_current_user puts it here for the rest of the request, and
money entries and the audit log use it.
"""
from contextvars import ContextVar

acting_owner: ContextVar[str | None] = ContextVar("acting_owner", default=None)


def actor_id(user) -> str:
    """The person to hold responsible: the owner when acting, else the user."""
    return acting_owner.get() or user.id
