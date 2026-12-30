"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { PageHeader, Badge } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import Pager, { matches, usePages } from "@/components/Pager";
import LeaveForm from "@/components/LeaveForm";
import { ngn, nice } from "@/lib/due";
import { useToast } from "@/components/Toast";
import StudentImport from "@/components/StudentImport";

type Student = {
  id: string;
  admission_number: string;
  first_name: string;
  last_name: string;
  gender: "male" | "female";
  is_active: boolean;
  current_arm_id: string | null;
  left_on: string | null;
  left_reason: string | null;
};

type Arm = { id: string; label: string };
type RenumRow = { student_id: string; name: string; old: string; new: string; conflict: boolean };

export default function StudentsPage() {
  const [students, setStudents] = useState<Student[] | null>(null);
  const [arms, setArms] = useState<Arm[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");

  // renumber a class (admin only)
  const [role, setRole] = useState("");
  const [schoolPrefix, setSchoolPrefix] = useState("");
  const [rOpen, setROpen] = useState(false);
  const [rForm, setRForm] = useState({ arm_id: "", prefix: "", year: "", start: "1" });
  const [rPreview, setRPreview] = useState<RenumRow[] | null>(null);
  const [rBusy, setRBusy] = useState(false);
  const isAdmin = role === "school_admin" || role === "super_admin";

  // admit form
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    admission_number: "", first_name: "", last_name: "",
    gender: "male", arm_id: "",
  });
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // transfer between arms
  const [selected, setSelected] = useState<string[]>([]);
  const [toArm, setToArm] = useState("");

  // the roll, or those who have left
  const toast = useToast();
  const [view, setView] = useState<"in" | "left">("in");
  const [leaving, setLeaving] = useState(false);
  const [returning, setReturning] = useState<{ id: string; arm: string } | null>(null);

  async function markLeft(leftOn: string, reason: string) {
    setSaving(true);
    try {
      const r = await api<{ left: number; owing: number; owed: number }>("/api/students/leave", {
        method: "POST", body: JSON.stringify({ student_ids: selected, left_on: leftOn, reason }) });
      toast.ok(`${r.left} student${r.left === 1 ? "" : "s"} marked as left.` +
        (r.owing ? ` ${ngn(r.owed)} is still owed and stays on the debtors list.` : ""));
      setSelected([]); setLeaving(false);
      load();
    } catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not reach Fiyox. Check your connection."); }
    finally { setSaving(false); }
  }

  async function bringBack(id: string, arm: string) {
    setSaving(true);
    try {
      await api(`/api/students/${id}/return`, { method: "POST", body: JSON.stringify({ arm_id: arm }) });
      toast.ok("Back on the roll.");
      setReturning(null);
      load();
    } catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not reach Fiyox. Check your connection."); }
    finally { setSaving(false); }
  }

  const load = useCallback(() => {
    api<Student[]>("/api/students")
      .then(setStudents)
      .catch((e) =>
        setError(e instanceof ApiError ? e.message : "Could not load students"),
      );
    api<Arm[]>("/api/academics/arms").then(setArms).catch(() => {});
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api<{ role: string }>("/api/auth/me").then((m) => setRole(m.role)).catch(() => {});
    api<{ admission_prefix: string | null }>("/api/schools/me")
      .then((s) => setSchoolPrefix(s.admission_prefix ?? "")).catch(() => {});
  }, []);

  async function renumber(apply: boolean) {
    if (!rForm.arm_id || !rForm.year.trim()) {
      setNotice({ kind: "err", text: "Choose a class and a year." }); return;
    }
    setRBusy(true); setNotice(null);
    try {
      const res = await api<{ preview: RenumRow[]; count: number; conflicts: number; applied: boolean }>(
        "/api/students/renumber", { method: "POST", body: JSON.stringify({
          arm_id: rForm.arm_id, year: rForm.year.trim(),
          prefix: rForm.prefix.trim() || null, start: Number(rForm.start) || 1, apply }) });
      if (res.applied) {
        setNotice({ kind: "ok", text: `Renumbered ${res.count} student(s).` });
        setRPreview(null); setRForm({ arm_id: "", prefix: "", year: "", start: "1" }); load();
      } else {
        setRPreview(res.preview);
        if (res.conflicts) setNotice({ kind: "err",
          text: `${res.conflicts} new number(s) clash with students in other classes — change the year or start number.` });
      }
    } catch (e) { setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not renumber." }); }
    finally { setRBusy(false); }
  }

  function toggleSelect(id: string) {
    setSelected((p) => p.includes(id) ? p.filter((x) => x !== id) : [...p, id]);
  }

  async function transfer() {
    if (selected.length === 0 || !toArm) {
      setNotice({ kind: "err", text: "Select students and choose the class to move them to." });
      return;
    }
    setSaving(true); setNotice(null);
    try {
      const res = await api<{ moved: number }>("/api/academics/students/transfer", {
        method: "POST",
        body: JSON.stringify({ student_ids: selected, to_arm_id: toArm }),
      });
      const label = arms.find((a) => a.id === toArm)?.label ?? "the new class";
      setNotice({ kind: "ok", text: `${res.moved} student(s) moved to ${label}.` });
      setSelected([]); setToArm("");
      load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Transfer failed." });
    } finally { setSaving(false); }
  }

  async function admit() {
    if (!form.admission_number.trim() || !form.first_name.trim() ||
        !form.last_name.trim() || !form.arm_id) {
      setNotice({ kind: "err", text: "Admission number, names and class are all required." });
      return;
    }
    setSaving(true); setNotice(null);
    try {
      await api("/api/students", {
        method: "POST",
        body: JSON.stringify({
          admission_number: form.admission_number.trim(),
          first_name: form.first_name.trim(),
          last_name: form.last_name.trim(),
          gender: form.gender,
          current_arm_id: form.arm_id,
        }),
      });
      setNotice({ kind: "ok", text: `${form.first_name} ${form.last_name} admitted.` });
      setForm({ admission_number: "", first_name: "", last_name: "",
                gender: form.gender, arm_id: form.arm_id });
      load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not admit the student." });
    } finally { setSaving(false); }
  }

  const inSchool = (students ?? []).filter((s) => s.is_active).length;
  const gone = (students?.length ?? 0) - inSchool;
  const classOf = (id: string | null) => arms.find((a) => a.id === id)?.label ?? "";
  const shown = (students ?? []).filter((s) => s.is_active === (view === "in")).filter((s) =>
    matches(q, s.admission_number, s.first_name, s.last_name));
  const list = usePages(shown, `${view}|${q}`);

  return (
    <div className="max-w-4xl">
      <PageHeader icon={<NavIcon name="students" className="h-5 w-5" />}
        title="Students"
        subtitle={`The school register — ${students ? `${inSchool} enrolled` : "loading"}.`}
        actions={
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search name or admission no."
            className="rounded-md border border-line bg-white px-3 py-2 text-sm w-full sm:w-64"
          />
        } />

      {/* ---- Admit a student ---- */}
      <section className="mt-5 rounded-lg border border-line bg-card">
        <button onClick={() => setOpen(!open)}
                className="w-full flex items-center justify-between px-4 py-3 text-sm font-medium">
          <span>Admit a student</span>
          <span aria-hidden className="text-ink-soft">{open ? "▴" : "▾"}</span>
        </button>
        {open && (
          <div className="border-t border-line px-4 py-4 space-y-3">
            {arms.length === 0 ? (
              <p className="text-sm text-sanction">
                No classes exist yet — set up the school first (School setup in the sidebar).
              </p>
            ) : (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">Admission number</span>
                    <input value={form.admission_number} placeholder="FDC/26/001"
                           onChange={(e) => setForm({ ...form, admission_number: e.target.value })}
                           className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                  </label>
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">First name</span>
                    <input value={form.first_name}
                           onChange={(e) => setForm({ ...form, first_name: e.target.value })}
                           className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                  </label>
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">Last name</span>
                    <input value={form.last_name}
                           onChange={(e) => setForm({ ...form, last_name: e.target.value })}
                           className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                  </label>
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">Gender</span>
                    <select value={form.gender}
                            onChange={(e) => setForm({ ...form, gender: e.target.value })}
                            className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white">
                      <option value="male">Male</option>
                      <option value="female">Female</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">Class</span>
                    <select value={form.arm_id}
                            onChange={(e) => setForm({ ...form, arm_id: e.target.value })}
                            className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white">
                      <option value="">Select class…</option>
                      {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                    </select>
                  </label>
                </div>
                <div className="flex items-center gap-3">
                  <button onClick={admit} disabled={saving}
                          className="btn-primary">
                    {saving ? "Admitting…" : "Admit student"}
                  </button>
                  {notice && (
                    <span role="status"
                          className={`text-sm ${notice.kind === "ok" ? "text-ledger" : "text-sanction"}`}>
                      {notice.text}
                    </span>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </section>

      {/* ---- Import a class list (admin only) ---- */}
      {role === "school_admin" && <StudentImport onImported={load} />}

      {/* ---- Renumber a class (admin only) ---- */}
      {isAdmin && (
        <section className="mt-3 rounded-lg border border-line bg-card">
          <button onClick={() => setROpen(!rOpen)}
                  className="w-full flex items-center justify-between px-4 py-3 text-sm font-medium">
            <span>Renumber a class</span>
            <span aria-hidden className="text-ink-soft">{rOpen ? "▴" : "▾"}</span>
          </button>
          {rOpen && (
            <div className="border-t border-line px-4 py-4 space-y-3">
              <p className="text-xs text-ink-soft">
                Re-sequence a whole class&apos;s admission numbers into your school&apos;s format. Set the year to the
                students&apos; intake year (e.g. 25), preview the changes, then apply. Nothing changes until you apply.
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <label className="block col-span-2 sm:col-span-1">
                  <span className="block text-xs text-ink-soft mb-1">Class</span>
                  <select value={rForm.arm_id} onChange={(e) => { setRForm({ ...rForm, arm_id: e.target.value }); setRPreview(null); }}
                          className="w-full rounded border border-line px-2 py-1.5 text-sm bg-white">
                    <option value="">Select class…</option>
                    {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </select>
                </label>
                <label className="block">
                  <span className="block text-xs text-ink-soft mb-1">Prefix</span>
                  <input value={rForm.prefix} onChange={(e) => { setRForm({ ...rForm, prefix: e.target.value.toUpperCase() }); setRPreview(null); }}
                         placeholder={schoolPrefix || "FAD"} maxLength={12}
                         className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                </label>
                <label className="block">
                  <span className="block text-xs text-ink-soft mb-1">Year</span>
                  <input value={rForm.year} onChange={(e) => { setRForm({ ...rForm, year: e.target.value }); setRPreview(null); }}
                         placeholder="25" maxLength={4}
                         className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                </label>
                <label className="block">
                  <span className="block text-xs text-ink-soft mb-1">Start at</span>
                  <input type="number" min={1} value={rForm.start} onChange={(e) => { setRForm({ ...rForm, start: e.target.value }); setRPreview(null); }}
                         className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                </label>
              </div>
              <div className="flex items-center gap-3">
                <button onClick={() => renumber(false)} disabled={rBusy}
                        className="btn-secondary">
                  {rBusy ? "Working…" : "Preview"}
                </button>
                {notice && (
                  <span role="status" className={`text-sm ${notice.kind === "ok" ? "text-ledger" : "text-sanction"}`}>{notice.text}</span>
                )}
              </div>

              {rPreview && rPreview.length > 0 && (() => {
                const conflicts = rPreview.filter((r) => r.conflict).length;
                return (
                  <div className="space-y-3">
                    <ul className="rounded-lg border border-line divide-y divide-line overflow-hidden">
                      {rPreview.map((r) => (
                        <li key={r.student_id} className={`px-3 py-2 ${r.conflict ? "bg-sanction/10" : ""}`}>
                          <p className="font-medium truncate">{r.name}</p>
                          <p className="text-sm tabular text-ink-soft">
                            {r.old} <span className="text-ink">→</span> <span className="font-semibold text-ink">{r.new}</span>
                            {r.conflict && <span className="text-sanction"> · clashes with another class</span>}
                          </p>
                        </li>
                      ))}
                    </ul>
                    <button onClick={() => renumber(true)} disabled={rBusy || conflicts > 0}
                            className="btn-primary">
                      {rBusy ? "Applying…" : `Apply to ${rPreview.length} student${rPreview.length === 1 ? "" : "s"}`}
                    </button>
                    {conflicts > 0 && <span className="ml-3 text-sm text-sanction">Resolve the clashes before applying.</span>}
                  </div>
                );
              })()}
            </div>
          )}
        </section>
      )}

      {error && (
        <p role="alert" className="mt-6 text-sanction text-sm">
          {error}
        </p>
      )}

      {students && (
        <>
        <div id="register" className="mt-6 flex flex-wrap gap-2 scroll-mt-24">
          {([["in", `In school (${inSchool})`], ["left", `Left (${gone})`]] as const).map(([key, label]) => (
            <button key={key} onClick={() => { setView(key); setSelected([]); setLeaving(false); }} aria-pressed={view === key}
                    className={`rounded-full border px-4 py-1.5 text-sm font-medium ${view === key ? "border-ink bg-ink text-white" : "border-line bg-card hover:bg-paper"}`}>
              {label}
            </button>
          ))}
        </div>
        {selected.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center gap-3 rounded-lg border border-brass bg-brass/10 p-3">
            <span className="text-sm font-medium">
              {selected.length} student{selected.length === 1 ? "" : "s"} selected
            </span>
            <label className="flex items-center gap-2">
              <span className="text-xs text-ink-soft">Move to</span>
              <select value={toArm} onChange={(e) => setToArm(e.target.value)}
                      className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                <option value="">Select class…</option>
                {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
              </select>
            </label>
            <button onClick={transfer} disabled={saving || !toArm}
                    className="btn-primary">
              {saving ? "Moving…" : "Move students"}
            </button>
            <button onClick={() => setSelected([])} disabled={saving}
                    className="text-sm text-ink-soft underline underline-offset-2">
              Clear
            </button>
            {role === "school_admin" && !leaving && (
              <button onClick={() => setLeaving(true)} disabled={saving} className="btn-secondary btn-sm">Mark as left</button>
            )}
            {leaving && (
              <LeaveForm busy={saving} onClose={() => setLeaving(false)} onSubmit={markLeft}
                         names={(students ?? []).filter((s) => selected.includes(s.id)).map((s) => `${s.first_name} ${s.last_name}`)} />
            )}
          </div>
        )}

        {view === "left" && (
          <ul className="mt-4 space-y-2">
            {list.shown.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-card p-3">
                <div className="min-w-0 grow basis-56">
                  <p className="font-medium break-words">{s.first_name} {s.last_name}</p>
                  <p className="text-xs text-ink-soft mt-0.5">
                    <span className="tabular">{s.admission_number}</span>{classOf(s.current_arm_id) && `, last in ${classOf(s.current_arm_id)}`}
                  </p>
                  <p className="text-sm mt-1 break-words">{s.left_on ? `Left on ${nice(s.left_on)}` : "Left"}{s.left_reason && `: ${s.left_reason}`}</p>
                </div>
                {role === "school_admin" && (returning?.id === s.id ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <select aria-label="Class they return to" value={returning.arm} onChange={(e) => setReturning({ id: s.id, arm: e.target.value })}
                            className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                      <option value="">Select class…</option>
                      {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                    </select>
                    <button onClick={() => bringBack(s.id, returning.arm)} disabled={saving || !returning.arm} className="btn-primary btn-sm">{saving ? "Saving…" : "Bring back"}</button>
                    <button onClick={() => setReturning(null)} disabled={saving} className="btn-secondary btn-sm">Close</button>
                  </div>
                ) : (
                  <button onClick={() => setReturning({ id: s.id, arm: arms.some((a) => a.id === s.current_arm_id) ? s.current_arm_id! : "" })}
                          disabled={saving} className="btn-secondary btn-sm">Bring back</button>
                ))}
              </li>
            ))}
            {shown.length === 0 && (
              <li className="rounded-xl border border-dashed border-line bg-card px-4 py-8 text-center text-ink-soft text-sm">
                {q ? "No student matches that search." : "Nobody has been marked as left. To do it, tick a student under In school."}
              </li>
            )}
          </ul>
        )}

        {view === "in" && <>
        {/* ---- phones: one tappable card per student (no sideways scroll) ---- */}
        <ul className="md:hidden mt-4 space-y-2">
          {list.shown.map((s) => {
            const on = selected.includes(s.id);
            return (
              <li
                key={s.id}
                className={`flex items-center gap-3 rounded-xl border bg-card p-3 ${
                  on ? "border-brass bg-brass/5" : "border-line"
                }`}
              >
                <input
                  type="checkbox"
                  checked={on}
                  onChange={() => toggleSelect(s.id)}
                  aria-label={`Select ${s.first_name} ${s.last_name}`}
                  className="h-5 w-5 shrink-0"
                />
                <div className="min-w-0 flex-1">
                  <p className="font-medium leading-snug break-words">{s.first_name} {s.last_name}</p>
                  <p className="text-xs text-ink-soft mt-0.5">
                    <span className="tabular">{s.admission_number}</span>
                    <span className="capitalize"> · {s.gender}</span>
                  </p>
                </div>
                <Badge tone={s.is_active ? "success" : "danger"} className="shrink-0">
                  {s.is_active ? "Active" : "Inactive"}
                </Badge>
              </li>
            );
          })}
          {shown.length === 0 && (
            <li className="rounded-xl border border-dashed border-line bg-card px-4 py-8 text-center text-ink-soft text-sm">
              {q ? "No student matches that search." : (role === "school_admin" ? "No students yet. Import a class list above to begin." : "No students yet.")}
            </li>
          )}
        </ul>

        {/* ---- tablet / desktop: the full register table ---- */}
        <div className="hidden md:block mt-4 bg-card border border-line rounded-xl overflow-hidden overflow-x-auto">
          <table className="table-premium w-full min-w-[560px] text-sm">
            <thead>
              <tr className="bg-ink text-white text-left">
                <th className="px-3 py-2.5 font-medium w-8"><span className="sr-only">Select</span></th>
                <th className="px-4 py-2.5 font-medium">Admission No.</th>
                <th className="px-4 py-2.5 font-medium">Name</th>
                <th className="px-4 py-2.5 font-medium">Gender</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {list.shown.map((s, i) => (
                <tr key={s.id} className={i % 2 ? "bg-paper/60" : ""}>
                  <td className="px-3 py-2.5">
                    <input type="checkbox" checked={selected.includes(s.id)}
                           onChange={() => toggleSelect(s.id)}
                           aria-label={`Select ${s.first_name} ${s.last_name}`}
                           className="h-4 w-4" />
                  </td>
                  <td className="px-4 py-2.5 tabular">{s.admission_number}</td>
                  <td className="px-4 py-2.5">
                    {s.first_name} {s.last_name}
                  </td>
                  <td className="px-4 py-2.5 capitalize">{s.gender}</td>
                  <td className="px-4 py-2.5">
                    <Badge tone={s.is_active ? "success" : "danger"}>
                      {s.is_active ? "Active" : "Inactive"}
                    </Badge>
                  </td>
                </tr>
              ))}
              {shown.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-4 py-8 text-center text-ink-soft">
                    {q
                      ? "No student matches that search."
                      : (role === "school_admin" ? "No students yet. Import a class list above to begin." : "No students yet.")}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        </>}
        <div className="mt-3"><Pager {...list.pager} label="students" top="register" /></div>
        </>
      )}
    </div>
  );
}
