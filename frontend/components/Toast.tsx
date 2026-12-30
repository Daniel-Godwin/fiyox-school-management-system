"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

type ToastKind = "ok" | "err" | "info";
type Toast = { id: number; kind: ToastKind; text: string };
export type Notice = { kind: ToastKind; text: string };

type ToastCtx = {
  toast: (kind: ToastKind, text: string) => void;
  ok: (text: string) => void;
  err: (text: string) => void;
  info: (text: string) => void;
  /** Take away the errors on screen: the person is trying again. */
  clear: () => void;
};

const Ctx = createContext<ToastCtx | null>(null);

export function useToast(): ToastCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useToast must be used within <ToastProvider>");
  return ctx;
}

/** Say what happened, at the top of the screen; null before a new try. */
export function useNotice(): (n: Notice | null) => void {
  const { toast, clear } = useToast();
  return useCallback((n) => { if (n) toast(n.kind, n.text); else clear(); }, [toast, clear]);
}

/* ---------- pointing at the entry that needs attention ---------- */

type Mark = { el: HTMLElement; text: string };
let mark: ((m: Mark) => void) | null = null;

/** Go to the box marked data-field="name", outline it and say what is wrong
 *  beside it. False when that box is not on the page. */
export function pointAt(field: string, text: string): boolean {
  const el = [...document.querySelectorAll<HTMLElement>(`[data-field="${field}"]`)]
    .find((x) => x.getClientRects().length > 0);
  if (!el || !mark) return false;
  mark({ el, text });
  return true;
}

/** The checks before saving, in the order of the boxes: [what is wrong, field,
 *  words]. Goes to the first one that is wrong and returns true. */
export function missing(checks: [boolean, string, string][]): boolean {
  const first = checks.find((c) => c[0]);
  if (!first) return false;
  if (!pointAt(first[1], first[2])) say?.("err", first[2]);
  return true;
}
let say: ToastCtx["toast"] | null = null;

function FieldMark() {
  const [m, setM] = useState<Mark | null>(null);
  const [at, setAt] = useState<{ left: number; top: number; width: number; above: boolean } | null>(null);
  useEffect(() => { mark = setM; return () => { mark = null; }; }, []);
  useEffect(() => {
    if (!m) return;
    const { el } = m;
    const place = () => {
      if ((el as HTMLInputElement).value !== was) { setM(null); return; }
      if (told) return;
      const r = el.getBoundingClientRect();
      if (!r.width) { setM(null); return; }     // the form was closed
      const above = r.bottom + 70 > window.innerHeight;      // no room under it: say it over the box
      setAt({ left: r.left, top: above ? r.top - 6 : r.bottom + 6, width: r.width, above });
    };
    const gone = () => setM(null);
    const was = (el as HTMLInputElement).value;
    let told = false;       // the next tap takes the words away; the outline stays until it is right
    const tap = () => { told = true; setAt(null); };
    el.setAttribute("aria-invalid", "true");
    el.scrollIntoView({ block: "center" });
    el.focus({ preventScroll: true });
    place();
    el.addEventListener("input", gone);
    el.addEventListener("change", gone);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    window.visualViewport?.addEventListener("resize", place);
    document.addEventListener("pointerdown", tap, true);
    const check = setInterval(place, 400);
    return () => {
      el.removeAttribute("aria-invalid");
      el.removeEventListener("input", gone);
      el.removeEventListener("change", gone);
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
      window.visualViewport?.removeEventListener("resize", place);
      document.removeEventListener("pointerdown", tap, true);
      clearInterval(check);
      setAt(null);
    };
  }, [m]);
  if (!m || !at) return null;
  const width = Math.min(Math.max(at.width, 220), window.innerWidth - 24);
  return (
    <p role="alert" style={{ left: Math.max(12, Math.min(at.left, window.innerWidth - width - 12)), top: at.top, maxWidth: width, translate: at.above ? "0 -100%" : undefined }}
       className="toast-in pointer-events-none fixed z-[75] rounded-md bg-sanction px-3 py-1.5 text-sm font-medium text-white shadow-lg">
      {m.text}
    </p>
  );
}

/* ---------- messages ---------- */

const STYLE: Record<ToastKind, { bar: string; dot: string; sign: string }> = {
  ok: { bar: "border-l-ledger", dot: "bg-ledger", sign: "✓" },
  err: { bar: "border-l-sanction", dot: "bg-sanction", sign: "!" },
  info: { bar: "border-l-ink-soft", dot: "bg-ink-soft", sign: "i" },
};

/** Long enough to read: about three words a second, and more for a problem. */
const lifetime = (kind: ToastKind, text: string) =>
  Math.max(kind === "err" ? 8000 : 4000, text.length * (kind === "err" ? 90 : 65));

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [ready, setReady] = useState(false);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());
  useEffect(() => { setReady(true); }, []);   // there is no page to draw on until then

  const close = useCallback((id: number) => {
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setToasts((t) => t.filter((x) => x.id !== id));
  }, []);

  const toast = useCallback((kind: ToastKind, text: string) => {
    const id = Date.now() + Math.random();
    // the same words again replace the old ones, and never more than three at once
    setToasts((t) => [...t.filter((x) => x.text !== text), { id, kind, text }].slice(-3));
    timers.current.set(id, setTimeout(() => close(id), lifetime(kind, text)));
  }, [close]);

  useEffect(() => { say = toast; return () => { say = null; }; }, [toast]);

  // the same object every time: pages load their data in effects that depend on
  // it, and a new one with each message would load again without end
  const value = useMemo<ToastCtx>(() => ({
    toast,
    ok: (t) => toast("ok", t),
    err: (t) => toast("err", t),
    info: (t) => toast("info", t),
    clear: () => setToasts((t) => (t.some((x) => x.kind === "err") ? t.filter((x) => x.kind !== "err") : t)),
  }), [toast]);

  return (
    <Ctx.Provider value={value}>
      {children}
      {ready && createPortal(
        <>
          <FieldMark />
          <div aria-live="polite" className="pointer-events-none fixed inset-x-0 top-0 z-[80] flex flex-col items-center gap-2 px-3 pt-[max(0.75rem,env(safe-area-inset-top))]">
            {toasts.map((t) => (
              <div key={t.id} role={t.kind === "err" ? "alert" : "status"}
                   className={`toast-in pointer-events-auto flex w-full max-w-md items-start gap-3 rounded-lg border border-line border-l-4 bg-card py-2.5 pl-3 pr-1.5 text-sm text-ink shadow-xl ${STYLE[t.kind].bar}`}>
                <span aria-hidden className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white ${STYLE[t.kind].dot}`}>
                  {STYLE[t.kind].sign}
                </span>
                <span className="min-w-0 flex-1 break-words">{t.text}</span>
                <button type="button" onClick={() => close(t.id)} aria-label="Close message"
                        className="toast-x flex h-7 w-8 shrink-0 items-center justify-center rounded text-lg leading-none text-ink-soft hover:bg-paper">×</button>
              </div>
            ))}
          </div>
        </>, document.body)}
    </Ctx.Provider>
  );
}
