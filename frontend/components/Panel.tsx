"use client";

import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { backCloses } from "@/lib/backCloses";
import { lockPage } from "@/lib/lockPage";

/** A form or some details over the page: from the bottom of a phone, in the
 *  middle of a larger screen. Closing it leaves the person where they were.
 *  `hold`: only the buttons close it, for what is shown once. */
export default function Panel({ title, sub, onClose, hold = false, wide = false, children }: {
  title: React.ReactNode; sub?: React.ReactNode; onClose: () => void;
  hold?: boolean; wide?: boolean; children: React.ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const typed = useRef(false);        // a stray tap must not throw away what was entered
  const id = useId();

  useEffect(() => {
    const el = box.current;
    const inside = !!el?.contains(document.activeElement);
    // a mouse means a keyboard is there: start in the first box. On a phone that
    // would cover half the panel before it has been read.
    const first = window.matchMedia("(pointer: fine)").matches
      ? el?.querySelector<HTMLElement>(".panel-body :is(input:not([type=file]):not([type=checkbox]), select, textarea):not(:disabled)") : null;
    if (!inside) (first ?? el)?.focus({ preventScroll: true });
    return lockPage();
  }, []);
  // measured before the panel takes the focus, so it can be given back
  const opener = useRef<HTMLElement | null>(null);
  if (opener.current === null && typeof document !== "undefined") opener.current = document.activeElement as HTMLElement | null;
  useEffect(() => () => { const o = opener.current; if (o?.isConnected) o.focus({ preventScroll: true }); }, []);

  const latest = useRef({ onClose, hold });
  useEffect(() => { latest.current = { onClose, hold }; });
  useEffect(() => backCloses(() => {
    if (latest.current.hold) return false;
    latest.current.onClose();
    return true;
  }), []);

  const stray = () => { if (!hold && !typed.current) onClose(); };
  function keys(e: React.KeyboardEvent) {
    if (e.key === "Escape") { e.stopPropagation(); stray(); }
    if (e.key !== "Tab") return;
    const stops = [...(box.current?.querySelectorAll<HTMLElement>("a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)") ?? [])]
      .filter((x) => x.getClientRects().length > 0);
    if (!stops.length) return;
    const at = document.activeElement, first = stops[0], last = stops[stops.length - 1];
    if (e.shiftKey ? at === first || at === box.current : at === last) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
  }

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center sm:p-4" onKeyDown={keys}>
      <div className="ask-back absolute inset-0 bg-ink/45" onClick={stray} />
      <div ref={box} role="dialog" aria-modal="true" aria-labelledby={id} tabIndex={-1}
           onInput={() => { typed.current = true; }}
           className={`ask-box relative flex max-h-[92dvh] w-full flex-col rounded-t-2xl bg-card shadow-2xl outline-none sm:rounded-2xl ${wide ? "sm:max-w-3xl" : "sm:max-w-xl"}`}>
        <header className="flex items-start justify-between gap-3 border-b border-line py-3 pl-5 pr-2">
          <div className="min-w-0 py-1">
            <h2 id={id} className="text-base font-semibold leading-snug text-ink break-words">{title}</h2>
            {sub && <p className="mt-0.5 text-sm text-ink-soft break-words">{sub}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close"
                  className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg text-2xl leading-none text-ink-soft hover:bg-paper hover:text-ink">×</button>
        </header>
        <div className="panel-body min-h-0 flex-1 overflow-y-auto overscroll-contain p-5">{children}</div>
      </div>
    </div>, document.body);
}
