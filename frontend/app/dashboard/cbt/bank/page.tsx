"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import { bankQuery, noFilter, useBankLists, type BankQ, type Filter, type Summary } from "@/lib/cbtBank";
import { useImages } from "@/lib/cbtImages";
import { ask } from "@/components/Ask";
import CbtBankFilters from "@/components/CbtBankFilters";
import CbtBankRow from "@/components/CbtBankRow";
import CbtBulkImport from "@/components/CbtBulkImport";
import CbtQuestionForm, { box, LEVELS, TERMS, type Draft, type Klass, type Place } from "@/components/CbtQuestionForm";
import { LoadingRows } from "@/components/Loading";
import Panel from "@/components/Panel";
import { useToast } from "@/components/Toast";
import { EmptyState, PageHeader } from "@/components/ui";

const PAGE = 50;

export default function QuestionBank() {
  const toast = useToast();
  const lists = useBankLists();
  const [f, setF] = useState<Filter>(noFilter);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [rows, setRows] = useState<BankQ[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [panel, setPanel] = useState<"add" | "import" | "sort" | BankQ | null>(null);
  const [busy, setBusy] = useState(false);
  const [round, setRound] = useState(0);       // a new form after each question added
  const asked = useRef(0);
  const pics = useImages((rows ?? []).map((r) => r.image_id));
  const said = (e: unknown, other: string) => toast.err(e instanceof ApiError ? e.message : other);

  const load = useCallback(async (from = 0) => {
    if (!f.subject) return;
    const mine = ++asked.current, q = bankQuery(f, true);
    try {
      const [list, sum] = await Promise.all([api<BankQ[]>(`/api/cbt/bank?${q}&limit=${PAGE}&offset=${from}`), api<Summary>(`/api/cbt/bank/summary?${q}`)]);
      if (mine !== asked.current) return;      // the choice has changed meanwhile
      setRows((had) => from ? [...(had ?? []), ...list] : list);
      setSummary(sum);
    } catch (e) { if (mine === asked.current) { toast.err(e instanceof ApiError ? e.message : "Could not load the questions."); setRows((r) => r ?? []); } }
  }, [f, toast]);
  useEffect(() => { const t = setTimeout(() => load(), f.search ? 350 : 0); return () => clearTimeout(t); }, [load, f.search]);

  const choose = (next: Filter) => { if (next.subject !== f.subject) { setRows(null); setSummary(null); } setF(next); setPicked([]); };
  const klass = (id: string | null) => id ? lists?.classes.find((c) => c.id === id)?.name : "All classes";
  const here: Place = { class_id: f.klass && f.klass !== "all" ? f.klass : null, term_name: f.term || null };
  const topics = summary?.topics.map((t) => t.topic) ?? [];

  async function save(q: Draft, place: Place) {
    setBusy(true);
    const editing = typeof panel === "object" && panel ? panel.id : null;
    try {
      await api(editing ? `/api/cbt/bank/${editing}` : "/api/cbt/bank", { method: editing ? "PATCH" : "POST", body: JSON.stringify({ ...q, ...place, ...(editing ? {} : { subject_id: f.subject }) }) });
      toast.ok(editing ? "Question saved." : "Added. You can write the next one.");
      if (editing) setPanel(null); else setRound((n) => n + 1);
      await load();
    } catch (e) { said(e, "Could not save the question. Try again."); }
    setBusy(false);
  }
  async function bulk(body: object, done: string) {
    setBusy(true);
    try {
      await api("/api/cbt/bank/bulk", { method: "POST", body: JSON.stringify({ ids: picked, ...body }) });
      toast.ok(done);
      setPicked([]);
      setPanel(null);
      await load();
    } catch (e) { said(e, "Could not do that. Try again."); }
    setBusy(false);
  }
  const some = `${picked.length} question${picked.length === 1 ? "" : "s"}`;
  const all = !!rows?.length && rows.every((r) => picked.includes(r.id));

  return (
    <div className="max-w-4xl space-y-5">
      <Link href="/dashboard/cbt" className="text-sm text-ink-soft hover:underline">← All tests</Link>
      <PageHeader title="Question bank" subtitle="Questions you can use again in any test."
        actions={f.subject && <><button onClick={() => setPanel("import")} className="btn-secondary">Import questions</button><button onClick={() => setPanel("add")} className="btn-primary">Add a question</button></>} />

      <label className="block max-w-sm text-sm"><span className="mb-1 block font-medium">Subject</span>
        <select className={box} value={f.subject} onChange={(e) => choose({ ...noFilter, subject: e.target.value })}>
          <option value="">Choose a subject</option>{lists?.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>

      {f.subject && lists && <>
        <CbtBankFilters value={f} onChange={choose} classes={lists.classes} summary={summary} />
        {summary && !f.klass && summary.all_classes > 0 && lists.classes.length > 1 && (
          <p className="rounded-lg border border-brass/50 bg-brass/10 p-3 text-sm">{summary.all_classes} question{summary.all_classes === 1 ? " is" : "s are"} kept for all classes, so any class can get {summary.all_classes === 1 ? "it" : "them"} in a test.{" "}
            <button onClick={() => choose({ ...f, klass: "all" })} className="font-medium underline underline-offset-2">Show them and choose a class</button></p>
        )}
        {rows === null ? <LoadingRows rows={4} /> : rows.length === 0 ? (
          <EmptyState title={f.klass || f.term || f.topics.length || f.level || f.search ? "No question matches" : "No questions yet"} />
        ) : <>
          <div className="flex min-h-10 flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            <label className="flex items-center gap-2.5"><input type="checkbox" checked={all} onChange={() => setPicked(all ? [] : rows.map((r) => r.id))} /><span>{picked.length ? `${some} chosen` : `${summary?.total ?? rows.length} questions: ${summary?.easy ?? 0} easy, ${summary?.medium ?? 0} medium, ${summary?.hard ?? 0} hard`}</span></label>
            {picked.length > 0 && <span className="flex gap-2"><button onClick={() => setPanel("sort")} className="btn-secondary btn-sm">Change class, term or topic</button>
              <button disabled={busy} className="btn-danger-outline btn-sm" onClick={async () => { if (await ask(`Delete ${some} from the bank?\n\nTests that already use them are not changed.`, { yes: "Delete", danger: true })) bulk({ delete: true }, `${some} deleted.`); }}>Delete</button></span>}
          </div>
          <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-card">
            {rows.map((q) => (
              <li key={q.id} className="flex items-start gap-3 px-4 py-3">
                <input type="checkbox" aria-label="Choose this question" className="!min-h-0 mt-0.5 h-5 w-5 shrink-0" checked={picked.includes(q.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, q.id] : picked.filter((x) => x !== q.id))} />
                <CbtBankRow q={q} src={q.image_id ? pics[q.image_id] : undefined} klass={klass(q.class_id)} />
                <button onClick={() => setPanel(q)} className="shrink-0 text-sm underline underline-offset-2">Edit</button>
              </li>
            ))}
          </ul>
          {summary && rows.length < summary.total && <button onClick={() => load(rows.length)} className="btn-secondary">Show more ({summary.total - rows.length} left)</button>}
        </>}
      </>}

      {panel === "import" && <CbtBulkImport subjectId={f.subject} classes={lists!.classes} topics={topics} place={here} onImported={() => load()} onClose={() => setPanel(null)} />}
      {panel === "add" && <Panel wide title="Add a question" onClose={() => setPanel(null)}><CbtQuestionForm key={round} tags classes={lists!.classes} topics={topics} place={here} busy={busy} action="Add to the bank" onSave={save} onCancel={() => setPanel(null)} /></Panel>}
      {typeof panel === "object" && panel && <Panel wide title="Edit question" sub="Tests that already use it are not changed." onClose={() => setPanel(null)}>
        <CbtQuestionForm start={panel} tags classes={lists!.classes} topics={topics} place={{ class_id: panel.class_id, term_name: panel.term_name }} busy={busy} action="Save" onSave={save} onCancel={() => setPanel(null)} /></Panel>}
      {panel === "sort" && <Sort title={some} classes={lists!.classes} topics={topics} busy={busy} onClose={() => setPanel(null)} onSave={(b) => bulk(b, `${some} changed.`)} />}
    </div>
  );
}

const SAME = "same";
function Sort({ title, classes, topics, busy, onClose, onSave }: { title: string; classes: Klass[]; topics: string[]; busy: boolean; onClose: () => void; onSave: (b: object) => void }) {
  const [klass, setKlass] = useState(SAME), [term, setTerm] = useState(SAME), [topic, setTopic] = useState(""), [level, setLevel] = useState(SAME);
  const body = { ...(klass !== SAME && { class_id: klass || null }), ...(term !== SAME && { term_name: term || null }), ...(topic.trim() && { topic: topic.trim() }), ...(level !== SAME && { difficulty: level }) };
  const pick = (label: string, value: string, set: (v: string) => void, any: string | null, list: [string, string][]) => (
    <label className="block text-sm"><span className="mb-1 block font-medium">{label}</span>
      <select className={box} value={value} onChange={(e) => set(e.target.value)}><option value={SAME}>Leave as it is</option>{any && <option value="">{any}</option>}{list.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
  );
  return (
    <Panel title={`Change ${title}`} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); onSave(body); }}>
        {pick("Class", klass, setKlass, "All classes", classes.map((c) => [c.id, c.name]))}
        {pick("Term", term, setTerm, "Any term", Object.entries(TERMS))}
        <label className="block text-sm"><span className="mb-1 block font-medium">Topic</span><input list="sort-topics" maxLength={120} className={box} placeholder="Leave as it is" value={topic} onChange={(e) => setTopic(e.target.value)} />
          <datalist id="sort-topics">{topics.map((t) => <option key={t} value={t} />)}</datalist></label>
        {pick("Level", level, setLevel, null, LEVELS.map((l) => [l, l[0].toUpperCase() + l.slice(1)]))}
        <button type="submit" disabled={busy || !Object.keys(body).length} className="btn-primary w-full sm:w-auto">{busy ? "Saving…" : "Change"}</button>
      </form>
    </Panel>
  );
}
