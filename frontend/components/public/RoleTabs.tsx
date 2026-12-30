"use client";

import { useState } from "react";
import { Icon } from "@/components/public/ui";

const ROLES = [
  { name: "Proprietors", line: "See the money and the school without being in the building.",
    points: ["What came in, what went out and what is left, for any day or term", "Discounts, cancelled payments and salaries wait for approval", "A log of who changed what, and when"], photo: 10, alt: "Pupils laughing with their hands together" },
  { name: "Principals", line: "Approve results from one list instead of a pile of papers.",
    points: ["Read a class's results and comments, then approve or return them", "See which class has not finished its scores", "Broadsheets and report cards ready to print"], photo: 11, alt: "A student raising his hand in class" },
  { name: "Bursars", line: "Close the day with every naira explained.",
    points: ["Bill a whole class at once and record payments as they come", "Numbered receipts that anyone can check online", "Count the cash against the system each day, and see who still owes"], photo: 5, alt: "A teacher and four pupils writing at a table" },
  { name: "Teachers", line: "Enter scores once and leave the adding to Fiyox.",
    points: ["Call the roll on your phone, even without network", "Only your own subjects and classes, so nothing gets mixed up", "Set tests that mark themselves"], photo: 2, alt: "A teacher helping pupils in a computer room" },
];

export default function RoleTabs() {
  const [at, setAt] = useState(0);
  const role = ROLES[at];
  return (
    <>
      <div role="tablist" aria-label="Roles" className="mt-5 flex flex-wrap gap-2">
        {ROLES.map((r, i) => (
          <button key={r.name} role="tab" type="button" aria-selected={i === at} onClick={() => setAt(i)}
                  className={`h-11 rounded-full border px-4 text-sm font-medium ${i === at ? "border-ink bg-ink text-white" : "border-slate-300 bg-white text-slate-700 hover:border-slate-400"}`}>{r.name}</button>
        ))}
      </div>
      <div role="tabpanel" className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-white md:grid md:grid-cols-[1.2fr_1fr]">
        <div key={role.name} className="fiyox-swap min-h-[17rem] p-5 sm:p-7">
          <h3 className="display text-xl font-bold text-ink">{role.line}</h3>
          <ul className="mt-4 space-y-3 text-base text-slate-700">
            {role.points.map((p) => <li key={p} className="flex items-start gap-3"><Icon name="check" className="mt-1 h-4 w-4 shrink-0 text-emerald-600" />{p}</li>)}
          </ul>
        </div>
        <img key={role.photo} src={`/photos/${role.photo}.webp`} srcSet={`/photos/${role.photo}-s.webp 440w, /photos/${role.photo}.webp 736w`} sizes="(min-width: 768px) 480px, 100vw"
             alt={role.alt} width={736} height={552} loading="lazy" className="fiyox-swap h-52 w-full object-cover md:h-full md:max-h-[20rem]" />
      </div>
    </>
  );
}
