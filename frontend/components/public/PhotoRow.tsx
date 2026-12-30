"use client";

import { useCallback, useEffect, useRef, useState } from "react";

const PHOTOS = [
  [5, "A teacher and four pupils in green check uniforms writing together"], [7, "Pupils in the school yard waving"],
  [8, "A full class writing an examination"], [2, "A teacher helping pupils in a computer room"],
  [11, "A student in a blazer raising his hand"], [10, "Pupils laughing with their hands together"],
  [6, "Pupils and their teacher planting a tree"], [4, "Graduates in caps with gold tassels"],
] as const;

/** The school photos. Swipe on a phone; on a laptop use the arrows, or leave it
 *  and it moves by itself while it is on the screen and nobody is touching it. */
export default function PhotoRow() {
  const row = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(0);
  const [held, setHeld] = useState(false);
  const [near, setNear] = useState(false);

  const show = useCallback((i: number) => {
    const el = row.current; if (!el) return;
    const n = (i + PHOTOS.length) % PHOTOS.length;
    const item = el.children[n] as HTMLElement;
    el.scrollTo({ left: item.offsetLeft - (el.clientWidth - item.clientWidth) / 2, behavior: "smooth" });
  }, []);

  useEffect(() => {
    const el = row.current; if (!el) return;
    // a laptop starts on the second photo, so there is one on each side of it
    if (window.innerWidth >= 1024) { const it = el.children[1] as HTMLElement; el.scrollLeft = it.offsetLeft - (el.clientWidth - it.clientWidth) / 2; }
    const seen = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { threshold: 0.4 });
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  useEffect(() => {
    if (held || !near || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const t = setTimeout(() => show(at + 1), 4500);
    return () => clearTimeout(t);
  }, [at, held, near, show]);

  function scrolled() {
    const el = row.current; if (!el) return;
    const mid = el.scrollLeft + el.clientWidth / 2;
    let best = 0, gap = Infinity;
    [...el.children].forEach((c, i) => { const h = c as HTMLElement; const d = Math.abs(h.offsetLeft + h.clientWidth / 2 - mid); if (d < gap) { gap = d; best = i; } });
    setAt(best);
  }

  return (
    <div role="group" aria-roledescription="carousel" aria-label="School photos" className="relative mt-7"
         onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onTouchStart={() => setHeld(true)}
         onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      <div ref={row} onScroll={scrolled} tabIndex={0} aria-label="School photos, swipe or use the arrow keys"
           className="photo-row relative flex snap-x snap-mandatory gap-4 overflow-x-auto px-[7vw] lg:px-[calc(50vw-18rem)]">
        {PHOTOS.map(([n, alt], i) => (
          <img key={n} src={`/photos/${n}.webp`} srcSet={`/photos/${n}-s.webp 440w, /photos/${n}.webp 736w`} sizes="(min-width: 1024px) 576px, 86vw"
               alt={alt} width={736} height={490} loading="lazy" draggable={false}
               className={`aspect-[3/2] w-[86vw] shrink-0 snap-center rounded-2xl bg-slate-200 object-cover transition-opacity duration-300 sm:w-[60vw] lg:w-[36rem] ${i === at ? "" : "lg:opacity-55"}`} />
        ))}
      </div>
      <div className="mt-4 flex items-center justify-center gap-3">
        <button type="button" aria-label="Previous photo" onClick={() => show(at - 1)} className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-xl leading-none text-ink hover:border-slate-400">‹</button>
        <p className="w-16 text-center text-sm text-slate-600 tabular" aria-live="off">{at + 1} of {PHOTOS.length}</p>
        <button type="button" aria-label="Next photo" onClick={() => show(at + 1)} className="grid h-11 w-11 place-items-center rounded-full border border-slate-300 bg-white text-xl leading-none text-ink hover:border-slate-400">›</button>
      </div>
    </div>
  );
}
