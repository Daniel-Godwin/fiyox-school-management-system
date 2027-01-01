/** The scores of one test, and where they are on the road to the student. */
export type Row = {
  attempt_id: string; student_id: string; student_name: string; attempt_no: number; status: string;
  score: number; max_score: number; final: number; percent: number; submitted_at: string | null;
  ended_by: "student" | "time" | "teacher" | "rules" | null; auto_submitted: boolean; violations: number;
  late_waiting: boolean; corrected: boolean; to_mark: number; counts: boolean; for_sheet: number | null; typed: number | null;
};
export type ScoresStatus = "open" | "sent" | "returned" | "approved";
export type Results = {
  exam_id: string; title: string; total_marks: number; status: string; sittings: number; submitted: number;
  to_mark: number; has_theory: boolean; pass_mark: number; rows: Row[]; component: { name: string; max_score: number } | null; not_sat: string[];
  scores: {
    status: ScoresStatus; extra_marks: number; extra_reason: string; replace_typed: boolean; note: string;
    sent_by: string | null; sent_at: string | null; decided_by: string | null; decided_at: string | null;
    can_edit: boolean; can_take_back: boolean; can_decide: boolean; own_test: boolean;
    can_reopen: boolean; shown_at_once: boolean;
  };
};
export type Paper = {
  attempt_id: string; student_name: string; score: number; max_score: number;
  late: { waiting: boolean; accepted: boolean | null; minutes: number } | null;
  images: Record<string, string>;
  questions: {
    image_id: string | null; id: string; type: string; text: string; options: { id: string; text: string }[]; key: unknown; max: number;
    right_answer: string; answer: string; late_answer: string | null; correct: boolean; marks: number; by_teacher: boolean; pending: boolean; skipped: boolean; comment: string;
  }[];
};

/** Scores as they should be read: 7, 7.5, 6.67. */
export const num = (n: number) => String(Math.round(n * 100) / 100);

/** The class with some marks added to everyone, never above full marks. */
export function classWith(rows: Row[], extra: number, passMark: number) {
  const p = rows.filter((r) => r.counts && r.max_score > 0 && !r.to_mark)
    .map((r) => Math.min(r.score + extra, r.max_score) / r.max_score * 100);
  if (!p.length) return null;
  const passed = p.filter((x) => x >= passMark).length;
  return {
    average: Math.round(p.reduce((a, b) => a + b, 0) / p.length * 10) / 10,
    passed, of: p.length, pass: Math.round(passed / p.length * 100),
  };
}

export const CBT_CHANGED = "fiyox:cbt";
export const cbtChanged = () => window.dispatchEvent(new Event(CBT_CHANGED));
