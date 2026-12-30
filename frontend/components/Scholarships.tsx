"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { askApproval, failure, SENT } from "@/lib/approvals";
import { isoIn, naira, ngn, nice, number } from "@/lib/due";
import { useToast, missing } from "@/components/Toast";
import ReasonForm from "@/components/ReasonForm";
import Panel from "@/components/Panel";

type Award = {
  id: string; student_id: string; name: string; admission_number: string; worth: string; ends_on: string;
  reason: string; given: number; bills: number; asked_by: string; approved_by: string; started_on: string; ended: string | null;
};
type List = { current: Award[]; past: Award[]; this_term: number };
type Student = { id: string; admission_number: string; first_name: string; last_name: string; is_active?: boolean };

const REASONS = ["Best in entrance exam", "Academic excellence", "Staff child", "Orphan", "Hardship", "Sports or talent"];
const box = "rounded border border-line bg-white px-2 py-1.5 text-sm";
const named = (s: Student) => `${s.first_name} ${s.last_name} (${s.admission_number})`;

function GiveForm({ students, busy, onSubmit, onClose }: {
  students: Student[]; busy: boolean; onClose: () => void;
  onSubmit: (studentId: string, reason: string, s: { percent?: number; amount?: number; ends_on: string; this_term: boolean }) => void;
}) {
  const [who, setWho] = useState("");
  const [kind, setKind] = useState<"percent" | "amount">("percent");
  const [typed, setTyped] = useState("50");
  const [ends, setEnds] = useState(isoIn(365));
  const [thisTerm, setThisTerm] = useState(false);
  const [reason, setReason] = useState("");
  const student = students.find((s) => named(s) === who);
  const value = number(typed);
  const problem = who && !student ? "Choose the student from the list."
    : typed && !(value > 0) ? "Enter a number above zero."
    : kind === "percent" && (value > 100 || !Number.isInteger(value)) && typed ? "Enter a whole number from 1 to 100."
    : !ends || ends < isoIn(0) ? "The end date must be today or later." : null;

  function submit() {
    if (busy || missing([
      [!student, "sch-student", "Choose the student from the list."],
      [!(value > 0), "sch-value", "Enter a number above zero."],
      [kind === "percent" && (value > 100 || !Number.isInteger(value)), "sch-value", "Enter a whole number from 1 to 100."],
      [!ends || ends < isoIn(0), "sch-until", "Choose today or a later day."],
      [reason.trim().length < 5, "sch-why", "Say why, in a few words."],
    ])) return;
    onSubmit(student!.id, reason.trim(), { [kind]: value, ends_on: ends, this_term: thisTerm });
  }

  return (
    <form noValidate onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
          className="rounded-md border border-line bg-white p-3 space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="block grow basis-56 max-w-sm">
          <span className="block text-xs text-ink-soft mb-1">Student</span>
          <input data-field="sch-student" autoFocus list="scholarship-students" value={who} onChange={(e) => setWho(e.target.value)}
                 placeholder="Type a name or admission number" className={`${box} w-full`} />
          <datalist id="scholarship-students">{students.map((s) => <option key={s.id} value={named(s)} />)}</datalist>
        </label>
        <div>
          <span className="block text-xs text-ink-soft mb-1">Off each bill</span>
          <div className="flex">
            <input data-field="sch-value" aria-label={kind === "percent" ? "Share of each bill, in percent" : "Amount off each bill, in naira"} inputMode="decimal"
                   value={typed} onChange={(e) => setTyped(e.target.value)} className={`${box} w-28 rounded-r-none tabular`} />
            <select aria-label="Percent or naira" value={kind} onChange={(e) => { setKind(e.target.value as typeof kind); setTyped(""); }}
                    className={`${box} rounded-l-none border-l-0`}>
              <option value="percent">%</option>
              <option value="amount">naira</option>
            </select>
          </div>
        </div>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Until</span>
          <input data-field="sch-until" type="date" value={ends} min={isoIn(0)} onChange={(e) => setEnds(e.target.value)} className={box} />
        </label>
        <label className="block grow basis-52 max-w-sm">
          <span className="block text-xs text-ink-soft mb-1">Why?</span>
          <input data-field="sch-why" list="scholarship-reasons" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)}
                 placeholder="e.g. Best in entrance exam" className={`${box} w-full`} />
          <datalist id="scholarship-reasons">{REASONS.map((r) => <option key={r} value={r} />)}</datalist>
        </label>
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" checked={thisTerm} onChange={(e) => setThisTerm(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0" />
        <span>Also take it off this term&apos;s bill, if it has been issued</span>
      </label>
      <p className={`text-sm ${problem ? "text-sanction" : "text-ink-soft"}`}>
        {problem ?? "Once the principal or proprietor approves, every new bill carries it by itself until the end date. It replaces any scholarship the student has now."}
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Sending…" : "Ask for approval"}</button>
        <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">Close</button>
      </div>
    </form>
  );
}

/** Who pays less, how much it costs the school, and until when. */
export default function Scholarships({ students, canAsk, decides, onChanged }: {
  students: Student[]; canAsk: boolean; decides: boolean; onChanged: () => void;
}) {
  const toast = useToast();
  const [list, setList] = useState<List | null>(null);
  const [giving, setGiving] = useState(false);
  const [stopping, setStopping] = useState<string | null>(null);
  const [showPast, setShowPast] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<List>("/api/scholarships").then(setList).catch(() => {});      // offline: nothing to show
  }, []);
  useEffect(() => { load(); }, [load]);

  async function run(work: () => Promise<unknown>, said: string) {
    setBusy(true);
    try {
      await work();
      toast.ok(said);
      setGiving(false); setStopping(null);
      load(); onChanged();
    } catch (e) { toast.err(failure(e)); }
    finally { setBusy(false); }
  }

  if (!list) return null;
  return (
    <section className="rounded-lg border border-line bg-card p-4 space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-sm font-medium">Scholarships</h2>
          <p className="mt-0.5 text-sm text-ink-soft">
            {list.current.length === 0 ? "No student has one now. A scholarship is approved once and comes off every new bill."
              : <>{list.current.length} student{list.current.length === 1 ? "" : "s"}, <b className="tabular text-ink">{ngn(list.this_term)}</b> off this term&apos;s bills.</>}
          </p>
        </div>
        {canAsk && <button onClick={() => setGiving(true)} className="btn-secondary btn-sm">Give a scholarship</button>}
      </div>

      {giving && (
        <Panel title="Give a scholarship" onClose={() => setGiving(false)}>
          <GiveForm students={students.filter((s) => s.is_active !== false)} busy={busy} onClose={() => setGiving(false)}
                    onSubmit={(id, reason, s) => run(() => askApproval("scholarship", id, reason, undefined, undefined, s), SENT)} />
        </Panel>
      )}

      {list.current.length > 0 && (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {list.current.map((a) => (
            <li key={a.id} className="px-3 py-2.5 space-y-2">
              <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                <div className="min-w-0 grow basis-56">
                  <p className="text-sm break-words">{a.name} <span className="text-xs tabular text-ink-soft whitespace-nowrap">{a.admission_number}</span></p>
                  <p className="text-xs text-ink-soft break-words">{a.reason}. Approved by {a.approved_by}.</p>
                </div>
                <div className="text-sm sm:text-right">
                  <p className="font-medium">{naira(a.worth)}</p>
                  <p className="text-xs text-ink-soft">Until {nice(a.ends_on)}{a.bills > 0 && `, ${ngn(a.given)} so far`}</p>
                </div>
                {decides && stopping !== a.id && (
                  <button onClick={() => setStopping(a.id)} disabled={busy} className="text-sm text-sanction underline underline-offset-2">Stop</button>
                )}
              </div>
              {stopping === a.id && (
                <ReasonForm title={`Stop ${a.name}'s scholarship? New bills will be charged in full. Bills already issued stay as they are.`}
                            action="Stop it" hint="e.g. results below the agreed average" busy={busy} onClose={() => setStopping(null)}
                            onSubmit={(reason) => run(() => api(`/api/scholarships/${a.id}/stop`, {
                              method: "POST", body: JSON.stringify({ reason }) }), "Stopped. New bills will be charged in full.")} />
              )}
            </li>
          ))}
        </ul>
      )}

      {list.past.length > 0 && (
        <div>
          <button onClick={() => setShowPast(!showPast)} aria-expanded={showPast} className="text-sm underline underline-offset-2 hover:text-ink-soft">
            {showPast ? "Hide" : "Show"} {list.past.length} that ended
          </button>
          {showPast && (
            <ul className="mt-2 space-y-2 text-sm">
              {list.past.map((a) => (
                <li key={a.id} className="break-words">{a.name}: {naira(a.worth)}{a.bills > 0 && `, ${ngn(a.given)} in all`}
                  <span className="block text-xs text-ink-soft">{a.ended}</span></li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
