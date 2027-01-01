"use client";

import { useState } from "react";

const SHAPES: [string, string, React.ReactNode][] = [
  ["^{", "Power", <span key="p">x<sup>2</sup></span>], ["_{", "Small number below", <span key="s">H<sub>2</sub></span>],
  ["{/", "Fraction", <span key="f" className="inline-flex flex-col text-[0.65rem] leading-none"><span className="border-b border-current px-0.5">a</span><span>b</span></span>],
  ["√{", "Square root", "√x"],
];
const SIGNS = "× ÷ ± ≤ ≥ ≠ ≈ ° π θ α β Δ λ μ Ω ∞ → ⇌ ∠ ∪ ∩ ∈ ₦".split(" ");

/** Puts signs where the cursor is, in whichever box of the form is being typed
 *  in. Chosen words go inside the power, fraction or root. */
export default function MathBar() {
  const [more, setMore] = useState(false);
  function put(what: string) {
    const el = document.activeElement;
    if (!(el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && el.type === "text"))) return;
    const from = el.selectionStart ?? el.value.length, to = el.selectionEnd ?? from, picked = el.value.slice(from, to);
    const fraction = what === "{/", shape = what.includes("{");
    const text = fraction ? `{${picked}/}` : shape ? `${what}${picked}}` : what;
    el.setRangeText(text, from, to, "end");
    // the cursor goes to the part still to be filled
    const at = fraction ? from + (picked ? picked.length + 2 : 1) : shape && !picked ? from + what.length : from + text.length;
    el.setSelectionRange(at, at);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
  // pressing a button must not take the cursor out of the box
  const press = (what: string) => ({ onPointerDown: (e: React.PointerEvent) => e.preventDefault(), onMouseDown: (e: React.MouseEvent) => e.preventDefault(), onClick: () => put(what) });
  const key = "grid h-9 min-w-9 place-items-center rounded-md border border-line bg-white px-2 text-sm hover:border-ink";
  return (
    <div role="toolbar" aria-label="Maths and science signs" className="flex flex-wrap items-center gap-1.5">
      {SHAPES.map(([w, name, show]) => <button key={w} type="button" aria-label={name} title={name} className={key} {...press(w)}>{show}</button>)}
      {(more ? SIGNS : SIGNS.slice(0, 4)).map((s) => <button key={s} type="button" className={key} {...press(s)}>{s}</button>)}
      <button type="button" aria-expanded={more} onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()} onClick={() => setMore(!more)} className="px-2 text-sm underline underline-offset-2">{more ? "Fewer signs" : "More signs"}</button>
    </div>
  );
}
