"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { backCloses } from "@/lib/backCloses";
import { num } from "@/lib/cbt";
import { lockPage } from "@/lib/lockPage";
import { answered, useSitting, type Kept, type Net, type Question, type Seen } from "@/lib/sitting";
import { useProctor } from "@/lib/useProctor";
import { ask } from "@/components/Ask";
import CbtPicture from "@/components/CbtPicture";
import Panel from "@/components/Panel";
import Rich from "@/components/Rich";
import MathBar from "@/components/MathBar";
import { hasMaths } from "@/components/Rich";
import { useToast } from "@/components/Toast";

const clock = (s: number) => {
  const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, two = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
};
const letter = (i: number) => String.fromCharCode(65 + i);
const NET: Record<Net, [string, string]> = {
  saved: ["Saved", "bg-ledger"], saving: ["Saving…", "bg-brass"],
  offline: ["No internet. Kept on this device", "bg-sanction"], signin: ["Sign in again to send your answers", "bg-sanction"],
};

const WARN: Record<string, string> = {
  copy: "Copying is not allowed", cut: "Copying is not allowed", paste: "Pasting is not allowed", right_click: "Right-clicking is not allowed",
  print: "Printing is not allowed", screenshot: "Screenshots are not allowed",
};

function Flag({ on = false }: { on?: boolean }) {
  return <svg aria-hidden viewBox="0 0 20 20" className="h-4 w-4 shrink-0" fill={on ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round"><path d="M5 17.5V3h10l-2.2 3.5L15 10H5" /></svg>;
}

/** The test itself, over the whole screen: one question at a time. */
export default function CbtSitting({ first, onDone, onMoved }: { first: Kept; onDone: (r: Seen, byRules: boolean) => void; onMoved: () => void }) {
  const { started } = first;
  const { questions, exam } = started;
  const toast = useToast();
  const byRules = useRef(false);
  const guardRef = useRef<ReturnType<typeof useProctor> | null>(null);
  const s = useSitting(first, {
    done: (r) => onDone(r, byRules.current || !!guardRef.current?.stopped),
    moreTime: (n) => toast.info(`Your teacher gave you ${n} more minute${n === 1 ? "" : "s"}.`),
    standing: (x) => guardRef.current?.standing(x), moved: onMoved,
  });
  const guard = useProctor(!!exam.proctored, exam.id, started.attempt_id, started.watch, s.catchUp, () => { if (guardRef.current?.stopped) byRules.current = true; s.end(); });
  useEffect(() => { guardRef.current = guard; });
  const held = guard.locked || guard.stopped;
  const { save } = s;
  const saveNow = useRef(save);
  useEffect(() => { saveNow.current = save; });
  useEffect(() => {          // locked: look often, so the student goes on as soon as the teacher agrees
    if (!guard.locked) return;
    const t = setInterval(() => saveNow.current(), 5000);
    return () => clearInterval(t);
  }, [guard.locked]);
  const tries = useRef(guard.devices);
  useEffect(() => {
    if (guard.devices > tries.current) toast.err("Someone tried to open your test on another device. If it was not you, tell your teacher.");
    tries.current = guard.devices;
  }, [guard.devices, toast]);
  const [panel, setPanel] = useState<"list" | "submit" | null>(null);
  const page = useRef<HTMLDivElement>(null);

  useEffect(() => lockPage(), []);
  // a phone's Back button must not throw a student out of the test
  useEffect(() => backCloses(() => { toast.info("Submit the test to leave it."); return false; }), [toast]);
  useEffect(() => { page.current?.scrollTo(0, 0); }, [s.at]);

  const q = questions[s.at];
  const { at, goTo, answer, flag, answers } = s;
  const choose = useCallback((id: string) => {
    if (q.type !== "multiple") return answer(q.id, id);
    const had = Array.isArray(answers[q.id]) ? answers[q.id] as string[] : [];
    answer(q.id, had.includes(id) ? had.filter((x) => x !== id) : [...had, id]);
  }, [q, answers, answer]);

  // on a computer: arrows move, letters or numbers choose, M marks
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || panel || s.sending || held || guard.warning) return;
      if ((e.target as HTMLElement).matches?.("input:not([type=radio]):not([type=checkbox]), textarea")) return;
      const k = e.key.toLowerCase();
      if (k === "arrowright" || k === "arrowleft") { e.preventDefault(); goTo(at + (k === "arrowright" ? 1 : -1)); return; }
      const i = /^[1-9]$/.test(k) ? Number(k) - 1 : /^[a-z]$/.test(k) ? k.charCodeAt(0) - 97 : -1;
      if (q.options[i]) { e.preventDefault(); choose(q.options[i].id); } else if (k === "m") flag(q.id);
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [panel, s.sending, held, guard.warning, at, goTo, q, choose, flag]);

  // "answer any 3 of 5": the theory questions a student need not answer
  const theory = questions.filter((x) => x.type === "theory"), few = exam.theory_choose ?? 0;
  const wrote = theory.filter((x) => answered(answers[x.id])).length;
  const full = few > 0 && wrote >= few, need = questions.length - (few ? theory.length - few : 0);
  const empty = questions.map((x, i) => i).filter((i) => !answered(answers[questions[i].id]));
  const open = empty.filter((i) => !few || questions[i].type !== "theory");
  const openTheory = few && !full ? empty.filter((i) => questions[i].type === "theory") : [];
  const marked = questions.map((x, i) => i).filter((i) => s.flagged.includes(questions[i].id));
  const count = Math.min(need, questions.length - empty.length - Math.max(0, few ? wrote - few : 0));
  const left = s.left ?? 0;
  const go = (i: number) => { goTo(i); setPanel(null); };
  const lastOne = at === questions.length - 1;
  const [netWords, netDot] = NET[s.net];

  const grid = (
    <div className="space-y-3">
      <ol className="grid grid-cols-[repeat(auto-fill,minmax(2.75rem,1fr))] gap-2">
        {questions.map((x, i) => {
          const has = answered(answers[x.id]), mark = s.flagged.includes(x.id);
          return (
            <li key={x.id}><button onClick={() => go(i)} aria-current={i === at ? "true" : undefined}
              aria-label={`Question ${i + 1}, ${has ? "answered" : "not answered"}${mark ? ", marked for review" : ""}`}
              className={`relative h-11 w-full rounded-lg border text-sm font-semibold tabular ${has ? "border-ledger bg-ledger text-white" : "border-line bg-white text-ink hover:border-ink"} ${i === at ? "ring-2 ring-ink ring-offset-2" : ""}`}>
              {i + 1}{mark && <span className="absolute -right-1 -top-1 grid h-5 w-5 place-items-center rounded-full bg-brass text-ink"><Flag on /></span>}</button></li>
          );
        })}
      </ol>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-soft">
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded bg-ledger" /> Answered</span>
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded border border-line bg-white" /> Not answered</span>
        <span className="flex items-center gap-1.5"><i className="h-3 w-3 rounded-full bg-brass" /> Marked for review</span>
      </p>
    </div>
  );

  return createPortal(
    <div className={`fixed inset-0 z-50 flex h-dvh flex-col bg-paper text-ink print:hidden ${exam.proctored ? "select-none [-webkit-touch-callout:none]" : ""}`}>
      <header className="flex items-center justify-between gap-3 border-b border-line bg-card px-4 py-2 pt-[max(0.5rem,env(safe-area-inset-top))]">
        <div className="min-w-0">
          <h1 className="truncate font-semibold leading-tight">{exam.title}</h1>
          <p role="status" className="flex items-center gap-1.5 text-xs text-ink-soft"><i className={`h-2 w-2 shrink-0 rounded-full ${netDot}`} />{netWords}
            {guard.warnings > 0 && <b className="ml-1.5 font-medium text-sanction">{guard.warnings} warning{guard.warnings === 1 ? "" : "s"}</b>}</p>
        </div>
        <p role="timer" aria-label="Time left" className={`shrink-0 rounded-lg border px-3 py-1.5 text-lg font-bold tabular leading-none ${left <= 60 ? "border-sanction bg-sanction text-white" : left <= 300 ? "border-brass bg-brass/20" : "border-line"}`}>
          {s.left === null ? "–:––" : clock(left)}</p>
      </header>
      <p aria-live="assertive" className="sr-only">{s.left !== null && left <= 60 ? "One minute left" : s.left !== null && left <= 300 ? "Five minutes left" : ""}</p>

      {guard.small && (
        <button onClick={guard.fullScreen} className="border-b border-line bg-brass/15 px-4 py-2 text-sm font-medium underline underline-offset-2">Go back to full screen</button>
      )}

      <div ref={page} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="mx-auto grid max-w-5xl gap-5 p-4 sm:p-6 lg:grid-cols-[minmax(0,1fr)_17rem]">
          <Ask q={q} src={q.image_id ? started.images[q.image_id] : undefined} n={at + 1} of={questions.length} value={answers[q.id]} marked={s.flagged.includes(q.id)}
               rule={q.type === "theory" && few ? { choose: few, of: theory.length, full: full && !answered(answers[q.id]) } : undefined}
               onChoose={choose} onType={(v) => answer(q.id, v)} onClear={() => answer(q.id, null)} onFlag={() => flag(q.id)} />
          <aside className="hidden lg:block"><div className="sticky top-0 rounded-xl border border-line bg-card p-4">
            <h2 className="mb-3 font-semibold">{count} of {need} answered</h2>{grid}</div></aside>
        </div>
      </div>

      <footer className="border-t border-line bg-card px-4 py-2.5 pb-[max(0.625rem,env(safe-area-inset-bottom))]">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-2">
          <button onClick={() => goTo(at - 1)} disabled={at === 0} className="btn-secondary">Previous</button>
          <button onClick={() => setPanel("list")} className="btn-ghost tabular lg:hidden" aria-label={`All questions, ${count} of ${need} answered`}>{count}/{need} answered</button>
          <div className="flex gap-2">
            <button onClick={() => setPanel("submit")} className={lastOne ? "btn-primary" : "btn-secondary hidden lg:inline-flex"}>Submit test</button>
            {!lastOne && <button onClick={() => goTo(at + 1)} className="btn-primary">Next</button>}
          </div>
        </div>
      </footer>

      {exam.proctored && <Watermark who={started.student} />}
      {guard.away && !s.sending && !held && (
        <div className="fixed inset-0 z-[55] grid place-items-center bg-ink px-6 text-center text-white"><div>
          <p className="text-lg font-bold">Come back to your test</p><p className="mt-1 text-sm text-white/75">Tap here to go on. Leaving the test is recorded for your teacher.</p></div></div>
      )}

      {panel === "list" && !held && (
        <Panel title={`${count} of ${need} answered`} onClose={() => setPanel(null)}>
          {grid}<button onClick={() => setPanel("submit")} className="btn-primary mt-5 w-full">Submit test</button>
        </Panel>
      )}
      {panel === "submit" && !s.sending && !held && (
        <Panel title="Submit your test?" sub="You cannot change your answers after this." onClose={() => setPanel(null)}>
          <div className="space-y-4">
            {open.length === 0 && !openTheory.length && marked.length === 0 && <p>You answered all {need} questions.</p>}
            <Numbers title={open.length === 1 ? "1 question has no answer" : `${open.length} questions have no answer`} list={open} onGo={go} />
            <Numbers title={`Answer ${few - wrote} more theory question${few - wrote === 1 ? "" : "s"}. You may choose from these`} list={openTheory} onGo={go} />
            <Numbers title={marked.length === 1 ? "1 question is marked for review" : `${marked.length} questions are marked for review`} list={marked} onGo={go} />
            <div className="flex flex-col gap-2 sm:flex-row-reverse sm:justify-start">
              <button onClick={() => { setPanel(null); s.submit(); }} className="btn-primary">Submit test</button>
              <button onClick={() => setPanel(null)} className="btn-secondary">Go back</button>
            </div>
          </div>
        </Panel>
      )}
      {s.sending && (
        <div role="status" className="fixed inset-0 z-[70] grid place-items-center bg-paper px-6 text-center">
          <div className="max-w-sm space-y-3">
            <p className="display text-xl font-bold">{s.sending === "time" ? "Time is up" : "Sending your answers"}</p>
            {s.net === "offline" ? <p>There is no internet. Your answers are safe on this device and are sent as soon as it is back. Keep this page open if you can.</p>
              : s.net === "signin" ? <p>You were signed out. Your answers are safe on this device. Sign in again here and open this test to send them.</p>
              : <p className="text-ink-soft"><span className="spinner" /> Please wait a moment.</p>}
            {s.sending === "student" && s.net !== "saved" && left > 0 && <button onClick={s.goOn} className="btn-secondary">Go back to the test</button>}
            {s.net === "signin" && <a href="/login" className="btn-primary">Sign in</a>}
          </div>
        </div>
      )}
      {held && !s.sending && (
        <div role="alertdialog" aria-label={guard.stopped ? "Test ended" : "Test locked"} className="fixed inset-0 z-[70] grid place-items-center bg-ink px-6 text-center text-white">
          <div className="max-w-sm space-y-3">
            <p className="display text-xl font-bold">{guard.stopped ? "Your test has ended" : "Your test is locked"}</p>
            {guard.stopped ? <p className="text-white/85">Copying, printing or taking screenshots was tried {num(started.watch?.limit ?? 3)} times, so your test is being submitted.
              {s.net === "offline" && " There is no internet. Your answers are safe on this device and are sent when it is back."}</p>
              : <><p className="text-white/85">You left the test too many times. Raise your hand and ask your teacher to unlock it. This page opens again by itself.</p>
                <p className="text-sm text-white/75">Your answers are saved. The clock is still running: <b className="tabular text-white">{clock(left)}</b></p>
                {s.net === "offline" && <p className="text-sm text-white/75">There is no internet. It must be on before your teacher can unlock the test.</p>}</>}
          </div>
        </div>
      )}
      {guard.warning && !held && !guard.away && (        <Panel hold title={WARN[guard.warning.kind] ?? "Stay on the test"} onClose={guard.dismiss}>
          <p><b>Warning {guard.warning.count} of {guard.warning.limit}.</b> {guard.warning.copying ? "This was recorded for your teacher." : "Leaving the test was recorded for your teacher."}
            {guard.warning.count >= guard.warning.limit - 1 && (guard.warning.copying ? " Next time your test is submitted at once." : " Next time your test is locked until your teacher unlocks it.")}</p>
          <button onClick={guard.dismiss} className="btn-primary mt-4 w-full sm:w-auto">I understand</button>
        </Panel>
      )}
    </div>, document.body);
}

function Numbers({ title, list, onGo }: { title: string; list: number[]; onGo: (i: number) => void }) {
  if (!list.length) return null;
  return (
    <div><p className="font-medium">{title}</p>
      <div className="mt-2 flex max-h-40 flex-wrap gap-2 overflow-y-auto">{list.map((i) => (
        <button key={i} onClick={() => onGo(i)} aria-label={`Go to question ${i + 1}`} className="h-11 min-w-11 rounded-lg border border-line bg-white px-2 text-sm font-semibold tabular hover:border-ink">{i + 1}</button>
      ))}</div>
    </div>
  );
}

function Ask({ q, src, n, of, value, marked, rule, onChoose, onType, onClear, onFlag }: {
  q: Question; src?: string; n: number; of: number; value: unknown; marked: boolean; rule?: { choose: number; of: number; full: boolean };
  onChoose: (id: string) => void; onType: (v: string) => void; onClear: () => void; onFlag: () => void;
}) {
  const many = q.type === "multiple", picked = (Array.isArray(value) ? value : [value]).map(String);
  return (
    <section key={q.id} aria-label={`Question ${n} of ${of}`} className="min-w-0 space-y-4">
      <div className="flex items-center justify-between gap-3 text-sm text-ink-soft">
        <p>Question <b className="text-ink">{n}</b> of {of}, {num(q.marks)} mark{q.marks === 1 ? "" : "s"}</p>
        <button onClick={onFlag} aria-pressed={marked} className={`flex min-h-9 items-center gap-1.5 rounded-lg border px-2.5 font-medium ${marked ? "border-brass bg-brass/20 text-ink" : "border-line bg-white hover:border-ink"}`}>
          <Flag on={marked} />{marked ? "Marked" : "Mark for review"}</button>
      </div>
      <h2 className="whitespace-pre-line break-words text-lg font-medium leading-relaxed"><Rich text={q.text} /></h2>
      <CbtPicture key={q.id} src={src} />
      {q.image_id && !src && <p className="text-sm text-sanction">The picture for this question is not on this device. It comes back with the internet: refresh the page.</p>}
      {many && <p className="text-sm text-ink-soft">Choose every right answer.</p>}
      {rule && <p className="rounded-lg border border-line bg-white px-4 py-2 text-sm"><b>Answer any {rule.choose} of the {rule.of} theory questions.</b>
        {rule.full && ` You have already answered ${rule.choose}. To answer this one instead, first remove one of the others.`}</p>}
      {rule?.full ? null : q.type === "theory" ? (
        <div className="space-y-2">
          <textarea value={typeof value === "string" ? value : ""} onChange={(e) => onType(e.target.value)} maxLength={10000} rows={9} aria-label="Your answer" placeholder="Write your answer"
                    autoComplete="off" autoCorrect="off" spellCheck={false} className="w-full select-text rounded-xl border border-line bg-white px-4 py-3 text-base leading-relaxed [field-sizing:content]" style={{ minHeight: "14rem" }} />
          <MathBar />
          {typeof value === "string" && hasMaths(value) && <p className="rounded-lg border border-line bg-white px-4 py-2 whitespace-pre-line break-words"><span className="text-ink-soft">Your teacher sees: </span><Rich text={value} /></p>}
          <p className="text-sm text-ink-soft">{typeof value === "string" ? value.trim().split(/\s+/).filter(Boolean).length : 0} words. Your teacher marks this answer.</p>
          {rule && answered(value) && <button onClick={async () => { if (await ask("Remove this answer?\n\nWhat you wrote for this question is deleted.", { yes: "Remove it", danger: true })) onClear(); }} className="text-sm text-sanction underline underline-offset-2">Remove this answer</button>}
        </div>
      ) : q.type === "short" ? (
        <input value={typeof value === "string" ? value : ""} onChange={(e) => onType(e.target.value)} maxLength={500} aria-label="Your answer" placeholder="Type your answer"
               autoComplete="off" autoCorrect="off" spellCheck={false} className="w-full select-text rounded-xl border border-line bg-white px-4 py-3 text-base" />
      ) : (
        <fieldset className="space-y-2.5"><legend className="sr-only">Answers</legend>
          {q.options.map((o, i) => {
            const on = picked.includes(String(o.id));
            return (
              <label key={o.id} className={`flex min-h-13 cursor-pointer items-center gap-3 rounded-xl border bg-white px-3 py-2.5 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink ${on ? "border-ink bg-ink/5" : "border-line hover:border-ink-soft"}`}>
                <input type={many ? "checkbox" : "radio"} name={q.id} checked={on} onChange={() => onChoose(o.id)} className="sr-only" />
                <span aria-hidden className={`grid h-8 w-8 shrink-0 place-items-center border text-sm font-semibold ${many ? "rounded-md" : "rounded-full"} ${on ? "border-ink bg-ink text-white" : "border-line text-ink-soft"}`}>{letter(i)}</span>
                <span className="min-w-0 break-words"><Rich text={o.text} /></span>
              </label>
            );
          })}
        </fieldset>
      )}
      {q.type !== "short" && q.type !== "theory" && answered(value) && <button onClick={onClear} className="text-sm text-ink-soft underline underline-offset-2">Clear my answer</button>}
    </section>
  );
}

/** The student's name and the time, repeated over the whole test, so a photo or
 *  a screenshot of it names its owner. */
function Watermark({ who }: { who: string }) {
  const [at, setAt] = useState("");
  useEffect(() => {
    const t = () => setAt(new Date().toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));
    t();
    const h = setInterval(t, 20_000);
    return () => clearInterval(h);
  }, []);
  const safe = (x: string) => x.replace(/[&<>"']/g, " ");
  const wide = Math.max(200, who.length * 8 + 40);
  const tile = `<svg xmlns="http://www.w3.org/2000/svg" width="${wide}" height="130"><g transform="rotate(-18 ${wide / 2} 65)" font-family="sans-serif" font-size="13" font-weight="600" fill="#0b1f3a" fill-opacity="0.13" text-anchor="middle"><text x="${wide / 2}" y="62">${safe(who)}</text><text x="${wide / 2}" y="79">${safe(at)}</text></g></svg>`;
  return <div aria-hidden data-watermark className="pointer-events-none absolute inset-0 z-10" style={{ backgroundImage: `url("data:image/svg+xml,${encodeURIComponent(tile)}")` }} />;
}
