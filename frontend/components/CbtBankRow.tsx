"use client";

import CbtPicture from "@/components/CbtPicture";
import Rich from "@/components/Rich";
import { answerOf, TERMS, type Draft } from "@/components/CbtQuestionForm";
import { num } from "@/lib/cbt";

/** A question as it appears in a list: the words, the right answer, and where
 *  it belongs. */
export default function CbtBankRow({ q, src, klass }: { q: Draft & { term_name?: string | null }; src?: string; klass?: string }) {
  const tags = [klass, q.term_name && TERMS[q.term_name], q.topic, q.difficulty, `${num(q.marks)} mark${q.marks === 1 ? "" : "s"}`].filter(Boolean).join(", ");
  return (
    <div className="min-w-0 flex-1 space-y-0.5 text-sm">
      <p className="font-medium break-words whitespace-pre-line"><Rich text={q.text} /></p>
      <CbtPicture src={src} small />
      {q.type === "theory" ? <p className="text-ink-soft">Theory, marked by the teacher</p> : <p className="break-words text-ledger"><Rich text={answerOf(q)} /></p>}
      <p className="break-words text-xs text-ink-soft first-letter:uppercase">{tags}</p>
    </div>
  );
}
