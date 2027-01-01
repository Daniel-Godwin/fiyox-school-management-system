"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { bankQuery, type Summary } from "@/lib/cbtBank";
import { box, LEVELS, TERMS } from "@/components/CbtQuestionForm";

export type Pool = { size: number; ratio: Record<string, number>; topics: string[]; term: string };
const NONE: string[] = [];

/** How a pool splits over the levels, as the server does it. */
function split(size: number, ratio: Record<string, number>) {
  const total = LEVELS.reduce((n, l) => n + (ratio[l] ?? 0), 0) || 1;
  const raw = LEVELS.map((l) => size * (ratio[l] ?? 0) / total), out = raw.map(Math.floor);
  let left = size - out.reduce((a, b) => a + b, 0);
  [0, 1, 2].sort((a, b) => raw[b] - out[b] - (raw[a] - out[a])).forEach((i) => { if (left-- > 0) out[i]++; });
  return out;
}

/** The part of the bank a test draws from, and whether it holds enough. */
export default function CbtPool({ subjectId, classId, value, onChange, onEnough }: {
  subjectId: string; classId: string; value: Pool; onChange: (p: Pool) => void; onEnough?: (yes: boolean) => void;
}) {
  const [wide, setWide] = useState<Summary | null>(null);       // every topic
  const [sum, setSum] = useState<Summary | null>(null);         // the chosen ones
  const { term, topics } = value, key = topics.join("\n");
  useEffect(() => {
    if (!subjectId) return;
    let live = true;
    const list = key ? key.split("\n") : NONE, ask = (t: string[]) => api<Summary>(`/api/cbt/bank/summary?${bankQuery({ subject: subjectId, klass: classId, term, topics: t, kind: "objective" })}`);
    Promise.all([ask(NONE), list.length ? ask(list) : null]).then(([a, b]) => { if (live) { setWide(a); setSum(b ?? a); } }).catch(() => {});
    return () => { live = false; };
  }, [subjectId, classId, term, key]);
  const want = useMemo(() => split(value.size, value.ratio), [value.size, value.ratio]);
  const enough = !!sum && sum.total >= value.size && value.size > 0;
  useEffect(() => { onEnough?.(enough); }, [enough, onEnough]);
  if (!subjectId) return <p className="text-sm text-ink-soft">Choose a class and a subject first.</p>;
  const short = sum && LEVELS.some((l, i) => sum[l] < want[i]);

  return (
    <div className="space-y-3 text-sm">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <label className="block"><span className="mb-1 block font-medium">Questions each</span>
          <input type="number" inputMode="numeric" min={1} max={200} className={box} value={value.size || ""} onChange={(e) => onChange({ ...value, size: Number(e.target.value) })} /></label>
        {LEVELS.map((l) => (
          <label key={l} className="block"><span className="mb-1 block font-medium capitalize">{l} %</span>
            <input type="number" inputMode="numeric" min={0} max={100} className={box} value={value.ratio[l] ?? 0} onChange={(e) => onChange({ ...value, ratio: { ...value.ratio, [l]: Number(e.target.value) } })} /></label>
        ))}
      </div>
      <label className="block max-w-xs"><span className="mb-1 block font-medium">Term</span>
        <select className={box} value={term} onChange={(e) => onChange({ ...value, term: e.target.value, topics: [] })}><option value="">Any term</option>{Object.entries(TERMS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      {!!wide?.topics.length && (
        <fieldset><legend className="mb-1 font-medium">Topics{topics.length ? ` (${topics.length} chosen)` : " (all)"}</legend>
          <div className="flex max-h-44 flex-wrap gap-2 overflow-y-auto">{wide.topics.map((t) => {
            const on = topics.includes(t.topic);
            return <button key={t.topic} type="button" aria-pressed={on} onClick={() => onChange({ ...value, topics: on ? topics.filter((x) => x !== t.topic) : [...topics, t.topic] })}
              className={`rounded-full border px-3 py-1 text-left ${on ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>{t.topic} ({t.count})</button>;
          })}</div></fieldset>
      )}
      <p className="text-ink-soft">Theory questions are not drawn by chance. To use them, write your own test and add them to it.</p>
      {sum && (
        <p className={enough ? "text-ledger" : "text-sanction"}>{enough
          ? `The bank has ${sum.total} matching questions, enough for this test.${short ? " Some levels are short, so other levels fill the gap." : ""}`
          : `The bank has ${sum.total} matching question${sum.total === 1 ? "" : "s"}. This test needs ${value.size || "a number"}.`}{" "}
          <Link href="/dashboard/cbt/bank" className="text-ink underline underline-offset-2">Open the question bank</Link></p>
      )}
    </div>
  );
}
