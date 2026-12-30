"use client";

import { useEffect } from "react";

/** Lets the parts marked data-reveal rise into place as they are reached. Only
 *  what is still below the screen is held back, so nothing on show ever
 *  disappears, and without scripts the page is simply there. */
export default function RevealAll() {
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const waiting = [...document.querySelectorAll<HTMLElement>("[data-reveal]")]
      .filter((el) => el.getBoundingClientRect().top > window.innerHeight);
    waiting.forEach((el) => el.classList.add("reveal-wait"));
    const seen = new IntersectionObserver((all) => all.forEach((e) => {
      if (!e.isIntersecting && e.boundingClientRect.top > 0) return;      // also show what was jumped over
      e.target.classList.replace("reveal-wait", "reveal-go");
      seen.unobserve(e.target);
    }), { rootMargin: "0px 0px -6% 0px" });
    waiting.forEach((el) => seen.observe(el));
    return () => { seen.disconnect(); waiting.forEach((el) => el.classList.remove("reveal-wait")); };
  }, []);
  return null;
}
