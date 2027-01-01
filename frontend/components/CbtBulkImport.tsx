"use client";

import Rich from "@/components/Rich";
import { useState } from "react";
import { api, ApiError, downloadFile } from "@/lib/api";
import { useImages } from "@/lib/cbtImages";
import CbtBankRow from "@/components/CbtBankRow";
import CbtQuestionForm, { box, TERMS, type Draft, type Klass, type Place } from "@/components/CbtQuestionForm";
import Panel from "@/components/Panel";
import { useToast } from "@/components/Toast";

type Item = Draft & { topic: string; difficulty: string; issues: string[]; notes: string[]; known: boolean; take: boolean };
type Show = "all" | "issues" | "known";

/** Many questions at once: read, look, put right, then save. Nothing is in the
 *  bank until the last button. */
export default function CbtBulkImport({ subjectId, classes, topics, place, onImported, onClose }: {
  subjectId: string; classes: Klass[]; topics: string[]; place: Place; onImported: () => void; onClose: () => void;
}) {
  const toast = useToast();
  const [how, setHow] = useState<"file" | "paste">("file");
  const [pasted, setPasted] = useState("");
  const [items, setItems] = useState<Item[] | null>(null);
  const [where, setWhere] = useState<Place>(place);
  const [topic, setTopic] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [fixing, setFixing] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const pics = useImages((items ?? []).map((i) => i.image_id));
  const said = (e: unknown, other: string) => toast.err(e instanceof ApiError ? e.message : other);

  async function read(url: string, body: BodyInit) {
    setBusy(true);
    try {
      const r = await api<{ questions: Omit<Item, "take" | "image_id">[] }>(url, { method: "POST", body });
      setItems(r.questions.map((q) => ({ ...q, image_id: null, take: !q.issues.length && !q.known })));
      setShow("all");
    } catch (e) { said(e, "Could not read that. Check your internet and try again."); }
    setBusy(false);
  }
  function file(f?: File) {
    if (!f) return;
    if (f.size > 5 * 1024 * 1024) { toast.err("That file is over 5 MB. Please split it."); return; }
    const form = new FormData();
    form.append("file", f);
    form.append("subject_id", subjectId);
    read("/api/cbt/bank/parse", form);
  }
  const change = (i: number, more: Partial<Item>) => setItems((all) => all && all.map((x, j) => j === i ? { ...x, ...more } : x));

  async function save() {
    const chosen = items!.filter((i) => i.take).map(({ text, type, options, correct, difficulty, topic: t, marks, image_id }) => ({ text, type, options, correct, difficulty, topic: t, marks, image_id }));
    setBusy(true);
    try {
      const r = await api<{ created: number; skipped: number }>("/api/cbt/bank/import", { method: "POST", body: JSON.stringify({ subject_id: subjectId, ...where, topic: topic.trim(), questions: chosen }) });
      toast.ok(`${r.created} question${r.created === 1 ? "" : "s"} added to the bank${r.skipped ? `. ${r.skipped} could not be used` : ""}.`);
      onImported();
      onClose();
    } catch (e) { said(e, "Could not save. Nothing was added. Try again."); setBusy(false); }
  }

  if (!items) return (
    <Panel wide title="Import questions" sub="You see every question before anything is saved." onClose={onClose}>
      <div className="space-y-4 text-sm">
        <div role="radiogroup" aria-label="Where the questions are" className="grid grid-cols-2 gap-2">
          {([["file", "From a file"], ["paste", "Paste text"]] as const).map(([v, l]) => (
            <button key={v} type="button" role="radio" aria-checked={how === v} onClick={() => setHow(v)} className={`rounded-lg border px-3 py-2 font-medium ${how === v ? "border-ink bg-paper" : "border-line"}`}>{l}</button>))}
        </div>
        {how === "file" ? <>
          <p>Excel is the easiest. Download the template, write one question in each row, and upload it. Word, PDF and CSV files also work.</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => downloadFile("/api/cbt/bank/template", "fiyox_questions_template.xlsx").catch((e) => said(e, "Could not download it."))} className="btn-secondary">Download the template</button>
            <label className={`btn-primary cursor-pointer focus-within:ring-2 focus-within:ring-ink ${busy ? "pointer-events-none opacity-60" : ""}`}>{busy ? "Reading…" : "Choose a file"}
              <input type="file" accept=".xlsx,.csv,.docx,.pdf" className="sr-only" disabled={busy} onChange={(e) => { file(e.target.files?.[0]); e.target.value = ""; }} /></label>
          </div>
        </> : <>
          <label className="block"><span className="mb-1 block">Number each question, put A) B) C) before the options, and write an “Answer:” line. For theory, write [theory] after the question and your marking guide after “Answer:”. Cells copied from Excel also work.</span>
            <textarea className={`${box} min-h-52 font-mono`} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={"1. What is 15% of 200? [easy]\nA) 20   B) 30   C) 35\nAnswer: B"} /></label>
          <button type="button" disabled={busy || !pasted.trim()} onClick={() => read("/api/cbt/bank/parse-text", JSON.stringify({ text: pasted, subject_id: subjectId }))} className="btn-primary">{busy ? "Reading…" : "Read the questions"}</button>
        </>}
      </div>
    </Panel>
  );

  const bad = items.filter((i) => i.issues.length).length, known = items.filter((i) => i.known).length, take = items.filter((i) => i.take).length;
  const tabs: [Show, string][] = [["all", `All ${items.length}`], ...(bad ? [["issues", `${bad} to put right`] as [Show, string]] : []), ...(known ? [["known", `${known} already there`] as [Show, string]] : [])];
  return (
    <Panel wide title={`${items.length} question${items.length === 1 ? "" : "s"} found`} sub="Nothing is saved yet." onClose={onClose}>
      <div className="space-y-4">
        <fieldset className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-3"><legend className="mb-1 font-medium">These questions are for</legend>
          <select aria-label="Class" className={box} value={where.class_id ?? ""} onChange={(e) => setWhere({ ...where, class_id: e.target.value || null })}><option value="">All classes</option>{classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          <select aria-label="Term" className={box} value={where.term_name ?? ""} onChange={(e) => setWhere({ ...where, term_name: e.target.value || null })}><option value="">Any term</option>{Object.entries(TERMS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          <input aria-label="Topic" list="import-topics" maxLength={120} className={`${box} col-span-2 sm:col-span-1`} placeholder="Topic, if none is given" value={topic} onChange={(e) => setTopic(e.target.value)} />
          <datalist id="import-topics">{topics.map((t) => <option key={t} value={t} />)}</datalist>
        </fieldset>
        {tabs.length > 1 && <div className="flex flex-wrap gap-2 text-sm">{tabs.map(([v, l]) => <button key={v} type="button" aria-pressed={show === v} onClick={() => setShow(v)} className={`rounded-full border px-3 py-1 ${show === v ? "border-ink bg-ink text-white" : "border-line bg-white"}`}>{l}</button>)}</div>}
        <ul className="divide-y divide-line">
          {items.map((it, i) => (show === "all" || (show === "issues" ? it.issues.length > 0 : it.known)) && (
            <li key={i} className="flex items-start gap-3 py-3 first:pt-0">
              <input type="checkbox" aria-label={`Import question ${i + 1}`} className="!min-h-0 mt-0.5 h-5 w-5 shrink-0" checked={it.take} disabled={it.issues.length > 0} onChange={(e) => change(i, { take: e.target.checked })} />
              <div className="min-w-0 flex-1 space-y-1 text-sm">
                <CbtBankRow q={it} src={it.image_id ? pics[it.image_id] : undefined} />
                {it.type !== "short" && it.options.length > 0 && <p className="break-words text-xs text-ink-soft"><Rich text={it.options.map((o, n) => `${String.fromCharCode(65 + n)}) ${o.text}`).join("   ")} /></p>}
                {it.issues.map((x) => <p key={x} className="font-medium text-sanction">{x}.</p>)}
                {it.notes.map((x) => <p key={x} className="text-brass-ink">{x}.</p>)}
                {it.known && <p className="text-brass-ink">This question is already in the bank, or twice in this list.</p>}
              </div>
              <button type="button" onClick={() => setFixing(i)} className={it.issues.length ? "btn-secondary btn-sm shrink-0" : "shrink-0 text-sm underline underline-offset-2"}>{it.issues.length ? "Put right" : "Edit"}</button>
            </li>
          ))}
        </ul>
        <div className="sticky -bottom-5 -mx-1 flex flex-wrap items-center gap-3 bg-card px-1 pb-5 pt-2">
          <button type="button" onClick={save} disabled={busy || !take} className="btn-primary">{busy ? "Saving…" : `Add ${take} to the bank`}</button>
          <button type="button" onClick={() => setItems(null)} disabled={busy} className="btn-secondary">Start again</button>
        </div>
      </div>
      {fixing !== null && (
        <Panel wide title={`Question ${fixing + 1}`} onClose={() => setFixing(null)}>
          <CbtQuestionForm start={items[fixing]} tags topics={topics} busy={false} action="Keep this" onCancel={() => setFixing(null)}
                           onSave={(q) => { change(fixing, { ...q, topic: q.topic ?? "", difficulty: q.difficulty ?? "medium", issues: [], notes: [], take: true }); setFixing(null); }} />
        </Panel>
      )}
    </Panel>
  );
}
