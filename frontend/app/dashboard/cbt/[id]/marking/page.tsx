"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { cbtChanged, num } from "@/lib/cbt";
import CbtPicture from "@/components/CbtPicture";
import CbtTheoryMark from "@/components/CbtTheoryMark";
import { LoadingPage } from "@/components/Loading";
import Rich from "@/components/Rich";
import { Badge, EmptyState, PageHeader } from "@/components/ui";

type Answer = { attempt_id: string; student: string; attempt_no: number; answer: string; marks: number | null; comment: string };
type Queue = {
  title: string; left: number; can_edit: boolean; writing: boolean; question_id: string | null;
  questions: { id: string; text: string; image_id: string | null; max: number; guide: string; left: number; answered: number; empty: number }[];
  answers: Answer[]; images: Record<string, string>;
};
const words = (t: string) => t.trim().split(/\s+/).filter(Boolean).length;
const HIDE = "fiyox_cbt_hide_names";

/** The written answers of one test, one question at a time: the whole class on
 *  the same question is quicker, and fairer, than one paper after another. */
export default function CbtMarking() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<Queue | null>(null);
  const [error, setError] = useState("");
  const [hide, setHide] = useState(false);
  const list = useRef<HTMLUListElement>(null);

  const load = useCallback((question = "") => api<Queue>(`/api/cbt/exams/${id}/marking${question ? `?question_id=${question}` : ""}`)
    .then((d) => {
      // what is left to mark comes first; the order then stays while marking
      setData({ ...d, answers: [...d.answers].sort((a, b) => Number(a.marks !== null) - Number(b.marks !== null)) });
      setError("");
    }).catch((e) => setError(failure(e))), [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = setTimeout(() => { try { setHide(localStorage.getItem(HIDE) === "1"); } catch { /* storage is off */ } }); return () => clearTimeout(t); }, []);

  if (error && !data) return <p className="text-sm text-sanction">{error} <button onClick={() => load()} className="underline underline-offset-2">Try again</button></p>;
  if (!data) return <LoadingPage />;
  const q = data.questions.find((x) => x.id === data.question_id);

  function marked(a: Answer, marks: number, comment: string) {
    const first = a.marks === null;
    setData((d) => d && ({
      ...d, left: d.left - Number(first),
      questions: d.questions.map((x) => x.id === d.question_id ? { ...x, left: x.left - Number(first) } : x),
      answers: d.answers.map((x) => x.attempt_id === a.attempt_id ? { ...x, marks, comment } : x),
    }));
    if (data!.left - Number(first) === 0) cbtChanged();
    // on a computer, go straight to the next box
    if (first && window.matchMedia("(pointer: fine)").matches) setTimeout(() => list.current?.querySelector<HTMLInputElement>("[data-left] input")?.focus(), 50);
  }
  function toggle() { setHide(!hide); try { localStorage.setItem(HIDE, hide ? "0" : "1"); } catch { /* as above */ } }

  return (
    <div className="max-w-4xl space-y-5">
      <Link href={`/dashboard/cbt/${id}/results`} className="text-sm text-ink-soft hover:underline">← Results</Link>
      <PageHeader title="Mark written answers" subtitle={data.title}
        actions={q && <button onClick={toggle} aria-pressed={hide} className="btn-secondary btn-sm">{hide ? "Show names" : "Hide names"}</button>} />

      {!q ? <EmptyState title="There are no written answers to mark" /> : <>
        <div className={`rounded-xl border bg-card p-4 text-sm ${data.left ? "border-line" : "border-ledger/40"}`}>
          {data.left ? <p><b>{data.left} answer{data.left === 1 ? "" : "s"} left to mark.</b>{data.writing && " The test is still open, so more may come."}</p>
            : <p><b>Every written answer is marked.</b> {data.can_edit && <>Next, {data.writing && "close the test and "}<Link href={`/dashboard/cbt/${id}/results`} className="underline underline-offset-2">send the scores for approval</Link>.</>}</p>}
          {!data.can_edit && <p className="text-ink-soft">These scores were sent for approval, so the marks cannot change now.</p>}
        </div>

        {data.questions.length > 1 && (
          <div className="flex flex-wrap gap-2" role="group" aria-label="Questions">
            {data.questions.map((x, i) => (
              <button key={x.id} onClick={() => load(x.id)} aria-pressed={x.id === q.id}
                      className={`rounded-full border px-3 py-1.5 text-sm ${x.id === q.id ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>
                Question {i + 1}: {x.left ? `${x.left} left` : "done"}</button>
            ))}
          </div>
        )}

        <section className="space-y-2 rounded-xl border border-line bg-card p-4">
          <p className="font-medium whitespace-pre-line break-words"><Rich text={q.text} /></p>
          {q.image_id && <CbtPicture src={data.images[q.image_id]} small />}
          <p className="text-sm text-ink-soft">{num(q.max)} mark{q.max === 1 ? "" : "s"}. {q.answered} answered{q.empty > 0 && `, ${q.empty} wrote nothing and got 0`}.</p>
          {q.guide && <div className="rounded-lg bg-paper p-3 text-sm"><p className="font-medium">Marking guide</p><p className="whitespace-pre-line break-words"><Rich text={q.guide} /></p></div>}
        </section>

        <ul ref={list} className="space-y-3">
          {data.answers.map((a, i) => (
            <li key={`${q.id}-${a.attempt_id}`} {...(a.marks === null ? { "data-left": true } : {})} className={`rounded-xl border bg-card p-4 ${a.marks === null ? "border-line" : "border-ledger/40"}`}>
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <p className="font-semibold break-words">{hide ? `Answer ${i + 1}` : a.student}{a.attempt_no > 1 && <span className="font-normal text-ink-soft">, attempt {a.attempt_no}</span>}</p>
                {a.marks === null ? <span className="text-ink-soft">{words(a.answer)} words</span> : <Badge tone="success">{num(a.marks)} of {num(q.max)}</Badge>}
              </div>
              <p className="my-3 whitespace-pre-line break-words leading-relaxed"><Rich text={a.answer} /></p>
              {data.can_edit ? <CbtTheoryMark attemptId={a.attempt_id} questionId={q.id} max={q.max} marks={a.marks} comment={a.comment} onSaved={(m, c) => marked(a, m, c)} />
                : a.comment && <p className="text-sm text-ink-soft break-words">Comment: {a.comment}</p>}
            </li>
          ))}
        </ul>
      </>}
    </div>
  );
}
