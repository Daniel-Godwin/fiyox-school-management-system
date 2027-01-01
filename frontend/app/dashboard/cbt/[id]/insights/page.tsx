"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { num } from "@/lib/cbt";
import CbtPicture from "@/components/CbtPicture";
import CbtSpread, { type Band } from "@/components/CbtSpread";
import { LoadingPage } from "@/components/Loading";
import { Kpi } from "@/components/Panels";
import Rich from "@/components/Rich";
import { EmptyState, PageHeader } from "@/components/ui";

type Q = {
  id: string; text: string; type: string; image_id: string | null; marks: number; topic: string; asked: number; right: number; empty: number;
  percent: number; choices: { text: string; count: number; right: boolean }[]; wrong_answers: { text: string; count: number }[]; check_key: boolean;
};
type Insights = {
  title: string; pass_mark: number; status: string; extra_marks: number; waiting: number;
  scores: { students: number; average: number; middle: number; highest: number; lowest: number; passed: number; pass_rate: number; bands: Band[] } | null;
  questions: Q[]; topics: { topic: string; percent: number; questions: number }[]; images: Record<string, string>;
};

/** How much of a whole, as a thin bar with its number beside it. */
function Share({ percent }: { percent: number }) {
  return (
    <span className="flex items-center gap-2"><span aria-hidden className="h-2 w-20 overflow-hidden rounded-full bg-ink/12 sm:w-28"><span className="block h-full rounded-full bg-ink/80" style={{ width: `${percent}%` }} /></span>
      <span className="w-11 text-right text-sm font-semibold tabular">{percent}%</span></span>
  );
}

function Question({ q, src }: { q: Q; src?: string }) {
  const people = (n: number) => `${n} student${n === 1 ? "" : "s"}`;
  return (
    <li className="py-3">
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-x-4 gap-y-1.5 [&::-webkit-details-marker]:hidden">
          <span className="min-w-0 flex-1 basis-56 text-sm font-medium break-words"><span className="line-clamp-2 group-open:line-clamp-none whitespace-pre-line"><Rich text={q.text} /></span>
            <span className="mt-0.5 block text-xs font-normal text-ink-soft">{q.topic && `${q.topic}. `}{q.type === "theory" ? "Average mark" : `${q.right} of ${q.asked} got it right`}{q.check_key && <b className="font-medium text-sanction">. Check the answer key</b>}</span></span>
          <Share percent={q.percent} />
        </summary>
        <div className="mt-3 space-y-2 rounded-lg bg-paper p-3 text-sm">
          <CbtPicture src={src} small />
          {q.check_key && <p>More students chose another answer than the one marked as right. If the key is wrong, correct it for everyone from any student&apos;s paper.</p>}
          {q.choices.length > 0 && (
            <ul className="space-y-1.5">{q.choices.map((c, i) => (
              <li key={i} className="flex items-start justify-between gap-3"><span className="min-w-0 break-words">{String.fromCharCode(65 + i)}. <Rich text={c.text} />{c.right && <b className="text-ledger"> ✓ right answer</b>}</span><span className="shrink-0 tabular">{people(c.count)}</span></li>))}</ul>
          )}
          {q.wrong_answers.length > 0 && <><p className="font-medium">Wrong answers given most</p><ul className="space-y-1">{q.wrong_answers.map((w) => <li key={w.text} className="flex justify-between gap-3"><span className="min-w-0 break-words">{w.text}</span><span className="shrink-0 tabular">{people(w.count)}</span></li>)}</ul></>}
          {q.type === "theory" && <p>The class got {q.percent}% of the {num(q.marks)} marks on average.</p>}
          {q.empty > 0 && <p className="text-ink-soft">{people(q.empty)} left it empty.</p>}
        </div>
      </details>
    </li>
  );
}

export default function CbtInsights() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Insights | null>(null);
  const [error, setError] = useState("");
  const [all, setAll] = useState(false);
  const load = useCallback(() => api<Insights>(`/api/cbt/exams/${id}/insights`).then((x) => { setD(x); setError(""); }).catch((e) => setError(failure(e))), [id]);
  useEffect(() => { load(); }, [load]);
  if (error && !d) return <p className="text-sm text-sanction">{error} <button onClick={load} className="underline underline-offset-2">Try again</button></p>;
  if (!d) return <LoadingPage />;
  const s = d.scores, shown = all ? d.questions : d.questions.slice(0, 10);
  return (
    <div className="max-w-4xl space-y-5">
      <Link href={`/dashboard/cbt/${id}/results`} className="text-sm text-ink-soft hover:underline">← Results</Link>
      <PageHeader title="How the class did" subtitle={d.title} />
      {d.waiting > 0 && <p className="rounded-lg border border-brass/50 bg-brass/10 p-3 text-sm">{d.waiting} student{d.waiting === 1 ? " is" : "s are"} left out of the scores because written answers are not marked yet.</p>}
      {!s && !d.questions.length ? <EmptyState title="Nothing to show until students finish the test" /> : <>
        {s && <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi label="Average" value={`${s.average}%`} hint={`Half the class has ${s.middle}% or more`} />
            <Kpi label="Passed" value={`${s.pass_rate}%`} hint={`${s.passed} of ${s.students} students`} />
            <Kpi label="Highest" value={`${s.highest}%`} /><Kpi label="Lowest" value={`${s.lowest}%`} />
          </div>
          <section className="rounded-xl border border-line bg-card p-4">
            <h2 className="font-semibold">Students at each score</h2>
            {d.extra_marks > 0 && <p className="text-sm text-ink-soft">With the {num(d.extra_marks)} extra mark{d.extra_marks === 1 ? "" : "s"} given to everyone.</p>}
            <CbtSpread bands={s.bands} passMark={d.pass_mark} />
          </section>
        </>}
        {d.topics.length > 0 && (
          <section className="rounded-xl border border-line bg-card p-4">
            <h2 className="font-semibold">Topics, weakest first</h2>
            <p className="text-sm text-ink-soft">How much of the marks the class got.</p>
            <ul className="mt-2 divide-y divide-line">{d.topics.map((t) => (
              <li key={t.topic} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5 text-sm"><span className="min-w-0 flex-1 basis-40 break-words font-medium">{t.topic} <span className="font-normal text-ink-soft">({t.questions} question{t.questions === 1 ? "" : "s"})</span></span><Share percent={t.percent} /></li>))}</ul>
          </section>
        )}
        <section className="rounded-xl border border-line bg-card p-4">
          <h2 className="font-semibold">Questions, most missed first</h2>
          <p className="text-sm text-ink-soft">Press a question to see what the class answered.</p>
          <ul className="mt-1 divide-y divide-line">{shown.map((q) => <Question key={q.id} q={q} src={q.image_id ? d.images[q.image_id] : undefined} />)}</ul>
          {d.questions.length > 10 && <button onClick={() => setAll(!all)} className="btn-secondary btn-sm mt-2">{all ? "Show the first 10" : `Show all ${d.questions.length}`}</button>}
        </section>
      </>}
    </div>
  );
}
