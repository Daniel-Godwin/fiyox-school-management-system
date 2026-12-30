"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { PageHeader, Badge, EmptyState } from "@/components/ui";
import { Card } from "@/components/Panels";
import NavIcon from "@/components/NavIcons";
import { useNotice, missing } from "@/components/Toast";
import { ask } from "@/components/Ask";
import { LoadFailed, LoadingRows } from "@/components/Loading";

type Teacher = { id: string; first_name: string; last_name: string };
type Subject = { id: string; name: string };
type Arm = { id: string; label: string };
type Session = { id: string; name: string; is_current: boolean };
type Assignment = {
  id: string;
  kind: "subject_teacher" | "form_master";
  teacher_id: string;
  teacher_name: string;
  subject_id: string | null;
  subject_name: string;
  arm_id: string;
  class_label: string;
  session_id: string | null;
  session_name: string | null;
  starts_on: string | null;
  ends_on: string | null;
};

export default function AssignmentsPage() {
  const [teachers, setTeachers] = useState<Teacher[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [arms, setArms] = useState<Arm[]>([]);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [rows, setRows] = useState<Assignment[]>([]);
  const [view, setView] = useState<"teacher" | "class">("teacher");
  const [sessionFilter, setSessionFilter] = useState("current");
  const [subjForm, setSubjForm] = useState({ teacher_id: "", subject_id: "", arm_id: "", starts_on: "", ends_on: "" });
  const [fmForm, setFmForm] = useState({ teacher_id: "", arm_id: "", starts_on: "", ends_on: "" });
  const [busy, setBusy] = useState<string | null>(null);
  const [denied, setDenied] = useState(false);
  const [shown, setShown] = useState<string | null>(null);   // the session the list is for
  const [failed, setFailed] = useState(false);
  const setNotice = useNotice();

  const load = useCallback(async () => {
    try {
      const [t, s, a, ses, asg] = await Promise.all([
        api<Teacher[]>("/api/users?role=teacher"),
        api<Subject[]>("/api/academics/subjects"),
        api<Arm[]>("/api/academics/arms"),
        api<Session[]>("/api/academics/sessions"),
        api<Assignment[]>(`/api/users/assignments?session_id=${encodeURIComponent(sessionFilter)}`),
      ]);
      setTeachers(t); setSubjects(s); setArms(a); setSessions(ses); setRows(asg);
      setShown(sessionFilter); setFailed(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) { setDenied(true); return; }
      setFailed(true);
      setNotice({ kind: "err", text: "Could not load assignments." });
    }
  }, [sessionFilter]);

  useEffect(() => { load(); }, [load]);

  const teacherName = (id: string) => {
    const t = teachers.find((x) => x.id === id);
    return t ? `${t.first_name} ${t.last_name}` : "Teacher";
  };

  async function addSubject(allowCoTeacher = false) {
    if (missing([
      [!subjForm.teacher_id, "subj-teacher", "Pick a teacher."],
      [!subjForm.subject_id, "subj-subject", "Pick a subject."],
      [!subjForm.arm_id, "subj-class", "Pick a class."],
    ])) return;
    setBusy("subj"); setNotice(null);
    try {
      await api("/api/users/assignments", {
        method: "POST",
        body: JSON.stringify({ ...subjForm, kind: "subject_teacher", allow_co_teacher: allowCoTeacher }),
      });
      setNotice({ kind: "ok", text: "Subject teacher assigned." });
      setSubjForm({ teacher_id: "", subject_id: "", arm_id: "", starts_on: "", ends_on: "" });
      await load();
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Could not assign.";
      if (e instanceof ApiError && e.status === 409 && msg.includes("already assigned to")) {
        if (await ask(`Add as a co-teacher?\n\n${msg}\n\nBoth will be able to enter these marks.`, { yes: "Add co-teacher" })) {
          setBusy(null);
          await addSubject(true);
          return;
        }
        setNotice(null);
      } else {
        setNotice({ kind: "err", text: msg });
      }
    } finally { setBusy(null); }
  }

  async function addFormMaster() {
    if (missing([
      [!fmForm.teacher_id, "fm-teacher", "Pick a teacher."],
      [!fmForm.arm_id, "fm-class", "Pick a class."],
    ])) return;
    setBusy("fm"); setNotice(null);
    try {
      await api("/api/users/assignments", {
        method: "POST",
        body: JSON.stringify({ ...fmForm, kind: "form_master" }),
      });
      setNotice({ kind: "ok", text: "Form master assigned. They can now take that class's register and see its roster." });
      setFmForm({ teacher_id: "", arm_id: "", starts_on: "", ends_on: "" });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not assign the form master." });
    } finally { setBusy(null); }
  }

  async function remove(a: Assignment) {
    const what = a.kind === "form_master"
      ? `Remove ${a.teacher_name} as form master of ${a.class_label}?`
      : `Remove ${a.teacher_name} from ${a.subject_name} (${a.class_label})?`;
    if (!await ask(what, { yes: "Remove", danger: true })) return;
    setBusy(a.id); setNotice(null);
    try {
      await api(`/api/users/assignments/${a.id}`, { method: "DELETE" });
      await load();
    } catch {
      setNotice({ kind: "err", text: "Could not remove the assignment." });
    } finally { setBusy(null); }
  }

  // group rows for the two views
  const grouped = useMemo(() => {
    const key = view === "teacher"
      ? (a: Assignment) => a.teacher_name
      : (a: Assignment) => a.class_label;
    const map = new Map<string, Assignment[]>();
    for (const a of rows) {
      const k = key(a) || "—";
      (map.get(k) ?? map.set(k, []).get(k)!).push(a);
    }
    return [...map.entries()].sort((x, y) => x[0].localeCompare(y[0]));
  }, [rows, view]);

  if (denied) {
    return (
      <div>
        <PageHeader icon={<NavIcon name="assignments" className="h-5 w-5" />}
          title="Teacher assignments" />
        <EmptyState title="Admins only"
          hint="Only the school admin can manage teacher assignments." />
      </div>
    );
  }

  const selLabel = sessionFilter === "current"
    ? "Current session"
    : sessions.find((s) => s.id === sessionFilter)?.name ?? "Session";

  return (
    <div>
      <PageHeader
        icon={<NavIcon name="assignments" className="h-5 w-5" />}
        title="Teacher assignments"
        subtitle="Who teaches what, and who runs each class. Assignments are per academic session."
        actions={
          <select
            value={sessionFilter}
            onChange={(e) => setSessionFilter(e.target.value)}
            className="rounded-lg border border-line bg-card px-3 py-2 text-sm"
            aria-label="Academic session"
          >
            <option value="current">Current session</option>
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>{s.name}{s.is_current ? " (current)" : ""}</option>
            ))}
          </select>
        }
      />


      {/* add forms */}
      <div className="grid gap-4 sm:grid-cols-2 mb-6">
        <Card title="Assign a subject teacher">
          <div className="grid gap-2">
            <select data-field="subj-teacher" value={subjForm.teacher_id}
              onChange={(e) => setSubjForm({ ...subjForm, teacher_id: e.target.value })}
              className="rounded-lg border border-line bg-card px-3 py-2 text-sm">
              <option value="">Teacher…</option>
              {teachers.map((t) => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}</option>)}
            </select>
            <select data-field="subj-subject" value={subjForm.subject_id}
              onChange={(e) => setSubjForm({ ...subjForm, subject_id: e.target.value })}
              className="rounded-lg border border-line bg-card px-3 py-2 text-sm">
              <option value="">Subject…</option>
              {subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <select data-field="subj-class" value={subjForm.arm_id}
              onChange={(e) => setSubjForm({ ...subjForm, arm_id: e.target.value })}
              className="rounded-lg border border-line bg-card px-3 py-2 text-sm">
              <option value="">Class…</option>
              {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
            </select>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(10rem,1fr))] gap-2">
              <label className="block text-xs text-ink-soft">From (optional)
                <input type="date" value={subjForm.starts_on}
                  onChange={(e) => setSubjForm({ ...subjForm, starts_on: e.target.value })}
                  className="mt-0.5 w-full rounded-lg border border-line bg-card px-2 py-1.5 text-sm" />
              </label>
              <label className="block text-xs text-ink-soft">Until (optional)
                <input type="date" value={subjForm.ends_on}
                  onChange={(e) => setSubjForm({ ...subjForm, ends_on: e.target.value })}
                  className="mt-0.5 w-full rounded-lg border border-line bg-card px-2 py-1.5 text-sm" />
              </label>
            </div>
            <button onClick={() => addSubject(false)} disabled={busy === "subj"}
              className="btn-primary btn-sm">
              {busy === "subj" ? "Assigning…" : "Assign subject"}
            </button>
          </div>
        </Card>

        <Card title="Assign a form master">
          <div className="grid gap-2">
            <select data-field="fm-teacher" value={fmForm.teacher_id}
              onChange={(e) => setFmForm({ ...fmForm, teacher_id: e.target.value })}
              className="rounded-lg border border-line bg-card px-3 py-2 text-sm">
              <option value="">Teacher…</option>
              {teachers.map((t) => <option key={t.id} value={t.id}>{t.first_name} {t.last_name}</option>)}
            </select>
            <select data-field="fm-class" value={fmForm.arm_id}
              onChange={(e) => setFmForm({ ...fmForm, arm_id: e.target.value })}
              className="rounded-lg border border-line bg-card px-3 py-2 text-sm">
              <option value="">Class…</option>
              {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
            </select>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(10rem,1fr))] gap-2">
              <label className="block text-xs text-ink-soft">From (optional)
                <input type="date" value={fmForm.starts_on}
                  onChange={(e) => setFmForm({ ...fmForm, starts_on: e.target.value })}
                  className="mt-0.5 w-full rounded-lg border border-line bg-card px-2 py-1.5 text-sm" />
              </label>
              <label className="block text-xs text-ink-soft">Until (optional)
                <input type="date" value={fmForm.ends_on}
                  onChange={(e) => setFmForm({ ...fmForm, ends_on: e.target.value })}
                  className="mt-0.5 w-full rounded-lg border border-line bg-card px-2 py-1.5 text-sm" />
              </label>
            </div>
            <p className="text-xs text-ink-soft">
              The form master runs the class: takes its register, sees its roster and
              consolidated results — without being able to enter marks for subjects
              they don&apos;t separately teach. One per class. Leave dates blank for
              an open-ended assignment.
            </p>
            <button onClick={addFormMaster} disabled={busy === "fm"}
              className="btn-primary btn-sm">
              {busy === "fm" ? "Assigning…" : "Assign form master"}
            </button>
          </div>
        </Card>
      </div>

      {/* view toggle */}
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-ink-soft">{selLabel}{shown === sessionFilter && <> · {rows.length} assignment{rows.length === 1 ? "" : "s"}</>}</p>
        <div className="inline-flex rounded-lg border border-line p-0.5 text-sm">
          {(["teacher", "class"] as const).map((v) => (
            <button key={v} onClick={() => setView(v)}
              className={`rounded-md px-3 py-1 ${view === v ? "bg-ink text-white" : "text-ink-soft"}`}>
              By {v}
            </button>
          ))}
        </div>
      </div>

      {shown !== sessionFilter ? (failed ? <LoadFailed what="the assignments" onRetry={load} /> : <LoadingRows />) : rows.length === 0 ? (
        <EmptyState title="No assignments yet"
          hint="Assign subject teachers and form masters above. They apply to the selected session." />
      ) : (
        <div className="grid gap-4">
          {grouped.map(([group, items]) => (
            <Card key={group} title={group}>
              <ul className="divide-y divide-line">
                {items.map((a) => (
                  <li key={a.id} className="flex items-center justify-between gap-3 py-2.5">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        {a.kind === "form_master"
                          ? <Badge tone="brass" dot>Form master</Badge>
                          : <Badge tone="info">{a.subject_name}</Badge>}
                        <span className="text-sm text-ink">
                          {view === "teacher" ? a.class_label : a.teacher_name}
                        </span>
                      </div>
                      {(a.starts_on || a.ends_on) && (
                        <p className="mt-0.5 text-xs text-ink-soft">
                          {a.starts_on ?? "…"} → {a.ends_on ?? "open"}
                        </p>
                      )}
                    </div>
                    <button onClick={() => remove(a)} disabled={busy === a.id}
                      className="shrink-0 rounded-lg border border-line px-2.5 py-1 text-xs text-sanction hover:bg-sanction/5 disabled:opacity-50">
                      {busy === a.id ? "…" : "Remove"}
                    </button>
                  </li>
                ))}
              </ul>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
