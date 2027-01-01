"use client";

import { useCallback, useEffect, useState } from "react";
import { api, openPdf, ApiError, me, User } from "@/lib/api";
import { useToast } from "@/components/Toast";
import PayOnline, { PaymentReturn } from "@/components/PayOnline";
import DueParts from "@/components/DueParts";
import { nice, type DuePosition } from "@/lib/due";
import PaymentHistory, { type WardMoney } from "@/components/PaymentHistory";
import { LoadingRows } from "@/components/Loading";

type Term = { id: string; name: string; session: string; is_current: boolean };
type Ward = { student_id: string; name: string; admission_number: string; class_label: string; left_on?: string | null };
type FeeLine = { name: string; amount: number };
type FeeView = { id: string; student_id: string; invoice_number: string; amount: number; discount?: number; scholarship?: boolean; paid: number; balance: number; status: string; can_pay_online?: boolean; items?: FeeLine[] } & DuePosition;
type AttSummary = { days_recorded: number; present: number; absent: number; late: number; excused: number };
type Report = { summary: { average: number; position: number; class_size: number; grand_total: number } };

type ResultState =
  | { kind: "ready"; report: Report }
  | { kind: "withheld" | "unpublished" | "none"; message: string };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);
const ordinal = (n: number) =>
  n + (["th", "st", "nd", "rd"][(n % 100 >> 3) ^ 1 && n % 10] || "th");

export default function WardsPage() {
  const [terms, setTerms] = useState<Term[]>([]);
  const [termId, setTermId] = useState("");
  const [wards, setWards] = useState<Ward[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [fees, setFees] = useState<Record<string, FeeView>>({});
  const [attendance, setAttendance] = useState<Record<string, AttSummary>>({});
  const [results, setResults] = useState<Record<string, ResultState>>({});
  const [money, setMoney] = useState<Record<string, WardMoney>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [self, setSelf] = useState<User | null>(null);
  const [codeSent, setCodeSent] = useState(false);
  const [verifyCode, setVerifyCode] = useState("");
  const [smsAvailable, setSmsAvailable] = useState(false);
  const [payAvailable, setPayAvailable] = useState(false);
  const toast = useToast();

  useEffect(() => {
    me().then(setSelf).catch(() => {});
    // only invite the parent to verify if a code can actually be delivered
    api<{ phone: boolean; online_payments: boolean }>("/api/verify/availability")
      .then((a) => { setSmsAvailable(a.phone); setPayAvailable(a.online_payments); })
      .catch(() => { setSmsAvailable(false); setPayAvailable(false); });
  }, []);

  async function requestVerifyCode() {
    setBusy("verify-request");
    try {
      const r = await api<{ sent: boolean; note: string }>("/api/verify/request", {
        method: "POST", body: JSON.stringify({ channel: "phone" }),
      });
      if (r.sent) {
        setCodeSent(true);
        toast.info(r.note);
      } else {
        toast.info(r.note);
      }
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "Could not send the code.");
    } finally { setBusy(null); }
  }

  async function confirmVerifyCode() {
    setBusy("verify-confirm");
    try {
      await api("/api/verify/confirm", {
        method: "POST",
        body: JSON.stringify({ channel: "phone", code: verifyCode.trim() }),
      });
      toast.ok("Phone verified — the school's messages will reach you.");
      setCodeSent(false);
      setVerifyCode("");
      me().then(setSelf).catch(() => {});
    } catch (e) {
      toast.err(e instanceof ApiError ? e.message : "That code was not accepted.");
    } finally { setBusy(null); }
  }
  const loadMoney = useCallback(() => {
    api<WardMoney[]>("/api/my/payments")
      .then((m) => setMoney(Object.fromEntries(m.map((x) => [x.student_id, x])))).catch(() => {});
  }, []);

  useEffect(() => {
    loadMoney();
    Promise.all([api<Term[]>("/api/academics/terms"), api<Ward[]>("/api/my/wards")])
      .then(([t, w]) => {
        setTerms(t);
        setWards(w);
        setLoaded(true);
        const current = t.find((x) => x.is_current);
        if (current) setTermId(current.id);
      })
      .catch(() => setError("Could not load your children. Check your internet connection and open this page again."));
  }, [loadMoney]);

  const load = useCallback(async () => {
    if (!termId || wards.length === 0) return;
    setError(null);

    // fees (one call for all wards)
    try {
      const f = await api<FeeView[]>(`/api/my/fees?term_id=${termId}`);
      setFees(Object.fromEntries(f.map((x) => [x.student_id, x])));
    } catch { /* fees stay empty */ }

    // per-ward attendance + result status
    for (const w of wards) {
      api<AttSummary>(`/api/attendance/summary?student_id=${w.student_id}`)
        .then((a) => setAttendance((prev) => ({ ...prev, [w.student_id]: a })))
        .catch(() => {});

      api<Report>(`/api/report/${w.student_id}?term_id=${termId}`)
        .then((r) => setResults((prev) => ({ ...prev, [w.student_id]: { kind: "ready", report: r } })))
        .catch((e) => {
          let state: ResultState;
          if (e instanceof ApiError && e.status === 402) {
            state = { kind: "withheld", message: e.message };
          } else if (e instanceof ApiError && e.status === 403) {
            state = { kind: "unpublished", message: "Result not yet published by the school." };
          } else {
            state = { kind: "none", message: "No result for this term yet." };
          }
          setResults((prev) => ({ ...prev, [w.student_id]: state }));
        });
    }
  }, [termId, wards]);

  useEffect(() => { load(); }, [load]);

  async function pdf(w: Ward) {
    setBusy(w.student_id);
    try {
      await openPdf(`/api/report/${w.student_id}/pdf?term_id=${termId}`, "report card");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : `Could not open ${w.name}'s report card.`);
    } finally { setBusy(null); }
  }

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-2xl font-semibold">My wards</h1>
        <p className="text-sm text-ink-soft mt-1">
          Results, attendance and fees for your children this term.
        </p>
      </header>

      <label className="block max-w-xs">
        <span className="block text-xs font-medium text-ink-soft mb-1">Term</span>
        <select value={termId} onChange={(e) => setTermId(e.target.value)}
                className="w-full rounded-md border border-line bg-white px-3 py-2 text-sm">
          {terms.map((t) => (
            <option key={t.id} value={t.id}>{t.name} term · {t.session}</option>
          ))}
        </select>
      </label>

      <PaymentReturn onPaid={() => { load(); loadMoney(); }} />

      {smsAvailable && self && self.role === "parent" && self.phone && self.phone_verified === false && (
        <div className="rounded-lg border border-brass bg-brass/10 p-3 text-sm space-y-2">
          <p>
            <b>Confirm your phone number</b> so results alerts and fee reminders
            reach you. We&apos;ll send a 6-digit code to {self.phone}.
          </p>
          {!codeSent ? (
            <button onClick={requestVerifyCode} disabled={busy !== null}
                    className="btn-primary btn-sm">
              {busy === "verify-request" ? "Sending…" : "Send the code"}
            </button>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <input value={verifyCode} onChange={(e) => setVerifyCode(e.target.value)}
                     placeholder="6-digit code" inputMode="numeric" maxLength={6}
                     className="rounded border border-line px-2 py-1.5 text-sm w-32 tabular" />
              <button onClick={confirmVerifyCode}
                      disabled={busy !== null || verifyCode.trim().length !== 6}
                      className="btn-primary btn-sm">
                {busy === "verify-confirm" ? "Checking…" : "Verify"}
              </button>
              <button onClick={requestVerifyCode} disabled={busy !== null}
                      className="text-xs text-ink-soft underline underline-offset-2">
                Resend
              </button>
            </div>
          )}
        </div>
      )}

      {error && <p role="alert" className="text-sm text-sanction">{error}</p>}

      {!loaded && !error && <LoadingRows rows={3} label="Loading your children" />}

      {loaded && wards.length === 0 && !error && (
        <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-6 max-w-xl">
          No wards are linked to your account yet. Ask the school to link your children.
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {wards.map((w) => {
          const fee = fees[w.student_id];
          const att = attendance[w.student_id];
          const res = results[w.student_id];
          return (
            <section key={w.student_id}
                     className="rounded-lg border border-line bg-card p-4 space-y-4">
              <div className="flex items-baseline justify-between gap-2">
                <h2 className="text-lg font-semibold">{w.name}</h2>
                <span className="text-xs text-ink-soft tabular">
                  {w.admission_number} · {w.left_on ? `left on ${nice(w.left_on)}` : w.class_label}
                </span>
              </div>

              {/* result */}
              <div className="rounded-md border border-line bg-paper p-3">
                <p className="text-xs font-medium text-ink-soft mb-1">Result</p>
                {!res && <p className="text-sm text-ink-soft">Checking…</p>}
                {res?.kind === "ready" && (
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-1">
                    <span className="text-sm">
                      Average <b className="tabular">{res.report.summary.average}%</b>
                    </span>
                    <span className="text-sm">
                      Position{" "}
                      <b className="tabular">
                        {ordinal(res.report.summary.position)} of {res.report.summary.class_size}
                      </b>
                    </span>
                    <button onClick={() => pdf(w)} disabled={busy !== null}
                            className="text-sm text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                      {busy === w.student_id ? "Opening…" : "Open report card"}
                    </button>
                  </div>
                )}
                {res && res.kind !== "ready" && (
                  <p className={`text-sm ${res.kind === "withheld" ? "text-sanction" : "text-ink-soft"}`}>
                    {res.message}
                  </p>
                )}
              </div>

              {/* attendance */}
              <div className="rounded-md border border-line bg-paper p-3">
                <p className="text-xs font-medium text-ink-soft mb-1">Attendance</p>
                {att ? (
                  att.days_recorded > 0 ? (
                    <p className="text-sm tabular">
                      {att.present} present · {att.absent} absent · {att.late} late
                      {att.excused ? ` · ${att.excused} excused` : ""}{" "}
                      <span className="text-ink-soft">({att.days_recorded} days)</span>
                    </p>
                  ) : (
                    <p className="text-sm text-ink-soft">No attendance recorded yet.</p>
                  )
                ) : (
                  <p className="text-sm text-ink-soft">Checking…</p>
                )}
              </div>

              {/* fees */}
              <div className="rounded-md border border-line bg-paper p-3">
                <p className="text-xs font-medium text-ink-soft mb-1">Fees</p>
                {fee ? (
                  <>
                  {fee.items && fee.items.length > 0 && (
                    <ul className="mb-2 text-xs text-ink-soft space-y-0.5">
                      {fee.items.map((line, i) => (
                        <li key={i} className="flex justify-between gap-4 max-w-xs">
                          <span>{line.name}</span>
                          <span className="tabular">{ngn(line.amount)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
                    <span>Invoice <b className="tabular">{fee.invoice_number}</b></span>
                    {(fee.discount ?? 0) > 0 && <span>{fee.scholarship ? "Scholarship" : "Discount"} <b className="tabular">{ngn(fee.discount!)}</b></span>}
                    <span>Paid <b className="tabular">{ngn(fee.paid)}</b></span>
                    <span className={fee.balance > 0 ? "text-sanction" : "text-ledger"}>
                      {fee.balance < 0 ? "Credit" : "Balance"} <b className="tabular">{ngn(Math.abs(fee.balance))}</b>
                    </span>
                    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                      fee.status === "paid" ? "bg-ledger/10 text-ledger"
                        : fee.status === "part_paid" ? "bg-brass/15 text-ink"
                        : "bg-sanction/10 text-sanction"}`}>
                      {fee.status.replace("_", " ")}
                    </span>
                  </div>
                  {fee.balance > 0 && <DueParts bill={fee} />}
                  {fee.balance > 0 && payAvailable && fee.can_pay_online && (
                    <PayOnline invoiceId={fee.id} balance={fee.balance} due={fee.overdue || fee.next_amount} />
                  )}
                  </>
                ) : (
                  <p className="text-sm text-ink-soft">No invoice for this term.</p>
                )}
              </div>

              {money[w.student_id] && <PaymentHistory money={money[w.student_id]} />}
            </section>
          );
        })}
      </div>
    </div>
  );
}
