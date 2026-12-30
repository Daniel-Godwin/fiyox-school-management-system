"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useToast, missing } from "@/components/Toast";

export type OnlineRow = {
  id: string; reference: string; status: "started" | "paid" | "failed" | "expired"; mode: string;
  amount: number; fee: number | null; channel: string | null; started_at: string;
  student: string | null; invoice_number: string | null; receipt_number: string | null;
  problem: string | null; handled: { by: string; note: string } | null;
};
export type Account = { name: string; bank: string; last4: string; mode: string; bearer: string; usable: boolean };
type View = {
  account: Account | null; enabled: boolean; mode: string | null;
  last_compared: string | null; payments: OnlineRow[];
};

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const when = (iso: string) => new Date(iso).toLocaleString("en-GB",
  { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB",
  { day: "numeric", month: "long", year: "numeric" });

const STATE: Record<OnlineRow["status"], { label: string; tone: string }> = {
  paid: { label: "Paid", tone: "bg-ledger/10 text-ledger" },
  started: { label: "Not finished", tone: "bg-brass/15 text-ink" },
  failed: { label: "Did not go through", tone: "bg-sanction/10 text-sanction" },
  expired: { label: "Never paid", tone: "bg-line/60 text-ink-soft" },
};

export const accountLine = (a: Account) => `${a.name}, ${a.bank}, account ending ${a.last4}`;

/** One problem with online money, and a place to say what was done about it. */
export function ProblemCard({ row, canAct, onDone }: { row: OnlineRow; canAct: boolean; onDone: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    try {
      await api(`/api/online/${row.id}/handled`, { method: "POST", body: JSON.stringify({ note: note.trim() }) });
      toast.ok("Saved. The note stays with this payment.");
      onDone();
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Not saved. Check your connection.");
    } finally { setBusy(false); }
  }

  return (
    <li className="rounded-md border border-sanction/40 bg-sanction/5 p-3 text-sm space-y-2">
      <p className="font-medium break-words">
        {row.student ? `${row.student}, ` : ""}<span className="tabular">{ngn(row.amount)}</span>
      </p>
      <p className="break-words">{row.problem}</p>
      <p className="text-xs text-ink-soft break-all">{when(row.started_at)}, {row.reference}</p>
      {canAct && (open ? (
        <form noValidate className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (!busy && !missing([[note.trim().length < 5, "handled", "Say what was done, in a few words."]])) save(); }}>
          <label className="block">
            <span className="block font-medium mb-1">What was done about it?</span>
            <input data-field="handled" autoFocus value={note} maxLength={300} onChange={(e) => setNote(e.target.value)}
                   placeholder="e.g. refunded on Paystack, parent told"
                   className="w-full rounded border border-line bg-white px-3 py-2 text-sm" />
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Saving…" : "Mark as dealt with"}</button>
            <button type="button" onClick={() => setOpen(false)} disabled={busy} className="btn-secondary btn-sm">Not yet</button>
          </div>
        </form>
      ) : (
        <button onClick={() => setOpen(true)} className="btn-secondary btn-sm">Mark as dealt with</button>
      ))}
    </li>
  );
}

/** What parents paid online in the last 30 days. Hidden until a school uses it. */
export default function OnlinePayments({ canAct }: { canAct: boolean }) {
  const toast = useToast();
  const [view, setView] = useState<View | null>(null);
  const [checking, setChecking] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setView(await api<View>("/api/online")); } catch { /* the rest of the page still works */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function check(r: OnlineRow) {
    setChecking(r.id);
    try {
      const now = await api<OnlineRow>(`/api/online/${r.id}/check`, { method: "POST" });
      if (now.status === "paid") toast.ok("Paystack confirms it was paid.");
      else toast.info("Paystack says this has not been paid.");
      await load();
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not ask Paystack. Check your connection.");
    } finally { setChecking(null); }
  }

  if (!view || (!view.account && view.payments.length === 0)) return null;
  const problems = view.payments.filter((p) => p.problem && !p.handled);
  const paid = view.payments.filter((p) => p.status === "paid");
  const total = paid.reduce((n, p) => n + p.amount, 0);
  const fees = paid.reduce((n, p) => n + (p.fee ?? 0), 0);

  return (
    <section className="rounded-lg border border-line bg-card p-4 space-y-4">
      <div>
        <h2 className="text-sm font-medium">
          Online payments
          {view.account?.mode === "test" && (
            <span className="ml-2 rounded-full bg-brass/20 px-2 py-0.5 text-xs font-medium">Test mode, no real money</span>
          )}
        </h2>
        <p className="text-xs text-ink-soft">
          {view.account
            ? <>Money goes to {accountLine(view.account)}. Parents {view.enabled && view.account.usable ? "can" : "cannot"} pay online now.</>
            : "No settlement account is connected."}
          {view.last_compared && <> Last compared with Paystack for {day(view.last_compared)}.</>}
        </p>
      </div>

      {problems.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-sanction">Needs attention ({problems.length})</h3>
          <ul className="grid gap-2 lg:grid-cols-2">
            {problems.map((p) => <ProblemCard key={p.id} row={p} canAct={canAct} onDone={load} />)}
          </ul>
        </div>
      )}

      {view.payments.length === 0 ? (
        <p className="text-sm text-ink-soft">Nobody has paid online in the last 30 days.</p>
      ) : (
        <>
          <p className="text-sm">
            <b className="tabular">{ngn(total)}</b> paid online in the last 30 days
            {fees > 0 && <span className="text-ink-soft">, Paystack&apos;s fee {ngn(fees)}</span>}
          </p>
          <ul className="max-h-96 overflow-y-auto rounded-md border border-line divide-y divide-line">
            {view.payments.map((p) => (
              <li key={p.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm">
                <div className="min-w-0">
                  <p>
                    <b className="tabular">{ngn(p.amount)}</b> {p.student}{" "}
                    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${STATE[p.status].tone}`}>{STATE[p.status].label}</span>
                  </p>
                  <p className="text-xs text-ink-soft break-words">
                    {when(p.started_at)}{p.invoice_number && `, ${p.invoice_number}`}{p.receipt_number && `, ${p.receipt_number}`}
                  </p>
                  {p.handled && <p className="text-xs text-ink-soft break-words">{p.problem} Dealt with by {p.handled.by}: {p.handled.note}</p>}
                </div>
                {canAct && !p.receipt_number && p.invoice_number && (
                  <button onClick={() => check(p)} disabled={checking !== null}
                          className="text-xs underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                    {checking === p.id ? "Asking Paystack…" : "Check again"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
