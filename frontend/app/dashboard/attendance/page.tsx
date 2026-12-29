"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError } from "@/lib/api";
import { cachedGet, queuedPost, putCache } from "@/lib/offline/offlineApi";
import { BRAND as C } from "@/components/Panels";
import { PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { useToast } from "@/components/Toast";

type Arm = { id: string; label: string };
type Student = {
  id: string; admission_number: string; first_name: string; last_name: string;
  gender: "male" | "female"; current_arm_id: string | null; is_active?: boolean;
};
type Session = "present" | "absent" | "late" | "sick" | "excused" | "holiday";
type Mark = { am: Session; pm: Session };
type RegisterRow = {
  student_id: string; morning_status: Session; afternoon_status: Session;
};
type Mode = "full_day" | "split";

// per-row selectable statuses (holiday is a whole-register action, not a pill)
const STATUSES: { value: Session; label: string; short: string; on: string }[] = [
  { value: "present", label: "Present", short: "P", on: "bg-ledger text-white border-ledger" },
  { value: "absent",  label: "Absent",  short: "A", on: "bg-sanction text-white border-sanction" },
  { value: "late",    label: "Late",    short: "L", on: "bg-brass text-ink border-brass" },
  { value: "sick",    label: "Sick",    short: "S", on: "bg-ink-soft text-white border-ink-soft" },
  { value: "excused", label: "Excused", short: "E", on: "bg-ink text-white border-ink" },
];
const PRESENT_LIKE = new Set<Session>(["present", "late"]);
const today = () => new Date().toISOString().slice(0, 10);
const fullName = (s: Student) => `${s.last_name} ${s.first_name}`.trim();

export default function AttendancePage() {
  const [arms, setArms] = useState<Arm[]>([]);
  const [armId, setArmId] = useState("");
  const [date, setDate] = useState(today());
  const [students, setStudents] = useState<Student[]>([]);
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [mode, setMode] = useState<Mode>("full_day");
  const [sortByAdmission, setSortByAdmission] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const toast = useToast();

  // the school's configured default roll-call mode
  useEffect(() => {
    cachedGet<{ attendance_mode?: Mode }>("/api/schools/me")
      .then((r) => { if (r.data.attendance_mode) setMode(r.data.attendance_mode); })
      .catch(() => { /* fall back to full_day */ });
  }, []);

  useEffect(() => {
    cachedGet<Arm[]>("/api/academics/arms")
      .then((a) => setArms(a.data))
      .catch(() => setNotice({ kind: "err", text: "Could not load classes. Open this page once while online so it can be used offline later." }));
  }, []);

  const load = useCallback(async () => {
    if (!armId || !date) return;
    setNotice(null);
    const registerPath = `/api/attendance/register?arm_id=${armId}&date=${date}`;
    try {
      const [all, register] = await Promise.all([
        cachedGet<Student[]>("/api/students"),
        cachedGet<RegisterRow[]>(registerPath),
      ]);
      setStudents(all.data.filter((s) => s.current_arm_id === armId && s.is_active !== false));
      setMarks(Object.fromEntries(register.data.map((r) =>
        [r.student_id, { am: r.morning_status, pm: r.afternoon_status }])));
      if (all.stale || register.stale) {
        setNotice({ kind: "ok", text: "You're offline — showing the last saved copy. Marks you take will sync automatically." });
      }
    } catch {
      setNotice({ kind: "err", text: "Could not load the register. Open it once while online to use it offline." });
    }
  }, [armId, date]);

  useEffect(() => { load(); }, [load]);

  // BOYS then GIRLS, each A–Z by name (or by admission number when toggled)
  const groups = useMemo(() => {
    const cmp = (a: Student, b: Student) => sortByAdmission
      ? a.admission_number.localeCompare(b.admission_number)
      : fullName(a).localeCompare(fullName(b));
    const boys = students.filter((s) => s.gender === "male").sort(cmp);
    const girls = students.filter((s) => s.gender === "female").sort(cmp);
    return [
      { key: "boys", label: "Boys", rows: boys },
      { key: "girls", label: "Girls", rows: girls },
    ].filter((g) => g.rows.length > 0);
  }, [students, sortByAdmission]);

  function setMark(id: string, m: Mark) { setMarks((p) => ({ ...p, [id]: m })); }
  function setBoth(id: string, s: Session) { setMark(id, { am: s, pm: s }); }
  function markAll(s: Session) {
    setMarks(Object.fromEntries(students.map((st) => [st.id, { am: s, pm: s }])));
  }

  const marked = Object.keys(marks).length;
  const allHoliday = students.length > 0 &&
    students.every((s) => marks[s.id]?.am === "holiday" && marks[s.id]?.pm === "holiday");

  // gendered day summary + session-based attendance %
  const summary = useMemo(() => {
    const per = (list: Student[]) => {
      let present = 0, absent = 0;
      list.forEach((s) => {
        const m = marks[s.id];
        if (!m) return;
        const amP = PRESENT_LIKE.has(m.am), pmP = PRESENT_LIKE.has(m.pm);
        const amH = m.am === "holiday", pmH = m.pm === "holiday";
        if (amH && pmH) return;            // holiday — not counted
        if (amP && pmP) present += 1;
        else if (!amP && !pmP) absent += 1;
        else present += 1;                  // partial day still counts as attended
      });
      return { present, absent, total: list.length };
    };
    let opened = 0, attended = 0;
    students.forEach((s) => {
      const m = marks[s.id];
      if (!m) return;
      [m.am, m.pm].forEach((v) => {
        if (v === "holiday") return;
        opened += 1;
        if (PRESENT_LIKE.has(v)) attended += 1;
      });
    });
    const boys = per(students.filter((s) => s.gender === "male"));
    const girls = per(students.filter((s) => s.gender === "female"));
    return { boys, girls, rate: opened ? Math.round((attended / opened) * 100) : 0, opened };
  }, [students, marks]);

  async function save() {
    const records = students.filter((s) => marks[s.id]).map((s) => ({
      student_id: s.id,
      morning_status: marks[s.id].am,
      afternoon_status: marks[s.id].pm,
    }));
    if (records.length === 0) {
      toast.err("Mark at least one student first.");
      return;
    }
    setSaving(true); setNotice(null);
    try {
      const label = `Attendance — ${arms.find((a) => a.id === armId)?.label ?? "class"}, ${date}`;
      const r = await queuedPost<{ created: number; updated: number; unchanged: number }>(
        "/api/attendance/mark", { arm_id: armId, date, records }, label);
      if (r.queued) {
        void putCache(`/api/attendance/register?arm_id=${armId}&date=${date}`,
          records.map((rec) => ({ student_id: rec.student_id,
            morning_status: rec.morning_status, afternoon_status: rec.afternoon_status })));
        toast.ok("Saved on this device — it will sync automatically when you're back online.");
      } else {
        const res = r.result ?? { created: 0, updated: 0, unchanged: 0 };
        const parts = [];
        if (res.created) parts.push(`${res.created} marked`);
        if (res.updated) parts.push(`${res.updated} corrected`);
        if (res.unchanged) parts.push(`${res.unchanged} unchanged`);
        toast.ok(`Register saved — ${parts.join(", ") || "no changes"}.`);
      }
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Save failed. Check your connection and try again.");
    } finally { setSaving(false); }
  }

  return (
    <div className="space-y-5">
      <PageHeader icon={<NavIcon name="attendance" className="h-5 w-5" />}
        title="Attendance"
        subtitle="Two sessions a day — morning (\) and afternoon (/). Re-saving a day corrects it; every correction is recorded in the audit trail." />

      {/* top control bar */}
      <div className="card bg-card border border-line rounded-xl p-4 sm:p-5 flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="block text-sm font-medium text-ink mb-1.5">Class</span>
          <select value={armId} onChange={(e) => setArmId(e.target.value)}
                  className="rounded-lg border border-line bg-white px-3 py-2.5 text-sm">
            <option value="">Select class…</option>
            {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="block text-sm font-medium text-ink mb-1.5">Date</span>
          <input type="date" value={date} max={today()}
                 onChange={(e) => setDate(e.target.value)}
                 className="rounded-lg border border-line bg-white px-3 py-2.5 text-sm" />
        </label>

        {/* roll-call mode segmented toggle */}
        <div className="block">
          <span className="block text-sm font-medium text-ink mb-1.5">Roll call</span>
          <div className="inline-flex rounded-md border border-line bg-white p-0.5 text-sm">
            {([["full_day", "Full day", "(AM+PM)"], ["split", "Split", "(AM / PM)"]] as const).map(([v, lbl, part]) => (
              <button key={v} onClick={() => setMode(v)}
                      className={`rounded px-3 py-1.5 font-medium whitespace-nowrap transition-colors ${
                        mode === v ? "bg-ink text-white" : "text-ink-soft hover:text-ink"}`}>
                {lbl}<span className="hidden sm:inline"> {part}</span>
              </button>
            ))}
          </div>
        </div>

        {students.length > 0 && (
          <div className="flex flex-wrap items-end gap-2 [&>button]:whitespace-nowrap">
            <button onClick={() => markAll("present")}
                    className="rounded-md border border-ledger text-ledger px-3 py-2 text-sm font-medium hover:bg-ledger hover:text-white transition-colors">
              Mark all present
            </button>
            <button onClick={() => markAll("holiday")}
                    className="rounded-md border border-line text-ink-soft px-3 py-2 text-sm font-medium hover:border-ink hover:text-ink transition-colors">
              Mark holiday
            </button>
          </div>
        )}
      </div>

      {notice && (
        <p role="status" className={`text-sm ${notice.kind === "ok" ? "text-ledger" : "text-sanction"}`}>
          {notice.text}
        </p>
      )}

      {!armId && (
        <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-6 max-w-xl">
          The register appears once a class is selected.
        </p>
      )}
      {armId && students.length === 0 && (
        <p className="text-sm text-ink-soft">No students in this class yet.</p>
      )}

      {students.length > 0 && (
        <>
          {allHoliday && (
            <div className="rounded-lg border border-brass/50 bg-brass/10 px-4 py-2.5 text-sm text-ink">
              Marked as a <strong>non-school day</strong> — these sessions are excluded from Times School Opened. Use “Mark all present” to undo.
            </div>
          )}

          {/* live gendered summary strip */}
          <div className="rounded-xl border border-line bg-card p-4 fiyox-rise">
            <div className="flex items-center justify-between gap-3 mb-3">
              <p className="text-xs uppercase tracking-wide text-ink-soft">Today&apos;s register</p>
              <p className="text-sm">
                <span className="text-xl font-bold tabular-nums"
                      style={{ color: summary.opened === 0 ? C.inkSoft : summary.rate >= 90 ? C.ledger : summary.rate >= 75 ? C.brass : C.sanction }}>
                  {summary.opened === 0 ? "—" : `${summary.rate}%`}
                </span>
                <span className="text-ink-soft"> present</span>
              </p>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {([["Boys", summary.boys], ["Girls", summary.girls]] as const).map(([lbl, g]) => (
                <div key={lbl} className="rounded-lg bg-paper px-3 py-2">
                  <div className="flex flex-wrap items-center justify-between gap-x-2 text-xs text-ink-soft">
                    <span className="font-medium text-ink">{lbl}</span>
                    <span>{g.total} enrolled</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-x-4 text-sm [&>span]:whitespace-nowrap">
                    <span><span className="font-semibold tabular-nums" style={{ color: C.ledger }}>{g.present}</span> <span className="text-ink-soft">present</span></span>
                    <span><span className="font-semibold tabular-nums" style={{ color: C.sanction }}>{g.absent}</span> <span className="text-ink-soft">absent</span></span>
                  </div>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 mt-3 text-xs text-ink-soft">
              <button onClick={() => setSortByAdmission((v) => !v)}
                      className="underline decoration-dotted hover:text-ink">
                Sort by {sortByAdmission ? "name (A–Z)" : "admission no."}
              </button>
              <span>{marked} of {students.length} marked</span>
            </div>
          </div>

          {/* register, grouped BOYS then GIRLS */}
          <div className="space-y-4">
            {groups.map((grp) => (
              <div key={grp.key} className="rounded-lg border border-line bg-card overflow-hidden">
                <div className="bg-paper px-3 py-1.5 text-xs font-semibold uppercase tracking-wide text-ink-soft">
                  {grp.label} <span className="font-normal">({grp.rows.length})</span>
                </div>
                <div className="divide-y divide-line">
                  {grp.rows.map((s) => (
                    <StudentRow key={s.id} student={s} mode={mode}
                                mark={marks[s.id]}
                                onBoth={(v) => setBoth(s.id, v)}
                                onSplit={(am, pm) => setMark(s.id, { am, pm })} />
                  ))}
                </div>
              </div>
            ))}
          </div>

          <div className="flex items-center gap-4">
            <button onClick={save} disabled={saving || marked === 0}
                    className="btn-primary">
              {saving ? "Saving…" : `Save register (${marked}/${students.length})`}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

/* ---- a single student's row ------------------------------------------- */
function StudentRow({ student, mode, mark, onBoth, onSplit }: {
  student: Student; mode: Mode; mark?: Mark;
  onBoth: (s: Session) => void; onSplit: (am: Session, pm: Session) => void;
}) {
  const [override, setOverride] = useState(false);
  const am = mark?.am, pm = mark?.pm;
  const split = !!mark && am !== pm;
  const showSplit = mode === "split" || split || override;

  return (
    <div className="px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm whitespace-nowrap">
          <span className="tabular-nums text-ink-soft mr-2">{student.admission_number}</span>
          {student.first_name} {student.last_name}
          {mark?.am === "holiday" && mark?.pm === "holiday" && (
            <span className="ml-2 text-xs text-brass">Holiday</span>
          )}
        </span>

        {mode === "full_day" && !showSplit && (
          <div className="flex flex-wrap items-center gap-1.5 w-full sm:w-auto">
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={`${student.first_name} attendance`}>
              {STATUSES.map((st) => (
                <Pill key={st.value} active={am === st.value && pm === st.value}
                      on={st.on} onClick={() => onBoth(st.value)}>{st.label}</Pill>
              ))}
            </div>
            <button onClick={() => setOverride(true)} title="Split this student's morning / afternoon"
                    className="shrink-0 rounded-md border border-line px-2.5 py-1 text-xs text-ink-soft hover:border-ink hover:text-ink transition-colors">
              AM/PM
            </button>
          </div>
        )}
      </div>

      {/* split view: morning (\) and afternoon (/) side by side */}
      {showSplit && (
        <div className="mt-2 grid sm:grid-cols-2 gap-2">
          {([["Morning \\", am, (v: Session) => onSplit(v, pm ?? v)],
             ["Afternoon /", pm, (v: Session) => onSplit(am ?? v, v)]] as const).map(([lbl, cur, set]) => (
            <div key={lbl} className="rounded-md bg-paper px-2.5 py-1.5">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] font-medium text-ink-soft">{lbl}</span>
                {mode === "full_day" && lbl.startsWith("Afternoon") && (
                  <button onClick={() => { setOverride(false); onBoth(am ?? "present"); }}
                          className="text-[11px] text-ink-soft underline decoration-dotted hover:text-ink">
                    use full day
                  </button>
                )}
              </div>
              <div className="flex flex-wrap gap-1" role="radiogroup" aria-label={`${student.first_name} ${lbl}`}>
                {STATUSES.map((st) => (
                  <Pill key={st.value} compact active={cur === st.value} on={st.on}
                        onClick={() => set(st.value)}>{st.short}</Pill>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function Pill({ active, on, onClick, compact, children }: {
  active: boolean; on: string; onClick: () => void; compact?: boolean; children: React.ReactNode;
}) {
  return (
    <button role="radio" aria-checked={active} onClick={onClick}
            className={`shrink-0 whitespace-nowrap rounded-full border font-medium transition-colors ${
              compact ? "px-2 py-0.5 text-xs" : "px-3 py-1 text-xs"} ${
              active ? on : "border-line bg-white text-ink-soft hover:border-ink"}`}>
      {children}
    </button>
  );
}
