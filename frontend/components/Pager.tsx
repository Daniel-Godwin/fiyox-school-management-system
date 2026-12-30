"use client";

import { useEffect, useMemo, useState } from "react";

const SIZE = 50;

/** Show a long list 50 at a time. Goes back to the start when `resetOn` changes. */
export function usePages<T>(rows: T[], resetOn: unknown = null) {
  const [page, setPage] = useState(0);
  useEffect(() => { setPage(0); }, [resetOn]);
  const pages = Math.max(1, Math.ceil(rows.length / SIZE));
  const at = Math.min(page, pages - 1);       // the list may have become shorter
  const shown = useMemo(() => rows.slice(at * SIZE, (at + 1) * SIZE), [rows, at]);
  return { shown, pager: { page: at, pages, total: rows.length, setPage } };
}

/** Which rows are showing, and the way to the others. Nothing when they all fit. */
export default function Pager({ page, pages, total, setPage, label, top }: {
  page: number; pages: number; total: number; setPage: (p: number) => void; label: string;
  /** Id of the element the list starts at, when these buttons sit below it. */
  top?: string;
}) {
  if (pages < 2) return null;
  const go = (p: number) => {
    setPage(p);
    if (top) document.getElementById(top)?.scrollIntoView({ block: "start" });
  };
  return (
    <nav aria-label={`Pages of ${label}`} className="flex flex-wrap items-center justify-between gap-3 py-1 text-sm">
      <p className="text-ink-soft tabular">{(page * SIZE + 1).toLocaleString()} to {Math.min((page + 1) * SIZE, total).toLocaleString()} of {total.toLocaleString()} {label}</p>
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => go(page - 1)} disabled={page === 0} className="btn-secondary btn-sm">Previous</button>
        <span className="text-ink-soft tabular">Page {page + 1} of {pages}</span>
        <button type="button" onClick={() => go(page + 1)} disabled={page >= pages - 1} className="btn-secondary btn-sm">Next</button>
      </div>
    </nav>
  );
}

/** Every word typed must appear somewhere, in any order: "okafor chi" finds Chioma Okafor. */
export function matches(typed: string, ...fields: (string | null | undefined)[]): boolean {
  const text = fields.join(" ").toLowerCase();
  return typed.toLowerCase().split(/\s+/).every((w) => text.includes(w));
}
