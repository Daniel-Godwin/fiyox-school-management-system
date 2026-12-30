"use client";

import { useCanEditMoney, useIsSchoolAdmin, useDecidesMoney } from "@/lib/useCanEditMoney";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, openPdf, downloadFile, ApiError } from "@/lib/api";
import { cachedGet, queuedPost, putCache } from "@/lib/offline/offlineApi";
import { Kpi, BRAND as C } from "@/components/Panels";
import { Donut, ProgressRing } from "@/components/Charts";
import { PageHeader } from "@/components/ui";
import { useToast } from "@/components/Toast";
import ReasonForm from "@/components/ReasonForm";
import OnlinePayments from "@/components/OnlinePayments";
import Scholarships from "@/components/Scholarships";
import Pager, { matches, usePages } from "@/components/Pager";
import FeeDates from "@/components/FeeDates";
import ExtraTimeForm, { type AskedDate } from "@/components/ExtraTimeForm";
import { ngn as short, nice, type DuePosition } from "@/lib/due";
import DiscountForm from "@/components/DiscountForm";
import { askApproval, failure, SENT, type Approval, type Kind } from "@/lib/approvals";
import Link from "next/link";
import CashClosing from "@/components/CashClosing";
import NavIcon from "@/components/NavIcons";

type Term = { id: string; name: string; session: string; is_current: boolean };
type Arm = { id: string; label: string };
type Student = { id: string; admission_number: string; first_name: string; last_name: string; is_active?: boolean };
type Summary = {
  invoices: number; expected: number; collected: number; outstanding: number;
  collection_rate: number; by_status: Record<string, number>;
  debtors: { student_id: string; invoice_number: string; balance: number }[];
};
type EntryKind = "payment" | "cancellation" | "credit" | "refund";
type ReconRow = {
  reference: string; student: string; admission_number: string;
  invoice_number: string; amount: number; method: string; recorded_by: string;
  payment_id: string; kind: EntryKind; cancelled: boolean; note: string | null;
  paid_at: string; entered_on: string;
};
type PaymentRow = {
  payment_id: string; reference: string; receipt_number: string;
  amount: number; method: string; paid_at: string | null; recorded_by: string;
  entered_on: string; note: string | null; kind: EntryKind;
  cancelled: { on: string; by: string } | null; cancel_reason: string | null;
  cancel_request: { by: string; on: string; reason: string } | null;
};
type Debtor = {
  student_id: string; admission_number: string; name: string; class: string;
  outstanding: number; terms_owing: number; oldest_due: string | null;
  days_overdue: number | null; guardian_name: string; guardian_phone: string;
  overdue: number; next_due: string | null; next_amount: number; extra_time: boolean; left: boolean; left_on: string | null;
};
type Ages = Record<"not_due" | "days_1_30" | "days_31_60" | "days_61_90" | "over_90" | "no_date", number>;
type DebtorsResult = { count: number; total_outstanding: number; total_overdue: number; ages: Ages; debtors: Debtor[] };
type Recon = {
  date: string; payments: ReconRow[];
  by_method: { method: string; count: number; total: number }[];
  by_recorder: { recorded_by: string; method: string; count: number; total: number }[];
  grand_total: number; count: number; entered_under_other_dates: ReconRow[];
};
type Invoice = {
  id: string; student_id: string; invoice_number: string; amount: number;
  discount: number; scholarship?: boolean; paid: number; balance: number; status: string;
} & DuePosition;
type PayForm = { amount: string; method: string; reference: string; paidAt: string; note: string };
type Category = { id: string; name: string };
type Structure = { id: string; class_id: string; term_id: string; category_id: string; amount: number };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);

const AGE_BANDS: { key: keyof Ages; label: string; late: boolean }[] = [
  { key: "not_due", label: "Not due yet", late: false },
  { key: "days_1_30", label: "1 to 30 days late", late: true },
  { key: "days_31_60", label: "31 to 60 days late", late: true },
  { key: "days_61_90", label: "61 to 90 days late", late: true },
  { key: "over_90", label: "Over 90 days late", late: true },
  { key: "no_date", label: "No date set", late: false },
];

// money received by hand; online payments are recorded by Fiyox itself
const METHODS = ["cash", "transfer", "pos"];

/** Today on this device, not in London: at 00:30 in Lagos they differ. */
const localToday = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};
/** Older than this and the server wants to know why (BACKDATE_DAYS). */
const isLate = (day: string) =>
  (Date.parse(localToday()) - Date.parse(day)) / 86400000 > 7;
const entryLabel = (p: { kind: EntryKind; amount: number }) =>
  p.kind === "cancellation" ? "Cancellation" : p.kind === "refund" ? "Refunded by Paystack" : p.kind === "credit"
    ? (p.amount < 0 ? "Credit moved out" : "Credit brought in") : null;

export default function FeesPage() {
  const [terms, setTerms] = useState<Term[]>([]);
  const [reconDate, setReconDate] = useState(localToday);
  const [recon, setRecon] = useState<Recon | null>(null);
  const [reconBusy, setReconBusy] = useState(false);
  const [debtors, setDebtors] = useState<DebtorsResult | null>(null);
  const [debtorArm, setDebtorArm] = useState("");
  const canEdit = useCanEditMoney();
  const isAdmin = useIsSchoolAdmin();
  const decides = useDecidesMoney();
  const [debtorTermScope, setDebtorTermScope] = useState<"all" | "current">("all");

  const [arms, setArms] = useState<Arm[]>([]);
  const [students, setStudents] = useState<Student[]>([]);
  const [termId, setTermId] = useState("");
  const [genArmId, setGenArmId] = useState("");

  const [summary, setSummary] = useState<Summary | null>(null);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [payOpen, setPayOpen] = useState<string | null>(null);      // invoice id
  const [pay, setPay] = useState<PayForm>({ amount: "", method: "cash", reference: "", paidAt: "", note: "" });
  const [requests, setRequests] = useState<Approval[]>([]);
  const [discounting, setDiscounting] = useState<string | null>(null);   // invoice id
  const [extending, setExtending] = useState<string | null>(null);   // invoice id
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [cancelling, setCancelling] = useState<string | null>(null);   // payment id
  const [lastReceipt, setLastReceipt] = useState<Record<string, string>>({}); // invoice -> payment id
  // receipts picker: an invoice may have several payments (instalments), and
  // each one is real evidence deserving its own printable receipt
  const [receiptsFor, setReceiptsFor] = useState<Invoice | null>(null);
  const [receiptList, setReceiptList] = useState<PaymentRow[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // the page is long: say it where the person is working, not only at the top
  const toast = useToast();
  useEffect(() => {
    if (notice) toast[notice.kind](notice.text);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [notice]);

  // fee setup
  const [categories, setCategories] = useState<Category[]>([]);
  const [structures, setStructures] = useState<Structure[]>([]);
  const [setupOpen, setSetupOpen] = useState(false);
  const [newCat, setNewCat] = useState("");
  const [newStruct, setNewStruct] = useState({ class_id: "", category_id: "", amount: "" });

  useEffect(() => {
    Promise.all([
      cachedGet<Term[]>("/api/academics/terms"),
      cachedGet<Arm[]>("/api/academics/arms"),
      cachedGet<Student[]>("/api/students"),
    ]).then(([t, a, s]) => {
      setTerms(t.data); setArms(a.data); setStudents(s.data);
      const current = t.data.find((x) => x.is_current);
      if (current) setTermId(current.id);
    }).catch(() => setNotice({ kind: "err", text: "Could not load lists. Open this page once while online so it can be used offline later." }));
  }, []);

  const nameOf = useMemo(() => {
    const m = new Map(students.map((s) => [s.id, `${s.first_name} ${s.last_name}`]));
    return (id: string) => m.get(id) ?? "Unknown";
  }, [students]);
  const admOf = useMemo(() => {
    const m = new Map(students.map((s) => [s.id, s.admission_number]));
    return (id: string) => m.get(id) ?? "";
  }, [students]);

  const load = useCallback(async () => {
    if (!termId) return;
    try {
      const [sum, invs, cats, structs] = await Promise.all([
        cachedGet<Summary>(`/api/fees/summary?term_id=${termId}`),
        cachedGet<Invoice[]>(`/api/fees/invoices?term_id=${termId}&items=false`),
        cachedGet<Category[]>("/api/fees/categories"),
        cachedGet<Structure[]>(`/api/fees/structures?term_id=${termId}`),
      ]);
      setSummary(sum.data);
      api<{ waiting: Approval[] }>("/api/approvals")
        .then((r) => setRequests(r.waiting.filter((a) => a.kind === "payment_cancel" || a.kind === "discount" || a.kind === "extra_time")))
        .catch(() => {});     // offline: nothing to show
      setInvoices([...invs.data].sort((a, b) => b.balance - a.balance));
      setCategories(cats.data);
      setStructures(structs.data);
      if (invs.stale) {
        setNotice({ kind: "ok", text: "You're offline — showing the last saved copy. Payments you record will sync automatically." });
      }
    } catch (e) {
      setNotice({
        kind: "err",
        text: e instanceof ApiError && e.status === 403
          ? "Fees are visible to the bursar and school admin only."
          : "Could not load fees data. Open this page once while online to use it offline.",
      });
    }
  }, [termId]);

  useEffect(() => { load(); }, [load]);

  // unique classes derived from arms (structures are per class, not per arm)
  const classes = useMemo(() => {
    const seen = new Map<string, string>();
    for (const a of arms as (Arm & { class_id?: string; class_name?: string })[]) {
      if (a.class_id && !seen.has(a.class_id)) seen.set(a.class_id, a.class_name || a.label);
    }
    return [...seen.entries()].map(([id, name]) => ({ id, name }));
  }, [arms]);

  const catName = useMemo(() => {
    const m = new Map(categories.map((c) => [c.id, c.name]));
    return (id: string) => m.get(id) ?? "?";
  }, [categories]);
  const className = useMemo(() => {
    const m = new Map(classes.map((c) => [c.id, c.name]));
    return (id: string) => m.get(id) ?? "?";
  }, [classes]);

  async function addCategory() {
    if (!newCat.trim()) return;
    setBusy("cat"); setNotice(null);
    try {
      await api("/api/fees/categories", { method: "POST", body: JSON.stringify({ name: newCat.trim() }) });
      setNewCat("");
      await load();
    } catch { setNotice({ kind: "err", text: "Could not add the category." }); }
    finally { setBusy(null); }
  }

  async function updateFee(structureId: string, amount: number) {
    setBusy(`f-${structureId}`); setNotice(null);
    try {
      await api(`/api/fees/structures/${structureId}`, {
        method: "PATCH", body: JSON.stringify({ amount }),
      });
      setNotice({
        kind: "ok",
        text: "Fee updated. Existing invoices keep their old amount until you re-issue.",
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not update the fee." });
    } finally { setBusy(null); }
  }

  async function removeFee(structureId: string) {
    setBusy(`f-${structureId}`); setNotice(null);
    try {
      await api(`/api/fees/structures/${structureId}`, { method: "DELETE" });
      setNotice({ kind: "ok", text: "Fee removed. Re-issue to apply the new total to existing invoices." });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not remove the fee." }); }
    finally { setBusy(null); }
  }

  async function retireCategory(categoryId: string, name: string) {
    setBusy(`c-${categoryId}`); setNotice(null);
    try {
      const res = await api<{ structures_removed: number }>(
        `/api/fees/categories/${categoryId}`, { method: "DELETE" });
      setNotice({
        kind: "ok",
        text: `"${name}" retired${res.structures_removed ? ` (${res.structures_removed} class fee(s) removed)` : ""}. Existing invoices are unchanged.`,
      });
      await load();
    } catch { setNotice({ kind: "err", text: "Could not retire the category." }); }
    finally { setBusy(null); }
  }

  async function reissue(classId: string) {
    setBusy("reissue"); setNotice(null);
    try {
      const res = await api<{ new_total: number; updated: number; skipped_paid: number;
                             clamped_to_amount_paid: number; unchanged: number }>(
        "/api/fees/invoices/reissue", {
          method: "POST",
          body: JSON.stringify({ term_id: termId, class_id: classId }),
        });
      const bits = [`${res.updated} invoice(s) updated to ${ngn(res.new_total)}`];
      if (res.skipped_paid) bits.push(`${res.skipped_paid} already settled (left alone)`);
      if (res.clamped_to_amount_paid) bits.push(`${res.clamped_to_amount_paid} kept at the amount already paid`);
      setNotice({ kind: "ok", text: bits.join(" · ") + "." });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not re-issue." });
    } finally { setBusy(null); }
  }

  async function addStructure() {
    const amount = Number(newStruct.amount);
    if (!newStruct.class_id || !newStruct.category_id || Number.isNaN(amount) || amount <= 0) {
      setNotice({ kind: "err", text: "Pick a class and category, and enter a positive amount." });
      return;
    }
    setBusy("struct"); setNotice(null);
    try {
      await api("/api/fees/structures", {
        method: "POST",
        body: JSON.stringify({ class_id: newStruct.class_id, term_id: termId,
                               category_id: newStruct.category_id, amount }),
      });
      setNewStruct({ class_id: "", category_id: "", amount: "" });
      setNotice({ kind: "ok", text: "Fee added. Repeat for other categories, then generate invoices." });
      await load();
    } catch (e) {
      setNotice({
        kind: "err",
        text: e instanceof ApiError && e.status === 409
          ? "That class already has a fee for this category this term."
          : "Could not add the fee.",
      });
    } finally { setBusy(null); }
  }

  async function generate() {
    if (!genArmId) return;
    setBusy("generate"); setNotice(null);
    try {
      const res = await api<{ created: number; skipped_already_invoiced: number; amount_per_student: number; on_scholarship: number }>(
        "/api/fees/invoices/generate",
        { method: "POST", body: JSON.stringify({ arm_id: genArmId, term_id: termId }) },
      );
      setNotice({
        kind: "ok",
        text: `Generated ${res.created} invoice${res.created === 1 ? "" : "s"} at ${ngn(res.amount_per_student)} each` +
          (res.on_scholarship ? `, ${res.on_scholarship} reduced by a scholarship` : "") +
          (res.skipped_already_invoiced ? ` (${res.skipped_already_invoiced} already invoiced).` : "."),
      });
      await load();
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Invoice generation failed.";
      if (msg.includes("no fee structure")) setSetupOpen(true);
      setNotice({
        kind: "err",
        text: msg.includes("no fee structure")
          ? "No fees set for this class and term yet — add them in Fee setup above, then try again."
          : msg,
      });
    } finally { setBusy(null); }
  }

  function openPay(inv: Invoice) {
    setPayOpen(inv.id); setDiscounting(null); setExtending(null);
    setPay({ amount: String(inv.balance > 0 ? inv.balance : ""), method: "cash", reference: "", paidAt: localToday(), note: "" });
    setNotice(null);
  }

  async function recordPayment(inv: Invoice, answers: { allow_credit?: boolean; shared_reference?: boolean } = {}) {
    const amount = Number(pay.amount);
    if (!pay.reference.trim() || Number.isNaN(amount) || amount <= 0) {
      setNotice({ kind: "err", text: "Enter a positive amount and a reference (e.g. teller or transfer number)." });
      return;
    }
    const reference = pay.reference.trim();
    const today = localToday();
    if (!pay.paidAt || pay.paidAt > today) {
      setNotice({ kind: "err", text: "Choose the day the money was received. It cannot be in the future." });
      return;
    }
    if (isLate(pay.paidAt) && !pay.note.trim()) {
      setNotice({ kind: "err", text: "This payment is more than 7 days old. Say why it is being entered late." });
      return;
    }
    // asked here as well as on the server, so it also works offline
    const extra = Math.round((amount - Math.max(inv.balance, 0)) * 100) / 100;
    if (extra > 0 && !answers.allow_credit) {
      if (!confirm(`${ngn(amount)} is ${ngn(extra)} more than ${nameOf(inv.student_id)} owes on this bill (${ngn(Math.max(inv.balance, 0))}).\n\nPress OK only if the parent really paid this much. The extra ${ngn(extra)} is kept as credit and used on the student's other bills.`)) return;
      answers = { ...answers, allow_credit: true };
    }
    setBusy(inv.id); setNotice(null);
    try {
      // the reference is the server's idempotency key and the outbox replays the
      // same body, so a queued payment can never post twice — safe to record offline
      const r = await queuedPost<{ payment_id: string; duplicate: boolean; credit?: number; credit_moved?: number; invoice: Invoice }>(
        "/api/fees/payments",
        { invoice_id: inv.id, method: pay.method, reference, amount,
          paid_at: pay.paidAt, entered_on: today, note: pay.note.trim() || null, ...answers },
        `Payment — ${nameOf(inv.student_id)}, ${inv.invoice_number}, ${ngn(amount)}`,
      );
      if (r.queued) {
        // optimistically reduce the balance locally and in the cache so the
        // bursar sees it reflected, and keep the printed/receipt step for later
        const newPaid = inv.paid + amount;
        const newBalance = inv.balance - amount;
        const next: Invoice = {
          ...inv, paid: newPaid, balance: newBalance,
          overdue: Math.max(0, (inv.overdue ?? 0) - amount),
          status: newBalance <= 0 ? "paid" : "part_paid",
        };
        setInvoices((prev) => prev.map((x) => (x.id === inv.id ? next : x))
                                   .sort((a, b) => b.balance - a.balance));
        void putCache(
          `/api/fees/invoices?term_id=${termId}&items=false`,
          invoices.map((x) => (x.id === inv.id ? next : x)),
        );
        setNotice({ kind: "ok", text: "Payment saved on this device — it will sync automatically when you're back online. Print the receipt once it has synced." });
        setPayOpen(null);
        return;
      }
      const res = r.result!;
      setLastReceipt((prev) => ({ ...prev, [inv.id]: res.payment_id }));
      setNotice({
        kind: "ok",
        text: res.duplicate
          ? "That reference was already recorded — money counted once. Receipt available."
          : res.credit
            ? `Payment recorded. ${ngn(res.credit)} is kept as credit` +
              (res.credit_moved ? `; ${ngn(res.credit_moved)} of it paid another bill.` : ".")
            : `Payment recorded. New balance: ${ngn(res.invoice.balance)}.`,
      });
      setPayOpen(null);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.code === "shared_reference" && confirm(
        `${e.message}\n\nDid one transfer pay for both children? Press OK to use it for ${nameOf(inv.student_id)} as well.`)) {
        await recordPayment(inv, { ...answers, shared_reference: true });
        return;
      }
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Payment failed." });
    } finally { setBusy(null); }
  }

  async function backfillBreakdown() {
    if (!termId) return;
    setBusy("backfill"); setNotice(null);
    try {
      const preview = await api<{
        invoices_seen: number; breakdown_added: number;
        already_had_breakdown: number;
        left_alone: { invoice_number: string; billed: number; structures_total: number; reason: string }[];
      }>(`/api/fees/invoices/backfill-items?term_id=${termId}&commit=false`, { method: "POST" });

      if (preview.breakdown_added === 0) {
        setNotice({
          kind: "err",
          text: preview.already_had_breakdown === preview.invoices_seen
            ? "Every invoice already shows its breakdown."
            : `No invoice could be matched safely. ${preview.left_alone[0]?.reason ?? ""}`,
        });
        return;
      }

      const skipped = preview.left_alone.length;
      if (!confirm(
        `Add the fee breakdown to ${preview.breakdown_added} invoice(s) for this term?\n\n` +
        (skipped
          ? `${skipped} invoice(s) will be LEFT ALONE because the fee structure has changed since they were issued — inventing a breakdown that contradicts what a parent paid would be wrong.\n\n`
          : "") +
        `Nothing about the amounts billed or paid changes — this only records what the total was made up of.`
      )) return;

      const done = await api<{ breakdown_added: number }>(
        `/api/fees/invoices/backfill-items?term_id=${termId}&commit=true`, { method: "POST" });
      setNotice({
        kind: "ok",
        text: `Breakdown added to ${done.breakdown_added} invoice(s). Their receipts now show what the fees are for.`,
      });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not add the breakdown." });
    } finally { setBusy(null); }
  }

  async function downloadDayReceipts() {
    if (!recon || recon.count === 0) return;
    // One zip beats a dozen browser tabs: it files, prints in order, and
    // survives an audit.
    setBusy("zip"); setNotice(null);
    try {
      await downloadFile(`/api/fees/receipts.zip?date=${reconDate}`,
                         `receipts-${reconDate}.zip`);
      setNotice({ kind: "ok", text: `${dayReceipts} receipt${dayReceipts === 1 ? "" : "s"} downloaded as a zip.` });
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not build the receipts zip." });
    } finally { setBusy(null); }
  }

  async function downloadInvoiceReceipts(inv: Invoice) {
    setBusy(`zip-${inv.id}`); setNotice(null);
    try {
      await downloadFile(`/api/fees/receipts.zip?invoice_id=${inv.id}`,
                         `receipts-${inv.invoice_number}.zip`);
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not build the zip." });
    } finally { setBusy(null); }
  }

  /** Cancelling and discounts wait for a second person. */
  async function ask(kind: Kind, id: string, reason: string, amount?: number, dates?: AskedDate[]) {
    setBusy(`x-${id}`); setNotice(null);
    try {
      await askApproval(kind, id, reason, amount, dates);
      setNotice({ kind: "ok", text: SENT });
      setCancelling(null); setDiscounting(null); setExtending(null);
      if (receiptsFor) setReceiptList(await api<PaymentRow[]>(`/api/fees/invoices/${receiptsFor.id}/payments`));
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: failure(e) });
    } finally { setBusy(null); }
  }

  async function openReceipts(inv: Invoice) {
    setReceiptsFor(inv);
    setReceiptList(null);
    setCancelling(null);
    setNotice(null);
    try {
      const rows = await api<PaymentRow[]>(`/api/fees/invoices/${inv.id}/payments`);
      setReceiptList(rows);
      setTimeout(() => document.getElementById("payments-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not load the receipts." });
      setReceiptsFor(null);
    }
  }

  async function receipt(invoiceId: string) {
    const pid = lastReceipt[invoiceId];
    if (!pid) return;
    setBusy(`r-${invoiceId}`);
    try { await openPdf(`/api/fees/payments/${pid}/receipt`); }
    catch { setNotice({ kind: "err", text: "Could not open the receipt." }); }
    finally { setBusy(null); }
  }

  // long lists, 50 at a time
  const [find, setFind] = useState("");
  const [show, setShow] = useState<"all" | "owing" | "overdue" | "paid">("all");
  const found = useMemo(() => invoices.filter((i) =>
    (show === "all" || (show === "paid" ? i.balance <= 0 : show === "owing" ? i.balance > 0 : (i.overdue ?? 0) > 0)) &&
    matches(find, nameOf(i.student_id), admOf(i.student_id), i.invoice_number)), [invoices, find, show, nameOf, admOf]);
  const bills = usePages(found, `${termId}|${find}|${show}`);
  const debts = usePages(debtors?.debtors ?? [], debtors);
  const dayRows = usePages(recon?.payments ?? [], recon);

  const dayReceipts = recon?.payments.filter((p) => p.kind === "payment" && !p.cancelled).length ?? 0;

  const statusOf = summary?.by_status ?? {};

  const debtorQuery = useCallback(() => {
    const p = new URLSearchParams();
    if (debtorArm) p.set("arm_id", debtorArm);
    if (debtorTermScope === "current" && termId) p.set("term_id", termId);
    if (overdueOnly) p.set("overdue_only", "true");
    return p.toString();
  }, [debtorArm, debtorTermScope, termId, overdueOnly]);

  async function loadDebtors() {
    setBusy("debtors"); setNotice(null);
    try {
      setDebtors(await api<DebtorsResult>(`/api/fees/debtors?${debtorQuery()}`));
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not load the debtors list." });
    } finally { setBusy(null); }
  }

  async function downloadDebtors() {
    setBusy("debtors-xlsx"); setNotice(null);
    try {
      await downloadFile(`/api/fees/debtors.xlsx?${debtorQuery()}`, "debtors.xlsx");
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not build the Excel file." });
    } finally { setBusy(null); }
  }

  async function remindDebtors() {
    const scope = debtorArm === "left" ? "the students who left" : debtorArm ? "this class" : "all classes";
    if (!window.confirm(`Email a fees reminder to the parents of every ${overdueOnly ? "overdue " : ""}debtor in ${scope}? Parents without an email on file are skipped.`)) return;
    setBusy("debtors-remind"); setNotice(null);
    try {
      const r = await api<{ sent: number; skipped_no_email: number; note: string }>(
        `/api/fees/debtors/remind`, {
          method: "POST",
          body: JSON.stringify({
            arm_id: debtorArm || null, overdue_only: overdueOnly,
            term_id: debtorTermScope === "current" && termId ? termId : null,
          }),
        });
      setNotice({ kind: r.sent > 0 ? "ok" : "err", text: r.note });
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not send reminders." });
    } finally { setBusy(null); }
  }

  async function loadRecon(day = reconDate) {
    setReconBusy(true);
    try {
      setRecon(await api<Recon>(`/api/fees/reconciliation?date=${day}`));
    } catch {
      setRecon(null);
    } finally { setReconBusy(false); }
  }

  return (
    <div className="space-y-5">
      <PageHeader icon={<NavIcon name="fees" className="h-5 w-5" />}
        title="Fees"
        subtitle={canEdit === false
          ? "What was billed, what has come in and who still owes. You can look but not change anything."
          : "Bill a class, record payments as they come in, and see where the term stands."} />

      {/* ---- Fee setup (categories + per-class amounts for this term) ---- */}
      <section className="rounded-lg border border-line bg-card">
        <button onClick={() => setSetupOpen(!setupOpen)}
                className="w-full flex items-center justify-between px-4 py-3 text-sm font-medium">
          <span>
            Fee setup
            <span className="ml-2 font-normal text-ink-soft">
              {categories.length} categor{categories.length === 1 ? "y" : "ies"} ·{" "}
              {structures.length} fee{structures.length === 1 ? "" : "s"} this term
            </span>
          </span>
          <span aria-hidden className="text-ink-soft">{setupOpen ? "▴" : "▾"}</span>
        </button>

        {setupOpen && (
          <div className="border-t border-line px-4 py-4 space-y-4">
            {canEdit && <p className="text-xs text-ink-soft">
              Invoices are the sum of a class&apos;s fees for the term. Add categories
              once (School Fees, Exam Fees…), then set each class&apos;s amount below —
              after that, Generate invoices will work.
            </p>}

            {/* categories */}
            <div className="flex flex-wrap items-center gap-2">
              {categories.map((c) => (
                <span key={c.id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-paper px-3 py-1 text-xs">
                  {c.name}
                  {isAdmin && <button
                    onClick={() => {
                      if (confirm(`Retire "${c.name}"? Fees under it are removed from future invoices. Existing invoices are not changed.`))
                        retireCategory(c.id, c.name);
                    }}
                    disabled={busy !== null}
                    aria-label={`Retire ${c.name}`}
                    className="text-ink-soft hover:text-sanction disabled:opacity-40"
                  >
                    ×
                  </button>}
                </span>
              ))}
              {canEdit && <>
              <input value={newCat} onChange={(e) => setNewCat(e.target.value)}
                     onKeyDown={(e) => e.key === "Enter" && addCategory()}
                     placeholder="New category, e.g. PTA levy"
                     className="rounded border border-line px-2 py-1.5 text-xs w-60 max-w-full" />
              <button onClick={addCategory} disabled={busy !== null || !newCat.trim()}
                      className="btn-secondary btn-sm">
                {busy === "cat" ? "Adding…" : "Add category"}
              </button>
              </>}
            </div>

            {/* structures for this term */}
            {structures.length > 0 && (
              <div className="overflow-x-auto max-w-2xl">
              <table className="table-premium w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-ink-soft">
                    <th className="pr-6 py-1 font-medium">Class</th>
                    <th className="pr-6 py-1 font-medium">Category</th>
                    <th className="py-1 font-medium text-right">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {structures.map((s) => (
                    <tr key={s.id}>
                      <td className="pr-6 py-1">{className(s.class_id)}</td>
                      <td className="pr-6 py-1">{catName(s.category_id)}</td>
                      <td className="py-1 text-right tabular">
                        {!isAdmin ? ngn(s.amount) : <input
                          type="text"
                          inputMode="decimal"
                          defaultValue={s.amount}
                          disabled={busy !== null}
                          onBlur={(e) => {
                            const v = Number(e.target.value);
                            if (!Number.isNaN(v) && v > 0 && v !== s.amount) updateFee(s.id, v);
                            else e.target.value = String(s.amount);
                          }}
                          className="w-24 sm:w-28 rounded border border-line px-2 py-1 text-sm text-right tabular"
                        />}
                      </td>
                      <td className="py-1 pl-3 text-right">
                        {isAdmin && <button
                          onClick={() => {
                            if (confirm(`Remove ${catName(s.category_id)} from ${className(s.class_id)}? Existing invoices are not changed.`))
                              removeFee(s.id);
                          }}
                          disabled={busy !== null}
                          className="text-xs text-ink-soft underline underline-offset-2 hover:text-sanction disabled:opacity-40"
                        >
                          Remove
                        </button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}

            {isAdmin && structures.length > 0 && (
              <div className="rounded-md border border-brass bg-brass/10 p-3 space-y-2">
                <p className="text-xs">
                  <b>Changed a fee?</b> Existing invoices keep the amount they were
                  issued with — nobody&apos;s debt changes behind their back. To apply
                  the new total to bills already issued, re-issue the class. Settled
                  invoices are left alone, and no invoice is ever reduced below what a
                  parent has already paid.
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  {classes.map((c) => (
                    <button key={c.id} onClick={() => {
                              if (confirm(`Re-issue ${c.name} invoices at the current fee total?`))
                                reissue(c.id);
                            }}
                            disabled={busy !== null || !termId}
                            className="btn-secondary btn-sm">
                      {busy === "reissue" ? "Re-issuing…" : `Re-issue ${c.name}`}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {canEdit && <div className="flex flex-wrap items-end gap-3">
              <label className="block">
                <span className="block text-xs text-ink-soft mb-1">Class</span>
                <select value={newStruct.class_id}
                        onChange={(e) => setNewStruct({ ...newStruct, class_id: e.target.value })}
                        className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                  <option value="">Select…</option>
                  {classes.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="block text-xs text-ink-soft mb-1">Category</span>
                <select value={newStruct.category_id}
                        onChange={(e) => setNewStruct({ ...newStruct, category_id: e.target.value })}
                        className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                  <option value="">Select…</option>
                  {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="block text-xs text-ink-soft mb-1">Amount (NGN)</span>
                <input inputMode="decimal" value={newStruct.amount}
                       onChange={(e) => setNewStruct({ ...newStruct, amount: e.target.value })}
                       className="w-32 rounded border border-line px-2 py-1.5 text-sm tabular" />
              </label>
              <button onClick={addStructure} disabled={busy !== null || !termId}
                      className="btn-primary">
                {busy === "struct" ? "Adding…" : "Add fee for class"}
              </button>
            </div>}
          </div>
        )}
      </section>

      <div className="card bg-card border border-line rounded-xl p-4 sm:p-5 flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="block text-sm font-medium text-ink mb-1.5">Term</span>
          <select value={termId} onChange={(e) => setTermId(e.target.value)}
                  className="rounded-lg border border-line bg-white px-3 py-2.5 text-sm">
            <option value="">Select term…</option>
            {terms.map((t) => (
              <option key={t.id} value={t.id}>{t.name} term · {t.session}</option>
            ))}
          </select>
        </label>
        {canEdit && <>
        <label className="block">
          <span className="block text-sm font-medium text-ink mb-1.5">Generate invoices for</span>
          <select value={genArmId} onChange={(e) => setGenArmId(e.target.value)}
                  className="rounded-lg border border-line bg-white px-3 py-2.5 text-sm">
            <option value="">Select class…</option>
            {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
        </label>
        <button onClick={generate} disabled={!termId || !genArmId || busy !== null}
                className="btn-primary">
          {busy === "generate" ? "Generating…" : "Generate invoices"}
        </button>
        {isAdmin && <button onClick={backfillBreakdown} disabled={!termId || busy !== null}
                title="Invoices issued before Fiyox stored the breakdown show only a total on their receipts. This records what that total was made up of, without changing any amount."
                className="rounded-md border border-line px-4 py-2 text-sm font-medium hover:border-ink disabled:opacity-40">
          {busy === "backfill" ? "Checking…" : "Add breakdown to old invoices"}
        </button>}
        </>}
        {notice && (
          <span role="status"
                className={`text-sm ${notice.kind === "ok" ? "text-ledger" : "text-sanction"}`}>
            {notice.text}
          </span>
        )}
      </div>

      {termId && <FeeDates termId={termId} canSet={isAdmin === true} onSaved={() => { load(); if (debtors) loadDebtors(); }} />}

      {requests.length > 0 && (
        <p className="rounded-lg border border-brass bg-brass/10 px-4 py-3 text-sm">
          {requests.length === 1 ? "1 request on these bills is" : `${requests.length} requests on these bills are`} waiting for approval.{" "}
          <Link href="/dashboard/approvals" className="font-medium underline underline-offset-2">Open Approvals</Link>
        </p>
      )}

      {summary && (
        <div className="space-y-3 fiyox-rise">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            <Kpi label="Expected" value={ngn(summary.expected)} accent={C.ink} />
            <Kpi label="Collected" value={ngn(summary.collected)}
                 hint={`${summary.collection_rate}% of expected`} accent={C.ledger} />
            <Kpi label="Outstanding" value={ngn(summary.outstanding)}
                 hint={`${summary.debtors.length} debtor${summary.debtors.length === 1 ? "" : "s"}`}
                 accent={summary.outstanding > 0 ? C.sanction : C.ledger} />
            <Kpi label="Invoices" value={summary.invoices.toLocaleString()}
                 hint={`${statusOf["paid"] ?? 0} paid · ${statusOf["part_paid"] ?? 0} part · ${statusOf["unpaid"] ?? 0} unpaid`}
                 accent={C.inkSoft} />
          </div>
          {summary.expected > 0 && (
            <div className="grid md:grid-cols-3 gap-3">
              <div className="bg-card border border-line rounded-xl p-5 grid place-items-center">
                <ProgressRing value={summary.collection_rate} sub="collected" label="of expected fees"
                              color={summary.collection_rate >= 70 ? C.ledger : C.brass} />
              </div>
              <div className="bg-card border border-line rounded-xl p-5 md:col-span-2">
                <p className="text-xs text-ink-soft mb-3 uppercase tracking-wide">Collected vs outstanding</p>
                <Donut centerSub="expected" data={[
                  { label: "Collected", value: summary.collected, color: C.ledger },
                  { label: "Outstanding", value: summary.outstanding, color: C.sanction },
                ]} />
              </div>
            </div>
          )}
        </div>
      )}

      {termId && invoices.length === 0 && (
        <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-6 max-w-xl">
          No invoices for this term yet.{canEdit && " Set up fee categories and structures, then generate invoices for a class."}
        </p>
      )}

      {invoices.length > 0 && (
        <div id="bills" className="space-y-2 scroll-mt-24">
        <div className="flex flex-wrap items-center gap-2">
          <input type="search" aria-label="Find a bill" value={find} onChange={(e) => setFind(e.target.value)}
                 placeholder="Name, admission or bill number" className="w-full sm:w-72 rounded-md border border-line bg-white px-3 py-2 text-sm" />
          {([["all", "All"], ["owing", "Owing"], ["overdue", "Overdue"], ["paid", "Paid"]] as const).map(([k, label]) => (
            <button key={k} onClick={() => setShow(k)} aria-pressed={show === k}
                    className={`rounded-full border px-3 py-1 text-sm ${show === k ? "border-ink bg-ink text-white" : "border-line bg-card hover:bg-paper"}`}>{label}</button>
          ))}
        </div>
        {found.length === 0 && <p className="rounded-lg border border-dashed border-line p-6 text-sm text-ink-soft">No bill matches. Change the search or choose All.</p>}
        {found.length > 0 && <div className="overflow-x-auto rounded-lg border border-line bg-card">
          <table className="table-premium w-full min-w-full text-sm">
            <thead>
              <tr className="bg-ink text-white text-left">
                <th className="px-3 py-2 font-medium">Student</th>
                <th className="px-3 py-2 font-medium">Invoice</th>
                <th className="px-3 py-2 font-medium text-right">Amount</th>
                <th className="px-3 py-2 font-medium text-right">Paid</th>
                <th className="px-3 py-2 font-medium text-right">Balance</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {bills.shown.map((inv, i) => (
                <FragmentRow key={inv.id} zebra={i % 2 === 1}>
                  <tr className={i % 2 ? "bg-paper" : "bg-card"}>
                    <td className="px-3 py-2 min-w-[9rem] leading-snug">
                      {nameOf(inv.student_id)}
                      <span className="block tabular text-xs text-ink-soft whitespace-nowrap">{admOf(inv.student_id)}</span>
                    </td>
                    <td className="px-3 py-2 tabular whitespace-nowrap">{inv.invoice_number}</td>
                    <td className="px-3 py-2 text-right tabular">{ngn(inv.amount)}
                      {inv.discount > 0 && <span className="block text-xs text-ink-soft">{inv.scholarship ? "scholarship" : "less"} {ngn(inv.discount)}</span>}</td>
                    <td className="px-3 py-2 text-right tabular">{ngn(inv.paid)}</td>
                    <td className={`px-3 py-2 text-right tabular font-medium ${inv.balance > 0 ? "text-sanction" : "text-ledger"}`}>
                      {inv.balance < 0 ? <>{ngn(-inv.balance)}<span className="block text-xs font-normal">in credit</span></> : ngn(inv.balance)}
                    </td>
                    <td className="px-3 py-2">
                      <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                        inv.status === "paid" ? "bg-ledger/10 text-ledger"
                          : inv.status === "part_paid" ? "bg-brass/15 text-ink"
                          : "bg-sanction/10 text-sanction"}`}>
                        {inv.status.replace("_", " ")}
                      </span>
                      {(inv.overdue ?? 0) > 0
                        ? <span className="mt-1 block text-xs text-sanction min-w-[8rem]"><b className="tabular">{ngn(inv.overdue!)}</b> overdue by {inv.days_overdue} day{inv.days_overdue === 1 ? "" : "s"}</span>
                        : inv.next_due && <span className="mt-1 block text-xs text-ink-soft min-w-[8rem]"><span className="tabular">{ngn(inv.next_amount!)}</span> due by {nice(inv.next_due)}</span>}
                      {inv.dates_from === "agreement" && inv.balance > 0 && <span className="block text-xs text-brass-ink">Extra time given</span>}
                    </td>
                    <td className="px-3 py-2 text-right whitespace-nowrap">
                      <div className="flex flex-col items-end gap-0.5">
                      {canEdit && inv.balance > 0 && (
                        <button onClick={() => openPay(inv)} disabled={busy !== null}
                                className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                          Record payment
                        </button>
                      )}
                      {canEdit && (
                        <button onClick={() => { setPayOpen(null); setExtending(null); setDiscounting(discounting === inv.id ? null : inv.id); }}
                                disabled={busy !== null}
                                className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                          Discount
                        </button>
                      )}
                      {canEdit && inv.balance > 0 && (
                        <button onClick={() => { setPayOpen(null); setDiscounting(null); setExtending(extending === inv.id ? null : inv.id); }}
                                disabled={busy !== null}
                                className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                          Extra time
                        </button>
                      )}
                      {(inv.paid > 0 || receiptsFor?.id === inv.id) && (
                        <button onClick={() => openReceipts(inv)} disabled={busy !== null}
                                title="See every payment on this bill, print receipts or correct a mistake"
                                className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50">
                          Payments
                        </button>
                      )}
                      </div>
                    </td>
                  </tr>
                  {discounting === inv.id && (
                    <tr className={i % 2 ? "bg-paper" : "bg-card"}>
                      <td colSpan={7} className="px-3 pb-3">
                        <div className="sticky left-3 max-w-[calc(100vw-4rem)]">
                        <DiscountForm billed={inv.amount} current={inv.discount} busy={busy !== null}
                                      onClose={() => setDiscounting(null)}
                                      onSubmit={(amount, reason) => ask("discount", inv.id, reason, amount)} />
                        </div>
                      </td>
                    </tr>
                  )}
                  {extending === inv.id && (
                    <tr className={i % 2 ? "bg-paper" : "bg-card"}>
                      <td colSpan={7} className="px-3 pb-3">
                        <div className="sticky left-3 max-w-[calc(100vw-4rem)]">
                        <ExtraTimeForm balance={inv.balance} hasExtra={inv.dates_from === "agreement"} busy={busy !== null}
                                       onClose={() => setExtending(null)}
                                       onSubmit={(dates, reason) => ask("extra_time", inv.id, reason, undefined, dates)} />
                        </div>
                      </td>
                    </tr>
                  )}
                  {payOpen === inv.id && (
                    <tr className={i % 2 ? "bg-paper" : "bg-card"}>
                      <td colSpan={7} className="px-3 pb-3">
                        <div className="sticky left-3 max-w-[calc(100vw-4rem)]">
                        <div className="flex flex-wrap items-end gap-3 rounded-md border border-line bg-white p-3">
                          <label className="block">
                            <span className="block text-xs text-ink-soft mb-1">Amount (NGN)</span>
                            <input inputMode="decimal" value={pay.amount}
                                   onChange={(e) => setPay({ ...pay, amount: e.target.value })}
                                   className="w-32 rounded border border-line px-2 py-1.5 text-sm tabular" />
                          </label>
                          <label className="block">
                            <span className="block text-xs text-ink-soft mb-1">Method</span>
                            <select value={pay.method}
                                    onChange={(e) => setPay({ ...pay, method: e.target.value })}
                                    className="rounded border border-line px-2 py-1.5 text-sm bg-white">
                              {METHODS.map((m) => <option key={m} value={m}>{m}</option>)}
                            </select>
                          </label>
                          <label className="block grow max-w-xs">
                            <span className="block text-xs text-ink-soft mb-1">Reference (teller / transfer no.)</span>
                            <input value={pay.reference}
                                   onChange={(e) => setPay({ ...pay, reference: e.target.value })}
                                   className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                          </label>
                          <label className="block">
                            <span className="block text-xs text-ink-soft mb-1">Date received</span>
                            <input type="date" value={pay.paidAt} max={localToday()}
                                   onChange={(e) => setPay({ ...pay, paidAt: e.target.value })}
                                   className="rounded border border-line px-2 py-1.5 text-sm bg-white" />
                          </label>
                          {pay.paidAt && isLate(pay.paidAt) && (
                            <label className="block grow max-w-sm">
                              <span className="block text-xs text-ink-soft mb-1">Why is it entered late?</span>
                              <input value={pay.note} maxLength={300}
                                     onChange={(e) => setPay({ ...pay, note: e.target.value })}
                                     placeholder="e.g. teller found in the file"
                                     className="w-full rounded border border-line px-2 py-1.5 text-sm" />
                            </label>
                          )}
                          <button onClick={() => recordPayment(inv)} disabled={busy !== null}
                                  className="btn-primary">
                            {busy === inv.id ? "Saving…" : "Save payment"}
                          </button>
                          <button onClick={() => setPayOpen(null)} disabled={busy !== null}
                                  className="text-sm text-ink-soft underline underline-offset-2">
                            Cancel
                          </button>
                        </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </FragmentRow>
              ))}
            </tbody>
          </table>
        </div>}
        <Pager {...bills.pager} label="bills" top="bills" />
        </div>
      )}
      {/* every payment on one bill: receipts, and putting mistakes right */}
      {receiptsFor && (
        <section id="payments-panel" className="rounded-lg border border-brass bg-brass/10 p-4 space-y-3 max-w-3xl">
          <div className="flex items-baseline justify-between gap-2">
            <p className="text-sm font-medium">
              Payments for {nameOf(receiptsFor.student_id)}
              <span className="ml-2 font-normal text-xs text-ink-soft">{receiptsFor.invoice_number}</span>
            </p>
            <button onClick={() => { setReceiptsFor(null); setReceiptList(null); setCancelling(null); }}
                    className="text-xs text-ink-soft underline underline-offset-2">Close</button>
          </div>

          {receiptList === null && <p className="text-sm text-ink-soft">Loading…</p>}
          {receiptList && receiptList.length === 0 && (
            <p className="text-sm text-ink-soft">No payments recorded on this invoice yet.</p>
          )}
          {receiptList && receiptList.length > 0 && (
            <>
              {receiptList.filter((p) => p.kind === "payment" && !p.cancelled).length > 1 && (
                <button onClick={() => downloadInvoiceReceipts(receiptsFor)} disabled={busy !== null}
                        className="rounded-md border border-line bg-white px-3 py-1.5 text-xs font-medium hover:border-ink disabled:opacity-40">
                  {busy === `zip-${receiptsFor.id}` ? "Preparing…" : "Download all receipts (.zip)"}
                </button>
              )}
              <ul className="space-y-1">
                {receiptList.map((p) => {
                  const label = entryLabel(p);
                  const standing = p.kind === "payment" && !p.cancelled;
                  return (
                    <li key={p.payment_id} className="rounded border border-line bg-white px-3 py-2 text-sm space-y-2">
                      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
                        <div className="min-w-0">
                          <p>
                            <b className={`tabular ${p.cancelled ? "line-through text-ink-soft" : ""}`}>{ngn(p.amount)}</b>
                            {label
                              ? <span className="ml-2 text-xs text-ink-soft">{label}</span>
                              : <><span className="ml-2 text-xs font-medium whitespace-nowrap">{p.receipt_number}</span>
                                  <span className="ml-2 text-xs text-ink-soft uppercase">{p.method}</span>
                                  <span className="ml-2 text-xs text-ink-soft font-mono break-all">{p.reference}</span></>}
                            {p.cancelled && <span className="ml-2 rounded-full bg-sanction/10 px-2 py-0.5 text-xs font-medium text-sanction">Cancelled</span>}
                          </p>
                          <p className="text-xs text-ink-soft">
                            {p.paid_at}{p.entered_on !== p.paid_at && ` (entered ${p.entered_on})`}, by {p.recorded_by}
                          </p>
                          {p.cancelled && <p className="text-xs text-sanction">{p.cancelled.by}, {p.cancelled.on}: {p.cancel_reason}</p>}
                          {!p.cancelled && p.note && <p className="text-xs text-ink-soft">{p.note}</p>}
                          {p.cancel_request && <p className="text-xs text-brass-ink">Waiting for approval: {p.cancel_request.by} asked to cancel it. {p.cancel_request.reason}</p>}
                        </div>
                        <div className="flex flex-wrap gap-x-3 gap-y-1">
                          {p.kind === "payment" && <>
                            <button onClick={() => openPdf(`/api/fees/payments/${p.payment_id}/receipt`)}
                                    className="text-xs text-ink underline underline-offset-2 hover:text-ink-soft">View receipt</button>
                            <button onClick={() => downloadFile(`/api/fees/payments/${p.payment_id}/receipt?download=true`, `receipt_${p.reference}.pdf`)}
                                    className="text-xs text-ink underline underline-offset-2 hover:text-ink-soft">Download</button>
                          </>}
                          {canEdit && standing && !p.cancel_request && p.recorded_by !== "system (online payment)" && cancelling !== p.payment_id && (
                            <button onClick={() => setCancelling(p.payment_id)} disabled={busy !== null}
                                    className="text-xs text-sanction underline underline-offset-2">
                              Ask to cancel
                            </button>
                          )}
                        </div>
                      </div>
                      {cancelling === p.payment_id && (
                        <ReasonForm title={`Cancel this payment of ${ngn(p.amount)}?`}
                                    action="Ask for approval"
                                    busy={busy !== null} onClose={() => setCancelling(null)}
                                    onSubmit={(reason) => ask("payment_cancel", p.payment_id, reason)} />
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </section>
      )}

      {/* debtors: who owes, how much, how long */}
      <section className="rounded-lg border border-line bg-card p-4 space-y-3">
        <div>
          <h2 className="text-sm font-medium">Fee debtors</h2>
          <p className="text-xs text-ink-soft mt-0.5">
            Every student with an outstanding balance, most owed first. Balances
            are summed live across terms — issued receipts never change.
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-2">
          <label className="block">
            <span className="block text-sm font-medium text-ink mb-1.5">Class</span>
            <select value={debtorArm} onChange={(e) => setDebtorArm(e.target.value)}
                    className="rounded border border-line px-2 py-1.5 text-sm">
              <option value="">All classes</option>
              <option value="left">Students who left</option>
              {arms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
            </select>
          </label>
          <label className="block">
            <span className="block text-sm font-medium text-ink mb-1.5">Scope</span>
            <select value={debtorTermScope}
                    onChange={(e) => setDebtorTermScope(e.target.value as "all" | "current")}
                    className="rounded border border-line px-2 py-1.5 text-sm">
              <option value="all">All terms</option>
              <option value="current">Selected term only</option>
            </select>
          </label>
          <label className="flex items-center gap-2 py-2 pr-2 text-sm">
            <input type="checkbox" checked={overdueOnly} onChange={(e) => { setOverdueOnly(e.target.checked); setDebtors(null); }} className="h-4 w-4" />
            Overdue only
          </label>
          <button onClick={() => loadDebtors()} disabled={busy !== null}
                  className="btn-secondary">
            {busy === "debtors" ? "Loading…" : "Show debtors"}
          </button>
          {debtors && debtors.count > 0 && (
            <button onClick={downloadDebtors} disabled={busy !== null}
                    className="rounded-md border border-line px-4 py-2 text-sm font-medium hover:border-ink disabled:opacity-40">
              {busy === "debtors-xlsx" ? "Preparing…" : "Download Excel"}
            </button>
          )}
          {canEdit && debtors && debtors.count > 0 && (
            <button onClick={remindDebtors} disabled={busy !== null}
                    className="rounded-md bg-ledger text-white px-4 py-2 text-sm font-medium hover:opacity-90 disabled:opacity-40">
              {busy === "debtors-remind" ? "Sending…" : "Email reminders"}
            </button>
          )}
          {debtors && (
            <span className="text-sm text-ink-soft pb-2">
              {debtors.count} debtor{debtors.count === 1 ? "" : "s"}, owing{" "}
              <b className="tabular text-sanction">{ngn(debtors.total_outstanding)}</b>
            </span>
          )}
        </div>

        {debtors && debtors.count === 0 && (
          <p className="text-sm text-ledger">{overdueOnly ? "Nobody is overdue for this selection." : "No outstanding fees for this selection — everyone is paid up."}</p>
        )}

        {debtors && debtors.count > 0 && (
          <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-px overflow-hidden rounded-lg border border-line bg-line">
            {AGE_BANDS.map((b) => (
              <div key={b.key} className="bg-card px-3 py-2">
                <dt className="text-xs text-ink-soft">{b.label}</dt>
                <dd className={`text-sm font-semibold tabular break-words ${b.late && debtors.ages[b.key] > 0 ? "text-sanction" : ""}`}>{short(debtors.ages[b.key])}</dd>
              </div>
            ))}
          </dl>
        )}

        {debtors && <Pager {...debts.pager} label="debtors" />}
        {debtors && debtors.count > 0 && (
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="table-premium min-w-[720px] w-full text-sm">
              <thead>
                <tr className="bg-ink text-white text-left">
                  <th className="px-3 py-2 font-medium">Student</th>
                  <th className="px-3 py-2 font-medium">Class</th>
                  <th className="px-3 py-2 font-medium">Guardian</th>
                  <th className="px-3 py-2 font-medium text-right">Terms</th>
                  <th className="px-3 py-2 font-medium text-right">Overdue</th>
                  <th className="px-3 py-2 font-medium text-right">Outstanding</th>
                </tr>
              </thead>
              <tbody>
                {debts.shown.map((d, i) => (
                  <tr key={d.student_id} className={i % 2 ? "bg-paper/50" : ""}>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {d.name}<span className="block text-xs tabular text-ink-soft">{d.admission_number}</span>
                      {d.left && <span className="block text-xs text-brass-ink">Left{d.left_on && ` on ${nice(d.left_on)}`}</span>}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">{d.class}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{d.guardian_name || "—"}
                      {d.guardian_phone && <a href={`tel:${d.guardian_phone}`} className="block text-xs tabular text-ink-soft underline underline-offset-2">{d.guardian_phone}</a>}</td>
                    <td className="px-3 py-2 text-right tabular">{d.terms_owing}</td>
                    <td className="px-3 py-2 text-right tabular">
                      {d.overdue > 0 ? <>
                        <span className="font-medium text-sanction">{ngn(d.overdue)}</span>
                        <span className="block text-xs text-ink-soft whitespace-nowrap">{d.days_overdue} day{d.days_overdue === 1 ? "" : "s"}</span>
                      </> : d.next_due ? <span className="text-xs text-ink-soft whitespace-nowrap">Next by {nice(d.next_due)}</span> : "—"}
                      {d.extra_time && <span className="block text-xs text-brass-ink whitespace-nowrap">Extra time given</span>}
                    </td>
                    <td className="px-3 py-2 text-right tabular font-medium text-sanction">
                      {ngn(d.outstanding)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <Scholarships students={students} canAsk={canEdit === true} decides={decides} onChanged={load} />

      <OnlinePayments canAct={canEdit === true} />

      {/* end-of-day reconciliation: paper vs system */}
      <section className="rounded-lg border border-line bg-card p-4 space-y-3">
        <div>
          <h2 className="text-sm font-medium">End-of-day reconciliation</h2>
          <p className="text-xs text-ink-soft">
            Count the cash drawer against this list. Every payment shows its
            reference (teller no.), who recorded it, and the method — so the
            paper ledger and Fiyox must agree line by line, not just in total.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="block">
            <span className="block text-xs text-ink-soft mb-1">Day</span>
            <input type="date" value={reconDate}
                   onChange={(e) => setReconDate(e.target.value)}
                   className="rounded border border-line px-2 py-1.5 text-sm bg-white" />
          </label>
          <button onClick={() => loadRecon()} disabled={reconBusy}
                  className="btn-secondary">
            {reconBusy ? "Loading…" : "Show the day"}
          </button>
          {recon && dayReceipts > 0 && (
            <button onClick={downloadDayReceipts} disabled={reconBusy || busy !== null}
                    title="Download every receipt for this date as one zip file"
                    className="rounded-md border border-line px-4 py-2 text-sm font-medium hover:border-ink disabled:opacity-40">
              {busy === "zip" ? "Preparing…" : `Download ${dayReceipts} receipt${dayReceipts === 1 ? "" : "s"} (.zip)`}
            </button>
          )}
          {recon && (
            <span className="text-sm text-ink-soft pb-2">
              {recon.count} {recon.count === 1 ? "entry" : "entries"} ·
              &nbsp;total <b className="tabular">{ngn(recon.grand_total)}</b>
            </span>
          )}
        </div>

        {recon && recon.count === 0 && (
          <p className="text-sm text-ink-soft">No payments recorded on {recon.date}.</p>
        )}

        {recon && recon.entered_under_other_dates.length > 0 && (
          <div className="rounded-md border border-brass bg-brass/10 p-3 text-sm space-y-1">
            <p className="font-medium">Typed in on this day, but dated another day</p>
            <ul className="text-xs space-y-0.5">
              {recon.entered_under_other_dates.map((p) => (
                <li key={p.payment_id} className="break-words">
                  <b className="tabular">{ngn(p.amount)}</b> {p.student}, {p.reference}, dated {p.paid_at}, by {p.recorded_by}{p.note ? `: ${p.note}` : ""}
                </li>
              ))}
            </ul>
          </div>
        )}

        {recon && recon.count > 0 && (
          <>
            <div className="flex flex-wrap gap-2">
              {recon.by_method.map((m) => (
                <span key={m.method}
                      className="rounded-full border border-line bg-paper px-3 py-1 text-xs">
                  <b className="uppercase">{m.method}</b> · {m.count} ·
                  &nbsp;<span className="tabular">{ngn(m.total)}</span>
                </span>
              ))}
            </div>

            <Pager {...dayRows.pager} label="entries" />
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table-premium min-w-[640px] w-full text-sm">
                <thead>
                  <tr className="bg-paper text-left text-xs uppercase tracking-wide text-ink-soft">
                    <th className="px-3 py-2">Ref / teller no.</th>
                    <th className="px-3 py-2">Student</th>
                    <th className="px-3 py-2">Invoice</th>
                    <th className="px-3 py-2 text-right">Amount</th>
                    <th className="px-3 py-2">Method</th>
                    <th className="px-3 py-2">Recorded by</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {dayRows.shown.map((p, i) => (
                    <tr key={p.payment_id} className={i % 2 ? "bg-paper/50" : ""}>
                      <td className="px-3 py-2 font-mono text-xs">
                        {p.kind === "payment" ? p.reference : <span className="font-sans text-ink-soft">{entryLabel(p)}</span>}
                        {p.cancelled && <span className="block font-sans text-sanction">Cancelled since</span>}
                        {p.entered_on !== recon.date && p.kind === "payment" && (
                          <span className="block font-sans text-brass-ink">Entered {p.entered_on}{p.note ? `: ${p.note}` : ""}</span>
                        )}
                      </td>
                      <td className="px-3 py-2">{p.student}
                        <span className="ml-1 text-xs text-ink-soft">{p.admission_number}</span>
                      </td>
                      <td className="px-3 py-2 text-xs">{p.invoice_number}</td>
                      <td className="px-3 py-2 text-right tabular">{ngn(p.amount)}</td>
                      <td className="px-3 py-2 uppercase text-xs">{p.method}</td>
                      <td className="px-3 py-2">{p.recorded_by}</td>
                      <td className="px-3 py-2 text-right">
                        {p.kind === "payment" && <button onClick={() => downloadFile(`/api/fees/payments/${p.payment_id}/receipt?download=true`, `receipt_${p.reference}.pdf`)}
                                className="text-xs text-ink underline underline-offset-2 hover:text-ink-soft">
                          Download
                        </button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div>
              <p className="text-xs font-medium text-ink-soft mb-1">Per person, per method — each signs for their own line:</p>
              <div className="flex flex-wrap gap-2">
                {recon.by_recorder.map((r, i) => (
                  <span key={i}
                        className="rounded-md border border-line bg-white px-3 py-1.5 text-xs">
                    <b>{r.recorded_by}</b> · <span className="uppercase">{r.method}</span> ·
                    {" "}{r.count} payment{r.count === 1 ? "" : "s"} ·
                    &nbsp;<b className="tabular">{ngn(r.total)}</b>
                  </span>
                ))}
              </div>
            </div>
          </>
        )}
        <CashClosing day={reconDate} canCount={canEdit === true} decides={decides}
                     refresh={invoices}
                     onPickDay={(d) => { setReconDate(d); void loadRecon(d); }} />
      </section>
    </div>
  );
}

/** Group a data row + its optional inline payment row without breaking table markup. */
function FragmentRow({ children }: { children: React.ReactNode; zebra?: boolean }) {
  return <>{children}</>;
}
