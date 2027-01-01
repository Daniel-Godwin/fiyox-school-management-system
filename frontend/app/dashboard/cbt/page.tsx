"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { api, me } from "@/lib/api";
import { when } from "@/lib/when";
import { sendLeftOver } from "@/lib/sitting";
import { num, type ScoresStatus } from "@/lib/cbt";
import { Kpi, BRAND as C } from "@/components/Panels";
import { PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { LoadingRows } from "@/components/Loading";

type Me = { role: string };

type StaffExam = {
  id: string; title: string; subject_name: string | null; class_label: string | null;
  status: string; total_marks: number; question_count: number;
  duration_minutes: number; scores_status: ScoresStatus; to_mark: number; opens_at: string | null; closes_at: string | null;
};

type AvailExam = {
  id: string; title: string; subject_name: string | null;
  duration_minutes: number; question_count: number; total_marks: number;
  open_now: boolean; can_start: boolean; attempts_used: number; max_attempts: number;
  in_progress_attempt: string | null; last_attempt_id: string | null;
  last_status: string | null; closed: boolean; start_until: string | null;
  result: { state: "writing" | "waiting" | "withheld" | "shown"; marking?: boolean; attempt_id: string; score?: number; max_score?: number; percent?: number } | null;
  opens_at: string | null; closes_at: string | null;
};

const STATUS_STYLE: Record<string, string> = {
  draft: "bg-brass/15 text-brass-ink border-brass/30",
  published: "bg-ledger/10 text-ledger border-ledger/30",
  closed: "bg-ink/10 text-ink-soft border-line",
};

function Badge({ status }: { status: string }) {
  return (
    <span className={`inline-block rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${STATUS_STYLE[status] ?? "border-line"}`}>
      {status}
    </span>
  );
}

/** Answers still on this device for a test that ended while it was offline. The
 *  teacher decides on them, so they must not be lost. */
async function sendAllLeftOver(list: AvailExam[]): Promise<boolean> {
  let sent = false;
  for (const e of list) if (!e.in_progress_attempt && await sendLeftOver(e.id)) sent = true;
  return sent;
}

/** What a finished test says to the student. */
function Outcome({ r }: { r: NonNullable<AvailExam["result"]> }) {
  if (r.state === "shown") return <span className="font-semibold tabular">{num(r.score!)}/{num(r.max_score!)} ({r.percent}%)</span>;
  return <span className="text-sm text-ink-soft">{r.state === "withheld"
    ? "Withheld for unpaid fees. Please see the bursar."
    : r.marking ? "Submitted. Your teacher is marking your written answers." : "Submitted. Your score will appear after it is approved."}</span>;
}

function Dates({ e }: { e: AvailExam }) {
  const text = e.start_until ? `You may start until ${when(e.start_until)}` : !e.open_now && e.opens_at && !e.closed && !e.can_start && Date.parse(e.opens_at) > Date.now() ? `Opens ${when(e.opens_at)}`
    : e.closes_at ? `${Date.parse(e.closes_at) > Date.now() ? "Closes" : "Closed"} ${when(e.closes_at)}` : "";
  return text ? <p className="mt-1 text-sm font-medium">{text}</p> : null;
}

const SCORES: Partial<Record<ScoresStatus, [string, string]>> = {
  sent: ["Waiting for approval", "text-brass-ink"], returned: ["Returned to the teacher", "text-sanction"], approved: ["Scores approved", "text-ledger"],
};

export default function CBTLanding() {
  const [user, setUser] = useState<Me | null>(null);
  const [exams, setExams] = useState<StaffExam[] | null>(null);
  const [avail, setAvail] = useState<AvailExam[] | null>(null);

  const staffStats = useMemo(() => {
    const e = exams ?? [];
    return {
      total: e.length,
      published: e.filter((x) => x.status === "published").length,
      drafts: e.filter((x) => x.status === "draft").length,
      questions: e.reduce((s, x) => s + (x.question_count || 0), 0),
    };
  }, [exams]);

  const studentStats = useMemo(() => {
    const a = avail ?? [];
    const done = a.filter((e) => e.last_status === "submitted" && !e.in_progress_attempt).length;
    const openNow = a.filter((e) => e.can_start || e.in_progress_attempt).length;
    return { total: a.length, done, openNow };
  }, [avail]);

  useEffect(() => {
    me().then((u) => {
      setUser(u);
      if (u.role === "student") {
        const look = () => api<AvailExam[]>("/api/cbt/available");
        look().then(async (list) => { setAvail(list); if (await sendAllLeftOver(list)) setAvail(await look()); })
          .catch(() => setAvail((a) => a ?? []));
      } else {
        api<StaffExam[]>("/api/cbt/exams").then(setExams).catch(() => setExams([]));
      }
    });
  }, []);

  if (!user) {
    return (
      <div className="grid place-items-center py-20 text-ink-soft text-sm">
        <span className="spinner" /> Loading tests…
      </div>
    );
  }

  // ---------------- student view ----------------
  if (user.role === "student") {
    return (
      <div className="max-w-3xl space-y-6">
        <PageHeader icon={<NavIcon name="cbt" className="h-5 w-5" />}
          title="My tests"
          subtitle="Computer-based tests set for your class. You read the instructions before the clock starts." />

        {avail && avail.length > 0 && (
          <div className="grid grid-cols-2 sm:grid-cols-3 [&>*:last-child]:col-span-2 sm:[&>*:last-child]:col-span-1 gap-3 fiyox-rise">
            <Kpi label="Ready to take" value={studentStats.openNow.toString()}
                 accent={studentStats.openNow > 0 ? C.ledger : C.inkSoft} />
            <Kpi label="Completed" value={studentStats.done.toString()} accent={C.ink} />
            <Kpi label="Set for you" value={studentStats.total.toString()} accent={C.inkSoft} />
          </div>
        )}

        {avail === null ? (
          <LoadingRows rows={3} />
        ) : avail.length === 0 ? (
          <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-6">
            No tests are open for you right now. Check back when your teacher sets one.
          </p>
        ) : (
          <div className="grid gap-4">
            {avail.map((e) => {
              const done = e.last_status === "submitted" && !e.in_progress_attempt;
              return (
                <div key={e.id} className="bg-card border border-line rounded-xl p-5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md hover:border-brass/40">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <h2 className="font-semibold">{e.title}</h2>
                      <p className="text-sm text-ink-soft mt-0.5">
                        {e.subject_name ?? "—"} · {e.question_count} questions ·
                        {" "}{e.total_marks} marks · {e.duration_minutes} min
                      </p>
                      <p className="text-xs text-ink-soft mt-1">
                        Attempt {Math.min(e.attempts_used + (done ? 0 : 1), e.max_attempts)} of {e.max_attempts}
                      </p>
                      {!done && !e.in_progress_attempt && <Dates e={e} />}
                      {done && e.result && <p className="mt-1.5"><Outcome r={e.result} /></p>}
                    </div>
                    <div className="shrink-0">
                      {e.in_progress_attempt ? (
                        <Link href={`/dashboard/cbt/take/${e.id}`}
                              className="rounded-md bg-brass text-white px-4 py-2 text-sm font-medium hover:opacity-90">
                          Resume
                        </Link>
                      ) : e.can_start ? (
                        <Link href={`/dashboard/cbt/take/${e.id}`}
                              className="btn-primary">
                          Open test
                        </Link>
                      ) : done && e.result?.state === "shown" ? (
                        <Link href={`/dashboard/cbt/take/${e.id}?review=${e.result.attempt_id}`}
                              className="btn-secondary">
                          See result
                        </Link>
                      ) : !done && (
                        <span className="text-xs text-ink-soft">Not open</span>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    );
  }

  // ---------------- staff / oversight view ----------------
  const canAuthor = user.role === "teacher" || user.role === "school_admin" || user.role === "super_admin";
  return (
    <div className="max-w-4xl space-y-6">
      <PageHeader icon={<NavIcon name="cbt" className="h-5 w-5" />}
        title="Computer-based tests"
        subtitle={canAuthor
          ? "Set timed tests for your classes. Fiyox marks the objective questions, and you mark the written ones."
          : "Oversight of every test set in the school, and how each class performed."}
        actions={canAuthor && (
          <>
            <Link href="/dashboard/cbt/bank"
                  className="flex-1 sm:flex-none text-center rounded-md border border-line px-4 py-2 text-sm font-medium hover:border-ink">
              Question bank
            </Link>
            <Link href="/dashboard/cbt/new"
                  className="flex-1 sm:flex-none btn-primary">
              + New test
            </Link>
          </>
        )} />

      {exams && exams.length > 0 && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 fiyox-rise">
          <Kpi label="Total tests" value={staffStats.total.toString()} accent={C.ink} />
          <Kpi label="Published" value={staffStats.published.toString()}
               hint="live to students" accent={C.ledger} />
          <Kpi label="Drafts" value={staffStats.drafts.toString()}
               hint="not yet published" accent={C.brass} />
          <Kpi label="Questions" value={staffStats.questions.toLocaleString()}
               hint="across all tests" accent={C.inkSoft} />
        </div>
      )}

      {exams === null ? (
        <LoadingRows rows={3} />
      ) : exams.length === 0 ? (
        <p className="text-sm text-ink-soft border border-dashed border-line rounded-lg p-6 max-w-xl">
          No tests yet. {canAuthor && "Create your first one with “New test”."}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line bg-card">
          <table className="table-premium w-full text-sm">
            <thead>
              <tr className="bg-ink text-white text-left">
                <th className="px-4 py-2.5 font-medium">Test</th>
                <th className="px-3 py-2.5 font-medium">Class</th>
                <th className="px-3 py-2.5 font-medium text-center">Qs</th>
                <th className="px-3 py-2.5 font-medium text-center">Marks</th>
                <th className="px-3 py-2.5 font-medium">Status</th>
                <th className="px-3 py-2.5 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {exams.map((e, i) => (
                <tr key={e.id} className={`${i % 2 ? "bg-paper/50" : ""} hover:bg-paper transition-colors`}>
                  <td className="px-4 py-3">
                    <div className="font-medium">{e.title}</div>
                    <div className="text-xs text-ink-soft">{e.subject_name ?? "—"} · {e.duration_minutes} min</div>
                    {e.status !== "closed" && (e.opens_at || e.closes_at) && <div className="text-xs text-ink-soft">{e.opens_at && `Opens ${when(e.opens_at)}`}{e.opens_at && e.closes_at && ". "}{e.closes_at && `Closes ${when(e.closes_at)}`}</div>}
                  </td>
                  <td className="px-3 py-3 whitespace-nowrap">{e.class_label ?? "—"}</td>
                  <td className="px-3 py-3 text-center tabular">{e.question_count}</td>
                  <td className="px-3 py-3 text-center tabular">{e.total_marks}</td>
                  <td className="px-3 py-3"><Badge status={e.status} />
                    {SCORES[e.scores_status] && <div className={`mt-1 text-xs font-medium ${SCORES[e.scores_status]![1]}`}>{SCORES[e.scores_status]![0]}</div>}
                    {e.to_mark > 0 && canAuthor && <Link href={`/dashboard/cbt/${e.id}/marking`} className="mt-1 block text-xs font-medium text-brass-ink underline underline-offset-2">{e.to_mark} to mark</Link>}</td>
                  <td className="px-3 py-3">
                    <div className="flex justify-end gap-3 whitespace-nowrap">
                      {canAuthor && (
                        <Link href={`/dashboard/cbt/${e.id}`} className="text-ink font-medium hover:underline">
                          {e.status === "draft" ? "Edit" : "Open"}
                        </Link>
                      )}
                      <Link href={`/dashboard/cbt/${e.id}/results`} className="text-ledger font-medium hover:underline">
                        Results
                      </Link>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
