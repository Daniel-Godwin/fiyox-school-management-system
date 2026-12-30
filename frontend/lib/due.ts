/** Where a bill stands against its dates. The server works it out (services/due.py). */
export type DuePart = { due: string; amount: number; left: number; state: "paid" | "overdue" | "coming" };
export type DuePosition = {
  dates_from?: "agreement" | "bill" | "school" | null; schedule?: DuePart[]; overdue?: number;
  days_overdue?: number | null; next_due?: string | null; next_amount?: number;
};
export const ngn = (n: number) => new Intl.NumberFormat("en-NG", {
  style: "currency", currency: "NGN", maximumFractionDigits: 2, minimumFractionDigits: Number.isInteger(n) ? 0 : 2,
}).format(n);
/** The server writes NGN in sentences; on screen it is ₦. */
export const naira = (said: string) => said.replace(/NGN /g, "₦").replace(/\.00\b/g, "");
export const nice = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB",
  { day: "numeric", month: "short", year: "numeric" });
export const isoIn = (days: number) => {
  const d = new Date(Date.now() - new Date().getTimezoneOffset() * 60000 + days * 86400000);
  return d.toISOString().slice(0, 10);
};
export const number = (typed: string) => Math.round(Number(typed.replace(/,/g, "") || NaN) * 100) / 100;
