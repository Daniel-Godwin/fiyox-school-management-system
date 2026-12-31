"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { useToast } from "@/components/Toast";
import { ask } from "@/components/Ask";
import { LoadingPage } from "@/components/Loading";
import Panel from "@/components/Panel";
import { PageHeader, Badge } from "@/components/ui";
import { when as time } from "@/lib/when";
import { isWarning, kindLabel } from "@/lib/watchWords";

type Row = {
  student_id: string; name: string; attempt_id: string | null;
  status: "not_started" | "in_progress" | "submitted";
  answered: number; total: number; remaining: number | null;
  violations: number; flagged: boolean; extra_minutes?: number; copies?: number; leaves?: number; devices?: number; locked?: boolean; device_blocked?: boolean;
};
type Monitor = {
  exam: { id: string; title: string; duration_minutes: number; proctored: boolean; max_violations: number; status: string; pin: string | null; closes_at: string | null };
  server_now: string;
  counts: { total: number; in_progress: number; submitted: number; not_started: number; flagged: number; locked: number };
  students: Row[];
};

function clock(sec: number | null) {
  if (sec === null) return "—";
  const m = Math.floor(sec / 60), s = sec % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

const STATUS = {
  not_started: ["Not started", "neutral"], in_progress: ["Writing", "warning"], submitted: ["Submitted", "success"],
} as const;

type Violation = { kind: string; detail: string; at: string };
function when(iso: string) {
  try { return new Date(iso).toLocaleTimeString(); } catch { return iso; }
}

type ExamViolation = {
  student: string; admission_number: string; attempt_no: number;
  kind: string; detail: string; at: string;
};
function downloadCsv(title: string, rows: ExamViolation[]) {
  const esc = (s: unknown) => `"${String(s ?? "").replace(/"/g, '""')}"`;
  const head = ["Student", "Admission no", "Attempt", "Event", "Detail", "Time"];
  const lines = [head.map(esc).join(",")];
  for (const r of rows) {
    lines.push([r.student, r.admission_number, r.attempt_no, kindLabel(r.kind),
      r.detail, (() => { try { return new Date(r.at).toLocaleString(); } catch { return r.at; } })()]
      .map(esc).join(","));
  }
  const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${title.replace(/[^\w.-]+/g, "_")}_proctor_log.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}

export default function ProctorMonitor() {
  const { id } = useParams<{ id: string }>();
  const { ok, err } = useToast();
  const [mon, setMon] = useState<Monitor | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [openLog, setOpenLog] = useState<Row | null>(null);
  const [log, setLog] = useState<Violation[] | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const load = useCallback(async () => {
    try {
      setMon(await api<Monitor>(`/api/cbt/exams/${id}/monitor`));
    } catch (e) {
      setFatal(e instanceof ApiError ? e.message : "Could not load the monitor.");
      if (timer.current) clearInterval(timer.current);
    }
  }, [id]);

  useEffect(() => {
    load();
    timer.current = setInterval(load, 4000);   // poll (one-way, low-frequency → SSE-ready)
    return () => { if (timer.current) clearInterval(timer.current); };
  }, [load]);

  async function extend(attemptId: string) {
    setBusy(attemptId);
    try {
      await api(`/api/cbt/attempts/${attemptId}/extend`, {
        method: "POST", body: JSON.stringify({ minutes: 5 }) });
      ok("Added 5 minutes");
      await load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not extend time"); }
    finally { setBusy(null); }
  }

  async function exportLog() {
    setBusy("export");
    try {
      const r = await api<{ exam_title: string; count: number; violations: ExamViolation[] }>(
        `/api/cbt/exams/${id}/violations`);
      if (r.count === 0) { ok("No flagged events to export yet."); return; }
      downloadCsv(r.exam_title, r.violations);
      ok(`Exported ${r.count} event${r.count === 1 ? "" : "s"}.`);
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not export the log"); }
    finally { setBusy(null); }
  }

  async function openLogOf(r: Row) {
    setOpenLog(r);
    setLog(null);
    try {
      setLog((await api<{ violations: Violation[] }>(`/api/cbt/attempts/${r.attempt_id}/violations`)).violations);
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not load the record"); setOpenLog(null); }
  }

  async function open(r: Row, what: "unlock" | "allow-device") {
    if (what === "allow-device" && !await ask(`Let ${r.name} use another device?\n\nThe next device they open the test on takes over, with the answers saved so far. The first device stops.`, { yes: "Allow" })) return;
    setBusy(r.attempt_id);
    try {
      await api(`/api/cbt/attempts/${r.attempt_id}/${what}`, { method: "POST" });
      ok(what === "unlock" ? `${r.name} can go on writing` : `${r.name} can now open the test on another device`);
      await load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not do that. Try again."); }
    finally { setBusy(null); }
  }

  async function everyone() {
    if (!await ask("Give everyone who is writing 5 more minutes?\n\nUse this after a power cut or a late start.", { yes: "Give 5 minutes" })) return;
    setBusy("all");
    try {
      const r = await api<{ students: number }>(`/api/cbt/exams/${id}/extend`, { method: "POST", body: JSON.stringify({ minutes: 5 }) });
      ok(`${r.students} student${r.students === 1 ? " has" : "s have"} 5 more minutes`);
      await load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not do that. Try again."); }
    finally { setBusy(null); }
  }

  async function forceSubmit(attemptId: string, name: string) {
    if (!await ask(`End ${name}'s test now and grade what they have?`, { yes: "End test", danger: true })) return;
    setBusy(attemptId);
    try {
      await api(`/api/cbt/attempts/${attemptId}/force-submit`, { method: "POST" });
      ok(`${name}'s test was submitted`);
      await load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not submit"); }
    finally { setBusy(null); }
  }

  if (fatal) {
    return (
      <div className="max-w-xl space-y-4">
        <p className="text-sm text-sanction border border-sanction/30 bg-sanction/5 rounded-lg p-4">{fatal}</p>
        <Link href="/dashboard/cbt" className="text-sm text-ink font-medium hover:underline">← Back to tests</Link>
      </div>
    );
  }
  if (!mon) return <LoadingPage />;

  const c = mon.counts;
  const needs = (r: Row) => r.locked || r.device_blocked ? 0 : r.status === "in_progress" ? 1 : r.status === "submitted" ? 2 : 3;
  const rows = [...mon.students].sort((a, b) => needs(a) - needs(b));       // who needs the teacher comes first
  const link = "text-sm font-medium underline underline-offset-2 disabled:opacity-50";
  return (
    <div className="max-w-4xl space-y-5">
      <Link href="/dashboard/cbt" className="text-sm text-ink-soft hover:underline">← All tests</Link>
      <PageHeader title={mon.exam.title} subtitle={mon.exam.proctored ? "Watched test. This page follows it by itself." : "This page follows the test by itself. This test is not watched for cheating."}
        actions={<>
          {c.in_progress > 0 && <button onClick={everyone} disabled={busy === "all"} className="btn-secondary btn-sm">5 minutes for everyone</button>}
          <button onClick={exportLog} disabled={busy === "export"} className="btn-secondary btn-sm">{busy === "export" ? "Saving…" : "Save the record"}</button>
          <Link href={`/dashboard/cbt/${id}/results`} className="btn-secondary btn-sm">Results</Link>
        </>} />

      {mon.exam.status === "published" && (mon.exam.pin || mon.exam.closes_at) && (
        <p className="flex flex-wrap items-baseline gap-x-6 gap-y-1 text-sm">
          {mon.exam.pin && <span>PIN to start: <b className="text-xl font-bold tracking-widest tabular">{mon.exam.pin}</b></span>}
          {mon.exam.closes_at && <span className="text-ink-soft">{Date.parse(mon.exam.closes_at) < Date.parse(mon.server_now) ? "Closed to new students since" : "Closes"} {time(mon.exam.closes_at)}</span>}
        </p>
      )}

      <dl className="flex flex-wrap gap-x-6 gap-y-2 rounded-xl border border-line bg-card px-4 py-3 text-sm">
        {([["Writing", c.in_progress], ["Submitted", c.submitted], ["Not started", c.not_started], ["With warnings", c.flagged], ["Locked", c.locked]] as const).map(([l, n]) => (
          <div key={l} className="flex items-baseline gap-1.5"><dd className={`text-lg font-bold tabular ${l === "Locked" && n > 0 ? "text-sanction" : ""}`}>{n}</dd><dt className="text-ink-soft">{l}</dt></div>
        ))}
      </dl>

      {rows.length === 0 ? <p className="text-sm text-ink-soft">No students in this class.</p> : (
        <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-card">
          {rows.map((r) => {
            const [label, tone] = STATUS[r.status], working = busy === r.attempt_id, writing = r.status === "in_progress";
            return (
              <li key={r.student_id} className={`px-4 py-2.5 text-sm ${r.locked || r.device_blocked ? "bg-sanction/5" : ""}`}>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <p className="min-w-0 grow basis-40 break-words"><span className="font-medium">{r.name}</span>{!!r.extra_minutes && <span className="text-ink-soft"> +{r.extra_minutes} min</span>}</p>
                  {writing && <p className="tabular text-ink-soft">{r.answered}/{r.total} answered</p>}
                  {writing && <p className={`w-14 text-right font-semibold tabular ${r.remaining !== null && r.remaining <= 60 ? "text-sanction" : ""}`}>{clock(r.remaining)}</p>}
                  {r.locked ? <Badge tone="danger">Locked</Badge> : <Badge tone={tone}>{label}</Badge>}
                </div>
                {r.violations > 0 && (
                  <p className="mt-0.5 text-sanction">{[r.copies ? `Copying ${r.copies}` : "", r.leaves ? `Leaving ${r.leaves}` : "", r.devices ? `Second device ${r.devices}` : ""].filter(Boolean).join(", ") || `${r.violations} warning${r.violations === 1 ? "" : "s"}`}{" "}
                    <button onClick={() => openLogOf(r)} className={`${link} ml-2 text-ink`}>See the record</button></p>
                )}
                {writing && (
                  <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1">
                    {r.locked && <button onClick={() => open(r, "unlock")} disabled={working} className="btn-primary btn-sm">Unlock</button>}
                    {!!r.devices && <button onClick={() => open(r, "allow-device")} disabled={working} className={r.device_blocked ? "btn-primary btn-sm" : link}>Allow another device</button>}
                    <button onClick={() => extend(r.attempt_id!)} disabled={working} className={link}>+5 minutes</button>
                    <button onClick={() => forceSubmit(r.attempt_id!, r.name)} disabled={working} className={`${link} text-sanction`}>End test</button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {openLog && (
        <Panel title={openLog.name} sub="Newest first" onClose={() => setOpenLog(null)}>
          {!log ? <p className="text-sm text-ink-soft">Loading…</p> : (
            <ul className="divide-y divide-line text-sm">
              {log.map((v, i) => (
                <li key={i} className="flex items-baseline justify-between gap-4 py-2">
                  <span className={`min-w-0 break-words ${isWarning(v.kind) ? "font-medium text-sanction" : "text-ink-soft"}`}>{kindLabel(v.kind)}{v.detail && `. ${v.detail}`}</span>
                  <time className="shrink-0 tabular text-ink-soft">{when(v.at)}</time>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}
    </div>
  );
}
