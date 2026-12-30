import { api, ApiError } from "@/lib/api";

export type Kind = "payment_cancel" | "expense_cancel" | "income_cancel" | "discount" | "payroll" | "extra_time" | "scholarship";
export type Approval = {
  id: string; kind: Kind; record_id: string; about: string; facts: string[]; amount: number; label: string | null;
  reason: string; asked_by: string; asked_on: string;
  decision: "approved" | "declined" | "withdrawn" | null; note: string | null;
  decided_by: string | null; decided_on: string | null;
  can_decide: boolean; can_withdraw: boolean;
};

/** The menu shows how many wait for this person; tell it when that changes. */
export const APPROVALS_CHANGED = "fiyox:approvals";
export const approvalsChanged = () => window.dispatchEvent(new Event(APPROVALS_CHANGED));

/** Ask a second person to agree. Nothing changes until they do. */
export async function askApproval(kind: Kind, recordId: string, reason: string, amount?: number, dates?: { due: string; amount: number | null }[],
                                  scholarship?: { percent?: number; amount?: number; ends_on: string; this_term: boolean }): Promise<Approval> {
  const a = await api<Approval>("/api/approvals", {
    method: "POST", body: JSON.stringify({ kind, record_id: recordId, reason, amount, dates, scholarship }),
  });
  approvalsChanged();
  return a;
}

export const SENT = "Sent for approval. Nothing changes until the principal or proprietor agrees.";
export const failure = (e: unknown) =>
  e instanceof ApiError ? e.message : "Could not reach Fiyox. Check your connection.";
