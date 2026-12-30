"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { cachedGet, putCache, queuedPost } from "@/lib/offline/offlineApi";
import { LoadingRows } from "@/components/Loading";

export type RatingKind = "affective" | "psychomotor";
type Student = {
  student_id: string; admission_number: string; name: string;
  ratings: Record<string, number>; locked?: boolean;
};
type Grid = { traits: string[]; students: Student[] };
type Saving = "idle" | "saving" | "saved" | "device" | "failed";

/**
 * One class's character or skill ratings. Every choice saves by itself, so
 * signing out, closing the page or opening another class loses nothing.
 * Give it a key of kind + class + term: it never carries rows between classes.
 */
export default function RatingsGrid({ kind, armId, termId, label, onClose }: {
  kind: RatingKind; armId: string; termId: string; label: string; onClose: () => void;
}) {
  const path = `/api/results/${kind}?arm_id=${armId}&term_id=${termId}`;
  const [grid, setGrid] = useState<Grid | null>(null);
  const [problem, setProblem] = useState("");
  const [saving, setSaving] = useState<Saving>("idle");
  const rows = useRef<Grid | null>(null);          // the newest rows, for the sender
  const waiting = useRef<Set<string>>(new Set());  // students changed and not yet sent
  const sending = useRef(false);

  useEffect(() => {
    let gone = false;
    cachedGet<Grid>(path)
      .then(({ data }) => { if (!gone) { rows.current = data; setGrid(data); } })
      .catch((e) => { if (!gone) setProblem(e instanceof ApiError ? e.message : "Could not load the ratings. Open this page once while online to use it offline."); });
    return () => { gone = true; };
  }, [path]);

  // one request at a time: two for the same student could otherwise arrive in
  // the wrong order and put an older choice back
  const send = useCallback(async () => {
    if (sending.current || waiting.current.size === 0) return;
    sending.current = true;
    let ids: string[] = [];
    try {
      while (waiting.current.size) {
        ids = [...waiting.current];
        waiting.current.clear();
        setSaving("saving");
        const chosen = new Set(ids);
        const ratings = Object.fromEntries((rows.current?.students ?? [])
          .filter((s) => chosen.has(s.student_id)).map((s) => [s.student_id, s.ratings]));
        const r = await queuedPost<{ saved: number }>(`/api/results/${kind}`,
          { arm_id: armId, term_id: termId, ratings },
          `${kind === "affective" ? "Character" : "Skill"} ratings, ${label}`);
        if (rows.current) void putCache(path, rows.current);
        setProblem("");
        setSaving(r.queued ? "device" : "saved");
      }
    } catch (e) {
      ids.forEach((id) => waiting.current.add(id));
      setProblem(e instanceof ApiError ? e.message : "The last choices are not saved.");
      setSaving("failed");
    } finally { sending.current = false; }
  }, [armId, kind, label, path, termId]);

  // the browser asks before closing while something is still on its way
  useEffect(() => {
    const ask = (e: BeforeUnloadEvent) => { if (sending.current || waiting.current.size) e.preventDefault(); };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, []);

  function change(edit: (s: Student) => Record<string, number>) {
    if (!rows.current) return;
    const students = rows.current.students.map((s) => {
      const ratings = s.locked ? s.ratings : edit(s);
      if (ratings === s.ratings) return s;
      waiting.current.add(s.student_id);
      return { ...s, ratings };
    });
    rows.current = { ...rows.current, students };
    setGrid(rows.current);
    void send();
  }
  const rate = (id: string, trait: string, value: number) => change((s) => {
    if (s.student_id !== id) return s.ratings;
    const next = { ...s.ratings };
    if (value) next[trait] = value; else delete next[trait];
    return next;
  });
  const fill = (trait: string, value: number) =>
    change((s) => (s.ratings[trait] ? s.ratings : { ...s.ratings, [trait]: value }));

  const what = kind === "affective" ? "Character" : "Skill";
  const traits = grid?.traits ?? [];
  const students = grid?.students ?? [];
  const done = students.filter((s) => traits.every((t) => s.ratings[t])).length;
  const locked = students.some((s) => s.locked);
  return (
    <section className="rounded-lg border border-brass bg-brass/5 p-4 space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-sm font-medium">
          {what} ratings, 1 to 5{traits.length > 0 && `: ${done} of ${students.length} students complete`}
        </p>
        <p role="status" className={`text-sm ${saving === "failed" ? "text-sanction" : "text-ledger"}`}>
          {saving === "saving" ? "Saving…" : saving === "saved" ? "Saved"
            : saving === "device" ? "Saved on this device. It will be sent when you are online." : ""}
        </p>
      </div>

      {problem && (
        <p role="alert" className="text-sm text-sanction">
          {problem}
          {saving === "failed" && (
            <button type="button" onClick={() => void send()} className="ml-2 underline underline-offset-2">Try again</button>
          )}
        </p>
      )}
      {!grid && !problem && <LoadingRows />}
      {grid && traits.length === 0 && (
        <p className="text-sm">
          The school has no {kind === "affective" ? "character traits" : "skills"} to rate yet. The admin adds them under School setup.
        </p>
      )}
      {locked && (
        <p className="text-sm">
          These results were already sent for approval, so the ratings are locked. To change one, ask the principal or admin to return the results for revision.
        </p>
      )}

      {traits.length > 0 && (
        <>
          {!locked && (
            <p className="text-xs text-ink-soft">
              Each choice is saved at once and stays until you change it. &ldquo;Fill blanks&rdquo; gives everyone not yet rated the same mark; then change the few that differ.
            </p>
          )}
          <div className="overflow-x-auto rounded-lg border border-line bg-card">
            <table className="table-premium min-w-[560px] w-full text-sm">
              <thead>
                <tr className="bg-gradient-to-r from-ink to-ink-deep text-white text-left">
                  <th className="px-3 py-2 font-medium sticky left-0 z-10 bg-ink">Student</th>
                  {traits.map((t) => (
                    <th key={t} className="px-2 py-2 font-medium text-center whitespace-nowrap">
                      <span className="block">{t}</span>
                      {!locked && (
                        <select value="" aria-label={`Fill blanks in ${t}`}
                                onChange={(e) => fill(t, Number(e.target.value))}
                                disabled={students.every((s) => s.ratings[t])}
                                className="mt-1 rounded border border-white/30 bg-ink px-1 py-0.5 text-xs font-normal text-white disabled:opacity-40">
                          <option value="">Fill blanks</option>
                          {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {students.map((s, i) => (
                  <tr key={s.student_id} className={i % 2 ? "bg-paper" : "bg-card"}>
                    <td className={`px-3 py-1.5 sticky left-0 z-10 max-w-36 sm:max-w-none sm:whitespace-nowrap ${i % 2 ? "bg-paper" : "bg-card"}`}>
                      <span className="tabular text-ink-soft mr-2 hidden sm:inline">{s.admission_number}</span>{s.name}
                    </td>
                    {traits.map((t) => (
                      <td key={t} className="px-2 py-1.5 text-center">
                        <select value={s.ratings[t] ?? 0} disabled={s.locked}
                                aria-label={`${t} for ${s.name}`}
                                onChange={(e) => rate(s.student_id, t, Number(e.target.value))}
                                className="rounded border border-line px-1.5 py-1 text-sm disabled:opacity-70">
                          <option value={0}>–</option>
                          {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                        </select>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <button type="button" onClick={onClose} disabled={saving === "saving"} className="btn-primary">Done</button>
    </section>
  );
}
