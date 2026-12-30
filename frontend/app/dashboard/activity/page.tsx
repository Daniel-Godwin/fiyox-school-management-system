"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, type User } from "@/lib/api";
import { cachedGet } from "@/lib/offline/offlineApi";
import { EmptyState, PageHeader } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { LoadingRows } from "@/components/Loading";

type Detail = { field: string; old: string | null; new: string | null };
type Entry = {
  id: string; at: string; who: string; did: string; thing: string; about: string;
  details: Detail[]; action: string; table: string;
};
type Page = { entries: Entry[]; next: string | null };
type Group = { key: string; entries: Entry[] };

const AREAS = [
  { id: "", label: "Everything" },
  { id: "money", label: "Money" },
  { id: "payroll", label: "Payroll" },
  { id: "results", label: "Results" },
  { id: "people", label: "People" },
  { id: "school", label: "School" },
];
/** Red is for money or records taken away; everything else stays quiet. */
const TAKEN_AWAY = new Set(["cancel", "delete", "offboard"]);

const time = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const day = (iso: string) => {
  const d = new Date(iso), now = new Date(), y = new Date(now.getTime() - 86400000);
  if (d.toDateString() === now.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
};
const plural = (thing: string) =>
  /(settings|data|timetable|attendance|income|payroll)$/.test(thing) ? thing
    : /(s|x|ch)$/.test(thing) ? `${thing}es` : /[^aeiou]y$/.test(thing) ? `${thing.slice(0, -1)}ies` : `${thing}s`;

/** Billing a class writes one entry per student: show such a run as one line. */
function grouped(entries: Entry[]): Group[] {
  const out: Group[] = [];
  for (const e of entries) {
    const g = out[out.length - 1];
    const last = g?.entries[g.entries.length - 1];
    if (last && last.who === e.who && last.did === e.did && last.table === e.table
        && day(last.at) === day(e.at) && Date.parse(last.at) - Date.parse(e.at) < 120000) g.entries.push(e);
    else out.push({ key: e.id, entries: [e] });
  }
  // two or three alike read better one by one
  return out.flatMap((g) => g.entries.length > 3 ? [g] : g.entries.map((e) => ({ key: e.id, entries: [e] })));
}

function Details({ e }: { e: Entry }) {
  if (e.details.length === 0) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-ink-soft">
      {e.details.map((d) => (
        <li key={d.field} className="min-w-0 break-words">
          {d.field}:{" "}
          {d.old && <><span className="line-through">{d.old}</span>{" "}</>}
          <span className="text-ink">{d.new ?? (d.old ? "removed" : "")}</span>
        </li>
      ))}
    </ul>
  );
}

function Line({ g }: { g: Group }) {
  const [open, setOpen] = useState(false);
  const e = g.entries[0], many = g.entries.length > 1;
  return (
    <li className="flex gap-3 px-3 sm:px-4 py-3">
      <span className="w-11 shrink-0 pt-0.5 text-xs tabular text-ink-soft">{time(e.at)}</span>
      <div className="min-w-0 flex-1">
        <p className="text-sm leading-snug break-words">
          <b>{e.who}</b>{" "}
          <span className={TAKEN_AWAY.has(e.action) ? "text-sanction font-medium" : ""}>{e.did}</span>{" "}
          {many ? `${g.entries.length} ${plural(e.thing)}` : e.thing}
          {!many && e.about && <>: <span className="font-medium">{e.about}</span></>}
        </p>
        {many ? (
          <>
            <button onClick={() => setOpen(!open)} aria-expanded={open}
                    className="mt-0.5 text-xs underline underline-offset-2 text-ink-soft hover:text-ink">
              {open ? "Hide them" : "Show them"}
            </button>
            {open && (
              <ul className="mt-2 space-y-2 border-l border-line pl-3">
                {g.entries.map((x) => (
                  <li key={x.id} className="text-sm leading-snug">{x.about || x.thing}<Details e={x} /></li>
                ))}
              </ul>
            )}
          </>
        ) : <Details e={e} />}
      </div>
    </li>
  );
}

export default function ActivityPage() {
  const [role, setRole] = useState("");
  const [area, setArea] = useState("");
  const [person, setPerson] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [people, setPeople] = useState<{ id: string; name: string }[]>([]);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [next, setNext] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    cachedGet<User>("/api/auth/me").then((u) => setRole(u.data.role)).catch(() => {});
    api<{ id: string; name: string }[]>("/api/audit-logs/people").then(setPeople).catch(() => {});
  }, []);

  const load = useCallback(async (before: string | null) => {
    setBusy(true); setError(null);
    const p = new URLSearchParams();
    if (area) p.set("area", area);
    if (person) p.set("user_id", person);
    if (from) p.set("start", from);
    if (to) p.set("end", to);
    if (before) p.set("before", before);
    try {
      const r = await api<Page>(`/api/audit-logs/activity?${p}`);
      setEntries((prev) => (before && prev ? [...prev, ...r.entries] : r.entries));
      setNext(r.next);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load the activity log. Check your connection and try again.");
    } finally { setBusy(false); }
  }, [area, person, from, to]);

  useEffect(() => { setEntries(null); load(null); }, [load]);

  const days = useMemo(() => {
    const out: { day: string; groups: Group[] }[] = [];
    for (const g of grouped(entries ?? [])) {
      const d = day(g.entries[0].at);
      if (out[out.length - 1]?.day === d) out[out.length - 1].groups.push(g);
      else out.push({ day: d, groups: [g] });
    }
    return out;
  }, [entries]);

  const field = "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm";
  const filtered = area || person || from || to;

  return (
    <div className="max-w-4xl space-y-5">
      <PageHeader icon={<NavIcon name="activity" className="h-5 w-5" />} title="Activity log"
                  subtitle="Who did what, and when. These entries cannot be edited or deleted." />

      <div className="flex flex-wrap gap-2" role="group" aria-label="Show">
        {AREAS.filter((a) => a.id !== "payroll" || role === "school_admin" || role === "proprietor").map((a) => (
          <button key={a.id} onClick={() => setArea(a.id)} aria-pressed={area === a.id}
                  className={`rounded-full px-4 py-1.5 text-sm font-medium ${area === a.id ? "bg-ink text-white" : "border border-line bg-white hover:border-ink"}`}>
            {a.label}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 min-[440px]:grid-cols-2 sm:grid-cols-[1.4fr_1fr_1fr_auto] items-end gap-3">
        <label className="block min-[440px]:col-span-2 sm:col-span-1">
          <span className="block text-xs text-ink-soft mb-1">Person</span>
          <select value={person} onChange={(e) => setPerson(e.target.value)} className={field}>
            <option value="">Everyone</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">From</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} className={field} />
        </label>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">To</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} className={field} />
        </label>
        <button onClick={() => { setArea(""); setPerson(""); setFrom(""); setTo(""); }} disabled={!filtered}
                className="btn-secondary justify-self-start">Clear</button>
      </div>

      {error && <p role="alert" className="text-sm text-sanction">{error}</p>}
      {entries === null && !error && <LoadingRows />}
      {entries?.length === 0 && (
        <EmptyState title="Nothing here"
                    hint={filtered ? "No activity matches these choices. Press Clear to see everything." : "Payments, scores and changes will appear here as people work."} />
      )}

      {days.map((d) => (
        <section key={d.day}>
          <h2 className="mb-2 text-sm font-semibold">{d.day}</h2>
          <ul className="rounded-xl border border-line bg-card divide-y divide-line">
            {d.groups.map((g) => <Line key={g.key} g={g} />)}
          </ul>
        </section>
      ))}

      {next && (
        <button onClick={() => load(next)} disabled={busy} className="btn-secondary">
          {busy ? "Loading…" : "Show older"}
        </button>
      )}
    </div>
  );
}
