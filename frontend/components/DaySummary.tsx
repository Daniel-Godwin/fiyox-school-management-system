"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { APPROVALS_CHANGED, failure, type Kind } from "@/lib/approvals";
import { naira } from "@/lib/due";
import { useToast } from "@/components/Toast";

type Decided = { kind: Kind; about: string; amount: number; label: string | null; reason: string; asked_by: string; decided_by: string };
type Day = {
  day: string; today: string; school: string; email_on: boolean; collected: number;
  by_method: { method: string; total: number }[]; late: { total: number; count: number };
  refunded: number; undone: number; other_income: number; spent: number; salaries: number;
  cash: { expected: number; entries: number; counted: number | null; difference: number | null; note: string | null; signed_by: string | null };
  cancelled: Decided[]; discounts: Decided[]; extra_time: Decided[]; scholarships: Decided[]; waiting: number;
  term: { billed: number; paid: number; left: number; overdue: number } | null;
};

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2, minimumFractionDigits: Number.isInteger(n) ? 0 : 2 }).format(n);
const move = (iso: string, days: number) => {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};
const long = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB",
  { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const METHOD: Record<string, string> = { cash: "Cash", transfer: "Bank transfer", pos: "POS", paystack: "Online" };

function Line({ label, value, sub, strong }: { label: string; value: string; sub?: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className={`min-w-0 text-sm ${strong ? "font-medium" : "text-ink-soft"}`}>{label}{sub && <span className="block text-xs text-ink-soft font-normal">{sub}</span>}</dt>
      <dd className={`shrink-0 tabular ${strong ? "font-semibold" : "text-sm"}`}>{value}</dd>
    </div>
  );
}

function Changes({ title, rows }: { title: string; rows: Decided[] }) {
  if (rows.length === 0) return null;
  return (
    <section className="rounded-xl border border-line bg-card p-4">
      <h3 className="text-sm font-semibold">{title}</h3>
      <ul className="mt-1 divide-y divide-line">
        {rows.map((r, i) => (
          <li key={i} className="py-2 text-sm">
            <div className="flex justify-between gap-4">
              <span className="min-w-0 break-words">{r.about}</span>
              <b className="shrink-0 tabular">{r.kind === "discount" && r.amount === 0 ? "Removed" : r.label ? naira(r.label) : ngn(r.amount)}</b>
            </div>
            <p className="text-xs text-ink-soft break-words">{r.reason}. Asked by {r.asked_by}, approved by {r.decided_by}.</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** One day of the school's money. The proprietor's home, and a page for the principal. */
export default function DaySummary({ canSwitchEmail }: { canSwitchEmail: boolean }) {
  const toast = useToast();
  const [day, setDay] = useState<string | null>(null);     // null: today, as the server has it
  const [f, setF] = useState<Day | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      setF(await api<Day>(`/api/daily${day ? `?day=${day}` : ""}`));
      setError(null);
    } catch (e) { setError(failure(e)); }
  }, [day]);
  useEffect(() => {
    load();
    window.addEventListener(APPROVALS_CHANGED, load);
    return () => window.removeEventListener(APPROVALS_CHANGED, load);
  }, [load]);

  async function setEmail(on: boolean) {
    setSaving(true);
    try {
      await api("/api/daily/email", { method: "PUT", body: JSON.stringify({ enabled: on }) });
      setF((x) => x && { ...x, email_on: on });
      toast.ok(on ? "You will get yesterday's figures by email each morning." : "The morning email is off.");
    } catch (e) { toast.err(failure(e)); }
    finally { setSaving(false); }
  }

  if (!f) return error
    ? <p role="alert" className="text-sm text-sanction">{error} <button onClick={load} className="underline underline-offset-2">Try again</button></p>
    : <div className="grid place-items-center py-16 text-sm text-ink-soft"><span className="spinner" /> Loading…</div>;

  const isToday = f.day === f.today;
  const c = f.cash;
  const rate = f.term && f.term.billed > 0 ? Math.round((f.term.paid / f.term.billed) * 100) : 0;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{isToday ? "Today" : long(f.day)}
          {isToday && <span className="block text-sm font-normal text-ink-soft">{long(f.day)}</span>}</h2>
        <div className="flex items-center gap-2">
          <button onClick={() => setDay(move(f.day, -1))} className="btn-secondary btn-sm">Day before</button>
          <input type="date" aria-label="Choose a day" value={f.day} max={f.today} onChange={(e) => e.target.value && setDay(e.target.value)}
                 className="rounded-md border border-line bg-white px-2 py-1.5 text-sm" />
          {!isToday && <button onClick={() => setDay(move(f.day, 1) >= f.today ? null : move(f.day, 1))} className="btn-secondary btn-sm">Next</button>}
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-sanction">{error}</p>}

      {f.waiting > 0 && (
        <Link href="/dashboard/approvals" className="flex items-center justify-between gap-3 rounded-xl border border-brass bg-brass/10 px-4 py-3 text-sm hover:bg-brass/20">
          <span><b>{f.waiting === 1 ? "1 request is" : `${f.waiting} requests are`}</b> waiting for a decision</span>
          <span className="font-medium underline underline-offset-2">Open</span>
        </Link>
      )}

      <div className="grid gap-4 md:grid-cols-2 items-start">
        <section className="rounded-xl border border-line bg-card p-4">
          <h3 className="text-sm text-ink-soft">Fees collected</h3>
          <p className="text-3xl font-bold tabular text-ledger break-words">{ngn(f.collected)}</p>
          <dl className="mt-2 divide-y divide-line">
            {f.by_method.map((m) => <Line key={m.method} label={METHOD[m.method] ?? m.method} value={ngn(m.total)} />)}
            {f.undone > 0 && <Line label="Recorded, then cancelled" sub="Not in the total above" value={ngn(f.undone)} />}
            {f.late.count > 0 && <Line label="Entered this day for other dates" sub={`${f.late.count} payment${f.late.count === 1 ? "" : "s"}, not in the total above`} value={ngn(f.late.total)} />}
          </dl>
        </section>

        <section className="rounded-xl border border-line bg-card p-4">
          <h3 className="text-sm text-ink-soft">Money out</h3>
          <p className="text-3xl font-bold tabular break-words">{ngn(f.spent + f.salaries + f.refunded)}</p>
          <dl className="mt-2 divide-y divide-line">
            <Line label="Expenses" value={ngn(f.spent)} />
            {f.salaries > 0 && <Line label="Salaries" value={ngn(f.salaries)} />}
            {f.refunded > 0 && <Line label="Refunded online" value={ngn(f.refunded)} />}
            {f.other_income > 0 && <Line label="Other income received" value={ngn(f.other_income)} />}
          </dl>
        </section>

        <section className={`rounded-xl border p-4 ${c.difference ? "border-sanction/40 bg-sanction/5" : "border-line bg-card"}`}>
          <h3 className="text-sm font-semibold">Cash in the box</h3>
          {c.counted === null ? (
            <p className="mt-1 text-sm text-ink-soft">
              {c.entries === 0 ? "No cash was recorded." : <>{ngn(c.expected)} was recorded. {isToday ? "It has not been counted yet." : <b className="text-sanction">It was never counted.</b>}</>}
            </p>
          ) : (
            <dl className="mt-1 divide-y divide-line">
              <Line label="Recorded" value={ngn(c.expected)} />
              <Line label="Counted" value={ngn(c.counted)} />
              <Line strong label={c.difference === 0 ? "Difference" : c.difference! > 0 ? "More than recorded" : "Missing"} sub={c.note ?? undefined}
                    value={c.difference === 0 ? "None" : ngn(Math.abs(c.difference!))} />
              <Line label="Signed by" value={c.signed_by ?? "Nobody yet"} />
            </dl>
          )}
        </section>

        {f.term && (
          <section className="rounded-xl border border-line bg-card p-4">
            <h3 className="text-sm font-semibold">This term so far</h3>
            <div className="mt-3 h-2.5 rounded-full bg-line overflow-hidden" role="img" aria-label={`${rate}% of fees paid`}>
              <div className="h-full bg-ledger" style={{ width: `${Math.min(100, rate)}%` }} />
            </div>
            <dl className="mt-1 divide-y divide-line">
              <Line label="Billed" value={ngn(f.term.billed)} />
              <Line label="Paid" sub={`${rate}%`} value={ngn(f.term.paid)} />
              <Line strong label="Still to come" value={ngn(Math.max(0, f.term.left))} />
              {f.term.overdue > 0 && <Line label="Of that, overdue" value={ngn(f.term.overdue)} />}
            </dl>
          </section>
        )}

        <Changes title="Cancelled" rows={f.cancelled} />
        <Changes title="Discounts changed" rows={f.discounts} />
        <Changes title="Payment dates changed" rows={f.extra_time} />
        <Changes title="Scholarships given" rows={f.scholarships} />
      </div>

      {canSwitchEmail && (
        <label className="flex items-start gap-3 rounded-xl border border-line bg-card p-4 text-sm">
          <input type="checkbox" checked={f.email_on} disabled={saving} onChange={(e) => setEmail(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0" />
          <span><b>Send me this every morning.</b><span className="block text-ink-soft">Yesterday&apos;s figures by email, after 6 am. Days with nothing to report are skipped.</span></span>
        </label>
      )}
    </div>
  );
}
