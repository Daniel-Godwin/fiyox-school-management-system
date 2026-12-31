"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ask } from "@/components/Ask";
import { missing, useNotice } from "@/components/Toast";
import { LoadingRows } from "@/components/Loading";
import Panel from "@/components/Panel";
import { Badge } from "@/components/ui";
import { isoIn, nice } from "@/lib/due";

type Stage = "new" | "contacted" | "training" | "pilot" | "permanent";
type Item = { text: string; done: boolean };
type Dates = {
  contacted_on: string | null; training_on: string | null; training_done_on: string | null;
  pilot_started_on: string | null; pilot_ends_on: string | null;
  terms_agreed_on: string | null; permanent_on: string | null;
};
export type Tracked = Dates & {
  id: string; school_name: string; contact_name: string; email: string; phone: string | null;
  message: string | null; handled: boolean; created_at: string;
  stage: Stage; notes: string | null; checklist: Item[]; school_id: string | null;
};
type Account = { id: string; name: string };

const STAGES: [Stage, string][] = [["new", "New"], ["contacted", "Contacted"], ["training", "Training"],
  ["pilot", "Free pilot"], ["permanent", "Permanent"]];
const TONE = { new: "warning", contacted: "info", training: "info", pilot: "success", permanent: "success" } as const;

/** What most schools need settled before they start. The owner edits it per school. */
const USUAL = ["Pilot agreement signed", "Class lists received", "School crest and signature received",
  "Fee amounts and due dates agreed", "Staff accounts created", "Parents told about Fiyox"];

const said = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise);

/** One line on where the school stands today. */
function standing(r: Tracked): string {
  const today = isoIn(0);
  if (r.permanent_on) return `Permanent since ${nice(r.permanent_on)}`;
  if (r.pilot_started_on) {
    if (r.pilot_started_on > today) return `Pilot starts ${nice(r.pilot_started_on)}`;
    if (!r.pilot_ends_on) return `On the pilot since ${nice(r.pilot_started_on)}`;
    return r.pilot_ends_on < today ? `Pilot ended ${nice(r.pilot_ends_on)}` : `On the pilot until ${nice(r.pilot_ends_on)}`;
  }
  if (r.training_done_on) return `Trained ${nice(r.training_done_on)}`;
  if (r.training_on) return r.training_on < today ? `Training was planned for ${nice(r.training_on)}` : `Training on ${nice(r.training_on)}`;
  if (r.handled) return r.contacted_on ? `Contacted ${nice(r.contacted_on)}` : "Contacted, day not recorded";
  return "Waiting for your first contact";
}

function Steps({ r }: { r: Tracked }) {
  const done = [r.handled, !!r.training_done_on, !!r.pilot_started_on && r.pilot_started_on <= isoIn(0), !!r.permanent_on];
  return (
    <ol className="grid grid-cols-4 gap-1.5" aria-label="Steps done">
      {STAGES.slice(1).map(([s, name], i) => (
        <li key={s}>
          <span aria-hidden className={`block h-1.5 rounded-full ${done[i] ? "bg-ledger" : "bg-line"}`} />
          <span className={`mt-1 block text-xs ${done[i] ? "font-medium text-ink" : "text-ink-soft"}`}>
            {name}<span className="sr-only">{done[i] ? ": done" : ": not yet"}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

export default function SchoolTracker({ rows, accounts, reload }: {
  rows: Tracked[] | null; accounts: Account[]; reload: () => Promise<void>;
}) {
  const [show, setShow] = useState<Stage | "all">("all");
  const [open, setOpen] = useState<Tracked | null>(null);
  const [adding, setAdding] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const setNotice = useNotice();

  const all = rows ?? [];
  const seen = show === "all" ? all : all.filter((r) => r.stage === show);
  const chosen = all.filter((r) => picked.includes(r.id));

  async function run(work: () => Promise<unknown>, ok: string, otherwise: string) {
    setBusy(true); setNotice(null);
    try { await work(); setNotice({ kind: "ok", text: ok }); await reload(); return true; }
    catch (e) { setNotice({ kind: "err", text: said(e, otherwise) }); return false; }
    finally { setBusy(false); }
  }

  async function remove(list: Tracked[]) {
    const one = list.length === 1;
    const busyOnes = list.filter((r) => r.stage === "pilot" || r.stage === "permanent");
    const names = list.slice(0, 5).map((r) => r.school_name).join(", ") + (list.length > 5 ? ` and ${list.length - 5} more` : "");
    const text = [
      one ? `Delete ${list[0].school_name}?` : `Delete these ${list.length} requests?`,
      one ? "" : names + ".",
      busyOnes.length ? `${one ? "This school is" : busyOnes.map((r) => r.school_name).join(", ") + (busyOnes.length === 1 ? " is" : " are")} already on the pilot or permanent.` : "",
      `The contact details, progress, notes and checklist go for good. This cannot be undone.${list.some((r) => r.school_id) ? " The school's account in Fiyox is not touched." : ""}`,
    ].filter(Boolean).join("\n\n");
    if (!await ask(text, { yes: one ? "Delete" : `Delete ${list.length}`, danger: true })) return;
    const done = await run(
      () => api("/api/demo-requests/delete", { method: "POST", body: JSON.stringify({ ids: list.map((r) => r.id) }) }),
      one ? `${list[0].school_name} is deleted.` : `${list.length} requests are deleted.`, "Nothing was deleted. Please try again.");
    if (done) setPicked((p) => p.filter((id) => !list.some((r) => r.id === id)));
  }

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-soft">
          Every school that asked for the pilot, and how far each has come. Only you can see this.
        </p>
        <button type="button" onClick={() => setAdding(true)} className="btn-secondary btn-sm">Add a school</button>
      </div>

      {rows === null && <LoadingRows rows={3} />}
      {rows && rows.length === 0 && (
        <p className="rounded-lg border border-line bg-card p-4 text-sm text-ink-soft">
          No requests yet. They arrive here from the form on fiyox.app, or you can add a school yourself.
        </p>
      )}

      {all.length > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Show">
          {([["all", "All"], ...STAGES] as [Stage | "all", string][]).map(([s, name]) => {
            const n = s === "all" ? all.length : all.filter((r) => r.stage === s).length;
            return (
              <button key={s} type="button" aria-pressed={show === s} onClick={() => setShow(s)}
                      className={`rounded-full border px-3 py-1.5 text-sm ${show === s ? "border-ink bg-ink font-medium text-white" : "border-line bg-card text-ink-soft hover:border-ink hover:text-ink"}`}>
                {name} <span className="tabular">{n}</span>
              </button>
            );
          })}
        </div>
      )}
      {all.length > 0 && seen.length === 0 && <p className="text-sm text-ink-soft">No school is at this step.</p>}

      {chosen.length > 0 && (
        <div className="sticky top-2 z-10 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-card px-4 py-2.5 shadow-md">
          <p className="mr-auto text-sm font-medium">{chosen.length} ticked</p>
          <button type="button" onClick={() => setPicked([])} className="btn-secondary btn-sm">Untick all</button>
          <button type="button" onClick={() => remove(chosen)} disabled={busy} className="btn-danger btn-sm">Delete {chosen.length}</button>
        </div>
      )}
      {seen.length > 1 && (
        <label className="flex w-fit items-center gap-2 px-4 text-sm text-ink-soft">
          <input type="checkbox" className="h-4 w-4" checked={seen.every((r) => picked.includes(r.id))}
                 onChange={(e) => setPicked(e.target.checked ? [...new Set([...picked, ...seen.map((r) => r.id)])] : picked.filter((id) => !seen.some((r) => r.id === id)))} />
          Tick all shown
        </label>
      )}

      <ul className="space-y-3">
        {seen.map((r) => {
          const ticked = r.checklist.filter((i) => i.done).length;
          return (
            <li key={r.id} className={`rounded-lg border bg-card p-4 ${r.stage === "new" ? "border-brass/50" : "border-line"}`}>
              <div className="flex items-start gap-3">
                <input type="checkbox" aria-label={`Tick ${r.school_name}`} checked={picked.includes(r.id)}
                       onChange={(e) => setPicked((p) => (e.target.checked ? [...p, r.id] : p.filter((id) => id !== r.id)))}
                       className="mt-0.5 h-5 w-5 shrink-0" />
                <div className="min-w-0 flex-1 space-y-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <h3 className="font-semibold break-words">{r.school_name}</h3>
                      <Badge tone={TONE[r.stage]}>{STAGES.find(([s]) => s === r.stage)?.[1]}</Badge>
                    </div>
                    <p className="mt-0.5 text-sm">{standing(r)}</p>
                  </div>
                  <Steps r={r} />
                  <div className="space-y-1 text-sm text-ink-soft">
                    <p className="break-words">
                      <span className="text-ink">{r.contact_name}</span>
                      {r.phone && <> · <a href={`tel:${r.phone.replace(/[^\d+]/g, "")}`} className="underline underline-offset-2 hover:text-ink">{r.phone}</a></>}
                      {r.email && <> · <a href={`mailto:${r.email}`} className="underline underline-offset-2 hover:text-ink">{r.email}</a></>}
                    </p>
                    {r.message && <p className="whitespace-pre-line break-words">{r.message}</p>}
                    <p className="text-xs">Added {r.created_at}</p>
                  </div>
                  {(r.notes || r.checklist.length > 0) && (
                    <div className="rounded-md bg-paper px-3 py-2 text-sm">
                      {r.checklist.length > 0 && <p className="font-medium">{ticked} of {r.checklist.length} on the checklist done</p>}
                      {r.notes && <p className="line-clamp-3 whitespace-pre-line break-words text-ink-soft">{r.notes}</p>}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <button type="button" onClick={() => setOpen(r)} disabled={busy} className="btn-primary btn-sm">Update progress</button>
                    {r.stage === "new" && (
                      <button type="button" disabled={busy} className="btn-secondary btn-sm"
                              onClick={() => run(() => api(`/api/demo-requests/${r.id}?handled=true`, { method: "PATCH" }),
                                `${r.school_name} is marked as contacted today.`, "That was not saved. Please try again.")}>
                        Contacted today
                      </button>
                    )}
                    <button type="button" onClick={() => remove([r])} disabled={busy} aria-label={`Delete ${r.school_name}`}
                            className="btn-sm ml-auto font-medium text-sanction underline underline-offset-2 hover:opacity-70 disabled:opacity-50">
                      Delete
                    </button>
                  </div>
                </div>
              </div>
            </li>
          );
        })}
      </ul>

      {open && (
        <Progress row={open} busy={busy} onClose={() => setOpen(null)}
                  accounts={accounts.filter((a) => !all.some((r) => r.id !== open.id && r.school_id === a.id))}
                  onSave={async (body) => {
                    if (await run(() => api(`/api/demo-requests/${open.id}/progress`, { method: "PUT", body: JSON.stringify(body) }),
                      `${open.school_name} is saved.`, "That was not saved. Check your internet connection and try again.")) setOpen(null);
                  }} />
      )}
      {adding && (
        <AddSchool busy={busy} onClose={() => setAdding(false)}
                   onSave={async (body, name) => {
                     if (await run(() => api("/api/demo-requests/add", { method: "POST", body: JSON.stringify(body) }),
                       `${name} is added.`, "The school was not added. Please try again.")) { setAdding(false); setShow("all"); }
                   }} />
      )}
    </section>
  );
}

type Body = Dates & { handled: boolean; notes: string; checklist: Item[]; school_id: string | null };

function Progress({ row, accounts, busy, onSave, onClose }: {
  row: Tracked; accounts: Account[]; busy: boolean; onSave: (b: Body) => void; onClose: () => void;
}) {
  const [f, setF] = useState<Body>({
    handled: row.handled, contacted_on: row.contacted_on, training_on: row.training_on, training_done_on: row.training_done_on,
    pilot_started_on: row.pilot_started_on, pilot_ends_on: row.pilot_ends_on, terms_agreed_on: row.terms_agreed_on,
    permanent_on: row.permanent_on, notes: row.notes ?? "", checklist: row.checklist, school_id: row.school_id,
  });
  const [extra, setExtra] = useState("");
  const today = isoIn(0);
  const set = (more: Partial<Body>) => setF((x) => ({ ...x, ...more }));
  const items = (checklist: Item[]) => set({ checklist });

  const day = (name: keyof Dates, label: string, past = false) => (
    <label className="block">
      <span className="mb-1 block text-sm">{label}</span>
      <input data-field={name} type="date" value={f[name] ?? ""} max={past ? today : undefined}
             onChange={(e) => set({ [name]: e.target.value || null })}
             className="w-full rounded border border-line bg-card px-2 py-1.5 text-sm" />
    </label>
  );
  const group = (title: string, body: React.ReactNode, note?: string) => (
    <fieldset className="space-y-2 border-t border-line pt-4 first:border-0 first:pt-0">
      <legend className="float-left mb-2 w-full text-sm font-semibold">{title}</legend>
      <div className="clear-both space-y-2">{body}{note && <p className="text-xs text-ink-soft">{note}</p>}</div>
    </fieldset>
  );
  const pair = "grid grid-cols-1 gap-3 sm:grid-cols-2";

  function save() {
    const late = (d: string | null) => !!d && d > today;
    // typed but not added: keep it rather than lose it
    const checklist = [...f.checklist, ...(extra.trim() ? [{ text: extra.trim(), done: false }] : [])].filter((i) => i.text.trim());
    if (busy || missing([
      [late(f.contacted_on), "contacted_on", "Choose today or an earlier day."],
      [late(f.training_done_on), "training_done_on", "Choose today or an earlier day."],
      [!!f.pilot_ends_on && !f.pilot_started_on, "pilot_started_on", "Add the day the pilot starts."],
      [!!f.pilot_ends_on && !!f.pilot_started_on && f.pilot_ends_on < f.pilot_started_on, "pilot_ends_on", "The end must come after the start."],
      [!!f.permanent_on && !f.pilot_started_on, "pilot_started_on", "Add the day the pilot started. Permanent use comes after it."],
      [late(f.terms_agreed_on), "terms_agreed_on", "Choose today or an earlier day."],
      [!!f.permanent_on && !f.terms_agreed_on, "terms_agreed_on", "Add the day the school agreed to the terms."],
      [late(f.permanent_on), "permanent_on", "Choose today or an earlier day."],
      [!!f.permanent_on && !!f.pilot_started_on && f.permanent_on < f.pilot_started_on, "permanent_on", "This must come after the pilot started."],
    ])) return;
    onSave({ ...f, checklist });
  }

  return (
    <Panel title={row.school_name} sub="Fill in only what has happened or is planned." onClose={onClose} wide>
      <form noValidate className="space-y-5" onSubmit={(e) => { e.preventDefault(); save(); }}>
        {group("First contact", <>
          <label className="flex w-fit items-center gap-2 text-sm">
            <input type="checkbox" className="h-4 w-4" checked={f.handled}
                   onChange={(e) => set(e.target.checked ? { handled: true, contacted_on: f.contacted_on ?? today } : { handled: false, contacted_on: null })} />
            I have contacted or followed up with this school
          </label>
          {f.handled && <div className={pair}>{day("contacted_on", "Last contacted on", true)}</div>}
        </>)}
        {group("Training for staff and admins", <div className={pair}>
          {day("training_on", "Planned for")}{day("training_done_on", "Completed on", true)}
        </div>)}
        {group("Free one-term pilot", <div className={pair}>
          {day("pilot_started_on", "Starts on")}{day("pilot_ends_on", "Ends on")}
        </div>)}
        {group("Permanent use", <div className={pair}>
          {day("terms_agreed_on", "Agreed to Fiyox's terms on", true)}{day("permanent_on", "Permanent from", true)}
        </div>, "A school becomes permanent after its pilot, once it has agreed to the terms.")}

        {group("Checklist", <>
          {f.checklist.length === 0 && (
            <button type="button" onClick={() => items(USUAL.map((text) => ({ text, done: false })))} className="btn-secondary btn-sm">
              Start with the usual list
            </button>
          )}
          <ul className="space-y-1.5">
            {f.checklist.map((item, i) => (
              <li key={i} className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 shrink-0" checked={item.done} aria-label={`Done: ${item.text}`}
                       onChange={(e) => items(f.checklist.map((x, j) => (j === i ? { ...x, done: e.target.checked } : x)))} />
                <input value={item.text} maxLength={200} aria-label={`Checklist item ${i + 1}`}
                       onChange={(e) => items(f.checklist.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))}
                       className={`min-w-0 flex-1 rounded border border-transparent bg-transparent px-2 py-1.5 text-sm hover:border-line focus:border-line ${item.done ? "text-ink-soft" : ""}`} />
                <button type="button" onClick={() => items(f.checklist.filter((_, j) => j !== i))} aria-label={`Remove ${item.text}`}
                        className="shrink-0 rounded px-2 py-1 text-sm text-ink-soft hover:text-sanction">Remove</button>
              </li>
            ))}
          </ul>
          {f.checklist.length < 50 && (
            <div className="flex gap-2">
              <input value={extra} maxLength={200} onChange={(e) => setExtra(e.target.value)} aria-label="New checklist item"
                     placeholder="Something this school needs or agreed to"
                     onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (extra.trim()) { items([...f.checklist, { text: extra.trim(), done: false }]); setExtra(""); } } }}
                     className="min-w-0 flex-1 rounded border border-line px-2 py-1.5 text-sm" />
              <button type="button" disabled={!extra.trim()} className="btn-secondary btn-sm"
                      onClick={() => { items([...f.checklist, { text: extra.trim(), done: false }]); setExtra(""); }}>Add</button>
            </div>
          )}
        </>)}
        {group("Notes", <textarea value={f.notes} rows={4} maxLength={5000} aria-label="Notes" onChange={(e) => set({ notes: e.target.value })}
                 placeholder="What was said, special requests, who decides"
                 className="w-full rounded border border-line px-2 py-1.5 text-sm" />)}
        {group("Account in Fiyox", <select value={f.school_id ?? ""} aria-label="Account in Fiyox" onChange={(e) => set({ school_id: e.target.value || null })}
                 className="w-full rounded border border-line bg-card px-2 py-1.5 text-sm sm:w-1/2">
          <option value="">Not created yet</option>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>, "Choose the school here once you have created it. If its records are ever deleted, this entry is deleted too.")}
        <button type="submit" disabled={busy} className="btn-primary w-full sm:w-auto">{busy ? "Saving…" : "Save"}</button>
      </form>
    </Panel>
  );
}

function AddSchool({ busy, onSave, onClose }: {
  busy: boolean; onClose: () => void;
  onSave: (b: { school_name: string; contact_name: string; phone: string | null; email: string | null }, name: string) => void;
}) {
  const [f, setF] = useState({ school: "", contact: "", phone: "", email: "" });
  const box = (key: keyof typeof f, label: string, max: number, type = "text") => (
    <label className="block">
      <span className="mb-1 block text-sm">{label}</span>
      <input data-field={`add-${key}`} type={type} value={f[key]} maxLength={max} onChange={(e) => setF({ ...f, [key]: e.target.value })}
             className="w-full rounded border border-line px-2 py-1.5 text-sm" />
    </label>
  );
  function save() {
    if (busy || missing([
      [f.school.trim().length < 2, "add-school", "Enter the school's name."],
      [f.contact.trim().length < 2, "add-contact", "Enter the name of the person you speak to."],
      [!!f.email.trim() && !/^\S+@\S+\.\S+$/.test(f.email.trim()), "add-email", "Enter an email address, like name@example.com."],
    ])) return;
    onSave({ school_name: f.school.trim(), contact_name: f.contact.trim(), phone: f.phone.trim() || null, email: f.email.trim() || null }, f.school.trim());
  }
  return (
    <Panel title="Add a school" sub="For a school you met another way. No email is sent to it." onClose={onClose}>
      <form noValidate className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        {box("school", "School name", 200)}
        {box("contact", "Person you speak to", 120)}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {box("phone", "Phone (optional)", 40, "tel")}{box("email", "Email (optional)", 200, "email")}
        </div>
        <button type="submit" disabled={busy} className="btn-primary">{busy ? "Adding…" : "Add school"}</button>
      </form>
    </Panel>
  );
}
