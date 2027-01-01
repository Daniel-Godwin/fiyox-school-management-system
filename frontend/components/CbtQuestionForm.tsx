"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { sendImage, useImages } from "@/lib/cbtImages";
import CbtPicture from "@/components/CbtPicture";
import MathBar from "@/components/MathBar";
import Rich, { hasMaths } from "@/components/Rich";
import { missing, useToast } from "@/components/Toast";

export type Opt = { id: string; text: string };
export type Draft = { type: string; text: string; options: Opt[]; correct: unknown; marks: number; image_id: string | null; topic?: string; difficulty?: string };
export type Klass = { id: string; name: string };
/** Where a question belongs in the bank. */
export type Place = { class_id: string | null; term_name: string | null };
export const TYPES: Record<string, string> = { single: "One right answer", multiple: "Several right answers", boolean: "True or false", short: "Short answer", theory: "Theory, marked by you" };
export const LEVELS = ["easy", "medium", "hard"] as const;
export const TERMS: Record<string, string> = { first: "First term", second: "Second term", third: "Third term" };
export const box = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm";

/** The right answer, in words. */
export function answerOf(q: { type: string; options: Opt[]; correct: unknown }): string {
  if (q.type === "boolean") return q.correct === true ? "True" : q.correct === false ? "False" : "";
  if (q.type === "theory") return "";
  if (q.type === "short") return ((q.correct as string[]) ?? []).join(" or ");
  const ids = q.type === "multiple" ? (q.correct as string[]) ?? [] : [q.correct];
  return q.options.filter((o) => ids.includes(o.id)).map((o) => o.text).join(", ");
}

/** One question: for a test, for the bank, or to correct one being imported. */
export default function CbtQuestionForm({ start, place, classes, topics = [], tags = false, askTopic = false, busy, action, onSave, onCancel }: {
  start?: Draft | null; place?: Place; classes?: Klass[]; topics?: string[]; tags?: boolean; askTopic?: boolean; busy: boolean; action: string;
  onSave: (q: Draft, place: Place) => void; onCancel?: () => void;
}) {
  const toast = useToast();
  const [type, setType] = useState(start?.type ?? "single");
  const [text, setText] = useState(start?.text ?? "");
  const [marks, setMarks] = useState(String(start?.marks ?? 1));
  const [options, setOptions] = useState<Opt[]>(start?.options.length ? start.options : ["a", "b", "c", "d"].map((id) => ({ id, text: "" })));
  const [right, setRight] = useState<string[]>(start?.type === "multiple" ? (start.correct as string[]) ?? [] : start?.type === "single" && start.correct ? [String(start.correct)] : []);
  const [truth, setTruth] = useState<boolean | null>(start?.type === "boolean" && typeof start.correct === "boolean" ? start.correct : null);
  const [short, setShort] = useState(start?.type === "short" ? ((start.correct as string[]) ?? []).join("; ") : "");
  const [guide, setGuide] = useState(start?.type === "theory" ? String(start.correct ?? "") : "");
  const [topic, setTopic] = useState(start?.topic ?? "");
  const [level, setLevel] = useState(start?.difficulty ?? "medium");
  const [where, setWhere] = useState<Place>(place ?? { class_id: null, term_name: null });
  const [image, setImage] = useState<string | null>(start?.image_id ?? null);
  const [sending, setSending] = useState(false);
  const pics = useImages([image]);
  // straight to the question, where there is a keyboard
  const first = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (window.matchMedia("(pointer: fine)").matches) first.current?.focus(); }, []);
  const choices = type === "single" || type === "multiple";

  function another() {
    const id = "abcdefghijklmnop".split("").find((x) => !options.some((o) => o.id === x)) ?? `o${options.length}`;
    setOptions([...options, { id, text: "" }]);
  }
  const tick = (id: string) => setRight(type === "single" ? [id] : right.includes(id) ? right.filter((x) => x !== id) : [...right, id]);

  async function picture(file?: File) {
    if (!file) return;
    if (file.size > 5_000_000) return toast.err("That picture is over 5 MB. Please choose a smaller one.");
    setSending(true);
    try { setImage((await sendImage(file)).id); }
    catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not send the picture. Check your internet."); }
    setSending(false);
  }

  function save(e: React.FormEvent) {
    e.preventDefault();
    const full = options.map((o) => ({ ...o, text: o.text.trim() })).filter((o) => o.text), good = right.filter((r) => full.some((o) => o.id === r));
    const accepted = short.split(";").map((x) => x.trim()).filter(Boolean), n = Number(marks);
    if (missing([[!text.trim(), "q-text", "Write the question."], [choices && full.length < 2, "q-option", "Write at least two options."],
      [choices && !good.length, "q-option", "Mark the right answer."], [type === "boolean" && truth === null, "q-truth", "Choose True or False."],
      [type === "short" && !accepted.length, "q-short", "Write the answer."], [!(n > 0 && n <= 100), "q-marks", "From 1 to 100."]])) return;
    onSave({ type, text: text.trim(), marks: n, image_id: image, options: choices ? full : [], topic: topic.trim(), difficulty: level,
      correct: type === "single" ? good[0] : type === "multiple" ? good : type === "boolean" ? truth : type === "theory" ? guide.trim() : accepted }, where);
  }

  return (
    <form noValidate onSubmit={save} className="space-y-3">
      <div className={`grid grid-cols-2 gap-x-2 gap-y-3 ${tags ? classes ? "sm:grid-cols-[1.5fr_4.25rem_1fr_1.1fr_1.2fr_1fr]" : "sm:grid-cols-[1.5fr_4.25rem_1.4fr_1fr]" : askTopic ? "!grid-cols-[1fr_5rem] sm:!grid-cols-[1fr_5rem_1fr]" : ""}`}>
        <label className="block text-sm"><span className="mb-1 block font-medium">Kind of question</span>
          <select className={box} value={type} onChange={(e) => { setType(e.target.value); if (e.target.value === "single") setRight(right.slice(0, 1)); }}>
            {Object.entries(TYPES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Marks</span>
          <input data-field="q-marks" type="number" inputMode="decimal" min={0.5} step="any" className={box} value={marks} onChange={(e) => setMarks(e.target.value)} /></label>
        {tags && classes && <>
          <label className="block text-sm"><span className="mb-1 block font-medium">Class</span>
            <select className={box} value={where.class_id ?? ""} onChange={(e) => setWhere({ ...where, class_id: e.target.value || null })}>
              <option value="">All classes</option>{classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label className="block text-sm"><span className="mb-1 block font-medium">Term</span>
            <select className={box} value={where.term_name ?? ""} onChange={(e) => setWhere({ ...where, term_name: e.target.value || null })}>
              <option value="">Any term</option>{Object.entries(TERMS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label></>}
        {(tags || askTopic) && <label className={`block text-sm ${tags ? "" : "col-span-2 sm:col-span-1"}`}><span className="mb-1 block font-medium">Topic{!tags && " (optional)"}</span>
          <input type="text" list="cbt-topics" maxLength={120} className={box} value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Fractions" />
          <datalist id="cbt-topics">{topics.map((t) => <option key={t} value={t} />)}</datalist></label>}
        {tags && <label className="block text-sm"><span className="mb-1 block font-medium">Level</span>
          <select className={`${box} capitalize`} value={level} onChange={(e) => setLevel(e.target.value)}>{LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}</select></label>}
      </div>
      <div className="space-y-2">
        <label className="block text-sm"><span className="mb-1 block font-medium">Question</span>
          <textarea ref={first} data-field="q-text" rows={2} className={`${box} block [field-sizing:content]`} style={{ minHeight: "3.75rem", maxHeight: "12rem" }} value={text} onChange={(e) => setText(e.target.value)} /></label>
        {hasMaths(text) && <p className="rounded-md bg-paper px-3 py-1.5 text-sm whitespace-pre-line break-words"><span className="text-ink-soft">Shows as: </span><Rich text={text} /></p>}
        {image && <CbtPicture src={pics[image]} small />}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
          <MathBar />
          <label className={`relative btn-secondary btn-sm cursor-pointer focus-within:ring-2 focus-within:ring-ink sm:ml-auto ${sending ? "pointer-events-none opacity-60" : ""}`}>
            {sending ? "Sending…" : image ? "Change the picture" : "Add a picture"}
            <input type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" disabled={sending} onChange={(e) => { picture(e.target.files?.[0]); e.target.value = ""; }} /></label>
          {image && <button type="button" onClick={() => setImage(null)} className="underline underline-offset-2">Remove it</button>}
        </div>
      </div>

      {choices && (
        <fieldset className="text-sm"><legend className="sr-only">Options</legend>
          <div className="mb-1 flex items-center justify-between gap-3"><p className="font-medium">{type === "single" ? "Options. Mark the right one." : "Options. Tick every right one."}</p>
            {options.length < 8 && <button type="button" onClick={another} className="shrink-0 underline underline-offset-2">Add an option</button>}</div>
          <div className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
          {options.map((o, i) => (
            <div key={o.id} className="flex items-center gap-2.5">
              <input type={type === "single" ? "radio" : "checkbox"} name="right" aria-label={`Option ${i + 1} is right`} checked={right.includes(o.id)} onChange={() => tick(o.id)} className="!min-h-0 h-5 w-5 shrink-0" />
              <div className="min-w-0 flex-1">
                <input data-field="q-option" type="text" aria-label={`Option ${i + 1}`} className={box} value={o.text} placeholder={`Option ${String.fromCharCode(65 + i)}`} onChange={(e) => setOptions(options.map((x) => x.id === o.id ? { ...x, text: e.target.value } : x))} />
                {hasMaths(o.text) && <p className="mt-0.5 px-1"><span className="text-ink-soft">Shows as: </span><Rich text={o.text} /></p>}
              </div>
              {options.length > 2 && <button type="button" aria-label={`Remove option ${i + 1}`} onClick={() => { setOptions(options.filter((x) => x.id !== o.id)); setRight(right.filter((x) => x !== o.id)); }} className="px-1.5 text-lg leading-none text-ink-soft hover:text-sanction">×</button>}
            </div>
          ))}
          </div>
        </fieldset>
      )}
      {type === "boolean" && (
        <fieldset className="flex gap-6 text-sm"><legend className="mb-1 font-medium">The right answer</legend>
          {[true, false].map((v) => <label key={String(v)} className="flex items-center gap-2"><input data-field="q-truth" type="radio" name="truth" checked={truth === v} onChange={() => setTruth(v)} />{v ? "True" : "False"}</label>)}
        </fieldset>
      )}
      {type === "short" && (
        <label className="block text-sm"><span className="mb-1 block font-medium">Answers you accept</span>
          <input data-field="q-short" type="text" className={box} value={short} onChange={(e) => setShort(e.target.value)} placeholder="e.g. carbon dioxide; CO2" />
          <span className="mt-1 block text-xs text-ink-soft">Put ; between them. Capital letters and extra spaces do not matter.</span></label>
      )}

      {type === "theory" && (
        <label className="block text-sm"><span className="mb-1 block font-medium">Marking guide (optional)</span>
          <textarea className={box} rows={3} maxLength={5000} value={guide} onChange={(e) => setGuide(e.target.value)} placeholder="e.g. 2 marks for each way, 1 mark for each reason" />
          <span className="mt-1 block text-xs text-ink-soft">You see this while marking. Students never see it.</span></label>
      )}

      <div className="sticky -bottom-5 z-10 -mx-1 flex flex-wrap gap-2 bg-card px-1 pb-5 pt-2 sm:static sm:pb-0 sm:pt-1">
        <button type="submit" disabled={busy || sending} className="btn-primary">{busy ? "Saving…" : action}</button>
        {onCancel && <button type="button" onClick={onCancel} disabled={busy} className="btn-secondary">Cancel</button>}
      </div>
    </form>
  );
}
