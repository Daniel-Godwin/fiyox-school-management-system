"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { num } from "@/lib/cbt";
import { missing, useToast } from "@/components/Toast";

/** The mark and a word to the student for one written answer. Pressing a number
 *  saves it at once. */
export default function CbtTheoryMark({ attemptId, questionId, max, marks, comment, onSaved }: {
  attemptId: string; questionId: string; max: number; marks: number | null; comment: string; onSaved: (marks: number, comment: string) => void;
}) {
  const toast = useToast();
  const [typed, setTyped] = useState(marks === null ? "" : num(marks));
  const [said, setSaid] = useState(comment);
  const [busy, setBusy] = useState(false);
  const field = `mark-${attemptId}-${questionId}`;
  const changed = marks === null || typed !== num(marks) || said.trim() !== comment;

  async function save(value: string) {
    const n = Number(value.replace(",", "."));
    if (missing([[value.trim() === "" || !(n >= 0 && n <= max), field, `From 0 to ${num(max)}.`]])) return;
    setBusy(true);
    try {
      await api(`/api/cbt/attempts/${attemptId}/theory`, { method: "POST", body: JSON.stringify({ question_id: questionId, marks: n, comment: said.trim() }) });
      setTyped(num(n));
      onSaved(n, said.trim());
    } catch (e) { toast.err(failure(e)); }
    setBusy(false);
  }
  return (
    <form noValidate className="space-y-3 border-t border-line pt-3 text-sm" onSubmit={(e) => { e.preventDefault(); save(typed); }}>
      {Number.isInteger(max) && max <= 10 && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Marks">
          {Array.from({ length: max + 1 }, (_, n) => (
            <button key={n} type="button" disabled={busy} aria-pressed={marks === n} onClick={() => { setTyped(String(n)); save(String(n)); }}
                    className={`h-10 min-w-10 rounded-lg border px-2 font-semibold tabular ${marks === n ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>{n}</button>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2">
        <label className="block"><span className="mb-1 block font-medium">Marks, out of {num(max)}</span>
          <input data-field={field} type="text" inputMode="decimal" value={typed} onChange={(e) => setTyped(e.target.value)} className="w-28 rounded-md border border-line bg-white px-3 py-2 tabular" /></label>
        <label className="block min-w-0 flex-1 basis-56"><span className="mb-1 block font-medium">Comment for the student (optional)</span>
          <input type="text" maxLength={1000} value={said} onChange={(e) => setSaid(e.target.value)} className="w-full rounded-md border border-line bg-white px-3 py-2" /></label>
        <button type="submit" disabled={busy || !changed} className="btn-primary">{busy ? "Saving…" : marks === null ? "Save" : changed ? "Save change" : "Saved"}</button>
      </div>
    </form>
  );
}
