"use client";

import { useState } from "react";

const TABS = [["results", "Results & Broadsheets", "Results"], ["fees", "Fees & Bursary", "Fees"], ["attendance", "Daily Attendance", "Attendance"]] as const;
type Tab = (typeof TABS)[number][0];

const CARD = {
  secondary: { school: "Government Secondary School", rows: [["Mathematics", 77, "A1", "2nd"], ["English Language", 63, "C4", "2nd"], ["Basic Science", 71, "B2", "3rd"], ["Civic Education", 87, "A1", "1st"]],
    average: "74.5%", position: "1st of 42" },
  primary: { school: "Greenfield Model Primary School", rows: [["Mathematics", 82, "A", "1st"], ["English Studies", 76, "B", "2nd"], ["Basic Science", 68, "C", "3rd"], ["National Values", 90, "A", "1st"]],
    average: "79.0%", position: "2nd of 35" },
} as const;

/** A small, working picture of the school's screen. The names and figures are examples. */
export default function ProductPreview() {
  const [tab, setTab] = useState<Tab>("results");
  return (
    <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-lg shadow-slate-900/5">
      <div role="tablist" aria-label="Look inside Fiyox" className="grid grid-cols-3 border-b border-slate-200 xl:grid-cols-[1.35fr_1fr_1.15fr]">
        {TABS.map(([t, long, short]) => (
          <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)}
                  className={`h-12 whitespace-nowrap border-b-2 px-1 text-sm ${tab === t ? "border-ink font-semibold text-ink" : "border-transparent font-medium text-slate-500 hover:text-slate-900"}`}>
            <span className="xl:hidden">{short}</span><span className="hidden xl:inline">{long}</span>
          </button>
        ))}
      </div>
      {/* one height for the three, so nothing below moves */}
      <div role="tabpanel" className="grid min-h-[21.5rem] p-4 sm:p-5">
        <div key={tab} className="fiyox-swap flex flex-col">
          {tab === "results" ? <Report /> : tab === "fees" ? <Fees /> : <Attendance />}
          <p className="mt-auto pt-3 text-xs text-slate-500">Example figures</p>
        </div>
      </div>
    </div>
  );
}

function Report() {
  const [level, setLevel] = useState<keyof typeof CARD>("secondary");
  const card = CARD[level];
  return (
    <>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0"><p className="text-sm font-semibold text-slate-900">{card.school}</p><p className="text-xs text-slate-500">Report card, first term</p></div>
        <div role="group" aria-label="Kind of school" className="flex shrink-0 rounded-lg bg-slate-100 p-0.5 text-xs font-medium">
          {(["primary", "secondary"] as const).map((l) => (
            <button key={l} type="button" aria-pressed={level === l} onClick={() => setLevel(l)}
                    className={`rounded-md px-2.5 py-1.5 capitalize ${level === l ? "bg-white text-ink shadow-sm" : "text-slate-600"}`}>{l}</button>
          ))}
        </div>
      </div>
      <table className="mt-3 w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500"><th className="pb-1.5 font-medium">Subject</th><th className="pb-1.5 text-right font-medium">Total</th><th className="pb-1.5 text-right font-medium">Grade</th><th className="pb-1.5 text-right font-medium">Pos.</th></tr></thead>
        <tbody key={level} className="fiyox-swap">
          {card.rows.map(([s, t, g, p]) => (
            <tr key={s} className="border-t border-slate-200"><td className="py-2">{s}</td><td className="py-2 text-right tabular">{t}</td><td className="py-2 text-right font-semibold">{g}</td><td className="py-2 text-right text-slate-500">{p}</td></tr>
          ))}
        </tbody>
      </table>
      <dl className="mt-2 grid grid-cols-3 gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-sm">
        <Fact k="Average" v={card.average} /><Fact k="Position" v={card.position} /><Fact k="Status" v="Promoted" good />
      </dl>
    </>
  );
}

function Fees() {
  return (
    <>
      <p className="text-sm font-semibold text-slate-900">Fees this term</p>
      <p className="display mt-1 text-2xl font-bold text-ink tabular">₦8,420,000</p>
      <p className="text-sm text-slate-600">collected of ₦12,300,000</p>
      <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full w-[68%] rounded-full bg-emerald-500" /></div>
      <ul className="mt-4 text-sm">
        {([["Adaeze Okonkwo", "RCT-000412", "₦85,000", true], ["Ibrahim Musa", "RCT-000411", "₦40,000", true], ["Tolu Adebayo", "Owes, 12 days late", "₦45,000", false]] as const).map(([n, d, a, paid]) => (
          <li key={n} className="flex items-center justify-between gap-3 border-t border-slate-200 py-2.5">
            <span className="min-w-0"><span className="block font-medium">{n}</span><span className="block text-xs text-slate-500">{d}</span></span>
            <span className={`tabular font-semibold ${paid ? "text-emerald-700" : "text-rose-700"}`}>{a}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

function Attendance() {
  const first = [["Chidi Eze", 0], ["Fatima Bello", 0], ["Grace Danladi", 1], ["Samuel Ojo", 0]] as const;
  const [away, setAway] = useState<number[]>(first.map(([, a]) => a));
  const absent = away.reduce((a, b) => a + b, 0);
  return (
    <>
      <div className="flex items-end justify-between gap-3">
        <div><p className="text-sm font-semibold text-slate-900">JSS2 A, this morning</p><p className="text-sm text-slate-600">Tap a name to mark it.</p></div>
        <p className="text-right text-sm text-slate-600"><b className="display block text-2xl font-bold text-ink tabular">{38 - absent} of 38</b>present</p>
      </div>
      <ul className="mt-3 text-sm">
        {first.map(([n], i) => (
          <li key={n} className="border-t border-slate-200">
            <button type="button" aria-pressed={!away[i]} onClick={() => setAway(away.map((a, k) => (k === i ? 1 - a : a)))}
                    className="flex h-12 w-full items-center justify-between gap-3 text-left">
              <span className="font-medium">{n}</span>
              <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${away[i] ? "bg-rose-50 text-rose-700" : "bg-emerald-50 text-emerald-700"}`}>{away[i] ? "Absent" : "Present"}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Fact({ k, v, good }: { k: string; v: string; good?: boolean }) {
  return <div><dt className="text-xs text-slate-500">{k}</dt><dd className={`font-semibold tabular ${good ? "text-emerald-700" : ""}`}>{v}</dd></div>;
}
