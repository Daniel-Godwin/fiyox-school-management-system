"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, downloadFile } from "@/lib/api";
import { isoIn, ngn, nice } from "@/lib/due";
import { FitNumber } from "@/components/Panels";
import { useToast } from "@/components/Toast";

type Named = { name: string; amount: number };
type Figures = {
  label: string; start: string; end: string; fees: number; fees_by_method: Named[]; taken_back: number;
  other_income: number; income_by_source: Named[]; expenses: number; expenses_by_category: Named[]; salaries: number;
  money_in: number; money_out: number; left: number; months: { month: string; in: number; out: number }[];
};
type Report = Figures & {
  key: string; running: boolean; before: Figures | null; nothing_before: string | null;
  bills: { billed: number; discounts: number; paid: number; owed: number } | null;
};
type Choice = { key: string; label: string; earlier?: boolean };
export type Days = { start: string; end: string };

const monthName = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-GB", { month: "short", year: "numeric" });
const pill = (on: boolean) => `rounded-full border px-4 py-1.5 text-sm font-medium ${on ? "border-ink bg-ink text-white" : "border-line bg-card hover:bg-paper"}`;

function Row({ name, now, then, kind = "part" }: { name: string; now: number; then?: number; kind?: "part" | "sum" | "total" }) {
  return (
    <tr className={kind === "total" ? "border-t-2 border-ink/20 font-semibold" : "border-t border-line"}>
      <th scope="row" className={`py-1.5 pr-3 text-left break-words ${kind === "part" ? "pl-4 font-normal text-ink-soft" : kind === "sum" ? "font-medium" : "font-semibold"}`}>{name}</th>
      <td className="py-1.5 text-right tabular whitespace-nowrap">{ngn(now)}
        {then !== undefined && <span className="block sm:hidden text-xs font-normal text-ink-soft">before {ngn(then)}</span>}</td>
      {then !== undefined && <td className="hidden sm:table-cell py-1.5 pl-4 text-right tabular whitespace-nowrap text-ink-soft font-normal">{ngn(then)}</td>}
    </tr>
  );
}

/** Every name in either period, so nothing that stopped is hidden. */
const both = (now: Named[], then?: Named[]) => [
  ...now.map((x) => ({ name: x.name, now: x.amount, then: then && (then.find((y) => y.name === x.name)?.amount ?? 0) })),
  ...(then ?? []).filter((y) => !now.some((x) => x.name === y.name)).map((y) => ({ name: y.name, now: 0, then: y.amount })),
];

/** Money in, money out and what is left, for any period, beside the one before. */
export default function FinanceReport({ version, onDays }: { version: number; onDays: (d: Days) => void }) {
  const toast = useToast();
  const [choices, setChoices] = useState<Choice[]>([]);
  const [period, setPeriod] = useState("this_month");
  const [dates, setDates] = useState<Days>({ start: isoIn(-30), end: isoIn(0) });
  const [r, setR] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"pdf" | "xlsx" | null>(null);

  const query = period === "dates" ? `period=dates&start=${dates.start}&end=${dates.end}` : `period=${encodeURIComponent(period)}`;
  const bad = period !== "dates" ? null : !dates.start || !dates.end ? "Choose both dates."
    : dates.end < dates.start ? "The last day is before the first." : null;

  useEffect(() => { api<Choice[]>("/api/finance/periods").then(setChoices).catch(() => {}); }, []);
  const load = useCallback(() => {
    if (bad) return () => {};
    let old = false;            // a slower, earlier answer must not replace a newer one
    api<Report>(`/api/finance/report?${query}`)
      .then((x) => { if (!old) { setR(x); setError(null); onDays({ start: x.start, end: x.end }); } })
      .catch((e) => { if (!old) setError(e instanceof ApiError ? e.message : "Could not load the report. Check your connection."); });
    return () => { old = true; };
  }, [query, bad, onDays]);
  useEffect(() => load(), [load, version]);

  async function save(kind: "pdf" | "xlsx") {
    setBusy(kind);
    try { await downloadFile(`/api/finance/report.${kind}?${query}`, `finance-report.${kind}`); }
    catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not make the file. Check your connection."); }
    finally { setBusy(null); }
  }

  const near = choices.filter((c) => !c.earlier);
  const earlier = choices.filter((c) => c.earlier);
  const b = r?.before ?? undefined;
  const change = (now: number, then?: number) => then === undefined ? null
    : now === then ? "Same as before" : `${ngn(Math.abs(now - then))} ${now > then ? "more" : "less"} than before`;
  const most = Math.max(1, ...(r?.months ?? []).flatMap((m) => [m.in, m.out]));

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {near.map((c) => <button key={c.key} onClick={() => setPeriod(c.key)} aria-pressed={period === c.key} className={pill(period === c.key)}>{c.label}</button>)}
        <button onClick={() => setPeriod("dates")} aria-pressed={period === "dates"} className={pill(period === "dates")}>Choose dates</button>
        {earlier.length > 0 && (
          <select aria-label="An earlier term or session" value={earlier.some((c) => c.key === period) ? period : ""} onChange={(e) => e.target.value && setPeriod(e.target.value)}
                  className="rounded-full border border-line bg-card px-3 py-1.5 text-sm">
            <option value="">Another term or session…</option>
            {earlier.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </select>
        )}
      </div>
      {choices.length > 0 && !choices.some((c) => c.key.startsWith("term:")) && (
        <p className="text-sm text-ink-soft">To see a whole term, the admin sets its start date in School setup.</p>
      )}
      {period === "dates" && (
        <div className="flex flex-wrap items-end gap-3">
          {([["start", "From"], ["end", "To"]] as const).map(([k, label]) => (
            <label key={k} className="block">
              <span className="block text-xs text-ink-soft mb-1">{label}</span>
              <input type="date" max={isoIn(0)} value={dates[k]} onChange={(e) => setDates({ ...dates, [k]: e.target.value })}
                     className="rounded border border-line bg-white px-2 py-1.5 text-sm" />
            </label>
          ))}
        </div>
      )}
      {(bad || error) && <p role="alert" className="text-sm text-sanction">{bad ?? error}</p>}

      {!r ? !error && <div className="grid place-items-center py-12 text-sm text-ink-soft"><span className="spinner" /> Loading…</div> : <>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold">{r.label}</h2>
            {r.key !== "dates" && <p className="text-sm text-ink-soft">{nice(r.start)} to {nice(r.end)}{r.running && ", so far"}</p>}
          </div>
          <div className="flex flex-wrap gap-2">
            <button onClick={() => save("pdf")} disabled={!!busy || !!bad} className="btn-secondary btn-sm">{busy === "pdf" ? "Preparing…" : "Download PDF"}</button>
            <button onClick={() => save("xlsx")} disabled={!!busy || !!bad} className="btn-secondary btn-sm">{busy === "xlsx" ? "Preparing…" : "Download Excel"}</button>
          </div>
        </div>

        <div className="grid gap-3 sm:grid-cols-3">
          {([["Money in", r.money_in, b?.money_in, "text-ledger"], ["Money out", r.money_out, b?.money_out, "text-ink"],
             ["What is left", r.left, b?.left, r.left >= 0 ? "text-ledger" : "text-sanction"]] as const).map(([label, now, then, tone]) => (
            <div key={label} className="rounded-xl border border-line bg-card p-4">
              <p className="text-sm text-ink-soft">{label}</p>
              <FitNumber max="1.6rem" className={tone}>{ngn(now)}</FitNumber>
              {then !== undefined && <p className="mt-1 text-xs text-ink-soft">{change(now, then)}</p>}
            </div>
          ))}
        </div>
        {b && <p className="text-sm text-ink-soft">Compared with {b.label} ({nice(b.start)} to {nice(b.end)}).</p>}
        {r.nothing_before && <p className="text-sm text-ink-soft">Nothing was recorded in Fiyox for {r.nothing_before}, so there is nothing to compare with.</p>}

        <div className="grid gap-4 lg:grid-cols-2 items-start">
          {([["Money in", [["School fees", r.fees, b?.fees, both(r.fees_by_method, b?.fees_by_method)], ["Other income", r.other_income, b?.other_income, both(r.income_by_source, b?.income_by_source)]], r.money_in, b?.money_in],
             ["Money out", [["Expenses", r.expenses, b?.expenses, both(r.expenses_by_category, b?.expenses_by_category)], ["Salaries", r.salaries, b?.salaries, []]], r.money_out, b?.money_out]] as
             [string, [string, number, number | undefined, { name: string; now: number; then?: number }[]][], number, number | undefined][]).map(([title, groups, total, was]) => (
            <div key={title} className="rounded-xl border border-line bg-card p-4">
              <table className="w-full text-sm">
                <thead><tr className="text-xs text-ink-soft">
                  <th className="pb-1.5 text-left text-sm font-semibold text-ink">{title}</th>
                  <th className="pb-1.5 text-right font-medium">Now</th>
                  {b && <th className="hidden sm:table-cell pb-1.5 pl-4 text-right font-medium">Before</th>}
                </tr></thead>
                {groups.map(([name, now, then, parts]) => (
                  <tbody key={name}>
                    <Row kind="sum" name={name} now={now} then={then} />
                    {parts.map((p) => <Row key={p.name} name={p.name} now={p.now} then={p.then} />)}
                  </tbody>
                ))}
                <tbody><Row kind="total" name="Total" now={total} then={was} /></tbody>
              </table>
              {title === "Money in" && r.taken_back > 0 && (
                <p className="mt-2 text-xs text-ink-soft">School fees are after {ngn(r.taken_back)} taken back for payments cancelled or refunded in this period.</p>
              )}
            </div>
          ))}
        </div>

        {r.bills && (
          <div className="rounded-xl border border-line bg-card p-4">
            <h3 className="text-sm font-semibold">Bills for {r.label}, as they stand today</h3>
            <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
              {([["Billed", r.bills.billed], ["Discounts and scholarships", r.bills.discounts], ["Paid", r.bills.paid], ["Still owed", r.bills.owed]] as const).map(([k, v]) => (
                <div key={k}><dt className="text-xs text-ink-soft">{k}</dt><dd className={`font-semibold tabular break-words ${k === "Still owed" && v > 0 ? "text-sanction" : ""}`}>{ngn(v)}</dd></div>
              ))}
            </dl>
          </div>
        )}

        {r.months.length > 1 && (
          <div className="rounded-xl border border-line bg-card p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-sm font-semibold">Month by month</h3>
              <p className="flex gap-4 text-xs text-ink-soft">
                <span className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-2.5 rounded-sm bg-ledger" />In</span>
                <span className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-2.5 rounded-sm bg-brass" />Out</span>
              </p>
            </div>
            <ul className="mt-3 space-y-3">
              {r.months.map((m) => (
                <li key={m.month} className="grid grid-cols-[4.75rem_1fr] items-center gap-3 text-sm">
                  <span className="text-ink-soft">{monthName(m.month)}</span>
                  <div className="space-y-1">
                    {([["in", m.in, "bg-ledger"], ["out", m.out, "bg-brass"]] as const).map(([k, v, tone]) => (
                      <div key={k} className="flex items-center gap-2">
                        <div className="h-3 min-w-0 flex-1"><div className={`h-full rounded-sm ${tone}`} style={{ width: `${Math.max(v > 0 ? 1 : 0, (v / most) * 100)}%` }} /></div>
                        <span className="w-28 shrink-0 text-right tabular text-xs">{ngn(v)}</span>
                      </div>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </>}
    </section>
  );
}
