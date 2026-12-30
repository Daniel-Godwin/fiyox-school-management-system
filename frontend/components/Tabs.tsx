"use client";

import { useEffect, useRef, useState } from "react";

/** The open section of a long screen. It is kept in the address, so a refresh
 *  or a link opens the same one. */
export function useTab<T extends string>(names: readonly T[]): [T, (t: T) => void] {
  const [tab, setTab] = useState<T>(() => {
    const asked = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("tab");
    return names.find((n) => n === asked) ?? names[0];
  });
  function choose(t: T) {
    setTab(t);
    const url = new URL(window.location.href);
    if (t === names[0]) url.searchParams.delete("tab"); else url.searchParams.set("tab", t);
    window.history.replaceState(window.history.state, "", url);
  }
  return [tab, choose];
}

/** Section names in one row; on a phone it slides sideways. */
export default function Tabs<T extends string>({ label, tabs, value, onChange }: {
  label: string; tabs: readonly (readonly [T, React.ReactNode])[]; value: T; onChange: (t: T) => void;
}) {
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const on = row.current?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (on && row.current) row.current.scrollLeft = on.offsetLeft - (row.current.clientWidth - on.clientWidth) / 2;
  }, [value]);
  function keys(e: React.KeyboardEvent) {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const i = (tabs.findIndex(([t]) => t === value) + step + tabs.length) % tabs.length;
    onChange(tabs[i][0]);
    (row.current?.children[i] as HTMLElement | undefined)?.focus();
  }
  return (
    <div ref={row} role="tablist" aria-label={label} onKeyDown={keys}
         className="tabs relative -mx-4 flex gap-1 overflow-x-auto border-b border-line px-4 sm:mx-0 sm:px-0">
      {tabs.map(([t, name]) => (
        <button key={t} type="button" role="tab" aria-selected={t === value} tabIndex={t === value ? 0 : -1}
                onClick={() => onChange(t)}
                className={`shrink-0 border-b-2 px-3 py-2.5 text-sm whitespace-nowrap ${
                  t === value ? "border-ink font-semibold text-ink" : "border-transparent font-medium text-ink-soft hover:text-ink"}`}>
          {name}
        </button>
      ))}
    </div>
  );
}
