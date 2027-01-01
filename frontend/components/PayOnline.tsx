"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError, openPdf } from "@/lib/api";
import { useToast } from "@/components/Toast";

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);

/** Pay all of a bill, or part of it, on Paystack's own page. */
export default function PayOnline({ invoiceId, balance, due }: { invoiceId: string; balance: number; due?: number }) {
  // when only some of it is due, that is the first thing offered
  const now = due && due >= 100 && due < balance ? due : null;
  const [how, setHow] = useState<"due" | "all" | "part">("due");
  const part = how === "part";
  const choices: ["due" | "all" | "part", string][] = now
    ? [["due", `Pay ${ngn(now)}`], ["all", `Pay all ${ngn(balance)}`], ["part", "Pay another amount"]]
    : [["due", "Pay all of it"], ["part", "Pay part of it"]];
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const amount = part ? Number(typed.replace(/,/g, "")) : how === "due" && now ? now : balance;
  const least = Math.min(100, balance);
  const ok = amount >= least && amount <= balance;

  async function pay() {
    if (!ok) {
      setError(`Enter an amount from ${ngn(least)} to ${ngn(balance)}.`);
      return;
    }
    setBusy(true); setError(null);
    try {
      const r = await api<{ authorization_url: string }>(`/api/online/pay/${invoiceId}`, {
        method: "POST", body: JSON.stringify({ amount }),
      });
      window.location.href = r.authorization_url;
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the payment. Check your connection.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); if (!busy) pay(); }}
          className="mt-3 border-t border-line pt-3 space-y-2">
      {part && (
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Amount to pay now (NGN)</span>
          <input autoFocus inputMode="decimal" value={typed} onChange={(e) => { setTyped(e.target.value); setError(null); }}
                 className="w-full max-w-48 rounded border border-line bg-white px-3 py-2 text-sm tabular" />
        </label>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button type="submit" disabled={busy} className="btn-primary">
          {busy ? "Opening Paystack…" : part ? (ok ? `Pay ${ngn(amount)}` : "Pay this amount") : `Pay ${ngn(amount)} online`}
        </button>
        {choices.filter(([key]) => key !== how).map(([key, label]) => (
          <button key={key} type="button" disabled={busy} onClick={() => { setHow(key); setTyped(""); setError(null); }}
                  className="text-sm underline underline-offset-2 hover:text-ink-soft">{label}</button>
        ))}
      </div>
      {error && <p role="alert" className="text-sm text-sanction">{error}</p>}
      <p className="text-xs text-ink-soft">You pay on Paystack&apos;s secure page. Fiyox never sees your card details.</p>
    </form>
  );
}

type Result = { state: "paid" | "waiting" | "failed"; amount: number; receipt_number: string | null; payment_id: string | null };

/** Back from Paystack: say what happened, and only claim what is confirmed. */
export function PaymentReturn({ onPaid }: { onPaid: () => void }) {
  const [reference, setReference] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const toast = useToast();
  const [asking, setAsking] = useState(true);
  const paidCb = useRef(onPaid);
  paidCb.current = onPaid;

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const ref = q.get("reference") ?? q.get("trxref");
    if (ref) {
      setReference(ref);
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []);

  useEffect(() => {
    if (!reference || !asking) return;
    let stop = false;
    (async () => {
      for (const wait of [0, 2000, 4000, 8000, 15000]) {
        await new Promise((r) => setTimeout(r, wait));
        if (stop) return;
        try {
          const r = await api<Result>(`/api/online/return/${encodeURIComponent(reference)}`, { method: "POST" });
          if (stop) return;
          setResult(r);
          if (r.state === "paid") paidCb.current();
          if (r.state !== "waiting") break;
        } catch (e) {
          // not this person's payment: say nothing about it
          if (e instanceof ApiError && e.status === 404) { setReference(null); return; }
        }
      }
      if (!stop) setAsking(false);
    })();
    return () => { stop = true; };
  }, [reference, asking]);

  if (!reference) return null;
  const tone = result?.state === "paid" ? "border-ledger/40 bg-ledger/10"
    : result?.state === "failed" ? "border-sanction/40 bg-sanction/5" : "border-brass bg-brass/10";
  return (
    <div role="status" className={`rounded-lg border p-4 text-sm space-y-2 max-w-xl ${tone}`}>
      {result?.state === "paid" ? (
        <>
          <p className="text-base font-semibold">{ngn(result.amount)} received. Thank you.</p>
          <p>Your receipt is {result.receipt_number}. The balance below is up to date.</p>
          <button onClick={() => openPdf(`/api/my/payments/${result.payment_id}/receipt`, "receipt").catch(() => toast.err("Could not open the receipt. Check your connection."))} className="btn-secondary btn-sm">Open receipt</button>
        </>
      ) : result?.state === "failed" ? (
        <>
          <p className="text-base font-semibold">The payment did not go through</p>
          <p>Paystack says no payment was made. You can try again below. If your bank shows the money left your account, tell the school and give this reference: <span className="font-mono break-all">{reference}</span></p>
        </>
      ) : asking ? (
        <>
          <p className="text-base font-semibold">Checking your payment…</p>
          <p>Please wait a moment. Do not pay again.</p>
        </>
      ) : (
        <>
          <p className="text-base font-semibold">Paystack has not confirmed a payment yet</p>
          <p>If you did not finish paying, you can start again below. If you did pay, do not pay again: Fiyox keeps checking, and the balance will change by itself. Reference: <span className="font-mono break-all">{reference}</span></p>
          <button onClick={() => setAsking(true)} className="btn-secondary btn-sm">Check again</button>
        </>
      )}
    </div>
  );
}
