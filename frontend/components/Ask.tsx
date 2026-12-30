"use client";

import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

type Options = {
  /** What the main button does, as a verb: "Remove", "Send reminders". */
  yes?: string;
  no?: string;
  /** Red button, for what cannot easily be undone. */
  danger?: boolean;
};
type TextOptions = Options & { label: string; required?: boolean; mustEqual?: string; long?: boolean };
type Question = { text: string; opts: Options & Partial<TextOptions>; typed: boolean; answer: (v: string | boolean | null) => void };

let show: ((q: Question) => void) | null = null;

/** Ask before going on: `if (!(await ask("Remove Maths?\n\nPast results stay.", { yes: "Remove" }))) return;`
 *  The first paragraph is the question, the rest explains it. */
export function ask(text: string, opts: Options = {}): Promise<boolean> {
  if (!show) return Promise.resolve(window.confirm(text));
  return new Promise((answer) => show!({ text, opts, typed: false, answer: (v) => answer(v === true) }));
}

/** Ask for a line of text. Null when the person cancels. */
export function askText(text: string, opts: TextOptions): Promise<string | null> {
  if (!show) return Promise.resolve(window.prompt(text));
  return new Promise((answer) => show!({ text, opts, typed: true, answer: (v) => answer(typeof v === "string" ? v : null) }));
}

/** Shows the question over the page, in reach on a phone and in the middle of a
 *  larger screen. One lives in the dashboard frame. */
export function AskHost() {
  const [q, setQ] = useState<Question | null>(null);
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState("");
  const box = useRef<HTMLFormElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const waiting = useRef<Question[]>([]);
  const id = useId();

  useEffect(() => {
    let open = false;
    const next = () => {
      const n = waiting.current.shift();
      open = !!n;
      setValue(""); setProblem("");
      setQ(n ? { ...n, answer: (v) => { n.answer(v); next(); } } : null);
    };
    show = (question) => {
      if (!open) opener.current = document.activeElement as HTMLElement | null;
      waiting.current.push(question);
      if (!open) next();
    };
    const queue = waiting.current;
    return () => { show = null; queue.splice(0).forEach((x) => x.answer(null)); };
  }, []);

  useEffect(() => {
    if (!q) { opener.current?.focus?.({ preventScroll: true }); return; }
    // the safe answer has the focus, so a stray Enter never deletes anything
    box.current?.querySelector<HTMLElement>("[data-first]")?.focus({ preventScroll: true });
    // the page behind stays still, and does not shift where the scroll bar was
    const page = document.documentElement;
    page.style.paddingRight = `${window.innerWidth - page.clientWidth}px`;
    page.classList.add("asking");
    return () => { page.classList.remove("asking"); page.style.paddingRight = ""; };
  }, [q]);

  if (!q) return null;
  const [title, ...rest] = q.text.split("\n\n");
  const { yes = "Continue", no = "Cancel", danger, label, required, mustEqual, long } = q.opts;

  function submit() {
    if (!q) return;
    if (!q.typed) { q.answer(true); return; }
    const typed = value.trim();
    const wrong = required && !typed ? "Please fill this in."
      : mustEqual && typed.toLowerCase() !== mustEqual.trim().toLowerCase() ? `Type exactly: ${mustEqual}` : "";
    if (wrong) { setProblem(wrong); box.current?.querySelector<HTMLElement>("[data-first]")?.focus(); return; }
    q.answer(typed);
  }
  function keys(e: React.KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); q?.answer(null); }
    if (e.key !== "Tab") return;
    const stops = [...(box.current?.querySelectorAll<HTMLElement>("button, input, textarea") ?? [])];
    const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
    if (document.activeElement === edge) { e.preventDefault(); (e.shiftKey ? stops[stops.length - 1] : stops[0]).focus(); }
  }
  const field = {
    "data-first": true, value, "aria-label": label, "aria-invalid": problem ? true : undefined,
    onChange: (e: { target: { value: string } }) => { setValue(e.target.value); setProblem(""); },
    className: "mt-1 w-full rounded-lg border border-line bg-white px-3 py-2.5 text-base",
  };
  return createPortal(
    <div className="fixed inset-0 z-[70] flex items-end justify-center sm:items-center sm:p-4" onKeyDown={keys}>
      <div className="ask-back absolute inset-0 bg-ink/45" onClick={() => q.answer(null)} />
      <form ref={box} role="alertdialog" aria-modal="true" aria-labelledby={`${id}t`} aria-describedby={`${id}d`}
            onSubmit={(e) => { e.preventDefault(); submit(); }}
            className="ask-box relative max-h-[85dvh] w-full overflow-y-auto overscroll-contain rounded-t-2xl bg-card p-5 shadow-2xl sm:max-w-md sm:rounded-2xl">
        <p id={`${id}t`} className="text-lg font-semibold leading-snug text-ink">{title}</p>
        <div id={`${id}d`} className="mt-2 space-y-2 text-sm text-ink-soft">
          {rest.map((p, i) => <p key={i}>{p}</p>)}
        </div>
        {q.typed && (
          <label className="mt-4 block text-sm font-medium text-ink">
            {label}
            {long ? <textarea rows={3} maxLength={300} {...field} /> : <input autoComplete="off" maxLength={300} {...field} />}
            {problem && <span role="alert" className="mt-1 block text-sm font-normal text-sanction">{problem}</span>}
          </label>
        )}
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button type="button" data-first={q.typed ? undefined : true} onClick={() => q.answer(null)} className="btn-secondary">{no}</button>
          <button type="submit" className={danger ? "btn-danger" : "btn-primary"}>{yes}</button>
        </div>
      </form>
    </div>, document.body);
}
