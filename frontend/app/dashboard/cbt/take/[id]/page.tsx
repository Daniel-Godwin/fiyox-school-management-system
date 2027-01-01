"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { num } from "@/lib/cbt";
import { cbt, forget, kept, sendLeftOver, type Kept, type Seen, type Started } from "@/lib/sitting";
import CbtBriefing, { type Briefing } from "@/components/CbtBriefing";
import CbtPicture from "@/components/CbtPicture";
import Rich from "@/components/Rich";
import CbtSitting from "@/components/CbtSitting";
import { LoadingPage } from "@/components/Loading";
import { useToast } from "@/components/Toast";

type Review = Seen & {
  exam_title: string; status: string;
  images?: Record<string, string>;
  review?: { image_id: string | null; question: string; your_answer: string; right_answer: string; correct: boolean; marks: number; max: number; type: string; comment: string; skipped: boolean }[];
};

/** The score, or in plain words why there is none to see. */
function Score({ r }: { r: Seen }) {
  if (r.state === "shown") return <>
    You scored <b className="text-ink">{num(r.score!)}/{num(r.max_score!)}</b> ({r.percent}%).
    {!!r.extra_marks && ` This includes ${num(r.extra_marks)} extra mark${r.extra_marks === 1 ? "" : "s"} given to the whole class.`}
    {!r.corrections && " The corrections open when the test is closed."}</>;
  if (r.state === "withheld") return <>Withheld for unpaid fees. Please see the bursar.</>;
  if (r.state === "writing") return <>This test is not finished yet.</>;
  return <>{r.marking ? "Your teacher is marking your written answers. Your score appears after that." : "Your score will appear after it is approved."}
    {r.late_waiting && " Some answers arrived after time was up. Your teacher will decide if they count."}</>;
}

const Back = () => <Link href="/dashboard/cbt" className="inline-block text-sm text-ink font-medium hover:underline">← Back to my tests</Link>;

function ReviewScreen({ id }: { id: string }) {
  const [r, setR] = useState<Review | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => { api<Review>(`/api/cbt/attempts/${id}`).then(setR).catch(() => setError(true)); }, [id]);
  if (error) return <div className="space-y-4"><p className="text-sm text-sanction">Could not load your result. Check your internet and try again.</p><Back /></div>;
  if (!r) return <LoadingPage />;
  return (
    <div className="max-w-2xl space-y-5">
      <header>
        <h1 className="text-2xl font-bold break-words">{r.exam_title}</h1>
        <p className="text-ink-soft mt-1"><Score r={r} /></p>
      </header>
      {r.review && (
        <ol className="space-y-2">
          {r.review.map((x, i) => (
            <li key={i} className={`rounded-lg border p-3 text-sm ${x.type === "theory" ? "border-line bg-card" : x.correct ? "border-ledger/30 bg-ledger/5" : "border-sanction/30 bg-sanction/5"}`}>
              <p className="font-medium break-words whitespace-pre-line">{i + 1}. <Rich text={x.question} /></p>
              {x.image_id && <CbtPicture src={r.images?.[x.image_id]} small />}
              <p className="mt-1 break-words whitespace-pre-line">Your answer: {x.your_answer ? <Rich text={x.your_answer} /> : "none"}</p>
              {x.marks < x.max && x.right_answer && <p className="break-words">Right answer: <b><Rich text={x.right_answer} /></b></p>}
              {x.comment && <p className="mt-1 break-words">Your teacher says: <b>{x.comment}</b></p>}
              <p className={`mt-1 font-medium ${x.correct ? "text-ledger" : x.type === "theory" && x.marks > 0 ? "text-brass-ink" : "text-sanction"}`}>{x.skipped ? <span className="font-normal text-ink-soft">{x.your_answer ? "Not counted. Your best answers count." : "You did not choose this question."}</span> : <>{num(x.marks)} of {num(x.max)} mark{x.max === 1 ? "" : "s"}</>}</p>
            </li>
          ))}
        </ol>
      )}
      <Back />
    </div>
  );
}

function Take({ id }: { id: string }) {
  const toast = useToast();
  const [briefing, setBriefing] = useState<Briefing | null>(null);
  const [sitting, setSitting] = useState<Kept | null>(null);
  const [done, setDone] = useState<{ r: Seen; byRules: boolean } | null>(null);
  const [error, setError] = useState<{ text: string; retry: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [wrong, setWrong] = useState("");
  const moved = useCallback(() => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    forget(id);
    setSitting(null);
    setError({ text: "Your teacher allowed another device, and your test has moved there. You can close this page.", retry: false });
  }, [id]);

  const start = useCallback(async (fullScreen: boolean, pin = "") => {
    setBusy(true);
    setWrong("");
    // the browser allows this only as part of the tap itself
    if (fullScreen) try { await document.documentElement.requestFullscreen(); } catch { /* not every phone can */ }
    try {
      setSitting({ started: await cbt<Started>(`/api/cbt/exams/${id}/start`, { method: "POST", body: JSON.stringify({ pin: pin || null }) }), ahead: null });
    } catch (e) {
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      if (e instanceof ApiError && e.code === "pin") setWrong(e.message);
      else toast.err(e instanceof ApiError ? e.message : "No internet. The clock has not started. Try again when it is back.");
    }
    setBusy(false);
  }, [id, toast]);

  const look = useCallback(async () => {
    setError(null);
    try {
      const b = await cbt<Briefing>(`/api/cbt/exams/${id}/briefing`);
      if (!b.in_progress && kept(id)) {
        // it ended while this device was away: what is left here still counts for the teacher
        const r = await sendLeftOver(id);
        if (r) { setDone({ r, byRules: false }); return; }
      }
      setBriefing(b);
      if (b.in_progress && !b.proctored) await start(false);
    } catch (e) {
      const saved = kept(id);
      if (!(e instanceof ApiError) && saved) setSitting(saved);        // no internet: carry on from this device
      else if (e instanceof ApiError && e.status === 404) setError({ text: "This test is not for your class, or it was removed.", retry: false });
      else setError({ text: e instanceof ApiError ? e.message : "No internet. Check your connection and try again.", retry: true });
    }
  }, [id, start]);
  useEffect(() => { look(); }, [look]);
  // waiting for the opening time: the Start button comes by itself
  useEffect(() => {
    if (briefing?.cannot_start !== "not_yet" || !briefing.opens_at) return;
    const wait = Date.parse(briefing.opens_at) - Date.parse(briefing.server_now) + 1000 + Math.random() * 4000;    // not the whole class in one second
    if (wait > 86_400_000) return;
    const t = setTimeout(look, wait);
    return () => clearTimeout(t);
  }, [briefing, look]);

  const finished = useCallback((r: Seen, byRules: boolean) => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    setSitting(null);
    setDone({ r, byRules });
  }, []);

  if (done) return (
    <div className="mx-auto max-w-xl space-y-5">
      <div className={`rounded-xl border p-6 text-center ${done.byRules ? "border-sanction/30 bg-sanction/5" : "border-ledger/30 bg-ledger/5"}`}>
        <h1 className="display text-xl font-bold">Test submitted</h1>
        {done.byRules && <p className="mt-2">You reached the limit of warnings, so your test was submitted. Your teacher can see the record.</p>}
        <p className="mt-2 text-ink-soft"><Score r={done.r} /></p>
      </div>
      <Back />
    </div>
  );
  if (sitting) return <CbtSitting first={sitting} onDone={finished} onMoved={moved} />;
  if (error) return (
    <div className="max-w-xl space-y-4">
      <p className="rounded-lg border border-sanction/30 bg-sanction/5 p-4 text-sm">{error.text}</p>
      <div className="flex items-center gap-4">{error.retry && <button onClick={look} className="btn-primary btn-sm">Try again</button>}<Back /></div>
    </div>
  );
  if (!briefing || (briefing.in_progress && !briefing.proctored && busy)) return <LoadingPage />;
  return <CbtBriefing b={briefing} busy={busy} wrong={wrong} onStart={(pin) => start(briefing.proctored, pin)} />;
}

function Page() {
  const { id } = useParams<{ id: string }>();
  const review = useSearchParams().get("review");
  return review ? <ReviewScreen id={review} /> : <Take id={id} />;
}
export default function TakeCBT() { return <Suspense fallback={<LoadingPage />}><Page /></Suspense>; }
