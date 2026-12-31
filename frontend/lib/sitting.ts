/** One student writing one test on this device: what is kept here, and how it
 *  gets to the server when the internet comes and goes. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, currentUserId } from "@/lib/api";

export type Option = { id: string; text: string };
export type Question = { id: string; type: string; text: string; marks: number; options: Option[] };
export type Started = {
  attempt_id: string;
  exam: { id: string; title: string; instructions: string; duration_minutes: number; total_marks: number; proctored?: boolean; max_violations?: number };
  deadline_at: string; server_now: string; violation_count?: number;
  saved_answers: Record<string, unknown>; questions: Question[];
};
/** What a student may know about a finished sitting. */
export type Seen = {
  state: "writing" | "waiting" | "withheld" | "shown"; late_waiting?: boolean;
  score?: number; max_score?: number; percent?: number; extra_marks?: number; corrections?: boolean;
};
type Answers = Record<string, unknown>;
/** Changes on every tap, so it is kept apart from the questions, which do not. */
type Work = { answers: Answers; unsent: string[]; flagged: string[]; at: number };
type Clock = { deadline: number; server: number; mono: number; ahead: number };
export type Net = "saved" | "saving" | "offline" | "signin";

// each person's own, on a computer that a whole class may share
const key = (exam: string, part: "paper" | "work") => `fiyox_cbt_${currentUserId()}_${exam}_${part}`;
function read<T>(exam: string, part: "paper" | "work"): T | null {
  try { return JSON.parse(localStorage.getItem(key(exam, part)) ?? "null") as T | null; } catch { return null; }
}
function write(exam: string, part: "paper" | "work", value: unknown) {
  try { localStorage.setItem(key(exam, part), JSON.stringify(value)); } catch { /* full or switched off: the server still gets every answer */ }
}
export function forget(exam: string) {
  try { localStorage.removeItem(key(exam, "paper")); localStorage.removeItem(key(exam, "work")); } catch { /* nothing was kept */ }
}

/** The test as it was left on this device, for when there is no internet. */
export type Kept = { started: Started; ahead: number | null };     // null: fresh from the server
export const kept = (exam: string) => read<Kept>(exam, "paper");

export function answered(v: unknown): boolean {
  return Array.isArray(v) ? v.length > 0 : v !== null && v !== undefined && String(v).trim() !== "";
}

/** A slow network must not hold a test for minutes. */
const patience = () => typeof AbortSignal !== "undefined" && "timeout" in AbortSignal ? AbortSignal.timeout(20_000) : undefined;
const post = <T,>(url: string, body: object) => api<T>(url, { method: "POST", body: JSON.stringify(body), signal: patience() });

/** Send answers left on this device for a test that has ended meanwhile. The
 *  server counts them, holds them for the teacher, or refuses them. Null when
 *  nothing was left or there is no internet. */
export async function sendLeftOver(exam: string): Promise<(Seen & { attempt_id: string }) | null> {
  const paper = kept(exam), work = read<Work>(exam, "work");
  if (!paper) return null;
  const url = `/api/cbt/attempts/${paper.started.attempt_id}`;
  try {
    const r = await post<Seen>(`${url}/submit`, { answers: work?.answers ?? {} });
    forget(exam);
    return { ...r, attempt_id: paper.started.attempt_id };
  } catch (e) {
    if (e instanceof ApiError && (e.status === 409 || e.status === 404)) forget(exam);
    return null;
  }
}

type Beat = { late: boolean; deadline_at: string; server_now: string };

export function useSitting(first: Kept, onDone: (r: Seen) => void, onMoreTime: (minutes: number) => void) {
  const { started } = first;
  const exam = started.exam.id, attempt = started.attempt_id;
  const url = `/api/cbt/attempts/${attempt}`;

  const [work, setWork] = useState<Work>(() => {
    // what the server has, with what this device has not sent yet over it.
    // Without internet the server's copy is as old as the start of the test, so
    // then this device's own answers are the ones to show.
    const w = read<Work>(exam, "work");
    const mine = w && kept(exam)?.started.attempt_id === attempt ? w : null;
    const unsent = (mine?.unsent ?? []).filter((id) => started.questions.some((q) => q.id === id));
    return {
      answers: { ...(first.ahead !== null && mine ? mine.answers : started.saved_answers), ...Object.fromEntries(unsent.map((id) => [id, mine!.answers[id]])) },
      unsent, flagged: mine?.flagged ?? [], at: Math.min(mine?.at ?? 0, started.questions.length - 1),
    };
  });
  const [net, setNet] = useState<Net>(work.unsent.length ? "saving" : "saved");
  const [left, setLeft] = useState<number | null>(null);
  const [sending, setSending] = useState<null | "time" | "student">(null);

  // the newest values, for timers and requests that outlive a render
  const now = useRef({ work, sending, onDone, onMoreTime });
  useEffect(() => { now.current.onDone = onDone; now.current.onMoreTime = onMoreTime; });
  const clock = useRef<Clock>({ deadline: 0, server: 0, mono: 0, ahead: 0 });
  const busy = useRef(false), over = useRef(false), tries = useRef(0);
  const later = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const change = useCallback((f: (w: Work) => Work) => {
    const next = f(now.current.work);
    now.current.work = next;
    write(exam, "work", next);
    setWork(next);
  }, [exam]);

  /** The server's time. The device's own clock may be wrong or be moved, so it
   *  is used only for how long has passed, and only to make the time shorter. */
  const serverTime = useCallback(() => Math.max(
    clock.current.server + performance.now() - clock.current.mono, Date.now() - clock.current.ahead), []);
  const setClock = useCallback((deadline: string, server: string) => {
    const d = Date.parse(deadline), s = Date.parse(server), had = clock.current.deadline;
    clock.current = { deadline: d, server: s, mono: performance.now(), ahead: Date.now() - s };
    write(exam, "paper", { started: { ...started, deadline_at: deadline }, ahead: clock.current.ahead } satisfies Kept);
    if (had && d > had + 1000) now.current.onMoreTime(Math.round((d - had) / 60_000));
  }, [exam, started]);

  const done = useCallback((r: Seen) => {
    if (over.current) return;
    over.current = true;
    clearTimeout(later.current);
    forget(exam);
    now.current.onDone(r);
  }, [exam]);
  /** The sitting was ended by the teacher, by the clock or on another device. */
  const endedElsewhere = useCallback(async () => {
    try { done(await api<Seen>(url, { signal: patience() })); } catch {
      clearTimeout(later.current);
      later.current = setTimeout(() => { if (!over.current) endedRef.current(); }, 5000);
    }
  }, [done, url]);
  const endedRef = useRef(endedElsewhere);
  useEffect(() => { endedRef.current = endedElsewhere; });

  const failed = useCallback((e: unknown, again: () => void) => {
    if (over.current) return;
    if (e instanceof ApiError && e.status === 409) { endedElsewhere(); return; }
    setNet(e instanceof ApiError && e.status === 401 ? "signin" : "offline");
    clearTimeout(later.current);
    later.current = setTimeout(again, Math.min(30_000, 3000 * 2 ** tries.current++));
  }, [endedElsewhere]);

  /** Send only what has changed. With nothing to send it still asks how much
   *  time is left, so extra time shows by itself. */
  const save = useCallback(async () => {
    if (busy.current || over.current || now.current.sending) return;
    busy.current = true;
    const { answers, unsent } = now.current.work;
    const sent = Object.fromEntries(unsent.map((id) => [id, answers[id] ?? null]));
    if (unsent.length) setNet("saving");
    try {
      const r = await post<Beat>(`${url}/answer`, { answers: sent });
      tries.current = 0;
      if (r.late) { await endedElsewhere(); return; }
      setClock(r.deadline_at, r.server_now);
      change((w) => ({ ...w, unsent: w.unsent.filter((id) => !(id in sent) || (w.answers[id] ?? null) !== sent[id]) }));
      const more = now.current.work.unsent.length > 0;
      setNet(more ? "saving" : "saved");
      clearTimeout(later.current);
      if (more) later.current = setTimeout(() => saveRef.current(), 500);
    } catch (e) { failed(e, () => saveRef.current()); } finally { busy.current = false; }
  }, [url, change, endedElsewhere, failed, setClock]);

  const hand = useCallback(async (why: "time" | "student") => {
    if (over.current) return;
    now.current.sending = why;
    setSending(why);
    clearTimeout(later.current);
    try {
      const r = await post<Seen & Partial<Beat>>(`${url}/submit`, { answers: now.current.work.answers, auto: why === "time" });
      tries.current = 0;
      if (r.state === "writing") {            // more time was given just now
        now.current.sending = null;
        setSending(null);
        change((w) => ({ ...w, unsent: [] }));
        setNet("saved");
        setClock(r.deadline_at!, r.server_now!);
      } else done(r);
    } catch (e) { if (now.current.sending) failed(e, () => { if (now.current.sending) handRef.current(now.current.sending); }); }
  }, [url, change, done, failed, setClock]);
  const saveRef = useRef(save), handRef = useRef(hand);
  useEffect(() => { saveRef.current = save; handRef.current = hand; });

  // the countdown, a word with the server every half minute, and at once when
  // the internet or the screen comes back
  useEffect(() => {
    over.current = false;
    if (first.ahead === null) setClock(started.deadline_at, started.server_now);
    else clock.current = { deadline: Date.parse(started.deadline_at), server: 0, mono: 0, ahead: first.ahead };
    write(exam, "work", now.current.work);
    navigator.serviceWorker?.controller?.postMessage({ type: "fiyox-keep-page", url: window.location.pathname });
    const tick = () => {
      const secs = Math.max(0, Math.ceil((clock.current.deadline - serverTime()) / 1000));
      setLeft(secs);
      if (secs === 0 && !now.current.sending && !over.current) handRef.current("time");
    };
    const wake = () => {
      if (document.visibilityState !== "visible") return;
      tries.current = 0;
      if (now.current.sending) handRef.current(now.current.sending); else saveRef.current();
    };
    tick();
    if (now.current.work.unsent.length || first.ahead !== null) saveRef.current();
    const a = setInterval(tick, 500), b = setInterval(() => saveRef.current(), 30_000);
    window.addEventListener("online", wake);
    document.addEventListener("visibilitychange", wake);
    return () => {
      clearInterval(a); clearInterval(b); clearTimeout(later.current);
      window.removeEventListener("online", wake);
      document.removeEventListener("visibilitychange", wake);
      over.current = true;
    };
  }, [exam, first, started, serverTime, setClock]);

  return {
    ...work, net, left, sending,
    answer(id: string, value: unknown) {
      if (now.current.sending) return;
      change((w) => ({ ...w, answers: { ...w.answers, [id]: value }, unsent: w.unsent.includes(id) ? w.unsent : [...w.unsent, id] }));
      setNet((n) => n === "offline" || n === "signin" ? n : "saving");
      if (net === "offline" || net === "signin") return;      // the retry already waits its turn
      clearTimeout(later.current);
      later.current = setTimeout(() => saveRef.current(), 800);
    },
    flag: (id: string) => change((w) => ({ ...w, flagged: w.flagged.includes(id) ? w.flagged.filter((x) => x !== id) : [...w.flagged, id] })),
    goTo: (at: number) => change((w) => ({ ...w, at: Math.max(0, Math.min(at, started.questions.length - 1)) })),
    submit: () => hand("student"),
    /** Changed their mind while the answers could not be sent. */
    goOn() { if (sending === "student") { now.current.sending = null; setSending(null); clearTimeout(later.current); saveRef.current(); } },
    end: () => { if (!over.current) endedElsewhere(); },
  };
}
