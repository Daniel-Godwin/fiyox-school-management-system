"use client";

import { useState } from "react";
import { missing } from "@/components/Toast";

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const REASONS = ["Scholarship", "Sibling discount", "Staff child", "Early payment", "Hardship"];

/** Ask for a discount on one bill. The amount is the bill's whole discount. */
export default function DiscountForm({ billed, current, busy, onSubmit, onClose }: {
  billed: number; current: number; busy: boolean;
  onSubmit: (amount: number, reason: string) => void; onClose: () => void;
}) {
  const [typed, setTyped] = useState(current > 0 ? String(current) : "");
  const [reason, setReason] = useState("");
  const amount = typed.trim() === "" ? NaN : Math.round(Number(typed.replace(/,/g, "")) * 100) / 100;
  const problem = !(amount >= 0) ? null : amount > billed ? `The bill is only ${ngn(billed)}.`
    : amount === current ? "That is the discount this bill already has." : null;

  function submit() {
    if (busy || missing([
      [!(amount >= 0), "discount", "Enter the discount, or 0 for none."],
      [!!problem, "discount", problem ?? ""],
      [reason.trim().length < 5, "discount-why", "Say why, in a few words."],
    ])) return;
    onSubmit(amount, reason.trim());
  }

  return (
    <form noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}
          className="rounded-md border border-line bg-white p-3 space-y-3 whitespace-normal text-left">
      <div className="flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Discount on this bill (NGN)</span>
          <input data-field="discount" autoFocus inputMode="decimal" value={typed} onChange={(e) => setTyped(e.target.value)}
                 className="w-36 rounded border border-line px-2 py-1.5 text-sm tabular" />
        </label>
        <div className="flex flex-wrap gap-2">
          {[10, 25, 50, 100].map((p) => (
            <button key={p} type="button" onClick={() => setTyped(String(Math.round(billed * p) / 100))}
                    className="rounded-full border border-line px-3 py-1 text-xs hover:bg-paper">{p}%</button>
          ))}
          {current > 0 && (
            <button type="button" onClick={() => setTyped("0")}
                    className="rounded-full border border-line px-3 py-1 text-xs hover:bg-paper">Remove it</button>
          )}
        </div>
        <label className="block grow basis-52 max-w-sm">
          <span className="block text-xs text-ink-soft mb-1">Why?</span>
          <input data-field="discount-why" list="discount-reasons" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
                 placeholder="e.g. Staff child" className="w-full rounded border border-line px-2 py-1.5 text-sm" />
          <datalist id="discount-reasons">{REASONS.map((r) => <option key={r} value={r} />)}</datalist>
        </label>
      </div>
      <p className={`text-sm ${problem ? "text-sanction" : "text-ink-soft"}`}>
        {problem ?? (amount >= 0
          ? <>The bill goes from <b className="tabular">{ngn(billed - current)}</b> to <b className="tabular text-ink">{ngn(billed - amount)}</b> once the principal or proprietor approves.</>
          : "The principal or proprietor must approve it before the bill changes.")}
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Sending…" : "Ask for approval"}</button>
        <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">Close</button>
      </div>
    </form>
  );
}
