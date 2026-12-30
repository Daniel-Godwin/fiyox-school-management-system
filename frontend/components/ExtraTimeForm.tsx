"use client";

import { useState } from "react";
import { missing } from "@/components/Toast";
import { isoIn, ngn, nice, number } from "@/lib/due";

type Row = { due: string; amount: string };
export type AskedDate = { due: string; amount: number | null };
const REASONS = ["Salary comes late", "Lost work", "Illness in the family", "Several children in the school"];
const box = "rounded border border-line bg-white px-2 py-1.5 text-sm tabular";

/** Ask for one family to pay later, in one part or a few. */
export default function ExtraTimeForm({ balance, hasExtra, busy, onSubmit, onClose }: {
  balance: number; hasExtra: boolean; busy: boolean;
  onSubmit: (dates: AskedDate[], reason: string) => void; onClose: () => void;
}) {
  const [rows, setRows] = useState<Row[]>([{ due: isoIn(30), amount: "" }]);
  const [reason, setReason] = useState("");
  const change = (i: number, x: Partial<Row>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...x } : r)));
  const add = () => setRows([...rows, { due: isoIn(30 * (rows.length + 1)), amount: "" }]);

  const before = rows.slice(0, -1).map((r) => number(r.amount));
  const rest = Math.round((balance - before.reduce((a, b) => a + (b || 0), 0)) * 100) / 100;
  const problem = rows.some((r) => !r.due) ? "Choose a day for each part."
    : rows[0].due < isoIn(0) ? "Extra time must end today or later."
    : rows.some((r, i) => i > 0 && r.due <= rows[i - 1].due) ? "Put the dates in order, each one later than the last."
    : before.some((a) => !(a > 0)) ? "Enter the amount for each date before the last."
    : rest <= 0 ? `Only ${ngn(balance)} is owed, so nothing is left for the last date.` : null;
  // the box the problem is in: a day, or the amount beside it
  const early = rows.findIndex((r, i) => !r.due || (i === 0 ? r.due < isoIn(0) : r.due <= rows[i - 1].due));
  const at = early >= 0 ? `extra-day-${early}` : `extra-amount-${Math.max(0, before.findIndex((a) => !(a > 0)))}`;

  function submit() {
    if (busy || missing([[!!problem, at, problem ?? ""], [reason.trim().length < 5, "extra-why", "Say why, in a few words."]])) return;
    onSubmit(rows.map((r, i) => ({ due: r.due, amount: i < rows.length - 1 ? before[i] : null })), reason.trim());
  }
  function backToSchoolDates() {
    if (!missing([[reason.trim().length < 5, "extra-why", "Say why, in a few words."]])) onSubmit([], reason.trim());
  }

  return (
    <form noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}
          className="rounded-md border border-line bg-white p-3 space-y-3 whitespace-normal text-left">
      <p className="text-sm">Give this family its own dates for the <b className="tabular">{ngn(balance)}</b> still owed.</p>
      <ul className="space-y-2">
        {rows.map((r, i) => {
          const last = i === rows.length - 1;
          return (
            <li key={i} className="flex flex-wrap items-center gap-2 text-sm">
              {last ? <span className="min-w-28 tabular">{rows.length === 1 ? "All of it" : rest > 0 ? `The rest, ${ngn(rest)}` : "The rest"}</span>
                : <input data-field={`extra-amount-${i}`} aria-label={`Amount of part ${i + 1}, in naira`} inputMode="decimal" placeholder="Amount (NGN)" value={r.amount}
                         onChange={(e) => change(i, { amount: e.target.value })} className={`${box} w-32`} />}
              <span>by</span>
              <input data-field={`extra-day-${i}`} aria-label={`Day part ${i + 1} is due`} type="date" min={isoIn(0)} value={r.due} onChange={(e) => change(i, { due: e.target.value })} className={box} />
              {rows.length > 1 && (
                <button type="button" onClick={() => setRows(rows.filter((_, k) => k !== i))} aria-label={`Remove part ${i + 1}`}
                        className="px-1 text-ink-soft hover:text-sanction">×</button>
              )}
            </li>
          );
        })}
      </ul>
      {rows.length < 6 && <button type="button" onClick={add} className="text-sm underline underline-offset-2 hover:text-ink-soft">Add another date</button>}
      <label className="block max-w-sm">
        <span className="block text-xs text-ink-soft mb-1">Why?</span>
        <input data-field="extra-why" list="extra-time-reasons" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
               placeholder="e.g. Salary comes late" className="w-full rounded border border-line px-2 py-1.5 text-sm" />
        <datalist id="extra-time-reasons">{REASONS.map((r) => <option key={r} value={r} />)}</datalist>
      </label>
      <p className={`text-sm ${problem ? "text-sanction" : "text-ink-soft"}`}>
        {problem ?? `The bill stays the same. It is not overdue before ${nice(rows[0].due)}, once the principal or proprietor approves.`}
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Sending…" : "Ask for approval"}</button>
        {hasExtra && (
          <button type="button" disabled={busy} onClick={backToSchoolDates} className="btn-secondary btn-sm">Ask to go back to the school&apos;s dates</button>
        )}
        <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">Close</button>
      </div>
    </form>
  );
}
