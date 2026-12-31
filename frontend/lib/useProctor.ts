import { useCallback, useEffect, useRef, useState } from "react";
import { keepEvent, keepStanding, sendEvents, waiting, type Standing } from "@/lib/sitting";

const COPYING = new Set(["copy", "cut", "paste", "right_click", "print", "screenshot"]);
const LEAVING = new Set(["tab_switch", "blur", "closed_page"]);
export type Warning = { kind: string; copying: boolean; count: number; limit: number };
const seenKey = (attempt: string) => `fiyox_cbt_left_${attempt}`;

/** Watches a proctored sitting on this device. Copying is blocked and counted,
 *  leaving is counted, and a few other things are only noted. The server keeps
 *  the count; this one runs ahead of it so the rules also hold offline. */
export function useProctor(on: boolean, exam: string, attempt: string, first: Standing | null,
                           catchUp: () => Promise<void>, onEnded: () => void) {
  const [server, setServer] = useState<Standing>(first ?? { copies: 0, leaves: 0, devices: 0, limit: 3, locked: false, ended: false });
  const [here, setHere] = useState({ copies: 0, leaves: 0 });        // seen, not yet sent
  const [warning, setWarning] = useState<Warning | null>(null);
  const [away, setAway] = useState(false);
  const [small, setSmall] = useState(false);                          // full screen was closed
  const now = useRef({ server, catchUp, onEnded });
  useEffect(() => { now.current.catchUp = catchUp; now.current.onEnded = onEnded; });

  const count = useCallback(() => {
    const e = waiting(exam, attempt);
    const c = { copies: e.filter((x) => COPYING.has(x.kind)).length, leaves: e.filter((x) => LEAVING.has(x.kind)).length };
    setHere(c);
    return c;
  }, [exam, attempt]);
  const standing = useCallback((s: Standing) => {
    now.current.server = s;
    setServer(s);
    keepStanding(exam, s);
    if (s.ended) now.current.onEnded();
  }, [exam]);

  const busy = useRef(false);
  const flush = useCallback(async (leaving = false) => {
    if (busy.current || !on) return;
    busy.current = true;
    try {
      const { copies } = count();
      // the third time ends the test: what was answered goes first
      if (!leaving && now.current.server.copies + copies >= now.current.server.limit) await now.current.catchUp();
      const r = await sendEvents(exam, leaving);
      if (r) standing(r);
      count();
    } finally { busy.current = false; }
    if (!leaving && navigator.onLine && waiting(exam, attempt).length) setTimeout(() => flushRef.current(), 3000);
  }, [on, exam, attempt, count, standing]);
  const flushRef = useRef(flush);
  useEffect(() => { flushRef.current = flush; });

  const last = useRef({ kind: "", at: 0 });
  const record = useCallback((kind: string, detail = "", leaving = false) => {
    const t = Date.now();
    if (last.current.kind === kind && t - last.current.at < 900) return;      // one act, two events
    last.current = { kind, at: t };
    keepEvent(exam, attempt, kind, detail);
    const c = count(), s = now.current.server;
    if (COPYING.has(kind)) setWarning({ kind, copying: true, count: s.copies + c.copies, limit: s.limit });
    else if (LEAVING.has(kind) && !s.locked) setWarning({ kind, copying: false, count: s.leaves + c.leaves, limit: s.limit });
    flushRef.current(leaving);
  }, [exam, attempt, count]);

  useEffect(() => {
    if (!on) return;
    const touch = window.matchMedia("(pointer: coarse)").matches;
    let unloading = false, goneAt = 0, counted = false, excused = 0, longPress = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    // back after the page was closed, or only refreshed?
    try {
      const at = Number(localStorage.getItem(seenKey(attempt)));
      localStorage.removeItem(seenKey(attempt));
      if (at) {
        const secs = Math.round((Date.now() - at) / 1000);
        if (secs > 20) record("closed_page", `Away for ${span(secs)}`); else record("refresh");
      }
    } catch { /* storage is off */ }
    flushRef.current();

    const gone = (kind: string, leaving = false) => {
      clearTimeout(timer);
      if (counted) return;
      counted = true;
      record(kind, "", leaving);
    };
    const back = () => {
      clearTimeout(timer);
      setAway(false);
      if (counted && goneAt) record("came_back", `Away for ${span(Math.round((Date.now() - goneAt) / 1000))}`);
      counted = false;
      goneAt = 0;
    };
    const hide = () => {
      if (document.hidden) {
        if (unloading) return;
        setAway(true);
        goneAt ||= Date.now();
        gone("tab_switch", true);
      } else if (document.hasFocus() || touch) back();
      else setAway(false);
    };
    const blur = () => {
      setAway(true);
      goneAt ||= Date.now();
      clearTimeout(timer);
      // a passing notice takes the focus for a moment; that is not leaving
      timer = setTimeout(() => { if (!document.hasFocus() && Date.now() > excused) gone("blur"); }, touch ? 3000 : 1200);
    };
    const bye = () => {
      unloading = true;
      if (!document.hidden) try { localStorage.setItem(seenKey(attempt), String(Date.now())); } catch { /* storage is off */ }
    };
    const stay = () => { unloading = false; };

    const stop = (kind: string) => (e: Event) => { e.preventDefault(); record(kind); };
    const copy = stop("copy"), cut = stop("cut"), paste = stop("paste");
    const menu = (e: Event) => {
      e.preventDefault();
      const how = (e as PointerEvent).pointerType;
      if (how ? how !== "mouse" : touch) {         // holding a finger down, often by accident
        if (Date.now() - longPress > 60_000) { longPress = Date.now(); record("long_press"); }
      } else record("right_click");
    };
    const never = (e: Event) => e.preventDefault();
    const shot = () => {
      excused = Date.now() + 5000;                 // the tool itself takes the focus
      try { navigator.clipboard?.writeText("").catch(() => {}); } catch { /* not allowed here */ }
      record("screenshot");
    };
    const down = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase(), ctrl = e.ctrlKey || e.metaKey;
      if (e.key === "PrintScreen" || (e.shiftKey && e.metaKey && ["s", "3", "4", "5"].includes(k))) { shot(); return; }
      if (ctrl && k === "p") { e.preventDefault(); record("print"); return; }
      if (e.key === "F12" || (ctrl && e.shiftKey && ["i", "j", "c"].includes(k)) || (ctrl && ["u", "s"].includes(k))) { e.preventDefault(); record("page_tools"); return; }
      if (ctrl && k === "a" && !(e.target as HTMLElement).matches?.("input")) e.preventDefault();
    };
    const up = (e: KeyboardEvent) => { if (e.key === "PrintScreen") shot(); };
    const print = () => record("print");
    const full = () => {
      const is = !!document.fullscreenElement;
      setSmall(!is && !!document.fullscreenEnabled);
      if (!is) record("fullscreen_exit");
    };
    let split = false;
    const size = () => {
      const typing = document.activeElement?.matches("input");
      const is = window.innerWidth < window.screen.availWidth * 0.6 || (touch && !typing && window.innerHeight < window.screen.height * 0.5);
      if (is && !split) record("split_screen");
      split = is;
    };
    const lost = () => record("internet_lost"), found = () => { record("internet_back"); flushRef.current(); };

    const doc: [string, (e: never) => void][] = [["visibilitychange", hide], ["copy", copy], ["cut", cut], ["paste", paste], ["contextmenu", menu],
      ["selectstart", never], ["dragstart", never], ["keydown", down], ["keyup", up], ["fullscreenchange", full]];
    const win: [string, (e: never) => void][] = [["blur", blur], ["focus", back], ["pagehide", bye], ["pageshow", stay], ["beforeprint", print],
      ["resize", size], ["offline", lost], ["online", found]];
    // typing in the answer box needs its own selection
    const add = (t: Document | Window, l: typeof doc) => l.forEach(([n, f]) => t.addEventListener(n, f as EventListener));
    const cutOff = (t: Document | Window, l: typeof doc) => l.forEach(([n, f]) => t.removeEventListener(n, f as EventListener));
    add(document, doc); add(window, win); size();
    return () => { clearTimeout(timer); cutOff(document, doc); cutOff(window, win); sendEvents(exam); };
  }, [on, exam, attempt, record]);

  const copies = server.copies + here.copies, leaves = server.leaves + here.leaves;
  return {
    standing, warning, away, small: on && small, devices: server.devices, warnings: copies + leaves,
    stopped: on && copies >= server.limit, locked: on && (server.locked || leaves >= server.limit),
    dismiss: () => setWarning(null),
    fullScreen: () => { document.documentElement.requestFullscreen?.().catch(() => {}); },
  };
}

function span(secs: number): string {
  return secs < 60 ? `${secs} second${secs === 1 ? "" : "s"}` : `${Math.round(secs / 60)} minute${Math.round(secs / 60) === 1 ? "" : "s"}`;
}
