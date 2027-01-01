"use client";

import Link from "next/link";
import { useState } from "react";
import { num } from "@/lib/cbt";
import { when } from "@/lib/when";

export type Briefing = {
  id: string; title: string; subject_name: string | null; instructions: string; theory_choose: number; theory_count: number; question_count: number; total_marks: number;
  duration_minutes: number; minutes_now: number; extra_minutes: number; needs_pin: boolean; attempts_left: number; max_attempts: number; proctored: boolean; max_violations: number;
  shows_score: boolean; server_now: string; opens_at: string | null; closes_at: string | null; cannot_start: "not_yet" | "closed" | "used" | null;
  in_progress: string | null; elsewhere: boolean; last_attempt_id: string | null;
};

/** Everything to know before the clock starts. */
export default function CbtBriefing({ b, busy, wrong, onStart }: { b: Briefing; busy: boolean; wrong: string; onStart: (pin: string) => void }) {
  const [pin, setPin] = useState("");
  const ask = b.needs_pin && !b.in_progress;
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
        {b.elsewhere && !stop && (
          <p className="rounded-lg border border-sanction/40 bg-sanction/5 p-3 text-sm"><b>This test is open on another device.</b> Go on writing there. Trying to open it here is recorded as a warning. If that device has stopped working, tell your teacher first.</p>
        )}
        <dl className="grid grid-cols-3 divide-x divide-line rounded-lg border border-line text-center">
          {facts.map(([n, what]) => (
            <div key={what} className="flex flex-col-reverse py-3"><dt className="text-sm text-ink-soft">{what}</dt><dd className="text-xl font-bold tabular">{n}</dd></div>
          ))}
        </dl>
        {b.instructions && <div><h2 className="font-semibold">Instructions</h2><p className="mt-1 whitespace-pre-line break-words">{b.instructions}</p></div>}
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>{b.in_progress ? "The clock is already running." : "The clock starts when you press Start test, and it does not stop if you leave."}</li>
          {b.theory_choose > 0 && <li><b>Answer any {b.theory_choose} of the {b.theory_count} theory questions.</b></li>}
          {b.extra_minutes > 0 && <li>Your teacher gave you {b.extra_minutes} extra minutes. They are included above.</li>}
          {!b.in_progress && minutes < b.duration_minutes && <li><b>The test closes soon, so you have {minutes} minute{minutes === 1 ? "" : "s"}, not {b.duration_minutes}.</b></li>}
          <li>Every answer is saved as you give it. If the internet goes off, carry on: your answers stay on this device and are sent when it is back.</li>
          <li>You can go back and change an answer until you submit. When time is up, the test submits itself.</li>
          {b.max_attempts > 1 && !b.in_progress && <li>You can take this test {b.attempts_left} more time{b.attempts_left === 1 ? "" : "s"}.</li>}
          {!b.shows_score && <li>Your score appears after it is approved.</li>}
          {b.proctored && <>
            <li><b>This test is watched.</b> It opens in full screen, with your name and the time across the page.</li>
            <li>Do not copy, paste, right-click, print or take screenshots. After {b.max_violations - 1} warnings, the next one submits your test.</li>
            <li>Do not open another tab or app. After {b.max_violations - 1} warnings, the next one locks your test until your teacher unlocks it.</li>
            <li>Use one device only. Switch off notifications and calls if you can.</li>
          </>}
        </ul>
        {stop ? <p className="rounded-lg border border-line bg-paper p-3 text-sm font-medium">{stop}</p> : (
          <form noValidate className="space-y-3" onSubmit={(e) => { e.preventDefault(); onStart(pin); }}>
            {ask && (
              <label className="block"><span className="mb-1 block font-medium">PIN</span>
                <input value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} inputMode="numeric" autoComplete="off" maxLength={6} aria-invalid={!!wrong}
                       className={`w-full rounded-lg border bg-white px-4 py-3 text-center text-xl font-bold tracking-[0.3em] tabular ${wrong ? "border-sanction" : "border-line"}`} />
                <span role="status" className={`mt-1 block text-sm ${wrong ? "text-sanction" : "text-ink-soft"}`}>{wrong || "Your teacher gives it in the room."}</span></label>
            )}
            <button disabled={busy || (ask && pin.length < 4)} className="btn-primary btn-lg w-full">{busy ? "Opening…" : b.in_progress ? "Continue test" : "Start test"}</button>
          </form>
        )}
      </div>
      <Link href="/dashboard/cbt" className="inline-block text-sm text-ink-soft hover:text-ink">← Back to my tests</Link>
    </div>
  );
}
