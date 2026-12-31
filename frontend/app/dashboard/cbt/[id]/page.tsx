"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { ask } from "@/components/Ask";
import { missing, useToast } from "@/components/Toast";
import { LoadingPage } from "@/components/Loading";
import CbtExtraTime from "@/components/CbtExtraTime";
import CbtSettings, { type Settings } from "@/components/CbtSettings";
import CbtTimes, { goodPin, timesFrom } from "@/components/CbtTimes";
import Panel from "@/components/Panel";
import { fromBox, when } from "@/lib/when";

type Option = { id: string; text: string };
type Question = {
  id: string; type: string; text: string; options: Option[];
  correct: unknown; marks: number; sequence: number;
};
type Exam = Settings & {
  subject_id: string; subject_name: string | null; class_label: string | null;
  total_marks: number; question_count: number; questions: Question[];
  component_name: string | null;
  source: string; pool_size: number; difficulty_ratio: Record<string, number>;
};
type Component = { id: string; name: string; max_score: number };
type BankSummary = { easy: number; medium: number; hard: number; total: number };

// largest-remainder split — mirrors the backend's pool balancing
function splitPool(poolSize: number, ratio: Record<string, number>) {
  const r = { easy: ratio.easy ?? 0, medium: ratio.medium ?? 0, hard: ratio.hard ?? 0 };
  const total = (r.easy + r.medium + r.hard) || 1;
  const raw = {
    easy: (poolSize * r.easy) / total,
    medium: (poolSize * r.medium) / total,
    hard: (poolSize * r.hard) / total,
  };
  const base = { easy: Math.floor(raw.easy), medium: Math.floor(raw.medium), hard: Math.floor(raw.hard) };
  let rem = poolSize - base.easy - base.medium - base.hard;
  const diffs: ("easy" | "medium" | "hard")[] = ["easy", "medium", "hard"];
  diffs.sort((a, b) => (raw[b] - base[b]) - (raw[a] - base[a]))
    .forEach((d) => { if (rem-- > 0) base[d]++; });
  return base;
}

const TYPES = [
  { v: "single", label: "Single choice" },
  { v: "multiple", label: "Multiple answers" },
  { v: "boolean", label: "True / False" },
  { v: "short", label: "Short answer" },
];
const field = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm";

function typeLabel(t: string) {
  return TYPES.find((x) => x.v === t)?.label ?? t;
}

/* ---------- question editor (add or edit one question) ---------- */
function QuestionEditor({ examId, initial, onSaved, onCancel }: {
  examId: string; initial: Question | null;
  onSaved: () => void; onCancel: () => void;
}) {
  const { err } = useToast();
  const [type, setType] = useState(initial?.type ?? "single");
  const [text, setText] = useState(initial?.text ?? "");
  const [marks, setMarks] = useState(initial?.marks ?? 1);
  const [options, setOptions] = useState<Option[]>(
    initial && (initial.type === "single" || initial.type === "multiple")
      ? initial.options
      : [{ id: "o1", text: "" }, { id: "o2", text: "" }]);
  const [single, setSingle] = useState<string>(
    initial?.type === "single" ? String(initial.correct ?? "") : "");
  const [multi, setMulti] = useState<string[]>(
    initial?.type === "multiple" ? (initial.correct as string[]) ?? [] : []);
  const [bool, setBool] = useState<boolean>(
    initial?.type === "boolean" ? Boolean(initial.correct) : true);
  const [short, setShort] = useState<string>(
    initial?.type === "short" ? ((initial.correct as string[]) ?? []).join(", ") : "");
  const [saving, setSaving] = useState(false);

  function addOption() {
    const n = options.reduce((m, o) => Math.max(m, Number(o.id.replace("o", "")) || 0), 0) + 1;
    setOptions([...options, { id: `o${n}`, text: "" }]);
  }
  function removeOption(id: string) {
    setOptions(options.filter((o) => o.id !== id));
    setSingle((s) => (s === id ? "" : s));
    setMulti((m) => m.filter((x) => x !== id));
  }

  async function save() {
    if (!text.trim()) return err("Write the question text");
    const body: Record<string, unknown> = { type, text: text.trim(), marks: Number(marks) };
    if (type === "single" || type === "multiple") {
      const cleaned = options.filter((o) => o.text.trim());
      if (cleaned.length < 2) return err("Give at least two options");
      body.options = cleaned;
      if (type === "single") {
        if (!single || !cleaned.some((o) => o.id === single)) return err("Mark the correct option");
        body.correct = single;
      } else {
        const chosen = multi.filter((id) => cleaned.some((o) => o.id === id));
        if (chosen.length === 0) return err("Tick at least one correct answer");
        body.correct = chosen;
      }
    } else if (type === "boolean") {
      body.correct = bool;
    } else {
      const accepted = short.split(",").map((s) => s.trim()).filter(Boolean);
      if (accepted.length === 0) return err("Give at least one accepted answer");
      body.correct = accepted;
    }

    setSaving(true);
    try {
      if (initial) {
        await api(`/api/cbt/exams/${examId}/questions/${initial.id}`, {
          method: "PATCH", body: JSON.stringify(body) });
      } else {
        await api(`/api/cbt/exams/${examId}/questions`, {
          method: "POST", body: JSON.stringify(body) });
      }
      onSaved();
    } catch (e) {
      err(e instanceof ApiError ? e.message : "Could not save the question");
      setSaving(false);
    }
  }

  return (
    <div className="rounded-lg border border-ink/30 bg-paper/60 p-4 space-y-3">
      <div className="grid sm:grid-cols-[1fr_auto] gap-3">
        <div>
          <label className="block text-xs font-medium mb-1 text-ink-soft">Type</label>
          <select className={field} value={type} onChange={(e) => setType(e.target.value)}>
            {TYPES.map((t) => <option key={t.v} value={t.v}>{t.label}</option>)}
          </select>
        </div>
        <div>
          <label className="block text-xs font-medium mb-1 text-ink-soft">Marks</label>
          <input type="number" min={1} step={1} className={`${field} w-24`} value={marks}
                 onChange={(e) => setMarks(Number(e.target.value))} />
        </div>
      </div>

      <div>
        <label className="block text-xs font-medium mb-1 text-ink-soft">Question</label>
        <textarea className={`${field} min-h-[60px]`} value={text}
                  onChange={(e) => setText(e.target.value)} />
      </div>

      {(type === "single" || type === "multiple") && (
        <div className="space-y-2">
          <p className="text-xs font-medium text-ink-soft">
            Options — {type === "single" ? "pick the one correct answer" : "tick every correct answer"}
          </p>
          {options.map((o) => (
            <div key={o.id} className="flex items-center gap-2">
              {type === "single" ? (
                <input type="radio" name="correct" checked={single === o.id}
                       onChange={() => setSingle(o.id)} />
              ) : (
                <input type="checkbox" checked={multi.includes(o.id)}
                       onChange={(e) => setMulti(e.target.checked
                         ? [...multi, o.id] : multi.filter((x) => x !== o.id))} />
              )}
              <input className={field} value={o.text} placeholder="Option text"
                     onChange={(e) => setOptions(options.map((x) =>
                       x.id === o.id ? { ...x, text: e.target.value } : x))} />
              {options.length > 2 && (
                <button onClick={() => removeOption(o.id)}
                        className="text-sanction text-sm px-2" aria-label="Remove option">✕</button>
              )}
            </div>
          ))}
          <button onClick={addOption} className="text-sm text-ink font-medium hover:underline">
            + Add option
          </button>
        </div>
      )}

      {type === "boolean" && (
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="radio" checked={bool} onChange={() => setBool(true)} /> True is correct
          </label>
          <label className="flex items-center gap-2">
            <input type="radio" checked={!bool} onChange={() => setBool(false)} /> False is correct
          </label>
        </div>
      )}

      {type === "short" && (
        <div>
          <label className="block text-xs font-medium mb-1 text-ink-soft">
            Accepted answers (comma-separated — matching ignores case and spacing)
          </label>
          <input className={field} value={short} onChange={(e) => setShort(e.target.value)}
                 placeholder="e.g. 8, eight" />
        </div>
      )}

      <div className="flex gap-2 pt-1">
        <button onClick={save} disabled={saving}
                className="btn-primary btn-sm">
          {saving ? "Saving…" : initial ? "Save changes" : "Add question"}
        </button>
        <button onClick={onCancel}
                className="btn-secondary">
          Cancel
        </button>
      </div>
    </div>
  );
}

/* ---------- a published/read-only summary of one question ---------- */
function correctSummary(q: Question): string {
  if (q.type === "single") {
    const o = q.options.find((x) => x.id === q.correct);
    return o ? o.text : String(q.correct);
  }
  if (q.type === "multiple") {
    const ids = (q.correct as string[]) ?? [];
    return q.options.filter((o) => ids.includes(o.id)).map((o) => o.text).join(", ");
  }
  if (q.type === "boolean") return q.correct ? "True" : "False";
  if (q.type === "short") return ((q.correct as string[]) ?? []).join(" / ");
  return "";
}

/* ---------- page ---------- */
export default function CBTBuilder() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { ok, err } = useToast();
  const [exam, setExam] = useState<Exam | null>(null);
  const [now] = useState(() => Date.now());
  const [components, setComponents] = useState<Component[]>([]);
  const [bank, setBank] = useState<BankSummary | null>(null);
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pullCount, setPullCount] = useState(20);
  const [pulling, setPulling] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [reopening, setReopening] = useState(false);

  const load = useCallback(() => {
    api<Exam>(`/api/cbt/exams/${id}`).then(setExam)
      .catch(() => err("Could not load this test"));
  }, [id, err]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api<Component[]>("/api/assessment-components").then(setComponents).catch(() => {});
  }, []);
  // bank counts for this subject — drives the pool check and the "fill from
  // bank" action on manual tests
  useEffect(() => {
    if (exam?.subject_id) {
      api<BankSummary>(`/api/cbt/bank/summary?subject_id=${exam.subject_id}`)
        .then(setBank).catch(() => setBank(null));
    }
  }, [exam?.subject_id]);

  async function setComponent(componentId: string) {
    try {
      await api(`/api/cbt/exams/${id}`, {
        method: "PATCH", body: JSON.stringify({ component_id: componentId || null }) });
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not update"); }
  }
  async function syncScores() {
    setSyncing(true);
    try {
      const r = await api<{ submitted: number; recorded: number }>(
        `/api/cbt/exams/${id}/sync-scores`, { method: "POST" });
      ok(`${r.recorded} score${r.recorded === 1 ? " is" : "s are"} in Score Entry.`);
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not sync scores"); }
    finally { setSyncing(false); }
  }

  if (!exam) {
    return <LoadingPage />;
  }

  const isDraft = exam.status === "draft";
  const isPool = exam.source === "pool";
  const want = isPool ? splitPool(exam.pool_size, exam.difficulty_ratio) : null;
  // the draw backfills across difficulties, so the bank only needs pool_size
  // questions overall — an uneven easy/medium/hard mix is topped up from the rest
  const bankEnough = !!(bank && bank.total >= exam.pool_size);
  // manual exams need attached questions; pool exams need a sufficient bank
  const canPublish = isPool ? bankEnough : exam.questions.length > 0;

  async function publish() {
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${id}/publish`, { method: "POST" });
      ok(exam?.opens_at && Date.parse(exam.opens_at) > Date.now() ? `Test published. It opens ${when(exam.opens_at)}.` : "Test published. Students in this class can start it now.");
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not publish"); }
    setBusy(false);
  }
  async function close() {
    if (!await ask("Close this test?\n\nNo more students can start. Anyone still writing is stopped, and what they have answered is marked.", { yes: "Close test", danger: true })) return;
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${id}/close`, { method: "POST" });
      ok("Test closed. Look at the marking on the Results page, then send the scores for approval.");
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not close"); }
    setBusy(false);
  }
  async function backToDraft() {
    if (!await ask("Take this test back to draft?\n\nStudents stop seeing it. You can change its questions and publish it again.", { yes: "Back to draft" })) return;
    setBusy(true);
    try { await api(`/api/cbt/exams/${id}/unpublish`, { method: "POST" }); ok("Back to draft."); }
    catch (e) { err(e instanceof ApiError ? e.message : "Could not do that. Try again."); }
    load();
    setBusy(false);
  }
  async function removeQuestion(qid: string) {
    try {
      await api(`/api/cbt/exams/${id}/questions/${qid}`, { method: "DELETE" });
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not delete"); }
  }
  async function fillFromBank() {
    setPulling(true);
    try {
      const r = await api<{ added: number }>(`/api/cbt/exams/${id}/questions/from-bank`, {
        method: "POST", body: JSON.stringify({ count: Number(pullCount) }) });
      ok(`Added ${r.added} question${r.added === 1 ? "" : "s"} from the bank.`);
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not add from the bank"); }
    setPulling(false);
  }

  return (
    <div className="max-w-3xl space-y-6">
      <div className="text-sm">
        <Link href="/dashboard/cbt" className="text-ink-soft hover:underline">← All tests</Link>
      </div>

      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold break-words">{exam.title}</h1>
          <p className="text-ink-soft text-sm mt-1">
            {exam.subject_name ?? "—"} · {exam.class_label ?? "—"} · {exam.duration_minutes} min ·
            {" "}{isPool && isDraft
              ? `${exam.pool_size} from the bank`
              : `${exam.question_count} questions · ${exam.total_marks} marks`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {exam.status === "published" && (
            <Link href={`/dashboard/cbt/${id}/monitor`}
                  className="btn-secondary">
              Monitor live
            </Link>
          )}
          <Link href={`/dashboard/cbt/${id}/results`}
                className="rounded-md border border-ledger text-ledger px-4 py-2 text-sm font-medium hover:bg-ledger hover:text-white">
            Results
          </Link>
          {isDraft ? (
            <button onClick={publish} disabled={busy || !canPublish}
                    title={!canPublish
                      ? (isPool ? "Add enough questions to the bank first" : "Add at least one question first")
                      : undefined}
                    className="btn-ledger">
              Publish
            </button>
          ) : exam.status === "published" ? (
            <button onClick={close} disabled={busy}
                    className="btn-danger-outline">
              Close test
            </button>
          ) : (
            <>
              <span className="rounded-full border border-line px-3 py-1 text-xs text-ink-soft">Closed</span>
              {(exam.scores_status === "open" || exam.scores_status === "returned") && <button onClick={() => setReopening(true)} className="btn-secondary">Open again</button>}
            </>
          )}
          {!isDraft && !exam.has_sittings && <button onClick={backToDraft} disabled={busy} className="btn-secondary">Back to draft</button>}
        </div>
      </header>

      {!isDraft && (
        <p className="text-sm rounded-lg border border-ledger/30 bg-ledger/5 text-ink-soft p-3">
          {exam.status === "published" && exam.opens_at && Date.parse(exam.opens_at) > now ? <>This test is published and opens <b className="text-ledger">{when(exam.opens_at)}</b>. </>
            : exam.status === "published" && exam.closes_at && Date.parse(exam.closes_at) < now ? <>The closing time has passed, so nobody else can start. </>
            : <>This test is <b className="text-ledger">{exam.status === "published" ? "open" : exam.status}</b>. </>}
          {exam.has_sittings ? "Its questions are fixed." : "No student has started. To change its questions, take it back to draft."}
          {exam.status === "published" ? " Close it when the class has finished."
            : " If an answer is wrong, correct it on the Results page and every paper is marked again."}
        </p>
      )}

      <CbtSettings exam={exam} onSaved={load} />
      {!isDraft && <CbtExtraTime examId={id} canEdit={exam.scores_status === "open" || exam.scores_status === "returned"} />}

      {/* result-sheet mapping */}
      <div className={`rounded-lg border p-4 ${!exam.component_id && !isDraft ? "border-sanction/40 bg-sanction/5" : "border-line bg-card"}`}>
        <p className="text-sm font-medium">Assessment category (Score Entry column)</p>
        <select value={exam.component_id ?? ""}
                disabled={exam.scores_status === "sent" || exam.scores_status === "approved"}
                onChange={(e) => setComponent(e.target.value)}
                className="mt-2 w-full max-w-sm rounded-md border border-line bg-white px-3 py-2 text-sm">
          <option value="">Practice only (not in results)</option>
          {components.map((c) => (
            <option key={c.id} value={c.id}>{c.name} (max {c.max_score})</option>
          ))}
        </select>
        {exam.component_id ? (
          <p className="text-xs text-ink-soft mt-1">
            Each student&apos;s score is scaled to{" "}
            <span className="font-medium text-ledger">{exam.component_name}</span> and put
            in Score Entry once the principal or admin approves the scores.
          </p>
        ) : (
          <p className="text-xs mt-1 text-sanction">
            This test is not recording scores anywhere. Pick a category above so each
            student&apos;s result lands in the right Score Entry column.
          </p>
        )}
        {/* scores left out because the term results were locked at the time */}
        {exam.scores_status === "approved" && exam.component_id && (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button onClick={syncScores} disabled={syncing} className="btn-secondary btn-sm">
              {syncing ? "Sending…" : "Send approved scores again"}
            </button>
            <span className="text-xs text-ink-soft">
              Use this if some students&apos; results were locked when the scores were approved.
            </span>
          </div>
        )}
      </div>

      {/* pool exams draw from the bank — no questions are attached to the exam itself */}
      {isPool && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">
            Questions — drawn from the bank
          </h2>
          <div className="rounded-lg border border-line bg-card p-4 space-y-3">
            <p className="text-sm">
              Each student gets a unique, balanced set of{" "}
              <span className="font-medium">{exam.pool_size}</span> question{exam.pool_size === 1 ? "" : "s"}
              {" "}drawn from the {exam.subject_name ?? "subject"} bank when they start.
            </p>
            {want && (
              <p className="text-xs text-ink-soft">
                Aims for <strong>{want.easy}</strong> easy · <strong>{want.medium}</strong> medium ·{" "}
                <strong>{want.hard}</strong> hard (short difficulties are filled from the rest).
                {bank !== null && (
                  <> Bank has {bank.easy} easy · {bank.medium} medium · {bank.hard} hard —{" "}
                    <strong>{bank.total} total</strong>.{" "}
                    {bankEnough
                      ? <span className="text-ledger font-medium">✓ enough to publish</span>
                      : <span className="text-sanction font-medium">
                          add {exam.pool_size - bank.total} more before publishing
                        </span>}
                  </>
                )}
                {bank === null && " Checking the bank…"}
              </p>
            )}
            {isDraft && (
              <a href="/dashboard/cbt/bank"
                 className="btn-secondary">
                Manage question bank →
              </a>
            )}
          </div>
          {isDraft && !bankEnough && bank !== null && (
            <p className="text-sm rounded-lg border border-sanction/30 bg-sanction/5 text-ink-soft p-3">
              The bank holds {bank.total} question{bank.total === 1 ? "" : "s"} for this subject but
              this test draws {exam.pool_size} per student, so Publish is disabled. Add{" "}
              {exam.pool_size - bank.total} more to the bank (you can bulk-import a Word or PDF),
              then come back here to publish.
            </p>
          )}
        </section>
      )}

      {/* manual exams: author questions directly on the exam */}
      {!isPool && (
      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">
          Questions ({exam.questions.length})
        </h2>

        {/* pull a ready set straight from the question bank */}
        {isDraft && bank !== null && bank.total > 0 && (
          <div className="rounded-lg border border-ink/30 bg-paper/60 p-4 space-y-2">
            <p className="text-sm font-medium">Add from your question bank</p>
            <p className="text-xs text-ink-soft">
              Your {exam.subject_name ?? "subject"} bank has <strong>{bank.total}</strong>{" "}
              question{bank.total === 1 ? "" : "s"} ({bank.easy} easy · {bank.medium} medium ·{" "}
              {bank.hard} hard). Pull a balanced set into this test — you can still edit or
              remove any of them afterwards.
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <label className="text-sm text-ink-soft">How many</label>
              <input type="number" min={1} max={bank.total} value={pullCount}
                     onChange={(e) => setPullCount(Number(e.target.value))}
                     className="w-20 rounded-md border border-line bg-white px-2 py-1 text-sm" />
              <button onClick={fillFromBank} disabled={pulling || pullCount < 1}
                      className="btn-primary btn-sm">
                {pulling ? "Adding…" : "Add from bank"}
              </button>
              {pullCount > bank.total && (
                <span className="text-xs text-sanction">
                  Only {bank.total} available — we&apos;ll add {bank.total}.
                </span>
              )}
            </div>
          </div>
        )}

        {exam.questions.length === 0 && !adding && (
          <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-5">
            No questions yet. Add some from the bank above, or write your own below, then publish.
          </p>
        )}

        {exam.questions.map((q, i) =>
          editingId === q.id ? (
            <QuestionEditor key={q.id} examId={id} initial={q}
                            onSaved={() => { setEditingId(null); load(); }}
                            onCancel={() => setEditingId(null)} />
          ) : (
            <div key={q.id} className="rounded-lg border border-line bg-card p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">
                    <span className="text-ink-soft mr-1">{i + 1}.</span>{q.text}
                  </p>
                  <p className="text-xs text-ink-soft mt-1">
                    {typeLabel(q.type)} · {q.marks} mark{q.marks === 1 ? "" : "s"} ·
                    {" "}answer: <span className="text-ledger font-medium">{correctSummary(q)}</span>
                  </p>
                </div>
                {isDraft && (
                  <div className="flex gap-3 shrink-0 text-sm">
                    <button onClick={() => setEditingId(q.id)}
                            className="text-ink font-medium hover:underline">Edit</button>
                    <button onClick={() => removeQuestion(q.id)}
                            className="text-sanction font-medium hover:underline">Delete</button>
                  </div>
                )}
              </div>
            </div>
          )
        )}

        {isDraft && (adding ? (
          <QuestionEditor examId={id} initial={null}
                          onSaved={() => { setAdding(false); load(); }}
                          onCancel={() => setAdding(false)} />
        ) : (
          <button onClick={() => setAdding(true)}
                  className="btn-secondary">
            + Add question
          </button>
        ))}
      </section>
      )}
      {reopening && <OpenAgain exam={exam} onClose={() => setReopening(false)} onDone={() => { setReopening(false); load(); }} />}
    </div>
  );
}

/* ---------- open a closed test again ---------- */
function OpenAgain({ exam, onClose, onDone }: { exam: Exam; onClose: () => void; onDone: () => void }) {
  const { ok, err } = useToast();
  const [times, setTimes] = useState({ ...timesFrom(exam), closes: "" });
  const [busy, setBusy] = useState(false);
  async function go() {
    if (missing([[!!times.closes && Date.parse(fromBox(times.closes)!) <= Date.now(), "closes", "This time has already passed."], [!goodPin(times.pin), "pin", "Use 4 to 6 numbers."]])) return;
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${exam.id}`, { method: "PATCH", body: JSON.stringify({ closes_at: fromBox(times.closes), pin: times.pin || null }) });
      await api(`/api/cbt/exams/${exam.id}/publish`, { method: "POST" });
      ok("The test is open again.");
      onDone();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not open it. Try again."); setBusy(false); }
  }
  return (
    <Panel title="Open this test again?" sub="Students who have not used their attempts can start it. Scores already marked stay." onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm text-ink-soft">For one or two students only, use “Give extra time” instead, so the rest of the class cannot start.</p>
        <CbtTimes value={times} onChange={setTimes} started={exam.has_sittings} />
        <button onClick={go} disabled={busy} className="btn-primary w-full sm:w-auto">{busy ? "Opening…" : "Open again"}</button>
      </div>
    </Panel>
  );
}
