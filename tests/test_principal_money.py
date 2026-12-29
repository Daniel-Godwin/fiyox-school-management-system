"""The principal oversees fees and finance: sees everything but salaries, changes nothing."""
from app.core.security import hash_password
from app.models.school import Role, User
from tests.conftest import headers


async def test_principal_sees_but_cannot_change(ctx):
    client, ids = ctx
    async with ids["session_factory"]() as db:
        db.add(User(school_id=ids["school_id"], email="head@gss-ikeja.ng", role=Role.PRINCIPAL,
                    hashed_password=hash_password("head12345"), first_name="G", last_name="D"))
        await db.commit()
    admin = await headers(client, "admin@gss-ikeja.ng", "admin123")
    head = await headers(client, "head@gss-ikeja.ng", "head12345")
    term = ids["term_id"]
    cat = (await client.post("/api/fees/categories", headers=admin, json={"name": "School Fees"})).json()
    ec = (await client.post("/api/finance/expense-categories", headers=admin, json={"name": "Repairs"})).json()
    spent = {"spent_on": "2026-01-10", "description": "Fans", "amount": 35000, "method": "cash"}
    exp = (await client.post("/api/finance/expenses", headers=admin, json=spent)).json()

    for path in ("/api/fees/categories", f"/api/fees/structures?term_id={term}",
                 f"/api/fees/summary?term_id={term}", f"/api/fees/invoices?term_id={term}",
                 "/api/fees/debtors", "/api/fees/reconciliation?date=2026-01-10",
                 "/api/finance/overview", "/api/finance/expenses", "/api/finance/income",
                 "/api/finance/expense-categories"):
        assert (await client.get(path, headers=head)).status_code == 200, path

    # what each person earns is not part of it
    for path in ("/api/finance/salaries", "/api/finance/payroll"):
        assert (await client.get(path, headers=head)).status_code == 403, path

    refused = [
        ("POST", "/api/fees/categories", {"name": "X"}),
        ("PATCH", f"/api/fees/categories/{cat['id']}", {"name": "X"}),
        ("DELETE", f"/api/fees/categories/{cat['id']}", None),
        ("POST", "/api/fees/structures", {"class_id": "x", "term_id": term, "category_id": cat["id"], "amount": 1}),
        ("POST", "/api/fees/invoices/generate", {"arm_id": ids["arm_id"], "term_id": term}),
        ("POST", "/api/fees/payments", {"invoice_id": "x", "method": "cash", "reference": "1", "amount": 1}),
        ("POST", "/api/fees/debtors/remind", {}),
        ("POST", "/api/finance/expenses", spent),
        ("POST", "/api/approvals", {"kind": "expense_cancel", "record_id": exp["id"], "reason": "mistake"}),
        ("POST", "/api/finance/income", {"received_on": "2026-01-10", "source": "X", "amount": 1, "method": "cash"}),
        ("POST", "/api/finance/expense-categories", {"name": "X"}),
        ("DELETE", f"/api/finance/expense-categories/{ec['id']}", None),
    ]
    for method, path, body in refused:
        r = await client.request(method, path, headers=head, json=body)
        assert r.status_code == 403, (method, path, r.status_code)
