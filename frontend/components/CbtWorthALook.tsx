"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

type Look = {
  alike: { students: [string, string]; same: number; of: number }[];
  writing: { students: [string, string]; question: string; percent: number }[];
  fast: { student: string; seconds: number; answered: number }[];
  one_device: string[][];
};

/** Papers that are too alike or too fast. Reasons to ask, not proof. */
export default function CbtWorthALook({ examId }: { examId: string }) {
  const [x, setX] = useState<Look | null>(null);
  useEffect(() => { api<Look>(`/api/cbt/exams/${examId}/worth-a-look`).then(setX).catch(() => {}); }, [examId]);
  if (!x || !(x.alike.length + x.writing.length + x.fast.length + x.one_device.length)) return null;
  const time = (s: number) => s < 60 ? `${s} seconds` : `${Math.floor(s / 60)} min ${s % 60} s`;
  return (
    <section className="rounded-xl border border-brass/50 bg-card p-4 text-sm">
      <h2 className="text-base font-semibold">Worth a look</h2>
      <p className="text-ink-soft">These are reasons to ask the students, not proof of cheating.</p>
      <ul className="mt-2 divide-y divide-line">
        {x.alike.slice(0, 10).map((p) => (
          <li key={p.students.join()} className="py-1.5 break-words"><b>{p.students[0]}</b> and <b>{p.students[1]}</b> gave the same wrong answer to {p.same} questions.</li>
        ))}
        {x.writing.slice(0, 10).map((p) => (
          <li key={p.students.join() + p.question} className="py-1.5 break-words">{p.percent}% of what <b>{p.students[0]}</b> and <b>{p.students[1]}</b> wrote is the same, for “{p.question}”.</li>
        ))}
        {x.fast.slice(0, 10).map((p) => (
          <li key={p.student} className="py-1.5 break-words"><b>{p.student}</b> answered {p.answered} questions in {time(p.seconds)}.</li>
        ))}
        {x.one_device.slice(0, 10).map((p) => (
          <li key={p.join()} className="py-1.5 break-words"><b>{p.join(", ")}</b> wrote on the same device. This is normal in a computer room.</li>
        ))}
      </ul>
    </section>
  );
}
