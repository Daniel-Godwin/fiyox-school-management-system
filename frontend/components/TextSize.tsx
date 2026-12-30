"use client";

import { useSyncExternalStore } from "react";

const KEY = "fiyox-text";
const watch = (tell: () => void) => { window.addEventListener("fiyox-text", tell); return () => window.removeEventListener("fiyox-text", tell); };
const now = () => document.documentElement.dataset.text === "large";

/** Normal or larger text, for this person's device only. */
export default function TextSize() {
  const large = useSyncExternalStore(watch, now, () => false);
  function choose(big: boolean) {
    if (big) document.documentElement.dataset.text = "large"; else delete document.documentElement.dataset.text;
    try { if (big) localStorage.setItem(KEY, "large"); else localStorage.removeItem(KEY); } catch { /* private window: it lasts until the page is closed */ }
    window.dispatchEvent(new Event("fiyox-text"));
  }
  return (
    <section className="rounded-lg border border-line bg-card p-4 space-y-3">
      <div>
        <p className="text-sm font-medium">Text size</p>
        <p className="mt-0.5 text-sm text-ink-soft">For every screen, on this phone or computer only.</p>
      </div>
      <div role="group" aria-label="Text size" className="grid grid-cols-2 gap-1 rounded-lg border border-line bg-paper p-1">
        {([[false, "Normal", "text-base"], [true, "Larger", "text-lg"]] as const).map(([big, label, size]) => (
          <button key={label} type="button" aria-pressed={large === big} onClick={() => choose(big)}
                  className={`rounded-md px-3 py-1.5 font-medium ${size} ${large === big ? "bg-white text-ink shadow-sm ring-1 ring-line" : "text-ink-soft hover:text-ink"}`}>{label}</button>
        ))}
      </div>
    </section>
  );
}
