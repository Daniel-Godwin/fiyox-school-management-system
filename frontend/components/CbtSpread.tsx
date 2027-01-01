"use client";

import { useState } from "react";

export type Band = { from: number; to: number; students: string[] };

/** How many students scored in each step of ten per cent. Pressing a column
 *  names them. */
export default function CbtSpread({ bands, passMark }: { bands: Band[]; passMark: number }) {
  const [at, setAt] = useState<number | null>(null);
  const most = Math.max(1, ...bands.map((b) => b.students.length));
  const b = at === null ? null : bands[at];
  const count = (n: number) => `${n} student${n === 1 ? "" : "s"}`;
  return (
    <figure>
      <div className="relative pt-6">
        <div className="flex h-44 items-end border-b border-ink/25">
          {bands.map((x, i) => (
            <button key={x.from} type="button" aria-pressed={at === i} aria-label={`${x.from} to ${x.to} per cent: ${count(x.students.length)}`}
                    onMouseEnter={() => setAt(i)} onFocus={() => setAt(i)} onClick={() => setAt(i)}
                    className="group flex h-full min-w-0 flex-1 flex-col items-center justify-end focus-visible:outline-offset-[-2px]">
              {x.students.length > 0 && <span className="mb-1 text-sm font-semibold tabular text-ink">{x.students.length}</span>}
              <span className={`w-[70%] max-w-6 rounded-t ${at === i ? "bg-ink" : "bg-ink/70 group-hover:bg-ink"}`} style={{ height: `${x.students.length / most * 82}%` }} />
            </button>
          ))}
        </div>
        <div aria-hidden className="pointer-events-none absolute bottom-0 top-0 border-l-[1.5px] border-dashed border-ink-soft" style={{ left: `${passMark}%` }}>
          <span className="absolute left-1.5 top-0 whitespace-nowrap text-xs text-ink-soft">Pass mark {passMark}%</span></div>
      </div>
      <div aria-hidden className="flex text-center text-[0.68rem] text-ink-soft tabular sm:text-xs">{bands.map((x) => <span key={x.from} className="min-w-0 flex-1 pt-1">{x.from}<span className="hidden sm:inline">–{x.to}</span></span>)}</div>
      <p role="status" className="mt-3 min-h-10 text-sm break-words">{b ? <><b>{b.from} to {b.to}%: {count(b.students.length)}.</b> {b.students.join(", ")}</> : <span className="text-ink-soft">Press a column to see who is in it.</span>}</p>
      <details className="text-sm"><summary className="cursor-pointer text-ink-soft">Show as a table</summary>
        <table className="mt-2 w-full max-w-sm"><thead><tr className="border-b border-line text-left text-ink-soft"><th className="py-1 font-medium">Score</th><th className="py-1 text-right font-medium">Students</th></tr></thead>
          <tbody className="tabular">{bands.map((x) => <tr key={x.from} className="border-b border-line"><td className="py-1">{x.from} to {x.to}%</td><td className="py-1 text-right">{x.students.length}</td></tr>)}</tbody></table></details>
    </figure>
  );
}
