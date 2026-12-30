"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { isoIn, nice } from "@/lib/due";
import { useToast } from "@/components/Toast";
import { ask } from "@/components/Ask";

type Part = { due: string; percent: number };
type Row = { due: string; percent: string };
const SPLITS: Record<number, number[]> = { 1: [100], 2: [50, 50], 3: [40, 30, 30], 4: [25, 25, 25, 25] };
const box = "rounded border border-line bg-white px-2 py-1.5 text-sm tabular";

/** The dates a term's fees are due, for the whole school. */
export default function FeeDates({ termId, canSet, onSaved }: { termId: string; canSet: boolean; onSaved: () => void }) {
  const toast = useToast();
  const [parts, setParts] = useState<Part[] | null>(null);
  const [rows, setRows] = useState<Row[] | null>(null);      // open while editing
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<{ parts: Part[] }>(`/api/fees/dates?term_id=${termId}`)
      .then((r) => setParts(r.parts)).catch(() => {});       // offline: nothing to show
  }, [termId]);
  useEffect(() => { setParts(null); setRows(null); load(); }, [load]);

  const split = (n: number) => setRows(SPLITS[n].map((percent, i) => ({
    percent: String(percent), due: rows?.[i]?.due ?? isoIn(14 + 30 * i) })));
  const change = (i: number, x: Partial<Row>) => setRows(rows!.map((r, k) => (k === i ? { ...r, ...x } : r)));

  async function save(next: Part[]) {
    setBusy(true);
    try {
      const r = await api<{ parts: Part[] }>("/api/fees/dates", {
        method: "PUT", body: JSON.stringify({ term_id: termId, parts: next }) });
      setParts(r.parts); setRows(null);
      toast.ok(r.parts.length ? "Dates saved for every bill this term." : "This term has no due dates now.");
      onSaved();
    } catch (e) { toast.err(failure(e)); }
    finally { setBusy(false); }
  }

  if (!parts) return null;
  const total = rows?.reduce((n, r) => n + (Number(r.percent) || 0), 0) ?? 0;
  const problem = !rows ? null
    : rows.some((r) => !r.due) ? "Choose a day for each part."
    : rows.some((r, i) => i > 0 && r.due <= rows[i - 1].due) ? "Put the dates in order, each one later than the last."
    : total !== 100 ? `The shares add up to ${total}%. They must make 100%.` : null;

  return (
    <section className="rounded-lg border border-line bg-card p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-medium">When fees are due</h2>
          {!rows && (parts.length === 0
            ? <p className="mt-0.5 text-sm text-ink-soft">No dates set for this term, so nobody is shown as overdue.</p>
            : (
              <ul className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm">
                {parts.map((p) => <li key={p.due}><b className="tabular">{p.percent === 100 ? "All of it" : `${p.percent}%`}</b> by {nice(p.due)}</li>)}
              </ul>
            ))}
        </div>
        {canSet && !rows && (
          <button onClick={() => (parts.length ? setRows(parts.map((p) => ({ due: p.due, percent: String(p.percent) }))) : split(2))}
                  className="btn-secondary btn-sm">{parts.length ? "Change dates" : "Set dates"}</button>
        )}
      </div>

      {rows && (
        <form onSubmit={(e) => { e.preventDefault(); if (!problem && !busy) save(rows.map((r) => ({ due: r.due, percent: Number(r.percent) }))); }}
              className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-ink-soft">Paid in</span>
            {[1, 2, 3, 4].map((n) => (
              <button key={n} type="button" onClick={() => split(n)} aria-pressed={rows.length === n}
                      className={`rounded-full border px-3 py-1 text-xs ${rows.length === n ? "border-ink bg-ink text-white" : "border-line hover:bg-paper"}`}>
                {n === 1 ? "one part" : `${n} parts`}
              </button>
            ))}
          </div>
          <ul className="space-y-2">
            {rows.map((r, i) => (
              <li key={i} className="flex items-center gap-2 text-sm">
                <input aria-label={`Share of part ${i + 1}, in percent`} inputMode="numeric" value={r.percent} maxLength={3}
                       onChange={(e) => change(i, { percent: e.target.value.replace(/\D/g, "") })} className={`${box} w-14 shrink-0 text-right`} />
                <span className="whitespace-nowrap">% by</span>
                <input aria-label={`Day part ${i + 1} is due`} type="date" value={r.due} onChange={(e) => change(i, { due: e.target.value })} className={`${box} min-w-0`} />
              </li>
            ))}
          </ul>
          <p className={`text-sm ${problem ? "text-sanction" : "text-ink-soft"}`}>
            {problem ?? "This applies to every bill this term, including those already issued. What parents owe does not change. A family given extra time keeps its own dates."}
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={!!problem || busy} className="btn-primary btn-sm">{busy ? "Saving…" : "Save dates"}</button>
            <button type="button" onClick={() => setRows(null)} disabled={busy} className="btn-secondary btn-sm">Close</button>
            {parts.length > 0 && (
              <button type="button" disabled={busy} className="btn-danger-outline btn-sm"
                      onClick={async () => { if (await ask("Remove this term's due dates?\n\nNobody will be shown as overdue.", { yes: "Remove dates", danger: true })) save([]); }}>Remove dates</button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
