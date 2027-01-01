"use client";

import { useState } from "react";
import { openPdf } from "@/lib/api";
import { useToast } from "@/components/Toast";

type Paid = {
  id: string; kind: "payment" | "credit" | "refund"; amount: number; date: string; method: string;
  receipt_number: string | null; cancelled_on: string | null;
};
export type Bill = {
  term: string; invoice_number: string; amount: number; discount: number;
  paid: number; balance: number; payments: Paid[];
};
export type WardMoney = { student_id: string; bills: Bill[]; owed: number };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const nice = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

/** Everything billed and paid for one child, across every term. */
export default function PaymentHistory({ money }: { money: WardMoney }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();
  const count = money.bills.reduce((n, b) => n + b.payments.filter((p) => p.kind === "payment").length, 0);

  async function receipt(p: Paid) {
    setBusy(p.id);
    try { await openPdf(`/api/my/payments/${p.id}/receipt`, "receipt"); }
    catch { toast.err("Could not open the receipt. Check your connection."); }
    finally { setBusy(null); }
  }

  if (money.bills.length === 0) return null;
  return (
    <div className="rounded-md border border-line bg-paper p-3">
      <button onClick={() => setOpen(!open)} aria-expanded={open}
              className="flex w-full items-center justify-between gap-3 text-left">
        <span>
          <span className="block text-sm font-medium">Payment history and receipts</span>
          <span className="block text-xs text-ink-soft">
            {count} {count === 1 ? "payment" : "payments"}.{" "}
            {money.owed > 0 ? <>{ngn(money.owed)} owed in all.</> : "Nothing owed."}
          </span>
        </span>
        <span aria-hidden className="text-ink-soft">{open ? "▴" : "▾"}</span>
      </button>

      {open && (
        <ul className="mt-3 space-y-4">
          {money.bills.map((b) => (
            <li key={b.invoice_number} className="border-t border-line pt-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                <p className="text-sm font-medium">{b.term}</p>
                <p className={`text-sm tabular ${b.balance > 0 ? "text-sanction" : "text-ledger"}`}>
                  {b.balance > 0 ? `${ngn(b.balance)} owed` : b.balance < 0 ? `${ngn(-b.balance)} in credit` : "Paid in full"}
                </p>
              </div>
              <p className="text-xs text-ink-soft tabular">
                {b.invoice_number}: {ngn(b.amount)} billed{b.discount > 0 && `, ${ngn(b.discount)} discount`}, {ngn(b.paid)} paid
              </p>
              {b.payments.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {b.payments.map((p) => (
                    <li key={p.id} className="flex items-start justify-between gap-3 rounded border border-line bg-white px-3 py-2 text-sm">
                      <div className="min-w-0">
                        <p>
                          <b className={`tabular ${p.cancelled_on ? "line-through text-ink-soft" : ""}`}>{ngn(p.amount)}</b>{" "}
                          <span className="text-xs text-ink-soft">
                            {p.kind === "refund" ? "refunded to you by Paystack" : p.kind === "credit" ? (p.amount < 0 ? "credit used on another bill" : "credit from another bill") : p.method}
                          </span>
                        </p>
                        <p className="text-xs text-ink-soft">{nice(p.date)}{p.receipt_number && <>, <span className="whitespace-nowrap">{p.receipt_number}</span></>}</p>
                        {p.cancelled_on && <p className="text-xs text-sanction">Cancelled by the school on {nice(p.cancelled_on)}</p>}
                      </div>
                      {p.kind === "payment" && !p.cancelled_on && (
                        <button onClick={() => receipt(p)} disabled={busy !== null}
                                className="shrink-0 text-sm underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                          {busy === p.id ? "Opening…" : "Receipt"}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
