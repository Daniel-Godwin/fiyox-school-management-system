"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { fromBox, when } from "@/lib/when";
import CbtTimes, { goodPin, timesFrom } from "@/components/CbtTimes";
import Panel from "@/components/Panel";
import { missing, useToast } from "@/components/Toast";

export type Settings = {
  id: string; title: string; instructions: string; status: string; scores_status: string; has_sittings: boolean;
  duration_minutes: number; max_attempts: number; opens_at: string | null; closes_at: string | null; pin: string | null;
  shuffle_questions: boolean; shuffle_options: boolean; show_results_immediately: boolean; proctored: boolean;
  component_id: string | null;
};

/** The test's settings at a glance, and the form that changes them. */
export default function CbtSettings({ exam, onSaved, children }: { exam: Settings; onSaved: () => void; children?: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const done = exam.scores_status === "sent" || exam.scores_status === "approved";
  const rows: [string, string][] = [
    ["Opens", exam.opens_at ? when(exam.opens_at) : exam.status === "draft" ? "When you publish it" : "Already open"],
    ["Closes", exam.closes_at ? when(exam.closes_at) : "When you close it"],
    ["Time allowed", `${exam.duration_minutes} minutes`],
    ["Attempts", String(exam.max_attempts)],
    ["PIN to start", exam.pin ?? "None"],
    ["Watched for cheating", exam.proctored ? "Yes" : "No"],
  ];
  return (
    <section className="rounded-lg border border-line bg-card px-4 py-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">Settings</h2>
        {!done && <button onClick={() => setOpen(true)} className="btn-secondary btn-sm">Change settings</button>}
      </div>
      <div className={children ? "mt-2 grid gap-x-8 gap-y-3 lg:grid-cols-[1.5fr_1fr]" : "mt-2"}>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
          {rows.map(([k, v]) => <div key={k}><dt className="text-xs text-ink-soft">{k}</dt><dd className="font-medium tabular break-words">{v}</dd></div>)}
        </dl>
        {children}
      </div>
      {exam.instructions && <p className="mt-3 text-sm break-words whitespace-pre-line"><span className="text-ink-soft">Instructions: </span>{exam.instructions}</p>}
      {open && <Form exam={exam} onClose={() => setOpen(false)} onSaved={() => { setOpen(false); onSaved(); }} />}
    </section>
  );
}

function Form({ exam, onClose, onSaved }: { exam: Settings; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [f, setF] = useState(exam);
  const [times, setTimes] = useState(timesFrom(exam));
  const [busy, setBusy] = useState(false);
  const fixed = exam.has_sittings;
  const box = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm disabled:bg-paper disabled:text-ink-soft";
  const tick = (key: "shuffle_questions" | "shuffle_options" | "proctored" | "show_results_immediately", label: string, more?: string, off = fixed) => (
    <label className="flex items-start gap-2.5 text-sm">
      <input type="checkbox" className="mt-1" checked={f[key]} disabled={off} onChange={(e) => setF({ ...f, [key]: e.target.checked })} />
      <span>{label}{more && <span className="block text-ink-soft">{more}</span>}</span>
    </label>
  );

  async function save(e: React.FormEvent) {
    e.preventDefault();
    const mins = Number(f.duration_minutes), tries = Number(f.max_attempts);
    if (missing([[!f.title.trim(), "title", "Give the test a title."],
      [!(mins >= 1 && mins <= 300), "duration", "From 1 to 300 minutes."], [!(tries >= 1 && tries <= 10), "attempts", "From 1 to 10."],
      [!!times.opens && !!times.closes && times.closes <= times.opens, "closes", "This must be after the opening time."],
      [!goodPin(times.pin), "pin", "Use 4 to 6 numbers."]])) return;
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${exam.id}`, { method: "PATCH", body: JSON.stringify({
        title: f.title.trim(), instructions: f.instructions.trim(), max_attempts: tries, pin: times.pin || null, closes_at: fromBox(times.closes),
        show_results_immediately: f.show_results_immediately,
        ...(fixed ? {} : { duration_minutes: mins, opens_at: fromBox(times.opens), shuffle_questions: f.shuffle_questions, shuffle_options: f.shuffle_options, proctored: f.proctored }),
      }) });
      toast.ok("Settings saved.");
      onSaved();
    } catch (x) { toast.err(x instanceof ApiError ? x.message : "Could not save. Try again."); setBusy(false); }
  }

  return (
    <Panel title="Test settings" sub={fixed ? "Students have started, so the length and rules are fixed." : undefined} onClose={onClose}>
      <form noValidate onSubmit={save} className="space-y-4">
        <label className="block text-sm"><span className="mb-1 block font-medium">Title</span>
          <input data-field="title" className={box} maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Instructions</span>
          <textarea className={`${box} min-h-20`} value={f.instructions} onChange={(e) => setF({ ...f, instructions: e.target.value })} /></label>
        <div className="grid grid-cols-2 gap-4">
          <label className="block text-sm"><span className="mb-1 block font-medium">Minutes</span>
            <input data-field="duration" type="number" inputMode="numeric" className={box} disabled={fixed} value={f.duration_minutes || ""} onChange={(e) => setF({ ...f, duration_minutes: Number(e.target.value) })} /></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Attempts</span>
            <input data-field="attempts" type="number" inputMode="numeric" className={box} value={f.max_attempts || ""} onChange={(e) => setF({ ...f, max_attempts: Number(e.target.value) })} /></label>
        </div>
        <CbtTimes value={times} onChange={setTimes} started={fixed} />
        <div className="space-y-2">
          {tick("proctored", "Watch for cheating", "Full screen, one device, no copying or leaving.")}
          {tick("shuffle_questions", "Mix the order of questions for each student")}
          {tick("shuffle_options", "Mix the order of answers for each student")}
          {!exam.component_id && tick("show_results_immediately", "Show each student their score as soon as they submit", undefined, false)}
        </div>
        <button type="submit" disabled={busy} className="btn-primary w-full sm:w-auto">{busy ? "Saving…" : "Save settings"}</button>
      </form>
    </Panel>
  );
}
