"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api, me, ApiError } from "@/lib/api";
import { missing, useToast } from "@/components/Toast";
import CbtTimes, { goodPin, type Times } from "@/components/CbtTimes";
import { fromBox } from "@/lib/when";

type Term = { id: string; name: string; session: string; is_current: boolean };
type Arm = { id: string; label: string };
type Subject = { id: string; name: string };
type Assignment = { subject_id: string; arm_id: string };
type Component = { id: string; name: string; max_score: number };

export default function NewCBT() {
  const router = useRouter();
  const { err } = useToast();

  const [role, setRole] = useState<string>("");
  const [terms, setTerms] = useState<Term[]>([]);
  const [arms, setArms] = useState<Arm[]>([]);
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [assignments, setAssignments] = useState<Assignment[]>([]);

  const [title, setTitle] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const [armId, setArmId] = useState("");
  const [termId, setTermId] = useState("");
  const [duration, setDuration] = useState(30);
  const [maxAttempts, setMaxAttempts] = useState(1);
  const [times, setTimes] = useState<Times>({ opens: "", closes: "", pin: "" });
  const [shuffle, setShuffle] = useState(true);
  const [shuffleOptions, setShuffleOptions] = useState(true);
  const [showResults, setShowResults] = useState(true);
  const [source, setSource] = useState<"manual" | "pool">("manual");
  const [proctored, setProctored] = useState<boolean | null>(null);     // null: not chosen yet
  const [poolSize, setPoolSize] = useState(25);
  const [ratio, setRatio] = useState({ easy: 40, medium: 40, hard: 20 });
  const [bank, setBank] = useState<{ easy: number; medium: number; hard: number; total: number } | null>(null);
  const [instructions, setInstructions] = useState("");
  const [components, setComponents] = useState<Component[]>([]);
  const [componentId, setComponentId] = useState("");
  const watch = proctored ?? !!componentId;
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    Promise.all([
      me(),
      api<Term[]>("/api/academics/terms"),
      api<Arm[]>("/api/academics/arms"),
      api<Subject[]>("/api/academics/subjects"),
      api<Assignment[]>("/api/users/assignments").catch(() => []),
      api<Component[]>("/api/assessment-components").catch(() => []),
    ]).then(([u, t, a, s, asg, comps]) => {
      setRole(u.role);
      setTerms(t); setArms(a); setSubjects(s); setAssignments(asg); setComponents(comps);
      const cur = t.find((x) => x.is_current);
      if (cur) setTermId(cur.id);
    }).catch(() => err("Could not load class lists. Is the backend running?"));
  }, [err]);

  // live bank counts for the chosen subject (pool mode only)
  useEffect(() => {
    if (source !== "pool" || !subjectId) { setBank(null); return; }
    api<{ easy: number; medium: number; hard: number; total: number }>(
      `/api/cbt/bank/summary?subject_id=${subjectId}`).then(setBank).catch(() => setBank(null));
  }, [source, subjectId]);

  // target counts per difficulty, mirroring the backend's largest-remainder split
  const want = useMemo(() => {
    const total = (ratio.easy + ratio.medium + ratio.hard) || 1;
    const raw = {
      easy: (poolSize * ratio.easy) / total,
      medium: (poolSize * ratio.medium) / total,
      hard: (poolSize * ratio.hard) / total,
    };
    const base = { easy: Math.floor(raw.easy), medium: Math.floor(raw.medium), hard: Math.floor(raw.hard) };
    let rem = poolSize - base.easy - base.medium - base.hard;
    const diffs: ("easy" | "medium" | "hard")[] = ["easy", "medium", "hard"];
    diffs.sort((a, b) => (raw[b] - base[b]) - (raw[a] - base[a]))
      .forEach((d) => { if (rem-- > 0) base[d]++; });
    return base;
  }, [poolSize, ratio]);

  const isTeacher = role === "teacher";
  // a teacher may only set tests for pairs they teach
  const allowedArms = useMemo(
    () => (isTeacher ? arms.filter((a) => assignments.some((x) => x.arm_id === a.id)) : arms),
    [isTeacher, arms, assignments]);
  const allowedSubjects = useMemo(
    () => (isTeacher
      ? subjects.filter((s) => assignments.some((x) => x.subject_id === s.id && (!armId || x.arm_id === armId)))
      : subjects),
    [isTeacher, subjects, assignments, armId]);

  async function create() {
    if (!title.trim()) return err("Give the test a title");
    if (!subjectId || !armId || !termId) return err("Choose a class, subject and term");
    if (missing([[!!times.opens && !!times.closes && times.closes <= times.opens, "closes", "This must be after the opening time."], [!goodPin(times.pin), "pin", "Use 4 to 6 numbers."]])) return;
    setSaving(true);
    try {
      const exam = await api<{ id: string }>("/api/cbt/exams", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(), subject_id: subjectId, arm_id: armId, term_id: termId,
          duration_minutes: Number(duration), max_attempts: Number(maxAttempts),
          shuffle_questions: shuffle, shuffle_options: shuffleOptions,
          show_results_immediately: showResults,
          instructions: instructions.trim(),
          component_id: componentId || null,
          source,
          pool_size: source === "pool" ? Number(poolSize) : 0,
          difficulty_ratio: source === "pool" ? ratio : {},
          proctored: watch,
          opens_at: fromBox(times.opens), closes_at: fromBox(times.closes), pin: times.pin || null,
        }),
      });
      router.push(`/dashboard/cbt/${exam.id}`);
    } catch (e) {
      err(e instanceof ApiError ? e.message : "Could not create the test");
      setSaving(false);
    }
  }

  const field = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm";
  const label = "block text-sm font-medium mb-1";

  return (
    <div className="max-w-2xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold">New test</h1>
        <p className="text-ink-soft text-sm mt-1">
          Set the basics now — you’ll add questions on the next screen, then publish
          when it’s ready.
        </p>
      </header>

      <div className="bg-card border border-line rounded-xl p-5 space-y-4 card">
        <div>
          <label className={label}>Title</label>
          <input className={field} value={title} onChange={(e) => setTitle(e.target.value)}
                 placeholder="e.g. Maths: First CA test" />
        </div>

        <div className="grid sm:grid-cols-2 gap-4">
          <div>
            <label className={label}>Class</label>
            <select className={field} value={armId}
                    onChange={(e) => { setArmId(e.target.value); setSubjectId(""); }}>
              <option value="">Select class…</option>
              {allowedArms.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
            </select>
          </div>
          <div>
            <label className={label}>Subject</label>
            <select className={field} value={subjectId}
                    onChange={(e) => setSubjectId(e.target.value)}>
              <option value="">Select subject…</option>
              {allowedSubjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-[1.6fr_1fr_1fr] gap-4 sm:[&>*:first-child]:col-span-2 lg:[&>*:first-child]:col-span-1">
          <div>
            <label className={label}>Term</label>
            <select className={field} value={termId} onChange={(e) => setTermId(e.target.value)}>
              <option value="">Select…</option>
              {terms.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} — {t.session}{t.is_current ? " (current)" : ""}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className={label}>Duration (min)</label>
            <input type="number" min={1} className={field} value={duration}
                   onChange={(e) => setDuration(Number(e.target.value))} />
          </div>
          <div>
            <label className={label}>Attempts allowed</label>
            <input type="number" min={1} className={field} value={maxAttempts}
                   onChange={(e) => setMaxAttempts(Number(e.target.value))} />
          </div>
        </div>

        <div>
          <label className={label}>Counts towards (result sheet)</label>
          <select className={field} value={componentId}
                  onChange={(e) => setComponentId(e.target.value)}>
            <option value="">Practice only — does not count</option>
            {components.map((c) => (
              <option key={c.id} value={c.id}>{c.name} (max {c.max_score})</option>
            ))}
          </select>
          <p className="text-xs text-ink-soft mt-1">
            When set, each student&apos;s score is scaled to this column and put in Score
            Entry after the principal or admin approves it.
          </p>
        </div>

        <div>
          <label className={label}>Instructions (optional)</label>
          <textarea className={`${field} min-h-[72px]`} value={instructions}
                    onChange={(e) => setInstructions(e.target.value)}
                    placeholder="Shown to students before they begin." />
        </div>

        <fieldset className="rounded-lg border border-line p-4">
          <legend className="px-1 text-sm font-medium">When students can start (optional)</legend>
          <CbtTimes value={times} onChange={setTimes} />
        </fieldset>

        {/* question source: author's own, or a balanced draw from the bank */}
        <div className="rounded-lg border border-line p-4 space-y-3">
          <label className={label}>Questions</label>
          <div className="grid sm:grid-cols-2 gap-2">
            <button type="button" onClick={() => setSource("manual")}
                    className={`rounded-md border px-3 py-2 text-sm text-left ${source === "manual" ? "border-ink bg-paper" : "border-line"}`}>
              <div className="font-medium">Write my own</div>
              <div className="text-xs text-ink-soft">Author the questions on the next screen.</div>
            </button>
            <button type="button" onClick={() => setSource("pool")}
                    className={`rounded-md border px-3 py-2 text-sm text-left ${source === "pool" ? "border-ink bg-paper" : "border-line"}`}>
              <div className="font-medium">Draw from the bank</div>
              <div className="text-xs text-ink-soft">Each student gets a unique balanced set.</div>
            </button>
          </div>

          {source === "pool" && (
            <div className="space-y-3 pt-1">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div>
                  <label className="block text-xs text-ink-soft mb-1">Questions per student</label>
                  <input type="number" min={1} className={field} value={poolSize}
                         onChange={(e) => setPoolSize(Number(e.target.value))} />
                </div>
                {(["easy", "medium", "hard"] as const).map((d) => (
                  <div key={d}>
                    <label className="block text-xs text-ink-soft mb-1 capitalize">{d} %</label>
                    <input type="number" min={0} max={100} className={field} value={ratio[d]}
                           onChange={(e) => setRatio({ ...ratio, [d]: Number(e.target.value) })} />
                  </div>
                ))}
              </div>
              <p className="text-xs text-ink-soft">
                Needs <strong>{want.easy}</strong> easy · <strong>{want.medium}</strong> medium · <strong>{want.hard}</strong> hard
                {bank !== null && (
                  <> — bank has {bank.easy} · {bank.medium} · {bank.hard} ({bank.total} total){" "}
                    {(bank.easy >= want.easy && bank.medium >= want.medium && bank.hard >= want.hard)
                      ? <span className="text-ledger">✓ enough</span>
                      : <span className="text-sanction">— add more before publishing</span>}
                  </>
                )}
                {!subjectId && " — pick a subject to check the bank."}
              </p>
              <a href="/dashboard/cbt/bank" className="text-xs text-ink underline underline-offset-2">
                Manage question bank →
              </a>
            </div>
          )}
        </div>

        <div className="flex flex-col gap-2 pt-1">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={shuffle} onChange={(e) => setShuffle(e.target.checked)} />
            Shuffle question order for each student
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={shuffleOptions} onChange={(e) => setShuffleOptions(e.target.checked)} />
            Shuffle the answer options for each student
          </label>
          {componentId ? (
            <p className="text-sm text-ink-soft">Students see their score after you send it and the principal or admin approves it.</p>
          ) : (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={showResults} onChange={(e) => setShowResults(e.target.checked)} />
              Practice test: show each student their score as soon as they submit
            </label>
          )}
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={watch} onChange={(e) => setProctored(e.target.checked)} />
            <span>Watch for cheating{componentId ? " (on for tests that count)" : ""}
              <span className="block text-ink-soft">Full screen, one device, no copying or leaving. Two warnings, then copying submits the test and leaving locks it until you unlock it.</span></span>
          </label>
        </div>

        <div className="flex gap-3 pt-2">
          <button onClick={create} disabled={saving}
                  className="btn-primary">
            {saving ? "Creating…" : "Create & add questions"}
          </button>
          <button onClick={() => router.push("/dashboard/cbt")}
                  className="btn-secondary">
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
