"use client";

import { useState } from "react";
import { missing } from "@/components/Toast";

/** Ask why before undoing something about money. The reason is kept with it. */
export default function ReasonForm({ title, action, initial = "", hint = "e.g. typed 3,500 instead of 35,000", back = "Keep it", busy, onSubmit, onClose }: {
  title: string; action: string; initial?: string; hint?: string; back?: string; busy: boolean;
  onSubmit: (reason: string) => void; onClose: () => void;
}) {
  const [reason, setReason] = useState(initial);
  return (
    <form noValidate onSubmit={(e) => { e.preventDefault(); if (!busy && !missing([[reason.trim().length < 5, "reason", "Say why, in a few words."]])) onSubmit(reason.trim()); }}
          className="w-full rounded-md border border-sanction/40 bg-sanction/5 p-3 space-y-2">
      <label className="block">
        <span className="block text-sm font-medium text-ink mb-1">{title}</span>
        <input data-field="reason" autoFocus value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300}
               placeholder={`Why? ${hint}`}
               className="w-full rounded border border-line bg-white px-3 py-2 text-sm" />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn-danger-outline btn-sm">
          {busy ? "Saving…" : action}
        </button>
        <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">{back}</button>
      </div>
    </form>
  );
}
