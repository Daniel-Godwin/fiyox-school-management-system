"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { failure } from "@/lib/approvals";
import { num, type Paper } from "@/lib/cbt";
import CbtPicture from "@/components/CbtPicture";
import Panel from "@/components/Panel";
import Rich from "@/components/Rich";
import { LoadingRows } from "@/components/Loading";
import { missing, useToast } from "@/components/Toast";
import CbtTheoryMark from "@/components/CbtTheoryMark";
import { Badge } from "@/components/ui";

type Question = Paper["questions"][number];
const box = "w-full rounded border border-line bg-white px-3 py-2 text-sm";

/** One student's marked paper. A teacher can change a mark, put a wrong answer
 *  key right for the whole class, and decide on answers that came in late. */
export default function CbtPaper({ examId, attemptId, canEdit, onClose, onChanged }: {
  examId: string; attemptId: string; canEdit: boolean; onClose: () => void; onChanged: () => void;
}) {
  const toast = useToast();
  const [paper, setPaper] = useState<Paper | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<{ id: string; what: "mark" | "key" } | null>(null);

  const load = useCallback(() => api<Paper>(`/api/cbt/attempts/${attemptId}/paper`)
    .then(setPaper).catch((e) => setError(failure(e))), [attemptId]);
  useEffect(() => { load(); }, [load]);

  async function send(url: string, body: object, done: (r: { changed?: number }) => string) {
    setBusy(true);
    try {
      toast.ok(done(await api(url, { method: "POST", body: JSON.stringify(body) })));
      setOpen(null);
      await load();
      onChanged();
    } catch (e) { toast.err(failure(e)); }
    setBusy(false);
  }
  const late = (accept: boolean) => send(`/api/cbt/attempts/${attemptId}/late`, { accept },
    () => accept ? "Late answers accepted and marked." : "Late answers refused.");

  return (
    <Panel wide title={paper?.student_name ?? "Paper"} onClose={onClose}
           sub={paper && `${num(paper.score)} of ${num(paper.max_score)} marks`}>
      {error ? <p className="text-sm text-sanction">{error}</p> : !paper ? <LoadingRows rows={4} /> : (
        <div className="space-y-3">
          {paper.late && (
            <div className="rounded-lg border border-brass/50 bg-brass/10 p-3 text-sm space-y-2">
              <p>{paper.late.waiting
                ? `Some answers arrived ${paper.late.minutes} minute${paper.late.minutes === 1 ? "" : "s"} after time was up. They are not counted yet.`
                : paper.late.accepted ? "Late answers were accepted and are counted." : "Late answers were refused and are not counted."}</p>
              {paper.late.waiting && canEdit && (
                <div className="flex flex-wrap gap-2">
                  <button onClick={() => late(true)} disabled={busy} className="btn-primary btn-sm">Accept them</button>
                  <button onClick={() => late(false)} disabled={busy} className="btn-secondary btn-sm">Refuse them</button>
                </div>
              )}
            </div>
          )}
          <ol className="divide-y divide-line">
            {paper.questions.map((q, i) => (
              <li key={q.id} className="py-3 first:pt-0">
                <div className="flex items-start justify-between gap-3">
                  <p className="min-w-0 text-sm font-medium break-words whitespace-pre-line"><span className="text-ink-soft">{i + 1}.</span> <Rich text={q.text} /></p>
                  <span className={`shrink-0 text-sm font-semibold tabular ${q.skipped ? "text-ink-soft" : q.pending ? "text-brass-ink" : q.marks >= q.max ? "text-ledger" : q.marks > 0 ? "text-brass-ink" : "text-sanction"}`}>
                    {q.skipped && !q.answer ? "Not chosen" : q.skipped ? `${num(q.marks)}/${num(q.max)}, not counted` : q.pending ? "To mark" : `${num(q.marks)}/${num(q.max)}`}</span>
                </div>
                {q.image_id && <CbtPicture src={paper.images[q.image_id]} small />}
                <dl className="mt-1 text-sm break-words">
                  <div><dt className="inline text-ink-soft">Answered: </dt><dd className="inline whitespace-pre-line">{q.answer ? <Rich text={q.answer} /> : <span className="text-ink-soft">nothing</span>}</dd></div>
                  {q.late_answer !== null && !paper.late?.accepted && <div><dt className="inline text-ink-soft">Late answer: </dt><dd className="inline">{q.late_answer || "nothing"}</dd></div>}
                  {(q.type === "theory" ? q.right_answer : q.marks < q.max) && <div><dt className="inline text-ink-soft">{q.type === "theory" ? "Marking guide: " : "Right answer: "}</dt><dd className="inline whitespace-pre-line"><Rich text={q.right_answer} /></dd></div>}
                </dl>
                {q.comment && !(canEdit && open?.id === q.id) && <p className="text-sm break-words"><span className="text-ink-soft">Comment: </span>{q.comment}</p>}
                {q.by_teacher && q.type !== "theory" && <Badge tone="info" className="mt-1">Marked by the teacher</Badge>}
                {canEdit && (open?.id !== q.id ? (
                  <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    <button onClick={() => setOpen({ id: q.id, what: "mark" })} className="text-ink underline underline-offset-2">{q.pending ? "Mark this answer" : "Change this mark"}</button>
                    <button onClick={() => setOpen({ id: q.id, what: "key" })} className="text-ink underline underline-offset-2">{q.type === "theory" ? "The question is bad" : "Correct the answer for everyone"}</button>
                  </div>
                ) : open.what === "mark" && q.type === "theory" ? (
                  <div className="mt-2"><CbtTheoryMark attemptId={attemptId} questionId={q.id} max={q.max} marks={q.pending ? null : q.marks} comment={q.comment}
                    onSaved={() => { toast.ok("Mark saved."); setOpen(null); load(); onChanged(); }} /></div>
                ) : open.what === "mark" ? (
                  <MarkForm q={q} busy={busy} onClose={() => setOpen(null)}
                            onSave={(marks, reason) => send(`/api/cbt/attempts/${attemptId}/mark`, { question_id: q.id, marks, reason }, () => "Mark changed.")} />
                ) : (
                  <KeyForm q={q} busy={busy} onClose={() => setOpen(null)}
                           onSave={(body) => send(`/api/cbt/exams/${examId}/correct-key`, { question_id: q.id, ...body },
                             (r) => r.changed ? `Marked again. ${r.changed} score${r.changed === 1 ? "" : "s"} changed.` : "Marked again. No score changed.")} />
                ))}
              </li>
            ))}
          </ol>
        </div>
      )}
    </Panel>
  );
}

function Why({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <label className="block text-sm"><span className="block font-medium mb-1">Reason</span>
      <input data-field="why" className={box} value={value} maxLength={200} onChange={(e) => onChange(e.target.value)} placeholder="Kept in the activity log" />
    </label>
  );
}
const noWhy = (why: string): [boolean, string, string] => [why.trim().length < 3, "why", "Say why, in a few words."];

function Buttons({ busy, yes, onClose }: { busy: boolean; yes: string; onClose: () => void }) {
  return (
    <div className="flex flex-wrap gap-2">
      <button type="submit" disabled={busy} className="btn-primary btn-sm">{busy ? "Saving…" : yes}</button>
      <button type="button" onClick={onClose} disabled={busy} className="btn-secondary btn-sm">Cancel</button>
    </div>
  );
}

function MarkForm({ q, busy, onSave, onClose }: { q: Question; busy: boolean; onSave: (marks: number, why: string) => void; onClose: () => void }) {
  const [marks, setMarks] = useState(String(q.max));
  const [why, setWhy] = useState("");
  const n = Number(marks);
  return (
    <form noValidate className="mt-2 rounded-lg bg-paper p-3 space-y-3" onSubmit={(e) => {
      e.preventDefault();
      if (!missing([[marks === "" || !(n >= 0 && n <= q.max), "marks", `From 0 to ${num(q.max)}.`], noWhy(why)])) onSave(n, why.trim());
    }}>
      <label className="block text-sm"><span className="block font-medium mb-1">Marks for this student, out of {num(q.max)}</span>
        <input data-field="marks" type="number" inputMode="decimal" min={0} max={q.max} step="any" value={marks}
               onChange={(e) => setMarks(e.target.value)} className={`${box} max-w-28`} />
      </label>
      <Why value={why} onChange={setWhy} />
      <Buttons busy={busy} yes="Change mark" onClose={onClose} />
    </form>
  );
}

function KeyForm({ q, busy, onSave, onClose }: {
  q: Question; busy: boolean; onSave: (body: { correct?: unknown; everyone?: boolean; reason: string }) => void; onClose: () => void;
}) {
  const [key, setKey] = useState<unknown>(q.type === "short" ? ((q.key as string[]) ?? []).join(", ") : q.key);
  const [everyone, setEveryone] = useState(q.type === "theory");
  const [why, setWhy] = useState("");
  const many = Array.isArray(key) ? key as string[] : [];
  const options = q.type === "boolean" ? [{ id: true, text: "True" }, { id: false, text: "False" }] : q.options;
  const value = q.type === "short" ? String(key ?? "").split(",").map((s) => s.trim()).filter(Boolean) : key;
  return (
    <form noValidate className="mt-2 rounded-lg bg-paper p-3 space-y-3" onSubmit={(e) => {
      e.preventDefault();
      if (!missing([[!everyone && Array.isArray(value) && value.length === 0, "key", "Give the right answer."], noWhy(why)]))
        onSave({ ...(everyone ? { everyone } : { correct: value }), reason: why.trim() });
    }}>
      {!everyone && (
        <fieldset className="text-sm space-y-1.5">
          <legend className="font-medium mb-1">The right answer</legend>
          {q.type === "short"
            ? <input data-field="key" aria-label="Accepted answers" className={box} value={String(key ?? "")} onChange={(e) => setKey(e.target.value)} placeholder="Accepted answers, with commas between them" />
            : options.map((o) => (
              <label key={String(o.id)} className="flex items-start gap-2.5">
                <input data-field="key" className="mt-1" type={q.type === "multiple" ? "checkbox" : "radio"} name={`key-${q.id}`}
                       checked={q.type === "multiple" ? many.includes(String(o.id)) : key === o.id}
                       onChange={(e) => setKey(q.type !== "multiple" ? o.id
                         : e.target.checked ? [...many, String(o.id)] : many.filter((x) => x !== o.id))} />
                <span className="min-w-0 break-words"><Rich text={o.text} /></span>
              </label>
            ))}
        </fieldset>
      )}
      <label className="flex items-start gap-2.5 text-sm">
        <input type="checkbox" className="mt-1" checked={everyone} disabled={q.type === "theory"} onChange={(e) => setEveryone(e.target.checked)} />
        The question itself is bad. Give everyone its {num(q.max)} mark{q.max === 1 ? "" : "s"}.
      </label>
      <Why value={why} onChange={setWhy} />
      <Buttons busy={busy} yes={q.type === "theory" ? "Give everyone the marks" : "Mark every paper again"} onClose={onClose} />
    </form>
  );
}
