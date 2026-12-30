"use client";

import FinanceReport, { type Days } from "@/components/FinanceReport";
import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { useCanEditMoney, useIsProprietor } from "@/lib/useCanEditMoney";
import { useToast } from "@/components/Toast";
import { PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { askApproval, failure, SENT, type Kind } from "@/lib/approvals";
import ReasonForm from "@/components/ReasonForm";

type Cancelled = { on: string; reason: string | null } | null;
type Category = { id: string; name: string };
type Expense = { id: string; spent_on: string; category: string | null; description: string; amount: number; payee: string | null; method: string; cancelled: Cancelled; waiting: boolean };
type Income = { id: string; received_on: string; source: string; description: string | null; amount: number; method: string; cancelled: Cancelled; waiting: boolean };

const field = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm";
const naira = (n: number) => "₦" + Math.round(n).toLocaleString("en-NG");
const today = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

const nice = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

export default function FinancePage() {
  const { ok, err } = useToast();
  const canEdit = useCanEditMoney();
  const owns = useIsProprietor();
  const [days, setDays] = useState<Days | null>(null);     // the period the report shows
  const [version, setVersion] = useState(0);               // goes up when an entry is added
  const [tab, setTab] = useState<"expenses" | "income">("expenses");
  const [cats, setCats] = useState<Category[]>([]);
  const [expenses, setExpenses] = useState<{ total: number; expenses: Expense[] } | null>(null);
  const [income, setIncome] = useState<{ total: number; income: Income[] } | null>(null);

  const [exp, setExp] = useState({ spent_on: today(), category_id: "", description: "", amount: "", payee: "", method: "cash" });
  const [inc, setInc] = useState({ received_on: today(), source: "", description: "", amount: "", method: "cash" });
  const [newCat, setNewCat] = useState("");

  const loadOv = useCallback(() => setVersion((v) => v + 1), []);
  const span = days ? `?start=${days.start}&end=${days.end}` : null;
  const loadExp = useCallback(() => { if (span) api<{ total: number; expenses: Expense[] }>(`/api/finance/expenses${span}`).then(setExpenses).catch(() => {}); }, [span]);
  const loadInc = useCallback(() => { if (span) api<{ total: number; income: Income[] }>(`/api/finance/income${span}`).then(setIncome).catch(() => {}); }, [span]);
  const loadCats = useCallback(() => { api<Category[]>("/api/finance/expense-categories").then(setCats).catch(() => {}); }, []);

  useEffect(() => { loadExp(); loadInc(); }, [loadExp, loadInc]);
  useEffect(() => { loadCats(); }, [loadCats]);

  const outside = (d: string) => !!days && (d < days.start || d > days.end);

  async function addExpense() {
    if (!exp.description.trim() || !exp.amount) return err("Enter a description and amount");
    try {
      await api("/api/finance/expenses", { method: "POST", body: JSON.stringify({
        spent_on: exp.spent_on, category_id: exp.category_id || null, description: exp.description.trim(),
        amount: Number(exp.amount), payee: exp.payee.trim() || null, method: exp.method }) });
      ok(outside(exp.spent_on) ? "Expense recorded. Its date is outside the period shown." : "Expense recorded."); setExp({ ...exp, description: "", amount: "", payee: "" }); loadExp(); loadOv();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not save"); }
  }
  async function addIncome() {
    if (!inc.source.trim() || !inc.amount) return err("Enter a source and amount");
    try {
      await api("/api/finance/income", { method: "POST", body: JSON.stringify({
        received_on: inc.received_on, source: inc.source.trim(), description: inc.description.trim() || null,
        amount: Number(inc.amount), method: inc.method }) });
      ok(outside(inc.received_on) ? "Income recorded. Its date is outside the period shown." : "Income recorded."); setInc({ ...inc, source: "", description: "", amount: "" }); loadInc(); loadOv();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not save"); }
  }
  async function addCat() {
    if (!newCat.trim()) return;
    try { await api("/api/finance/expense-categories", { method: "POST", body: JSON.stringify({ name: newCat.trim() }) }); setNewCat(""); loadCats(); }
    catch (e) { err(e instanceof ApiError ? e.message : "Could not add category"); }
  }
  // entries are cancelled with a reason and stay on the list
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  async function cancel(kind: Kind, id: string, reason: string) {
    setSaving(true);
    try {
      await askApproval(kind, id, reason);
      ok(SENT);
      setCancelling(null); loadExp(); loadInc();
    } catch (e) { err(failure(e)); }
    finally { setSaving(false); }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader icon={<NavIcon name="finance" className="h-5 w-5" />}
        title="Finance"
        subtitle="What came in, what went out and what is left, for any period."
        actions={
          (canEdit || owns) && <Link href="/dashboard/finance/payroll" className="shrink-0 btn-secondary">Payroll</Link>
        } />

      <FinanceReport version={version} onDays={setDays} />

      <div>
        <h2 className="text-lg font-semibold">Entries</h2>
        {days && <p className="text-sm text-ink-soft">Every expense and other income in the period above.</p>}
      </div>

      {/* tabs */}
      <div className="flex gap-2">
        <button onClick={() => setTab("expenses")} className={`rounded-full px-4 py-1.5 text-sm font-medium ${tab === "expenses" ? "bg-ink text-white" : "border border-line"}`}>Expenses</button>
        <button onClick={() => setTab("income")} className={`rounded-full px-4 py-1.5 text-sm font-medium ${tab === "income" ? "bg-ink text-white" : "border border-line"}`}>Other income</button>
      </div>

      {tab === "expenses" ? (
        <div className="space-y-4">
          {canEdit && <div className="bg-card border border-line rounded-xl p-4 space-y-3">
            <p className="text-sm font-semibold">Record an expense</p>
            <div className="grid sm:grid-cols-3 gap-2">
              <input type="date" max={today()} className={field} value={exp.spent_on} onChange={e => setExp({ ...exp, spent_on: e.target.value })} />
              <select className={field} value={exp.category_id} onChange={e => setExp({ ...exp, category_id: e.target.value })}>
                <option value="">Category…</option>{cats.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
              <input className={field} placeholder="Amount (₦)" type="number" value={exp.amount} onChange={e => setExp({ ...exp, amount: e.target.value })} />
              <input className={`${field} sm:col-span-2`} placeholder="Description" value={exp.description} onChange={e => setExp({ ...exp, description: e.target.value })} />
              <input className={field} placeholder="Paid to (optional)" value={exp.payee} onChange={e => setExp({ ...exp, payee: e.target.value })} />
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <button onClick={addExpense} className="btn-primary">Add expense</button>
              <span className="text-ink-soft text-sm">·</span>
              <input className="rounded-md border border-line bg-white px-2 py-1.5 text-sm w-40" placeholder="New category" value={newCat} onChange={e => setNewCat(e.target.value)} />
              <button onClick={addCat} className="text-sm text-ink font-medium hover:underline">+ Add category</button>
            </div>
          </div>}
          {expenses && expenses.expenses.length > 0 ? (
            <div className="overflow-x-auto rounded-xl border border-line bg-card">
              <table className="table-premium w-full text-sm">
                <thead><tr className="bg-ink text-white text-left"><th className="px-3 py-2 font-medium">Date</th><th className="px-3 py-2 font-medium">Description</th><th className="px-3 py-2 font-medium">Category</th><th className="px-3 py-2 font-medium text-right">Amount</th><th></th></tr></thead>
                <tbody>{expenses.expenses.map((e, i) => (
                  <Fragment key={e.id}>
                  <tr className={`${i % 2 ? "bg-paper/50" : ""} ${e.cancelled ? "text-ink-soft" : ""}`}>
                    <td className="px-3 py-2 tabular text-ink-soft">{nice(e.spent_on)}</td>
                    <td className="px-3 py-2">{e.description}{e.payee && <span className="text-ink-soft text-xs"> · {e.payee}</span>}{e.cancelled && <span className="block text-xs text-sanction">Cancelled {e.cancelled.on}: {e.cancelled.reason ?? "no reason kept"}</span>}</td>
                    <td className="px-3 py-2 text-ink-soft">{e.category ?? "—"}</td>
                    <td className={`px-3 py-2 text-right tabular font-medium ${e.cancelled ? "line-through" : ""}`}>{naira(e.amount)}</td>
                    <td className="px-3 py-2 text-right">{e.waiting ? <span className="text-xs text-brass-ink">Waiting for approval</span> : canEdit && !e.cancelled && <button onClick={() => setCancelling(e.id)} className="text-sanction text-xs hover:underline whitespace-nowrap">Ask to cancel</button>}</td>
                  </tr>
                  {cancelling === e.id && (
                    <tr><td colSpan={5} className="px-3 pb-3">
                      <ReasonForm title={`Cancel this entry of ${naira(e.amount)}?`} action="Ask for approval" busy={saving}
                                  onClose={() => setCancelling(null)}
                                  onSubmit={(reason) => cancel("expense_cancel", e.id, reason)} />
                    </td></tr>
                  )}
                  </Fragment>))}</tbody>
              </table>
            </div>
          ) : <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-5">No expenses in this period.</p>}
        </div>
      ) : (
        <div className="space-y-4">
          {canEdit && <div className="bg-card border border-line rounded-xl p-4 space-y-3">
            <p className="text-sm font-semibold">Record other income</p>
            <div className="grid sm:grid-cols-3 gap-2">
              <input type="date" max={today()} className={field} value={inc.received_on} onChange={e => setInc({ ...inc, received_on: e.target.value })} />
              <input className={field} placeholder="Source (e.g. PTA levy)" value={inc.source} onChange={e => setInc({ ...inc, source: e.target.value })} />
              <input className={field} placeholder="Amount (₦)" type="number" value={inc.amount} onChange={e => setInc({ ...inc, amount: e.target.value })} />
              <input className={`${field} sm:col-span-3`} placeholder="Description (optional)" value={inc.description} onChange={e => setInc({ ...inc, description: e.target.value })} />
            </div>
            <button onClick={addIncome} className="btn-primary">Add income</button>
          </div>}
          {income && income.income.length > 0 ? (
            <div className="overflow-x-auto rounded-xl border border-line bg-card">
              <table className="table-premium w-full text-sm">
                <thead><tr className="bg-ink text-white text-left"><th className="px-3 py-2 font-medium">Date</th><th className="px-3 py-2 font-medium">Source</th><th className="px-3 py-2 font-medium text-right">Amount</th><th></th></tr></thead>
                <tbody>{income.income.map((x, i) => (
                  <Fragment key={x.id}>
                  <tr className={`${i % 2 ? "bg-paper/50" : ""} ${x.cancelled ? "text-ink-soft" : ""}`}>
                    <td className="px-3 py-2 tabular text-ink-soft">{nice(x.received_on)}</td>
                    <td className="px-3 py-2">{x.source}{x.description && <span className="text-ink-soft text-xs"> · {x.description}</span>}{x.cancelled && <span className="block text-xs text-sanction">Cancelled {x.cancelled.on}: {x.cancelled.reason ?? "no reason kept"}</span>}</td>
                    <td className={`px-3 py-2 text-right tabular font-medium ${x.cancelled ? "line-through" : "text-ledger"}`}>{naira(x.amount)}</td>
                    <td className="px-3 py-2 text-right">{x.waiting ? <span className="text-xs text-brass-ink">Waiting for approval</span> : canEdit && !x.cancelled && <button onClick={() => setCancelling(x.id)} className="text-sanction text-xs hover:underline whitespace-nowrap">Ask to cancel</button>}</td>
                  </tr>
                  {cancelling === x.id && (
                    <tr><td colSpan={4} className="px-3 pb-3">
                      <ReasonForm title={`Cancel this entry of ${naira(x.amount)}?`} action="Ask for approval" busy={saving}
                                  onClose={() => setCancelling(null)}
                                  onSubmit={(reason) => cancel("income_cancel", x.id, reason)} />
                    </td></tr>
                  )}
                  </Fragment>))}</tbody>
              </table>
            </div>
          ) : <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-5">No other income in this period.</p>}
        </div>
      )}
    </div>
  );
}
