"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { approvalsChanged, failure, type Approval, type Kind } from "@/lib/approvals";
import { naira } from "@/lib/due";
import { useToast } from "@/components/Toast";
import { Badge, EmptyState, PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import ReasonForm from "@/components/ReasonForm";

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB",
  { day: "numeric", month: "short", year: "numeric" });

const WANTS: Record<Kind, string> = {
  payment_cancel: "Cancel a payment", expense_cancel: "Cancel an expense",
  income_cancel: "Cancel other income", discount: "Change a discount", payroll: "Pay salaries",
  extra_time: "Change payment dates", scholarship: "Give a scholarship",
};
// what saying yes will do, in the words of the person it affects
const EFFECT: Record<Kind, string> = {
  payment_cancel: "The bill goes back up by this amount and the parent is told.",
  expense_cancel: "It leaves the totals and stays on the list as cancelled.",
  income_cancel: "It leaves the totals and stays on the list as cancelled.",
  discount: "The bill changes at once.",
  payroll: "The bursar can then mark staff as paid.",
  extra_time: "The bill stays the same. Only the dates change.",
  scholarship: "It comes off every new bill until it ends. You can stop it at any time on the Fees page.",
};

export default function ApprovalsPage() {
  const toast = useToast();
  const [rows, setRows] = useState<{ waiting: Approval[]; decided: Approval[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<{ id: string; step: "yes" | "no" } | null>(null);

  const load = useCallback(async () => {
    try {
      setRows(await api("/api/approvals"));
      setError(null);
    } catch (e) { setError(failure(e)); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function answer(a: Approval, what: "approve" | "decline", note?: string) {
    setBusy(true);
    try {
      const r = await api<Approval & { parent_notified?: boolean }>(`/api/approvals/${a.id}/${what}`, {
        method: "POST", body: what === "decline" ? JSON.stringify({ note: note ?? null }) : undefined,
      });
      toast.ok(r.decision === "approved"
        ? `Approved.${r.parent_notified ? " The parent has been told." : ""}`
        : r.decision === "withdrawn" ? "Taken back. Nothing was changed." : "Declined. Nothing was changed.");
      setOpen(null);
    } catch (e) { toast.err(failure(e)); }
    finally {
      setBusy(false);
      approvalsChanged();
      load();
    }
  }

  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader icon={<NavIcon name="approvals" className="h-5 w-5" />} title="Approvals"
        subtitle="Cancelling money, discounts, scholarships, extra time to pay and salaries: the bursar or admin asks, the principal or proprietor decides." />

      {error && (
        <p role="alert" className="text-sm text-sanction">{error}{" "}
          <button onClick={load} className="underline underline-offset-2">Try again</button></p>
      )}
      {!rows && !error && <div className="grid place-items-center py-16 text-sm text-ink-soft"><span className="spinner" /> Loading…</div>}

      {rows && (rows.waiting.length === 0
        ? <EmptyState title="Nothing is waiting" hint="Requests appear here when someone asks to cancel money, change a discount, give a scholarship or extra time or pay salaries." />
        : (
          <ul className="space-y-3">
            {rows.waiting.map((a) => (
              <li key={a.id} className="rounded-xl border border-line bg-card p-4 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-1">
                  <div className="min-w-0 grow basis-60">
                    <h2 className="font-semibold">{WANTS[a.kind]}</h2>
                    <p className="text-sm break-words">{a.about}</p>
                  </div>
                  <p className="text-lg font-semibold tabular">
                    {a.kind === "discount" && a.amount === 0 ? "No discount" : a.label ? naira(a.label) : ngn(a.amount)}
                  </p>
                </div>
                <p className="border-l-2 border-brass pl-3 text-sm break-words">
                  {a.reason}
                  <span className="block text-xs text-ink-soft">{a.asked_by}, {day(a.asked_on)}</span>
                </p>
                <ul className="text-xs text-ink-soft space-y-0.5 break-words">{a.facts.map((f) => <li key={f}>{naira(f)}</li>)}</ul>

                {open?.id === a.id && open.step === "yes" ? (
                  <div className="rounded-md border border-ledger/40 bg-ledger/5 p-3 space-y-2 text-sm">
                    <p>{EFFECT[a.kind]} Your name is kept with this decision.</p>
                    <div className="flex flex-wrap gap-2">
                      <button onClick={() => answer(a, "approve")} disabled={busy} className="btn-primary btn-sm">{busy ? "Saving…" : "Yes, approve"}</button>
                      <button onClick={() => setOpen(null)} disabled={busy} className="btn-secondary btn-sm">Go back</button>
                    </div>
                  </div>
                ) : open?.id === a.id ? (
                  <ReasonForm title="Decline this request?" action="Decline" back="Go back" hint="e.g. the amount on the teller is right"
                              busy={busy} onClose={() => setOpen(null)} onSubmit={(why) => answer(a, "decline", why)} />
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    {a.can_decide && <>
                      <button onClick={() => setOpen({ id: a.id, step: "yes" })} disabled={busy} className="btn-primary btn-sm">Approve</button>
                      <button onClick={() => setOpen({ id: a.id, step: "no" })} disabled={busy} className="btn-secondary btn-sm">Decline</button>
                    </>}
                    {a.can_withdraw && <>
                      <span className="text-sm text-ink-soft">You asked for this. The principal or proprietor decides.</span>
                      <button onClick={() => answer(a, "decline")} disabled={busy} className="btn-secondary btn-sm">Take it back</button>
                    </>}
                    {!a.can_decide && !a.can_withdraw && <span className="text-sm text-ink-soft">Waiting for the principal or proprietor.</span>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        ))}

      {rows && rows.decided.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold">Decided in the last 30 days</h2>
          <ul className="rounded-xl border border-line bg-card divide-y divide-line">
            {rows.decided.map((a) => (
              <li key={a.id} className="px-4 py-3 text-sm flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                <div className="min-w-0 grow basis-60">
                  <p className="break-words">{WANTS[a.kind]}: {a.about}, <b className="tabular whitespace-nowrap">{a.label ? naira(a.label) : ngn(a.amount)}</b></p>
                  <p className="text-xs text-ink-soft break-words">
                    {a.asked_by} asked: {a.reason}.{" "}
                    {a.decision === "withdrawn" ? "Taken back" : `${a.decision === "approved" ? "Approved" : "Declined"} by ${a.decided_by}`} on {day(a.decided_on!)}
                    {a.note && `: ${a.note}`}
                  </p>
                </div>
                <Badge tone={a.decision === "approved" ? "success" : a.decision === "declined" ? "danger" : "neutral"}>
                  {a.decision === "approved" ? "Approved" : a.decision === "declined" ? "Declined" : "Taken back"}
                </Badge>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
