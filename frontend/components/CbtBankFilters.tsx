"use client";

import { type Filter, type Summary } from "@/lib/cbtBank";
import { box, LEVELS, TERMS, type Klass } from "@/components/CbtQuestionForm";

/** Class, term, topic, level and words: what to show of the bank. */
export default function CbtBankFilters({ value, onChange, classes, summary }: {
  value: Filter; onChange: (f: Filter) => void; classes?: Klass[]; summary: Summary | null;
}) {
  const set = (more: Partial<Filter>) => onChange({ ...value, ...more });
  return (
    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
      {classes && <select aria-label="Class" className={box} value={value.klass} onChange={(e) => set({ klass: e.target.value, topics: [] })}>
        <option value="">Every class</option>{classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}<option value="all">For all classes</option></select>}
      <select aria-label="Term" className={box} value={value.term} onChange={(e) => set({ term: e.target.value, topics: [] })}>
        <option value="">Every term</option>{Object.entries(TERMS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      <select aria-label="Topic" className={box} value={value.topics[0] ?? ""} onChange={(e) => set({ topics: e.target.value ? [e.target.value] : [] })}>
        <option value="">Every topic</option>{summary?.topics.map((t) => <option key={t.topic} value={t.topic}>{t.topic} ({t.count})</option>)}</select>
      <select aria-label="Level" className={`${box}`} value={value.level} onChange={(e) => set({ level: e.target.value })}>
        <option value="">Every level</option>{LEVELS.map((l) => <option key={l} value={l}>{l[0].toUpperCase() + l.slice(1)}</option>)}</select>
      <input type="search" aria-label="Find words" placeholder="Find words" className={`${box} col-span-2 sm:col-span-1`} value={value.search} onChange={(e) => set({ search: e.target.value })} />
    </div>
  );
}
