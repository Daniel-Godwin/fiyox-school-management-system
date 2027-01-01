"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { classWith, num, type Results, type Row } from "@/lib/cbt";
import CbtPaper from "@/components/CbtPaper";
import CbtPrint from "@/components/CbtPrint";
import CbtRelease from "@/components/CbtRelease";
import CbtWorthALook from "@/components/CbtWorthALook";
import { LoadingPage } from "@/components/Loading";
import { Kpi } from "@/components/Panels";
import { Badge, EmptyState, PageHeader } from "@/components/ui";

const ENDED: Record<string, string> = {
  time: "Time ran out", teacher: "Ended by staff", rules: "Ended after warnings",
};

function Notes({ r }: { r: Row }) {
  return (
    <span className="flex flex-wrap gap-1 empty:hidden">
      {r.to_mark > 0 && <Badge tone="warning">{r.to_mark} answer{r.to_mark === 1 ? "" : "s"} to mark</Badge>}
      {r.late_waiting && <Badge tone="danger">Late answers waiting</Badge>}
      {r.typed !== null && <Badge tone="warning">Typed score: {num(r.typed)}</Badge>}
      {r.corrected && <Badge tone="info">Mark changed</Badge>}
      {r.ended_by && ENDED[r.ended_by] && <Badge>{ENDED[r.ended_by]}</Badge>}
      {r.violations > 0 && <Badge tone="danger">{r.violations} warning{r.violations === 1 ? "" : "s"}</Badge>}
      {r.attempt_no > 1 && <Badge>Attempt {r.attempt_no}</Badge>}
      {!r.counts && r.status === "submitted" && <Badge>Not the best attempt</Badge>}
    </span>
  );
}

export default function CBTResults() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<Results | null>(null);
  const [error, setError] = useState("");
  const [paper, setPaper] = useState<string | null>(null);

  const load = useCallback(() => api<Results>(`/api/cbt/exams/${id}/results`)
    .then((d) => { setData(d); setError(""); }).catch((e) => setError(failure(e))), [id]);
  useEffect(() => { load(); }, [load]);

  if (error && !data) return <p className="text-sm text-sanction">{error} <button onClick={load} className="underline underline-offset-2">Try again</button></p>;
  if (!data) return <LoadingPage />;

  const extra = data.scores.extra_marks;
  const cls = classWith(data.rows, data.scores.status === "approved" ? extra : 0, data.pass_mark);
  return (
    <div className="max-w-4xl space-y-5">
      <Link href="/dashboard/cbt" className="text-sm text-ink-soft hover:underline">← All tests</Link>
      <PageHeader title={data.title} subtitle={`${data.status === "closed" ? "Closed" : data.status === "draft" ? "Draft" : "Open"}. ${num(data.total_marks)} marks${data.component ? `, counts as ${data.component.name}` : ", practice only"}.`}
        actions={<>
          {data.submitted > 0 && <Link href={`/dashboard/cbt/${id}/insights`} className="btn-primary">How the class did</Link>}
          <CbtPrint examId={id} title={data.title} />
          <Link href={`/dashboard/cbt/${id}/monitor`} className="btn-secondary">Warnings and time</Link></>} />

      {data.rows.length === 0 ? <EmptyState title="No one has sat this test yet" /> : <>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <Kpi label="Finished" value={String(data.submitted)} />
          <Kpi label="Class average" value={cls ? `${cls.average}%` : "—"} />
          <Kpi label="Passed" value={cls ? `${cls.passed} of ${cls.of}` : "—"} hint={`${data.pass_mark}% or more`} />
          <Kpi label="Did not sit" value={String(data.not_sat.length)} />
        </div>

        {data.has_theory && data.scores.can_edit && (
          <section className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card p-4 ${data.to_mark ? "border-brass/50" : "border-line"}`}>
            <div><h2 className="font-semibold">{data.to_mark ? `${data.to_mark} written answer${data.to_mark === 1 ? "" : "s"} to mark` : "Every written answer is marked"}</h2>
              {data.to_mark > 0 && <p className="text-sm text-ink-soft">Scores and the class average below are not complete until you finish.</p>}</div>
            <Link href={`/dashboard/cbt/${id}/marking`} className={data.to_mark ? "btn-primary btn-sm" : "btn-secondary btn-sm"}>{data.to_mark ? "Mark answers" : "Look at the marks"}</Link>
          </section>
        )}

        <CbtRelease data={data} onChanged={load} />

        <CbtWorthALook examId={id} />

        <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-card">
          {data.rows.map((r) => {
            const done = r.status === "submitted";
            return (
              <li key={r.attempt_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 sm:gap-x-4 py-2.5 text-sm">
                <div className="min-w-0 basis-full space-y-1 sm:grow sm:basis-44">
                  <p className="font-medium break-words">{r.student_name}</p>
                  <Notes r={r} />
                </div>
                {done ? <>
                  <p className="w-14 font-semibold tabular sm:w-20 sm:text-right">{num(r.score)}/{num(r.max_score)}
                    <span className={`block text-xs font-medium ${r.to_mark ? "text-brass-ink" : r.percent >= data.pass_mark ? "text-ledger" : "text-sanction"}`}>{r.to_mark ? "so far" : `${r.percent}%`}</span></p>
                  {extra > 0 && !r.to_mark && <p className="w-14 tabular sm:w-20 sm:text-right">{num(r.final)}/{num(r.max_score)}<span className="block text-xs text-ink-soft">Final</span></p>}
                  {data.component && r.for_sheet !== null && !r.to_mark && <p className="w-14 tabular sm:w-20 sm:text-right">{num(r.typed !== null && !data.scores.replace_typed ? r.typed : r.for_sheet)}/{num(data.component.max_score)}<span className="block text-xs text-ink-soft">{data.component.name}</span></p>}
                  <button onClick={() => setPaper(r.attempt_id)} aria-label={`Open the paper of ${r.student_name}`} className="btn-secondary btn-sm ml-auto">Open paper</button>
                </> : <Badge tone="warning">Writing now</Badge>}
              </li>
            );
          })}
        </ul>

        {data.not_sat.length > 0 && (
          <details className="text-sm"><summary className="cursor-pointer text-ink-soft">Did not sit the test ({data.not_sat.length})</summary>
            <p className="mt-2 break-words">{data.not_sat.join(", ")}</p></details>
        )}
      </>}

      {paper && <CbtPaper examId={id} attemptId={paper} canEdit={data.scores.can_edit} onClose={() => setPaper(null)} onChanged={load} />}
    </div>
  );
}
