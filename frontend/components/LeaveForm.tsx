"use client";

import { useState } from "react";
import { missing } from "@/components/Toast";
import { isoIn } from "@/lib/due";

const REASONS = ["Moved to another school", "Moved to another town", "Finished school", "Stopped coming", "Asked to leave"];

/** Take students off the roll. Nothing is deleted. */
export default function LeaveForm({ names, busy, onSubmit, onClose }: {
  names: string[]; busy: boolean; onSubmit: (leftOn: string, reason: string) => void; onClose: () => void;
}) {
  const [on, setOn] = useState(isoIn(0));
  const [reason, setReason] = useState("");

  function submit() {
    if (busy || missing([
      [!on || on > isoIn(0), "left-on", "Choose the last day, not a future day."],
      [reason.trim().length < 3, "left-why", "Say why, in a few words."],
    ])) return;
    onSubmit(on, reason.trim());
  }
  return (
    <form noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}
          className="w-full rounded-md border border-line bg-white p-3 space-y-3">
      <p className="text-sm">
        <b>{names.slice(0, 3).join(", ")}{names.length > 3 && ` and ${names.length - 3} more`}</b> will come off
        the class list, the register, score sheets and new bills. Results and receipts are kept, and anything still owed stays on the debtors list.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Last day in school</span>
          <input data-field="left-on" type="date" value={on} max={isoIn(0)} onChange={(e) => setOn(e.target.value)}
                 className="rounded border border-line bg-white px-2 py-1.5 text-sm" />
        </label>
        <label className="block grow basis-52 max-w-sm">
          <span className="block text-xs text-ink-soft mb-1">Why?</span>
          <input data-field="left-why" list="leave-reasons" value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)}
                 placeholder="e.g. Moved to another school" className="w-full rounded border border-line px-2 py-1.5 text-sm" />
          <datalist id="leave-reasons">{REASONS.map((r) => <option key={r} value={r} />)}</datalist>
        </label>
      </div>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Saving…" : "Mark as left"}</button>
        <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">Close</button>
      </div>
    </form>
  );
}
