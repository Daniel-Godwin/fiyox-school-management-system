"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import ReasonForm from "@/components/ReasonForm";
import { useToast, missing } from "@/components/Toast";
import { ask } from "@/components/Ask";

type Closing = {
  id: string; day: string; expected: number; counted: number; difference: number;
  entries: number; note: string | null; closed_by: string | null; signed_by: string | null;
  reopened: { by: string | null; reason: string | null } | null; can_sign: boolean;
};
type Days = { closings: Closing[]; not_counted: string[] };
type Day = { day: string; expected: number; entries: number; closing: Closing | null };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const nice = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

function Difference({ value }: { value: number }) {
  if (value === 0) return <span className="font-medium text-ledger">Agrees</span>;
  return <span className="font-medium text-sanction">{ngn(Math.abs(value))} {value < 0 ? "short" : "over"}</span>;
}

/** Count the day's cash, have someone else sign it, and lock it. */
export default function CashClosing({ day, canCount, decides, onPickDay, refresh }: {
  day: string; canCount: boolean; decides: boolean;
  onPickDay: (day: string) => void; refresh: unknown;
}) {
  const toast = useToast();
  const [days, setDays] = useState<Days | null>(null);
  const [now, setNow] = useState<Day | null>(null);
  const [counted, setCounted] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [reopening, setReopening] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [a, b] = await Promise.all([
        api<Days>("/api/fees/cash"),
        api<Day>(`/api/fees/cash/day?day=${day}`),
      ]);
      setDays(a); setNow(b);
    } catch { setError("The cash count needs a connection. Try again when you are online."); }
  }, [day]);
  useEffect(() => { setCounted(""); setNote(""); load(); }, [load, refresh]);

  async function send(path: string, body: unknown, done: string) {
    setBusy(true);
    try {
      await api(`/api/fees/cash/${path}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      toast.ok(done); setReopening(null); setCounted(""); setNote("");
      await load();
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Not saved. Check your connection.");
    } finally { setBusy(false); }
  }

  if (error) return <p className="text-sm text-ink-soft">{error}</p>;
  if (!days || !now) return <p className="text-sm text-ink-soft">Loading the cash count…</p>;

  const amount = Number(counted.replace(/,/g, ""));
  const typed = counted.trim() !== "" && !Number.isNaN(amount) && amount >= 0;
  const difference = typed ? Math.round((amount - now.expected) * 100) / 100 : 0;
  const waiting = days.closings.filter((c) => !c.signed_by && !c.reopened);

  return (
    <div className="space-y-4 border-t border-line pt-4">
      <h3 className="text-sm font-semibold">Close the day&apos;s cash</h3>

      {days.not_counted.length > 0 && (
        <div className="rounded-md border border-brass bg-brass/10 p-3 text-sm">
          <p>Cash was taken on {days.not_counted.length === 1 ? "a day that was" : "days that were"} never counted:</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {days.not_counted.map((d) => (
              <button key={d} onClick={() => onPickDay(d)} className="btn-secondary btn-sm">{nice(d)}</button>
            ))}
          </div>
        </div>
      )}

      {now.closing ? (
        <p className="text-sm">
          <b>{nice(day)}</b> is closed. {ngn(now.closing.counted)} was counted by {now.closing.closed_by}. <Difference value={now.closing.difference} />
        </p>
      ) : canCount ? (
        <form noValidate className="space-y-3" onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          if (missing([[!typed, "cash-count", "Count the cash and enter it here."], [difference !== 0 && !note.trim(), "cash-note", "Say why the count is different."]])) return;
          if (await ask(`Close the cash for ${nice(day)} at ${ngn(amount)}?\n\nAfter this, no cash can be recorded or cancelled for that day unless the principal or proprietor reopens it.`, { yes: "Close the day" }))
            send("close", { day, counted: amount, note: note.trim() || null }, "Day closed. It now waits for a signature.");
        }}>
          <div className="flex flex-wrap items-end gap-3">
            <div className="text-sm">
              <p className="text-xs text-ink-soft mb-1">Recorded for {nice(day)}</p>
              <p className="py-2 tabular"><b>{ngn(now.expected)}</b> <span className="text-xs text-ink-soft">in {now.entries} cash {now.entries === 1 ? "entry" : "entries"}</span></p>
            </div>
            <label className="block">
              <span className="block text-xs text-ink-soft mb-1">Cash you counted (NGN)</span>
              <input data-field="cash-count" inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)}
                     className="w-40 rounded border border-line bg-white px-3 py-2 text-sm tabular" />
            </label>
            {typed && <p className="py-2 text-sm"><Difference value={difference} /></p>}
            <button type="submit" disabled={busy} className="btn-primary">{busy ? "Saving…" : "Close the day"}</button>
          </div>
          {typed && difference !== 0 && (
            <label className="block max-w-xl">
              <span className="block text-xs text-ink-soft mb-1">Why is it different?</span>
              <input data-field="cash-note" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)}
                     placeholder="e.g. 500 spent on diesel, receipt in the file"
                     className="w-full rounded border border-line bg-white px-3 py-2 text-sm" />
            </label>
          )}
        </form>
      ) : (
        <p className="text-sm text-ink-soft">{nice(day)} is not closed yet. The bursar counts the cash first.</p>
      )}

      {days.closings.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs text-ink-soft">
            Last 30 days{waiting.length > 0 && <>, <b className="text-ink">{waiting.length} waiting for a signature</b></>}
          </p>
          <ul className="rounded-md border border-line divide-y divide-line">
            {days.closings.map((c) => (
              <li key={c.id} className="px-3 py-2 text-sm space-y-2">
                <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                  <div className="min-w-0">
                    <p className={c.reopened ? "text-ink-soft" : ""}>
                      <span className="font-medium">{nice(c.day)}</span>{" "}
                      <span className={`tabular ${c.reopened ? "line-through" : ""}`}>{ngn(c.counted)}</span>{" "}
                      {!c.reopened && <Difference value={c.difference} />}
                    </p>
                    <p className="text-xs text-ink-soft break-words">
                      Counted by {c.closed_by}
                      {c.signed_by ? `, signed by ${c.signed_by}` : c.reopened ? "" : ", not signed yet"}
                      {c.note && <>. {c.note}</>}
                    </p>
                    {c.reopened && <p className="text-xs text-sanction break-words">Reopened by {c.reopened.by}: {c.reopened.reason}</p>}
                  </div>
                  <div className="flex gap-3">
                    {c.can_sign && (
                      <button disabled={busy} className="btn-primary btn-sm"
                              onClick={async () => {
                                if (await ask(`Sign the cash for ${nice(c.day)}?\n\nYou confirm that ${ngn(c.counted)} was handed over.`, { yes: "Sign" }))
                                  send(`${c.id}/sign`, null, "Signed.");
                              }}>Sign</button>
                    )}
                    {decides && !c.reopened && reopening !== c.id && (
                      <button disabled={busy} onClick={() => setReopening(c.id)}
                              className="text-xs text-ink-soft underline underline-offset-2 hover:text-sanction">Reopen</button>
                    )}
                  </div>
                </div>
                {reopening === c.id && (
                  <ReasonForm title={`Reopen ${nice(c.day)}? The cash must be counted again.`} action="Reopen the day"
                              hint="e.g. one teller was missed" busy={busy} onClose={() => setReopening(null)}
                              onSubmit={(reason) => send(`${c.id}/reopen`, { reason }, "Reopened. Count it again when it is right.")} />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
