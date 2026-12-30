"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import KyshloxCredit from "@/components/KyshloxCredit";

type Receipt = {
  school: string; receipt_number: string; amount: number; paid_on: string;
  method: string; student: string; cancelled_on: string | null; refunded: number;
};
type State = { kind: "ask" } | { kind: "checking" } | { kind: "found"; r: Receipt }
  | { kind: "missing" } | { kind: "offline" };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN" }).format(n);
const nice = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

/** Where a receipt's QR code leads. No account needed. */
export default function CheckReceiptPage() {
  const given = useParams<{ code?: string[] }>().code?.[0] ?? "";
  const [code, setCode] = useState(given);
  const [state, setState] = useState<State>({ kind: given ? "checking" : "ask" });

  const check = useCallback(async (c: string) => {
    if (!c.trim()) return;
    setState({ kind: "checking" });
    try { setState({ kind: "found", r: await api<Receipt>(`/api/receipts/${encodeURIComponent(c.trim())}`) }); }
    catch (e) { setState({ kind: e instanceof ApiError && e.status === 404 ? "missing" : "offline" }); }
  }, []);
  useEffect(() => { if (given) check(given); }, [given, check]);

  const r = state.kind === "found" ? state.r : null;
  return (
    <main className="min-h-dvh bg-paper flex flex-col items-center px-4 py-3 sm:py-14">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <a href="/" className="rounded-xl bg-ink px-4 py-2 sm:px-5 sm:py-3"><img src="/fiyox-logo-white.png" alt="Fiyox" className="h-7 w-auto sm:h-9" /></a>
      {/* on a phone the answer itself is the heading, so all of it fits one screen */}
      <h1 className={`display mt-3 text-xl font-bold sm:mt-6 sm:text-2xl text-center ${r ? "max-sm:sr-only" : ""}`}>Check a school receipt</h1>

      <div className="mt-3 w-full max-w-md space-y-3 sm:mt-6 sm:space-y-4" aria-live="polite">
        {state.kind === "checking" && <p className="text-center text-sm text-ink-soft">Checking…</p>}

        {r && (
          <section className={`rounded-xl border-2 bg-card px-4 py-3 sm:p-5 ${r.cancelled_on ? "border-sanction" : "border-ledger"}`}>
            <p className={`text-lg font-semibold ${r.cancelled_on ? "text-sanction" : "text-ledger"}`}>
              {r.cancelled_on ? "This receipt was cancelled" : "This receipt is genuine"}
            </p>
            <p className="mt-1 text-sm text-ink-soft">
              {r.cancelled_on
                ? `${r.school} cancelled it on ${nice(r.cancelled_on)}. It is not proof of payment.`
                : r.refunded > 0
                ? `${ngn(r.refunded)} of it was later refunded to the payer.`
                : "Compare with the paper. If anything differs, the paper was altered."}
            </p>
            <dl className="mt-2 divide-y divide-line text-sm sm:mt-4">
              {([["School", r.school], ["Receipt", r.receipt_number], ["Amount", ngn(r.amount)],
                 ["Date paid", nice(r.paid_on)], ["Paid by", r.method], ["Student", r.student]] as const).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4 py-1 sm:py-2">
                  <dt className="text-ink-soft">{k}</dt>
                  <dd className={`text-right font-medium break-words min-w-0 ${k === "Paid by" ? "capitalize" : ""}`}>{v}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        {state.kind === "missing" && (
          <section role="alert" className="rounded-xl border-2 border-sanction bg-card p-5">
            <p className="text-lg font-semibold text-sanction">No receipt has this code</p>
            <p className="mt-1 text-sm text-ink-soft">
              Check the 12 letters and numbers under &ldquo;Is this receipt genuine?&rdquo; and try again. If they are right, ask the school&apos;s bursar about this receipt.
            </p>
          </section>
        )}
        {state.kind === "offline" && (
          <p role="alert" className="rounded-xl border border-line bg-card p-5 text-sm">
            We could not check it just now. This says nothing about the receipt. Check your connection and try again.
          </p>
        )}

        {/* one answer, one screen: the next code is asked for only when wanted */}
        {r ? (
          <button type="button" onClick={() => { setCode(""); setState({ kind: "ask" }); }} className="btn-secondary w-full">
            Check another receipt
          </button>
        ) : (
        <form onSubmit={(e) => { e.preventDefault(); check(code); }} className="rounded-xl border border-line bg-card p-5">
          <label className="block">
            <span className="block text-sm font-medium mb-1.5">Code on the receipt</span>
            <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="XXXX-XXXX-XXXX"
                   autoCapitalize="characters" autoComplete="off" spellCheck={false} maxLength={20}
                   className="w-full rounded-lg border border-line bg-white px-3 py-2.5 font-mono text-base uppercase tracking-wider placeholder:normal-case" />
          </label>
          <button type="submit" disabled={!code.trim() || state.kind === "checking"} className="btn-primary mt-3 w-full">Check receipt</button>
        </form>
        )}
      </div>
      <div className="mt-auto pt-2 sm:pt-6"><KyshloxCredit variant="dark" className="text-xs text-ink-soft" /></div>
    </main>
  );
}
