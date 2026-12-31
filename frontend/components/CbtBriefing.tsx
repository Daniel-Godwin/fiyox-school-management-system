"use client";

import Link from "next/link";
import { num } from "@/lib/cbt";

export type Briefing = {
  id: string; title: string; subject_name: string | null; instructions: string; question_count: number; total_marks: number;
  duration_minutes: number; minutes_now: number; attempts_left: number; max_attempts: number; proctored: boolean; max_violations: number;
  shows_score: boolean; opens_at: string | null; closes_at: string | null; cannot_start: "not_yet" | "closed" | "used" | null;
  in_progress: string | null; last_attempt_id: string | null;
};
const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true });

/** Everything to know before the clock starts. */
export default function CbtBriefing({ b, busy, onStart }: { b: Briefing; busy: boolean; onStart: () => void }) {
  const stop = b.cannot_start === "not_yet" ? `This test opens on ${when(b.opens_at!)}.`
    : b.cannot_start === "closed" ? "This test is closed." : b.cannot_start === "used" ? "You have already taken this test." : null;
  const minutes = b.in_progress ? b.duration_minutes : Math.min(b.minutes_now, b.duration_minutes);
  const facts: [string, string][] = [[String(b.question_count), b.question_count === 1 ? "question" : "questions"], [String(minutes), minutes === 1 ? "minute" : "minutes"], [num(b.total_marks), "marks"]];
  return (
    <div className="mx-auto max-w-xl space-y-5">
      <div className="rounded-xl border border-line bg-card p-5 sm:p-6 space-y-5">
        <header>
          <h1 className="display text-xl sm:text-2xl font-bold break-words">{b.title}</h1>
          {b.subject_name && <p className="text-ink-soft">{b.subject_name}</p>}
        </header>
        <dl className="grid grid-cols-3 divide-x divide-line rounded-lg border border-line text-center">
          {facts.map(([n, what]) => (
            <div key={what} className="flex flex-col-reverse py-3"><dt className="text-sm text-ink-soft">{what}</dt><dd className="text-xl font-bold tabular">{n}</dd></div>
          ))}
        </dl>
        {b.instructions && <div><h2 className="font-semibold">Instructions</h2><p className="mt-1 whitespace-pre-line break-words">{b.instructions}</p></div>}
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>{b.in_progress ? "The clock is already running." : "The clock starts when you press Start test, and it does not stop if you leave."}</li>
          {!b.in_progress && minutes < b.duration_minutes && <li><b>The test closes soon, so you have {minutes} minute{minutes === 1 ? "" : "s"}, not {b.duration_minutes}.</b></li>}
          <li>Every answer is saved as you choose it. If the internet goes off, carry on: your answers stay on this device and are sent when it is back.</li>
          <li>You can go back and change an answer until you submit. When time is up, the test submits itself.</li>
          {b.max_attempts > 1 && !b.in_progress && <li>You can take this test {b.attempts_left} more time{b.attempts_left === 1 ? "" : "s"}.</li>}
          {!b.shows_score && <li>Your score appears after it is approved.</li>}
          {b.proctored && <>
            <li>The test opens in full screen. Copying, pasting and right-clicking are off, and your name and the time are shown across the page.</li>
            <li>Leaving the test and taking screenshots are recorded. At {b.max_violations} warning{b.max_violations === 1 ? "" : "s"} the test is submitted.</li>
          </>}
        </ul>
        {stop ? <p className="rounded-lg border border-line bg-paper p-3 text-sm font-medium">{stop}</p> : (
          <button onClick={onStart} disabled={busy} className="btn-primary btn-lg w-full">{busy ? "Opening…" : b.in_progress ? "Continue test" : "Start test"}</button>
        )}
      </div>
      <Link href="/dashboard/cbt" className="inline-block text-sm text-ink-soft hover:text-ink">← Back to my tests</Link>
    </div>
  );
}
