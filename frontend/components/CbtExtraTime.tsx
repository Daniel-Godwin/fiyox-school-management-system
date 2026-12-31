"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { fromBox, toBox, when } from "@/lib/when";
import { ask } from "@/components/Ask";
import Panel from "@/components/Panel";
import { missing, useToast } from "@/components/Toast";

type Given = { student_id: string; name: string; extra_minutes: number; extra_attempts: number; start_until: string | null; reason: string };
type Data = { given: Given[]; students: { id: string; name: string }[] };
const words = (g: Given) => [
  g.extra_minutes ? `${g.extra_minutes} extra minutes` : "", g.start_until ? `may start until ${when(g.start_until)}` : "",
  g.extra_attempts ? `${g.extra_attempts} more attempt${g.extra_attempts === 1 ? "" : "s"}` : "",
].filter(Boolean).join(", ");

/** Students who get more than the class: extra minutes, a later start, another
 *  attempt. */
export default function CbtExtraTime({ examId, canEdit }: { examId: string; canEdit: boolean }) {
  const toast = useToast();
  const [data, setData] = useState<Data | null>(null);
  const [form, setForm] = useState<Given | "new" | null>(null);
  const url = `/api/cbt/exams/${examId}/allowances`;
  const load = useCallback(() => { api<Data>(url).then(setData).catch(() => {}); }, [url]);
  useEffect(() => { load(); }, [load]);
  if (!data || (!data.given.length && !canEdit)) return null;

  async function takeBack(g: Given) {
    if (!await ask(`Take back what ${g.name} was given?\n\n${words(g)}.`, { yes: "Take back", danger: true })) return;
    try { await api(`${url}/${g.student_id}`, { method: "DELETE" }); toast.ok("Taken back."); load(); }
    catch (e) { toast.err(e instanceof ApiError ? e.message : "Could not do that. Try again."); }
  }
  return (
    <section className="rounded-lg border border-line bg-card p-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold">Extra time for some students</h2>
        {canEdit && <button onClick={() => setForm("new")} className="btn-secondary btn-sm shrink-0">Give extra time</button>}
      </div>
      {data.given.length === 0 ? <p className="mt-1 text-sm text-ink-soft">For a student who needs longer, was absent, or had a problem during the test.</p> : (
        <ul className="mt-2 divide-y divide-line text-sm">
          {data.given.map((g) => (
            <li key={g.student_id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2">
              <p className="min-w-0 break-words"><b className="font-medium">{g.name}</b>: {words(g)}. <span className="text-ink-soft">{g.reason}</span></p>
              {canEdit && <span className="flex gap-4"><button onClick={() => setForm(g)} className="underline underline-offset-2">Change</button>
                <button onClick={() => takeBack(g)} className="text-sanction underline underline-offset-2">Take back</button></span>}
            </li>
          ))}
        </ul>
      )}
      {form && <Form url={url} students={data.students} one={form === "new" ? null : form} onClose={() => setForm(null)} onSaved={() => { setForm(null); load(); }} />}
    </section>
  );
}

function Form({ url, students, one, onClose, onSaved }: { url: string; students: Data["students"]; one: Given | null; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [who, setWho] = useState<string[]>(one ? [one.student_id] : []);
  const [minutes, setMinutes] = useState(one?.extra_minutes ? String(one.extra_minutes) : "");
  const [until, setUntil] = useState(toBox(one?.start_until));
  const [again, setAgain] = useState(!!one?.extra_attempts);
  const [why, setWhy] = useState(one?.reason ?? "");
  const [find, setFind] = useState("");
  const [busy, setBusy] = useState(false);
  const box = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm";
  const n = Number(minutes || 0);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (missing([[!who.length, "who", "Choose at least one student."], [!(Number.isInteger(n) && n >= 0 && n <= 180), "minutes", "From 1 to 180 minutes."],
      [!n && !until && !again, "minutes", "Give minutes, a later start or another attempt."],
      [!!until && Date.parse(fromBox(until)!) <= Date.now(), "until", "This time has already passed."], [why.trim().length < 3, "why", "Say why, in a few words."]])) return;
    setBusy(true);
    try {
      await api(url, { method: "PUT", body: JSON.stringify({ student_ids: who, extra_minutes: n, start_until: fromBox(until), extra_attempts: again ? Math.max(1, one?.extra_attempts ?? 1) : 0, reason: why.trim() }) });
      toast.ok("Saved.");
      onSaved();
    } catch (x) { toast.err(x instanceof ApiError ? x.message : "Could not save. Try again."); setBusy(false); }
  }
  return (
    <Panel title={one ? one.name : "Give extra time"} sub="If they are writing now, the added minutes count at once." onClose={onClose}>
      <form noValidate onSubmit={save} className="space-y-4">
        {!one && (
          <fieldset className="text-sm"><legend className="mb-1 font-medium">Students{who.length > 0 && ` (${who.length} chosen)`}</legend>
            {students.length > 12 && <input aria-label="Find a student" placeholder="Find a student" className={`${box} mb-2`} value={find} onChange={(e) => setFind(e.target.value)} />}
            <div className="max-h-44 divide-y divide-line overflow-y-auto rounded-md border border-line bg-white">
              {students.filter((s) => s.name.toLowerCase().includes(find.trim().toLowerCase())).map((s) => (
                <label key={s.id} className="flex items-center gap-2.5 px-3 py-1.5"><input data-field="who" type="checkbox" checked={who.includes(s.id)}
                  onChange={(e) => setWho(e.target.checked ? [...who, s.id] : who.filter((x) => x !== s.id))} /><span className="min-w-0 break-words">{s.name}</span></label>
              ))}
            </div></fieldset>
        )}
        <label className="block text-sm"><span className="mb-1 block font-medium">Extra minutes</span>
          <input data-field="minutes" type="number" inputMode="numeric" min={0} max={180} placeholder="0" className={`${box} max-w-28`} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">May start late, until</span>
          <input data-field="until" type="datetime-local" className={`${box} sm:max-w-60`} value={until} onChange={(e) => setUntil(e.target.value)} />
          <span className="mt-1 block text-xs text-ink-soft">For a student who was absent. It works after the test is closed too, with the full time. Nigerian time.</span></label>
        <label className="flex items-start gap-2.5 text-sm"><input type="checkbox" className="mt-1" checked={again} onChange={(e) => setAgain(e.target.checked)} />
          <span>One more attempt<span className="block text-ink-soft">For a student whose test went wrong. The better score counts.</span></span></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Why?</span>
          <input data-field="why" maxLength={200} className={box} value={why} onChange={(e) => setWhy(e.target.value)} placeholder="Kept in the activity log" /></label>
        <button type="submit" disabled={busy} className="btn-primary w-full sm:w-auto">{busy ? "Saving…" : "Save"}</button>
      </form>
    </Panel>
  );
}
