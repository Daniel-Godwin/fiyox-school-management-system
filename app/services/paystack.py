"""Talking to Paystack. Nothing here touches the database.

GatewayDown means "we do not know yet": ask again later, and never treat it as
a payment that failed.
"""
import hashlib
import hmac
import time

import httpx

from app.core.config import settings

BASE = "https://api.paystack.co"


class GatewayDown(Exception):
    """Paystack could not be reached or had a fault of its own."""


class GatewayRefused(Exception):
    """Paystack answered, and the answer is no."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def gateway_configured() -> bool:
    return bool(settings.PAYSTACK_SECRET_KEY)


def gateway_mode() -> str | None:
    """"test" or "live", from the key itself."""
    key = settings.PAYSTACK_SECRET_KEY or ""
    return None if not key else "live" if key.startswith("sk_live_") else "test"


async def call(method: str, path: str, *, json: dict | None = None,
               params: dict | None = None) -> dict:
    """One request; returns the whole reply. Tests replace this function."""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.request(
                method, BASE + path, json=json, params=params,
                headers={"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"})
    except httpx.HTTPError as e:
        raise GatewayDown(type(e).__name__) from e
    if r.status_code >= 500 or r.status_code == 429:
        raise GatewayDown(f"HTTP {r.status_code}")
    try:
        body = r.json()
    except ValueError as e:
        raise GatewayDown("unreadable reply") from e
    if r.status_code >= 400 or not body.get("status"):
        raise GatewayRefused(r.status_code, str(body.get("message") or "refused")[:200])
    return body


async def start_transaction(*, email: str, amount_kobo: int, reference: str,
                            subaccount: str, bearer: str, metadata: dict,
                            callback_url: str | None) -> str:
    """Open a checkout whose money settles into the school's subaccount."""
    body = {"email": email, "amount": amount_kobo, "currency": "NGN",
            "reference": reference, "subaccount": subaccount, "bearer": bearer,
            "metadata": metadata}
    if callback_url:
        body["callback_url"] = callback_url
    return (await call("POST", "/transaction/initialize", json=body))["data"]["authorization_url"]


async def verify_transaction(reference: str) -> dict:
    return (await call("GET", f"/transaction/verify/{reference}"))["data"]


async def fetch_subaccount(code: str) -> dict:
    return (await call("GET", f"/subaccount/{code}"))["data"]


async def successful_transactions(start: str, end: str) -> list[dict]:
    """Every successful transaction created between two ISO times."""
    out: list[dict] = []
    for page in range(1, 201):
        rows = (await call("GET", "/transaction", params={
            "status": "success", "from": start, "to": end,
            "perPage": 100, "page": page})).get("data") or []
        out += rows
        if len(rows) < 100:
            return out
    raise GatewayRefused(0, "Too many transactions to compare in one day")


async def fetch_transaction(transaction_id: int | str) -> dict:
    return (await call("GET", f"/transaction/{transaction_id}"))["data"]


async def list_refunds(**params) -> list[dict]:
    """Refunds, by `transaction` (Paystack's id) or by `from` and `to` dates."""
    out: list[dict] = []
    for page in range(1, 101):
        rows = (await call("GET", "/refund", params={
            **params, "perPage": 100, "page": page})).get("data") or []
        out += rows
        if len(rows) < 100:
            return out
    raise GatewayRefused(0, "Too many refunds to check at once")


def refund_transaction(refund: dict) -> str:
    """The id of the transaction a refund belongs to; Paystack sends either the
    id alone or the whole transaction."""
    t = refund.get("transaction")
    return str((t.get("id") if isinstance(t, dict) else t) or "")


def verify_signature(raw_body: bytes, old: str | None, new: str | None = None) -> bool:
    """Did Paystack send this? Accepts either signature it uses:

    * Paystack-Signature: t=<seconds>,v1=<key id>:<hex>, made with the whsec_
      signing secret, and refused after five minutes;
    * X-Paystack-Signature: the older one, made with the secret key.
    """
    secret = settings.PAYSTACK_WEBHOOK_SECRET
    if new and secret:
        stamp, sent = "", []
        for part in new.split(","):
            k, _, v = part.strip().partition("=")
            if k == "t":
                stamp = v
            elif k == "v1":
                sent.append(v.partition(":")[2])
        if not stamp.isdigit() or abs(time.time() - int(stamp)) > 300:
            return False
        want = hmac.new(secret.encode(), stamp.encode() + b"." + raw_body,
                        hashlib.sha512).hexdigest()
        return any(hmac.compare_digest(want.encode(), s.encode()) for s in sent)
    if not old or not gateway_configured():
        return False
    want = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), raw_body,
                    hashlib.sha512).hexdigest()
    return hmac.compare_digest(want.encode(), old.encode())
