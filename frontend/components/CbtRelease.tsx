"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { cbtChanged, classWith, num, type Results } from "@/lib/cbt";
import { ask } from "@/components/Ask";
import Panel from "@/components/Panel";
import ReasonForm from "@/components/ReasonForm";
import { missing, useToast } from "@/components/Toast";

const box = "w-full rounded border border-line bg-white px-3 py-2 text-sm";
const day = (iso: string | null) => iso ? new Date(iso).toLocaleString("en-GB",
  { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true }) : "";

/** Where the scores are between marking and the student, and the next step for
 *  whoever is looking. */
export default function CbtRelease({ data, onChanged }: { data: Results; onChanged: () => void }) {
  const toast = useToast();
  const s = data.scores;
  const [panel, setPanel] = useState<"send" | "approve" | null>(null);
  const [returning, setReturning] = useState(false);
  const [busy, setBusy] = useState(false);
  const base = `/api/cbt/exams/${data.exam_id}/scores`;
  const late = data.rows.filter((r) => r.late_waiting).length;
  const writing = data.rows.some((r) => r.status === "in_progress");

  async function go(step: string, body: object, done: string | ((r: Approved) => string)) {
    setBusy(true);
    try {
      const r = await api<Approved>(`${base}/${step}`, { method: "POST", body: JSON.stringify(body) });
      toast.ok(typeof done === "string" ? done : done(r));
      setPanel(null);
      setReturning(false);
      cbtChanged();
    } catch (e) { toast.err(failure(e)); }
    setBusy(false);
    onChanged();
  }

  const where = data.component ? `the ${data.component.name} column of Score Entry` : null;
  const lines: Record<string, [string, string]> = {
    open: ["Not sent for approval yet", s.shown_at_once
      ? "This is a practice test, so students already see their score. They see the corrections when the test is closed."
      : "Students only see that their test was received."],
    sent: [`Waiting for approval`, `Sent by ${s.sent_by ?? "the teacher"}, ${day(s.sent_at)}. Students cannot see any score yet.`],
    returned: [`Returned by ${s.decided_by ?? "the principal"}`, s.note],
    approved: ["Approved", `By ${s.decided_by ?? "the principal"}, ${day(s.decided_at)}. Students can see their scores and corrections, except those whose results are withheld for unpaid fees.`],
  };
  const [title, text] = lines[s.status];
  const stop = data.submitted === 0 ? null
    : data.status !== "closed" || writing ? "Close the test before you send the scores."
    : late ? `${late} student${late === 1 ? " has" : "s have"} late answers waiting. Open the paper and accept or refuse them first.`
    : data.to_mark ? "Mark the written answers before you send the scores." : null;

  return (
    <section className={`rounded-xl border bg-card p-4 space-y-3 ${s.status === "returned" ? "border-sanction/40" : s.status === "approved" ? "border-ledger/40" : "border-line"}`}>
      <div>
        <h2 className="font-semibold">{title}</h2>
        <p className="text-sm text-ink-soft break-words">{text}</p>
        {s.extra_marks > 0 && (
          <p className="mt-1 text-sm break-words">{s.status === "approved" ? "" : "Asked for: "}{num(s.extra_marks)} extra mark{s.extra_marks === 1 ? "" : "s"} for everyone. {s.extra_reason}</p>
        )}
        {s.status === "approved" && s.note && <p className="mt-1 text-sm break-words">Note: {s.note}</p>}
      </div>

      {s.can_edit && data.submitted > 0 && (stop
        ? <p className="text-sm text-brass-ink">{stop}</p>
        : <button onClick={() => setPanel("send")} className="btn-primary btn-sm">{s.status === "returned" ? "Send again" : "Send for approval"}</button>)}
      {s.can_take_back && (
        <button disabled={busy} className="btn-secondary btn-sm" onClick={async () => {
          if (await ask("Take these scores back?\n\nYou can correct them and send them again.", { yes: "Take back" })) go("take-back", {}, "Taken back.");
        }}>Take back</button>
      )}
      {s.own_test && <p className="text-sm text-ink-soft">You set this test or sent its scores, so another person must approve them.</p>}
      {(s.can_decide || s.own_test || s.can_reopen) && (returning ? (
        <ReasonForm title={s.can_reopen ? "Take the approval back?" : "Return these scores to the teacher?"} action="Return" back="Go back"
                    hint="e.g. question 4 has the wrong answer" busy={busy}
                    onClose={() => setReturning(false)} onSubmit={(note) => go("return", { note }, "Returned to the teacher.")} />
      ) : (
        <div className="flex flex-wrap gap-2">
          {s.can_decide && <button onClick={() => setPanel("approve")} className="btn-primary btn-sm">Review and approve</button>}
          <button onClick={() => setReturning(true)} className="btn-secondary btn-sm">Return to the teacher</button>
        </div>
      ))}

      {panel && (
        <ReleasePanel data={data} deciding={panel === "approve"} busy={busy} where={where} onClose={() => setPanel(null)}
                      onSend={(b) => go("send", b, "Sent for approval.")}
                      onApprove={(b) => go("approve", { ...b, seen_sent_at: s.sent_at }, approvedWords)} />
      )}
    </section>
  );
}

type Approved = { recorded: number; kept_typed: number; locked: number };
const approvedWords = (r: Approved) => ["Approved.",
  r.recorded ? `${r.recorded} score${r.recorded === 1 ? "" : "s"} put in Score Entry.` : "",
  r.kept_typed ? `${r.kept_typed} typed score${r.kept_typed === 1 ? " was" : "s were"} kept.` : "",
  r.locked ? `${r.locked} left alone because the term results are already approved.` : ""].filter(Boolean).join(" ");

function ReleasePanel({ data, deciding, busy, where, onClose, onSend, onApprove }: {
  data: Results; deciding: boolean; busy: boolean; where: string | null; onClose: () => void;
  onSend: (b: object) => void; onApprove: (b: object) => void;
}) {
  const s = data.scores;
  const [extra, setExtra] = useState(s.extra_marks ? num(s.extra_marks) : "");
  const [why, setWhy] = useState(s.extra_reason);
  const [note, setNote] = useState("");
  const [replace, setReplace] = useState(s.replace_typed);
  const full = Math.max(0, ...data.rows.map((r) => r.max_score));
  const n = extra.trim() === "" ? 0 : Number(extra);
  const good = n >= 0 && n < full;
  const before = classWith(data.rows, 0, data.pass_mark), after = good ? classWith(data.rows, n, data.pass_mark) : null;
  const typed = data.rows.filter((r) => r.typed !== null);

  return (
    <Panel title={deciding ? "Approve these scores" : "Send for approval"} sub={data.title} onClose={onClose}>
      <form noValidate className="space-y-4" onSubmit={(e) => {
        e.preventDefault();
        if (missing([[!good, "extra", `From 0 to less than ${num(full)}.`],
          [!deciding && n > 0 && why.trim().length < 3, "why", "Say why the class needs extra marks."],
          [deciding && n > s.extra_marks && note.trim().length < 3, "note", "You are giving more than was asked for. Say why."]])) return;
        if (deciding) onApprove({ extra_marks: n, note: note.trim() });
        else onSend({ extra_marks: n, extra_reason: why.trim(), replace_typed: replace });
      }}>
        <label className="block text-sm">
          <span className="block font-medium mb-1">Extra marks for the whole class</span>
          <input data-field="extra" type="number" inputMode="decimal" min={0} step="any" value={extra} placeholder="0"
                 onChange={(e) => setExtra(e.target.value)} className={`${box} max-w-28`} />
          <span className="mt-1 block text-ink-soft">{n > 0 && good && full
            ? `${Math.round(n / full * 1000) / 10}% of the test. Nobody goes above ${num(full)}, and each student's own score is kept.`
            : "Leave empty if none are needed."}</span>
        </label>
        {good && full > 0 && n / full > 0.1 && (
          <p className="rounded-lg border border-brass/50 bg-brass/10 p-3 text-sm">This is more than 10% of the test.</p>
        )}
        {!deciding && n > 0 && (
          <label className="block text-sm"><span className="block font-medium mb-1">Why?</span>
            <input data-field="why" className={box} value={why} maxLength={300} onChange={(e) => setWhy(e.target.value)} placeholder="e.g. most of the class did not finish" />
          </label>
        )}
        {deciding && s.extra_marks > 0 && <p className="text-sm break-words">The teacher asked for {num(s.extra_marks)}: {s.extra_reason}</p>}

        {before && (
          <table className="w-full text-sm">
            <thead><tr className="border-b border-line text-left text-ink-soft">
              <th className="py-1.5 pr-3 font-medium">Class of {before.of}</th><th className="px-3 py-1.5 text-right font-medium">As earned</th>
              <th className="py-1.5 pl-3 text-right font-medium">With extra marks</th></tr></thead>
            <tbody className="tabular">
              <tr className="border-b border-line"><td className="py-1.5 pr-3">Average</td><td className="px-3 text-right">{before.average}%</td><td className="pl-3 text-right font-semibold">{after ? `${after.average}%` : "—"}</td></tr>
              <tr><td className="py-1.5 pr-3">Passed ({data.pass_mark}% or more)</td><td className="px-3 text-right whitespace-nowrap">{before.passed} ({before.pass}%)</td><td className="pl-3 text-right font-semibold whitespace-nowrap">{after ? `${after.passed} (${after.pass}%)` : "—"}</td></tr>
            </tbody>
          </table>
        )}

        {typed.length > 0 && (deciding ? (
          <p className="text-sm">{typed.length} student{typed.length === 1 ? " has" : "s have"} a typed score already. {s.replace_typed ? "The teacher asked to replace it with the test score." : "It will be kept."}</p>
        ) : (
          <fieldset className="text-sm space-y-1.5">
            <legend className="font-medium mb-1">{typed.length} student{typed.length === 1 ? " already has" : "s already have"} a typed score in {data.component?.name}</legend>
            <ul className="text-ink-soft">{typed.slice(0, 5).map((r) => <li key={r.attempt_id} className="break-words">{r.student_name}: typed {num(r.typed!)}, test gives {num(r.for_sheet ?? 0)}</li>)}
              {typed.length > 5 && <li>and {typed.length - 5} more</li>}</ul>
            <label className="flex items-center gap-2.5"><input type="radio" name="typed" checked={!replace} onChange={() => setReplace(false)} /> Keep the typed scores</label>
            <label className="flex items-center gap-2.5"><input type="radio" name="typed" checked={replace} onChange={() => setReplace(true)} /> Use the test scores instead</label>
          </fieldset>
        ))}
        {deciding && (
          <label className="block text-sm"><span className="block font-medium mb-1">Note {n > s.extra_marks ? "" : "(optional)"}</span>
            <input data-field="note" className={box} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
          </label>
        )}
        <p className="text-sm text-ink-soft">{deciding
          ? `Students will see their scores and corrections${where ? `, and the scores go into ${where}` : ""}. Your name is kept with this decision.`
          : "The principal or admin looks at the scores next. You cannot change them while they wait."}</p>
        <button type="submit" disabled={busy} className="btn-primary w-full sm:w-auto">{busy ? "Saving…" : deciding ? "Approve scores" : "Send for approval"}</button>
      </form>
    </Panel>
  );
}
