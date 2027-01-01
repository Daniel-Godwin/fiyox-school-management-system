"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { ask } from "@/components/Ask";
import { missing, useToast } from "@/components/Toast";
import { LoadingPage } from "@/components/Loading";
import CbtExtraTime from "@/components/CbtExtraTime";
import CbtSettings, { type Settings } from "@/components/CbtSettings";
import CbtTimes, { goodPin, timesFrom } from "@/components/CbtTimes";
import CbtBankPicker from "@/components/CbtBankPicker";
import CbtBankRow from "@/components/CbtBankRow";
import CbtPrint from "@/components/CbtPrint";
import CbtPool, { type Pool } from "@/components/CbtPool";
import CbtQuestionForm, { TERMS, type Draft } from "@/components/CbtQuestionForm";
import { num } from "@/lib/cbt";
import { useImages } from "@/lib/cbtImages";
import Panel from "@/components/Panel";
import { fromBox, when } from "@/lib/when";

type Question = Draft & { id: string; sequence: number };
type Exam = Settings & {
  subject_id: string; subject_name: string | null; class_label: string | null;
  total_marks: number; question_count: number; questions: Question[];
  component_name: string | null;
  arm_id: string; pool_topics: string[] | null; pool_term: string | null;
  theory_choose: number; source: string; pool_size: number; difficulty_ratio: Record<string, number>;
};
type Component = { id: string; name: string; max_score: number };
const poolOf = (e: Exam): Pool => ({ size: e.pool_size, ratio: e.difficulty_ratio, topics: e.pool_topics ?? [], term: e.pool_term ?? "" });

/* ---------- page ---------- */
export default function CBTBuilder() {
  const { id } = useParams<{ id: string }>();
  const { ok, err } = useToast();
  const [exam, setExam] = useState<Exam | null>(null);
  const [now] = useState(() => Date.now());
  const [components, setComponents] = useState<Component[]>([]);
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [picking, setPicking] = useState(false);
  const [arms, setArms] = useState<{ id: string; class_id: string }[]>([]);
  const [pool, setPool] = useState<Pool | null>(null);
  const [enough, setEnough] = useState(false);
  const pics = useImages((exam?.questions ?? []).map((q) => q.image_id));
  const [syncing, setSyncing] = useState(false);
  const [reopening, setReopening] = useState(false);

  const load = useCallback(() => {
    api<Exam>(`/api/cbt/exams/${id}`).then((e) => { setExam(e); setPool(poolOf(e)); })
      .catch(() => err("Could not load this test"));
  }, [id, err]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    api<Component[]>("/api/assessment-components").then(setComponents).catch(() => {});
  }, []);
  useEffect(() => { api<{ id: string; class_id: string }[]>("/api/academics/arms").then(setArms).catch(() => {}); }, []);
  const classId = arms.find((a) => a.id === exam?.arm_id)?.class_id ?? "";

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
  const poolChanged = isPool && !!pool && JSON.stringify(pool) !== JSON.stringify(poolOf(exam));
  // manual exams need attached questions; pool exams need a sufficient bank
  const canPublish = isPool ? enough && !poolChanged : exam.questions.length > 0;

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
    if (!await ask("Delete this question from the test?\n\nIf it came from the bank, it stays in the bank.", { yes: "Delete", danger: true })) return;
    try {
      await api(`/api/cbt/exams/${id}/questions/${qid}`, { method: "DELETE" });
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not delete"); }
  }
  const theory = exam.questions.filter((q) => q.type === "theory");
  const uneven = exam.theory_choose > 0 && new Set(theory.map((q) => q.marks)).size > 1;
  async function setChoose(n: number) {
    try { await api(`/api/cbt/exams/${id}`, { method: "PATCH", body: JSON.stringify({ theory_choose: n }) }); ok("Saved."); load(); }
    catch (e) { err(e instanceof ApiError ? e.message : "Could not save. Try again."); }
  }
  async function savePool() {
    if (!pool) return;
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${id}`, { method: "PATCH", body: JSON.stringify({ pool_size: pool.size, difficulty_ratio: pool.ratio, pool_topics: pool.topics, pool_term: pool.term || null }) });
      ok("Saved.");
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not save. Try again."); }
    setBusy(false);
  }
  const topics = [...new Set(exam.questions.map((q) => q.topic).filter((t): t is string => !!t))];
  async function saveQuestion(q: Draft, qid: string | null) {
    setBusy(true);
    try {
      await api(`/api/cbt/exams/${id}/questions${qid ? `/${qid}` : ""}`, { method: qid ? "PATCH" : "POST", body: JSON.stringify({ type: q.type, text: q.text, options: q.options, correct: q.correct, marks: q.marks, image_id: q.image_id, topic: q.topic ?? "" }) });
      ok(qid ? "Question saved." : "Question added. You can write the next one.");
      setEditingId(null);
      load();
    } catch (e) { err(e instanceof ApiError ? e.message : "Could not save the question. Try again."); }
    setBusy(false);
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
          {(isPool || exam.questions.length > 0) && <CbtPrint examId={id} title={exam.title} />}
          <Link href={`/dashboard/cbt/${id}/results`}
                className="rounded-md border border-ledger text-ledger px-4 py-2 text-sm font-medium hover:bg-ledger hover:text-white">
            Results
          </Link>
          {isDraft ? (
            <button onClick={publish} disabled={busy || !canPublish}
                    title={!canPublish
                      ? (isPool ? (poolChanged ? "Save your choices first" : "The bank does not have enough questions yet") : "Add at least one question first")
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

      {isPool && (
        <section className="space-y-3 rounded-lg border border-line bg-card p-4">
          <div><h2 className="font-semibold">Questions from the bank</h2>
            <p className="text-sm text-ink-soft">Each student gets a different set when they start.</p></div>
          {isDraft && pool ? <>
            <CbtPool subjectId={exam.subject_id} classId={classId} value={pool} onChange={setPool} onEnough={setEnough} />
            {poolChanged && <button onClick={savePool} disabled={busy} className="btn-secondary btn-sm">Save these choices</button>}
          </> : <p className="text-sm">{exam.pool_size} questions each{exam.pool_term ? `, ${TERMS[exam.pool_term].toLowerCase()}` : ""}{exam.pool_topics?.length ? `, on ${exam.pool_topics.join(", ")}` : ""}.</p>}
        </section>
      )}

      {/* manual exams: author questions directly on the exam */}
      {!isPool && (
      <section className="space-y-3">
        <h2 className="font-semibold">
          Questions ({exam.questions.length})
        </h2>

        {isDraft && !adding && (
          <div className="flex flex-wrap gap-2">
            <button onClick={() => { setEditingId(null); setAdding(true); }} className="btn-primary">Write a question</button>
            <button onClick={() => setPicking(true)} className="btn-secondary">Add from the question bank</button>
          </div>
        )}
        {adding && <div className="rounded-lg border border-line bg-card p-4"><CbtQuestionForm key={exam.questions.length} askTopic topics={topics} busy={busy} action="Add to the test" onSave={(q) => saveQuestion(q, null)} onCancel={() => setAdding(false)} /></div>}

        {exam.questions.length === 0 && !adding && (
          <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-5">
            No questions yet.
          </p>
        )}

        {(theory.length > 1 || exam.theory_choose > 0) && (
          <div className="rounded-lg border border-line bg-card p-4 text-sm">
            {isDraft ? <>
              <label className="flex flex-wrap items-center gap-x-3 gap-y-1.5"><span className="font-medium">Theory questions to answer</span>
                <select value={exam.theory_choose} onChange={(e) => setChoose(Number(e.target.value))} className="rounded-md border border-line bg-white px-3 py-2">
                  <option value={0}>All {theory.length}</option>
                  {Array.from({ length: Math.max(theory.length - 1, exam.theory_choose) }, (_, i) => i + 1).map((n) => <option key={n} value={n}>Any {n} of {theory.length}</option>)}
                </select></label>
              {exam.theory_choose >= theory.length && exam.theory_choose > 0 ? <p className="mt-2 text-sanction">There are only {theory.length} theory questions. Add more, or choose a smaller number.</p>
                : uneven ? <p className="mt-2 text-sanction">When students choose, every theory question must carry the same marks.</p>
                : exam.theory_choose > 0 && <p className="mt-2 text-ink-soft">The test is out of {num(exam.questions.reduce((n, q) => n + q.marks, 0) - (theory.length - exam.theory_choose) * (theory[0]?.marks ?? 0))} marks.</p>}
            </> : <p>{exam.theory_choose ? `Students answer any ${exam.theory_choose} of the ${theory.length} theory questions.` : `Students answer all ${theory.length} theory questions.`}</p>}
          </div>
        )}
        <ol className="space-y-2">
          {exam.questions.map((q, i) => (
            <li key={q.id} className="rounded-lg border border-line bg-card p-4">
              {editingId === q.id ? <CbtQuestionForm start={q} askTopic topics={topics} busy={busy} action="Save" onSave={(d) => saveQuestion(d, q.id)} onCancel={() => setEditingId(null)} /> : (
                <div className="flex items-start gap-3">
                  <span className="text-sm text-ink-soft tabular">{i + 1}.</span>
                  <CbtBankRow q={q} src={q.image_id ? pics[q.image_id] : undefined} />
                  {isDraft && <span className="flex shrink-0 gap-3 text-sm"><button onClick={() => { setAdding(false); setEditingId(q.id); }} className="underline underline-offset-2">Edit</button>
                    <button onClick={() => removeQuestion(q.id)} className="text-sanction underline underline-offset-2">Delete</button></span>}
                </div>
              )}
            </li>
          ))}
        </ol>
      </section>
      )}
      {picking && <CbtBankPicker examId={id} subjectId={exam.subject_id} classId={classId} onClose={() => setPicking(false)} onAdded={() => { setPicking(false); load(); }} />}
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
