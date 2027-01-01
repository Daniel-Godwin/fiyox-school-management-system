import { useEffect, useState } from "react";
import { api, me } from "@/lib/api";
import type { Draft, Klass } from "@/components/CbtQuestionForm";

export type BankQ = Draft & { id: string; subject_id: string; class_id: string | null; term_name: string | null; topic: string; difficulty: string };
export type Summary = { easy: number; medium: number; hard: number; total: number; topics: { topic: string; count: number }[]; all_classes: number };
export type Filter = { subject: string; klass: string; term: string; topics: string[]; level: string; search: string; kind?: "objective" };
export const noFilter: Filter = { subject: "", klass: "", term: "", topics: [], level: "", search: "" };

/** The same question to the list and to the count. `exact`: a class's own
 *  questions only, without those kept for all classes. */
export function bankQuery(f: Partial<Filter>, exact = false): string {
  const q = new URLSearchParams();
  if (f.subject) q.set("subject_id", f.subject);
  if (f.klass) q.set("class_id", f.klass);
  if (f.term) q.set("term", f.term);
  f.topics?.forEach((t) => q.append("topic", t));
  if (f.level) q.set("difficulty", f.level);
  if (f.search?.trim()) q.set("q", f.search.trim());
  if (f.kind) q.set("type", f.kind);
  if (exact) q.set("only_class", "true");
  return q.toString();
}

/** Classes, and the subjects this person may keep questions for. */
export function useBankLists() {
  const [lists, setLists] = useState<{ subjects: Klass[]; classes: Klass[] } | null>(null);
  useEffect(() => {
    Promise.all([me(), api<Klass[]>("/api/academics/subjects"), api<{ class_id: string; class_name: string }[]>("/api/academics/arms"),
      api<{ subject_id: string }[]>("/api/users/assignments").catch(() => [])]).then(([u, s, arms, mine]) => setLists({
      subjects: u.role === "teacher" ? s.filter((x) => mine.some((m) => m.subject_id === x.id)) : s,
      classes: [...new Map(arms.map((a) => [a.class_id, { id: a.class_id, name: a.class_name }])).values()],
    })).catch(() => setLists({ subjects: [], classes: [] }));
  }, []);
  return lists;
}
