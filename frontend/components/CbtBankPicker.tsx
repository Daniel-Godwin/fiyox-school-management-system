"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { bankQuery, noFilter, type BankQ, type Filter, type Summary } from "@/lib/cbtBank";
import { useImages } from "@/lib/cbtImages";
import CbtBankFilters from "@/components/CbtBankFilters";
import CbtBankRow from "@/components/CbtBankRow";
import { LoadingRows } from "@/components/Loading";
import Panel from "@/components/Panel";
import { useToast } from "@/components/Toast";

/** Fill a test from the bank: by hand, or a mix chosen by Fiyox. */
export default function CbtBankPicker({ examId, subjectId, classId, onClose, onAdded }: {
  examId: string; subjectId: string; classId: string; onClose: () => void; onAdded: () => void;
}) {
  const toast = useToast();
  const [f, setF] = useState<Filter>({ ...noFilter, subject: subjectId, klass: classId });
  const [rows, setRows] = useState<BankQ[] | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [count, setCount] = useState("20");
  const [busy, setBusy] = useState(false);
  const pics = useImages((rows ?? []).map((r) => r.image_id));

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      const q = bankQuery(f);
      Promise.all([api<BankQ[]>(`/api/cbt/bank?${q}&limit=300`), api<Summary>(`/api/cbt/bank/summary?${q}`)])
        .then(([a, b]) => { if (live) { setRows(a); setSummary(b); } }).catch(() => { if (live) setRows([]); });
    }, f.search ? 350 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [f]);

  async function add(body: object) {
    setBusy(true);
    try {
      const r = await api<{ added: number }>(`/api/cbt/exams/${examId}/questions/from-bank`, { method: "POST", body: JSON.stringify(body) });
      toast.ok(`${r.added} question${r.added === 1 ? "" : "s"} added to the test.`);
      onAdded();
    } catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not add them. Try again."); setBusy(false); }
  }
  const n = Number(count);
  return (
    <Panel wide title="Add from the question bank" sub="Tick the ones you want, or let Fiyox choose a mix." onClose={onClose}>
      <div className="space-y-4">
        <CbtBankFilters value={f} onChange={setF} summary={summary} />
        <form className="flex flex-wrap items-center gap-2 rounded-lg bg-paper p-3 text-sm" onSubmit={(e) => { e.preventDefault(); add({ count: n, topics: f.topics.length ? f.topics : [], term: f.term || null }); }}>
          <label htmlFor="mix">Choose a mix of</label>
          <input id="mix" type="number" inputMode="numeric" min={1} max={200} value={count} onChange={(e) => setCount(e.target.value)} className="w-20 rounded-md border border-line bg-white px-2 py-1" />
          <span>questions{f.topics.length ? ` on ${f.topics[0]}` : ""}</span>
          <button disabled={busy || !(n >= 1 && n <= 200)} className="btn-secondary btn-sm">Add the mix</button>
        </form>
        {rows === null ? <LoadingRows rows={4} /> : rows.length === 0 ? <p className="text-sm text-ink-soft">No question matches.</p> : (
          <ul className="divide-y divide-line">{rows.map((q) => (
            <li key={q.id}><label className="flex cursor-pointer items-start gap-3 py-2.5">
              <input type="checkbox" className="mt-0.5" checked={picked.includes(q.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, q.id] : picked.filter((x) => x !== q.id))} />
              <CbtBankRow q={q} src={q.image_id ? pics[q.image_id] : undefined} /></label></li>))}</ul>
        )}
        {summary && rows && rows.length < summary.total && <p className="text-sm text-ink-soft">Showing the newest {rows.length} of {summary.total}. Use the choices above to find others.</p>}
        <div className="sticky -bottom-5 bg-card pb-5 pt-2"><button onClick={() => add({ ids: picked })} disabled={busy || !picked.length} className="btn-primary w-full sm:w-auto">{busy ? "Adding…" : `Add ${picked.length || ""} chosen`}</button></div>
      </div>
    </Panel>
  );
}
