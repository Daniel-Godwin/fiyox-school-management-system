import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";

/** Watches a proctored sitting: leaving the test and screenshots are recorded,
 *  copying is blocked. The server counts, and ends the test at the limit. */
export function useProctor(on: boolean, attempt: string, had: number, onEnded: () => void) {
  const [count, setCount] = useState(had);
  const [warning, setWarning] = useState<{ count: number; max: number; kind: string } | null>(null);
  const [away, setAway] = useState(false);
  const last = useRef(0);
  const ended = useRef(onEnded);
  useEffect(() => { ended.current = onEnded; });

  const record = useCallback(async (kind: string) => {
    const t = Date.now();
    if (t - last.current < 1200) return;        // one event often fires twice
    last.current = t;
    try {
      const r = await api<{ count: number; max: number; auto_submit: boolean }>(
        `/api/cbt/attempts/${attempt}/violation`, { method: "POST", body: JSON.stringify({ kind }) });
      setCount(r.count);
      if (r.auto_submit) ended.current(); else if (r.max) setWarning({ count: r.count, max: r.max, kind });
    } catch { /* a lost message must not stop the test */ }
  }, [attempt]);

  useEffect(() => {
    if (!on) return;
    const block = (e: Event) => e.preventDefault();
    const shot = () => {
      try { navigator.clipboard?.writeText("").catch(() => {}); } catch { /* not allowed here */ }
      record("screenshot");
    };
    const down = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      if (e.key === "PrintScreen" || (e.shiftKey && e.metaKey && k === "s")) return shot();
      if (e.key === "F12" || (e.ctrlKey && e.shiftKey && ["i", "j", "c"].includes(k))
        || (e.ctrlKey && ["u", "s", "p", "c", "x", "v", "a"].includes(k))) e.preventDefault();
    };
    const up = (e: KeyboardEvent) => { if (e.key === "PrintScreen") shot(); };
    const seen = () => { setAway(document.hidden); if (document.hidden) record("tab_switch"); };
    const blur = () => { setAway(true); record("blur"); };
    const focus = () => setAway(false);
    const blocked = ["contextmenu", "copy", "cut", "paste", "selectstart"];
    blocked.forEach((n) => document.addEventListener(n, block));
    document.addEventListener("keydown", down);
    document.addEventListener("keyup", up);
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("blur", blur);
    window.addEventListener("focus", focus);
    return () => {
      blocked.forEach((n) => document.removeEventListener(n, block));
      document.removeEventListener("keydown", down);
      document.removeEventListener("keyup", up);
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("blur", blur);
      window.removeEventListener("focus", focus);
    };
  }, [on, record]);

  return { count, warning, away, dismiss: () => setWarning(null) };
}
