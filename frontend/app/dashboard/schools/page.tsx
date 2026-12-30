"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import SchoolPayouts from "@/components/SchoolPayouts";
import { openSchoolAsAdmin } from "@/lib/session";
import { useNotice, missing } from "@/components/Toast";
import { ask, askText } from "@/components/Ask";

type SchoolRow = {
  id: string; name: string; slug: string; state: string | null;
  phone: string | null; students: number;
  proprietors: number; admins: number; principals: number; bursars: number; teachers: number; parents: number;
  active_accounts: number;
  ai_comments_enabled: boolean;
  created_at: string | null;
};

type ClosedSchool = { id: string; name: string; slug: string; closed_at: string; records: number;
                      erasable_from?: string; erasable?: boolean };
type ErasedSchool = { id: string; name: string; closed_at: string; erased_at: string; records: number };

const longDate = (iso: string) => new Date(iso).toLocaleDateString("en-GB",
  { day: "numeric", month: "long", year: "numeric", timeZone: "Africa/Lagos" });

/** The written confirmation the pilot agreement promises a departing school. */
const erasureLetter = (s: ErasedSchool) =>
  `Fiyox confirms that all records of ${s.name} were permanently deleted from the live Fiyox system on ${longDate(s.erased_at)} (${s.records.toLocaleString("en-GB")} records). Backup copies made before that date are deleted automatically within 30 days of it. Reference: ${s.id}`;

type DemoReq = {
  id: string; school_name: string; contact_name: string; email: string;
  phone: string | null; message: string | null; handled: boolean; created_at: string;
};

function slugify(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40);
}

/** The message sits at the top; bring it into view for buttons further down. */

export default function SchoolsConsole() {
  const router = useRouter();
  const [schools, setSchools] = useState<SchoolRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const setNotice = useNotice();
  const [slugTouched, setSlugTouched] = useState(false);
  const [form, setForm] = useState({
    name: "", slug: "", state: "", phone: "",
    admin_first_name: "", admin_last_name: "", admin_email: "", admin_password: "",
  });
  // shown exactly once after creation — the credentials you hand to the school
  const [handover, setHandover] = useState<{ school: string; email: string; password: string } | null>(null);
  // add-account panel (create a Principal / Admin / Bursar for a school)
  const [accountFor, setAccountFor] = useState<SchoolRow | null>(null);
  const [acctForm, setAcctForm] = useState({ role: "proprietor", first_name: "", last_name: "", email: "" });

  const [departed, setDeparted] = useState<{ closed: ClosedSchool[]; erased: ErasedSchool[] } | null>(null);
  const [demoReqs, setDemoReqs] = useState<DemoReq[] | null>(null);

  const loadDemos = useCallback(async () => {
    try { setDemoReqs(await api<DemoReq[]>("/api/demo-requests")); }
    catch { /* non-fatal */ }
  }, []);
  useEffect(() => { loadDemos(); }, [loadDemos]);

  async function toggleHandled(r: DemoReq) {
    setBusy(true);
    try {
      await api(`/api/demo-requests/${r.id}?handled=${!r.handled}`, { method: "PATCH" });
      await loadDemos();
    } catch { /* non-fatal */ } finally { setBusy(false); }
  }

  const load = useCallback(async () => {
    try { setSchools(await api<SchoolRow[]>("/api/schools")); }
    catch { setNotice({ kind: "err", text: "Could not load the schools list." }); }
    try { setDeparted(await api<{ closed: ClosedSchool[]; erased: ErasedSchool[] }>("/api/schools/departed")); }
    catch { /* non-fatal */ }
  }, []);
  useEffect(() => { load(); }, [load]);

  function setName(name: string) {
    setForm((f) => ({ ...f, name, slug: slugTouched ? f.slug : slugify(name) }));
  }

  function generatePassword() {
    const chars = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789";
    let out = "";
    const rnd = new Uint32Array(10);
    crypto.getRandomValues(rnd);
    for (const n of rnd) out += chars[n % chars.length];
    setForm((f) => ({ ...f, admin_password: out }));
  }

  async function openAsAdmin(s: SchoolRow, page = "") {
    setBusy(true); setNotice(null);
    try {
      await openSchoolAsAdmin(s.id);
      router.push(`/dashboard${page}`);
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not open this school." });
      setBusy(false);
    }
  }

  async function toggleAi(s: SchoolRow) {
    const next = !s.ai_comments_enabled;
    if (next && !await ask(
      `Switch on AI report card comments for ${s.name}?\n\nEach student's first name and results will be sent to an AI company to draft comments.`,
      { yes: "Switch on" })) return;
    setBusy(true); setNotice(null);
    try {
      await api(`/api/schools/${s.id}/ai-comments`, {
        method: "PATCH", body: JSON.stringify({ enabled: next }),
      });
      setNotice({ kind: "ok", text: `AI comments are now ${next ? "on" : "off"} for ${s.name}.` });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not change AI comments." });
    } finally { setBusy(false); }
  }

  async function offboardSchool(s: SchoolRow) {
    const typed = await askText(
      `Offboard ${s.name}?\n\nEvery account in this school (${s.active_accounts} active) stops signing in immediately. Its records are kept, and you can reopen it under Closed schools. Deleting the records becomes possible after 7 days.\n\nThe school should download its full data export first.`,
      { label: `Type ${s.name} to confirm`, mustEqual: s.name, required: true, yes: "Offboard school", danger: true });
    if (typed === null) return;
    setBusy(true); setNotice(null);
    try {
      const r = await api<{ accounts_blocked: number; note: string }>(
        `/api/schools/${s.id}`, { method: "DELETE" });
      setNotice({ kind: "ok",
        text: `${s.name} offboarded — ${r.accounts_blocked} account(s) blocked. ${r.note}` });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not offboard the school." });
    } finally { setBusy(false); }
  }

  async function reopenSchool(s: ClosedSchool) {
    if (!await ask(`Reopen ${s.name}?\n\nIts records come back as they were, and the accounts that were working when it was closed can sign in again with their old passwords.`, { yes: "Reopen school" })) return;
    setBusy(true); setNotice(null);
    try {
      const r = await api<{ name: string; accounts_restored: number; accounts_still_inactive: number;
                            email_taken: { name: string; email: string }[]; check_accounts: boolean }>(
        `/api/schools/${s.id}/reopen`, { method: "POST" });
      const parts = [`${r.name} is open again. ${r.accounts_restored} account${r.accounts_restored === 1 ? "" : "s"} can sign in.`];
      if (r.accounts_still_inactive > 0)
        parts.push(`${r.accounts_still_inactive} had been deactivated before closing and stayed that way.`);
      if (r.email_taken.length > 0)
        parts.push(`Not restored, because the email now belongs to another account: ${r.email_taken.map((a) => `${a.name} (${a.email})`).join(", ")}.`);
      if (r.check_accounts)
        parts.push("Please check its Users page: accounts that were deactivated before closing are active again.");
      setNotice({ kind: "ok", text: parts.join(" ") });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not reopen the school. Nothing was changed." });
    } finally { setBusy(false); }
  }

  async function eraseSchool(s: ClosedSchool) {
    const typed = await askText(
      `Permanently delete all ${s.records.toLocaleString("en-GB")} records of ${s.name}?\n\nThis removes its students, parents, staff, results, fees and everything else. It cannot be undone.\n\nMake sure the school has its data export first.`,
      { label: `Type ${s.name} to confirm`, mustEqual: s.name, required: true, yes: "Delete for ever", danger: true });
    if (typed === null) return;
    setBusy(true); setNotice(null);
    try {
      const r = await api<ErasedSchool>(`/api/schools/${s.id}/erase`, {
        method: "POST", body: JSON.stringify({ confirm_name: typed }),
      });
      setNotice({ kind: "ok",
        text: `${r.name}: ${r.records.toLocaleString("en-GB")} records permanently deleted. Copy the confirmation below to send to the school.` });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not delete the records. Nothing was changed." });
    } finally { setBusy(false); }
  }

  async function copyLetter(s: ErasedSchool) {
    try {
      await navigator.clipboard.writeText(erasureLetter(s));
      setNotice({ kind: "ok", text: `Confirmation for ${s.name} copied.` });
    } catch { setNotice({ kind: "err", text: "Could not copy. Select the text and copy it by hand." }); }
  }

  async function createAccount() {
    if (!accountFor) return;
    const { role, first_name, last_name, email } = acctForm;
    if (missing([
      [!/^\S+@\S+\.\S+$/.test(email.trim()), "acct-email", "Enter an email address, like name@example.com."],
      [!first_name.trim(), "acct-first", "Enter the first name."],
      [!last_name.trim(), "acct-last", "Enter the last name."],
    ])) return;
    setBusy(true); setNotice(null);
    try {
      const r = await api<{ email: string; password: string; role: string }>(
        `/api/schools/${accountFor.id}/accounts`,
        { method: "POST", body: JSON.stringify({ role, first_name, last_name, email }) });
      const label = role === "proprietor" ? "Proprietor" : role === "principal" ? "Principal" : role === "bursar" ? "Bursar" : "Admin";
      setHandover({ school: `${accountFor.name} · ${label}`, email: r.email, password: r.password });
      setAccountFor(null);
      setAcctForm({ role: "proprietor", first_name: "", last_name: "", email: "" });
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not create the account." });
    } finally { setBusy(false); }
  }

  async function createSchool() {
    if (missing([
      [!form.name.trim(), "school-name", "Enter the school's name."],
      [!form.slug.trim(), "school-slug", "Enter a web name."],
      [!form.admin_first_name.trim(), "admin-first", "Enter the admin's first name."],
      [!form.admin_last_name.trim(), "admin-last", "Enter the admin's last name."],
      [!/^\S+@\S+\.\S+$/.test(form.admin_email.trim()), "admin-email", "Enter an email address, like name@example.com."],
      [!form.admin_password.trim(), "admin-password", "Enter a temporary password."],
    ])) return;
    setBusy(true); setNotice(null);
    try {
      await api("/api/schools", {
        method: "POST",
        body: JSON.stringify({
          name: form.name.trim(), slug: form.slug.trim(),
          state: form.state.trim() || null, phone: form.phone.trim() || null,
          admin_first_name: form.admin_first_name.trim(),
          admin_last_name: form.admin_last_name.trim(),
          admin_email: form.admin_email.trim().toLowerCase(),
          admin_password: form.admin_password,
        }),
      });
      setHandover({ school: form.name.trim(), email: form.admin_email.trim().toLowerCase(),
                    password: form.admin_password });
      setForm({ name: "", slug: "", state: "", phone: "",
                admin_first_name: "", admin_last_name: "", admin_email: "", admin_password: "" });
      setSlugTouched(false);
      await load();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not create the school." });
    } finally { setBusy(false); }
  }

  return (
    <div className="max-w-6xl space-y-6">
      <header>
        <h1 className="text-2xl font-bold">Schools</h1>
        <p className="text-sm text-ink-soft mt-1">
          The platform console. Each school you create here is a fully isolated
          tenant with its own admin — nothing is shared between schools.
        </p>
      </header>


      {/* credentials handover — shown once */}
      {handover && (
        <section className="rounded-lg border border-ledger/40 bg-ledger/10 p-4 space-y-2">
          <p className="text-sm font-semibold">{handover.school} is ready.</p>
          <p className="text-sm">
            Send these sign-in details to the person. They are shown only this once:
          </p>
          <div className="rounded-md bg-white border border-line p-3 font-mono text-sm space-y-1">
            <div>Site: &nbsp;{typeof window !== "undefined" ? window.location.origin : ""}/login</div>
            <div>Email: {handover.email}</div>
            <div>Password: {handover.password}</div>
          </div>
          <p className="text-xs text-ink-soft">
            They choose their own password at the first sign-in. If the email is wrong,
            correct it under Manage accounts.
          </p>
          <button onClick={() => setHandover(null)}
                  className="text-xs text-ink-soft underline underline-offset-2">
            I have copied these — dismiss
          </button>
        </section>
      )}

      {/* add an account (principal / admin / bursar) to a school */}
      {accountFor && (
        <section className="rounded-lg border border-brass bg-brass/10 p-4 space-y-3 max-w-2xl">
          <div className="flex items-baseline justify-between gap-2">
            <p className="text-sm font-medium">Add an account to {accountFor.name}</p>
            <button onClick={() => setAccountFor(null)}
                    className="text-xs text-ink-soft underline underline-offset-2">Close</button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <select value={acctForm.role}
                    onChange={(e) => setAcctForm({ ...acctForm, role: e.target.value })}
                    className="rounded border border-line px-2 py-1.5 text-sm">
              <option value="proprietor">Proprietor (final word on money)</option>
              <option value="principal">Principal</option>
              <option value="school_admin">Admin</option>
              <option value="bursar">Bursar</option>
            </select>
            <input data-field="acct-email" value={acctForm.email} type="email" placeholder="Email"
                   onChange={(e) => setAcctForm({ ...acctForm, email: e.target.value })}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <input data-field="acct-first" value={acctForm.first_name} placeholder="First name"
                   onChange={(e) => setAcctForm({ ...acctForm, first_name: e.target.value })}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
            <input data-field="acct-last" value={acctForm.last_name} placeholder="Last name"
                   onChange={(e) => setAcctForm({ ...acctForm, last_name: e.target.value })}
                   className="rounded border border-line px-2 py-1.5 text-sm" />
          </div>
          <p className="text-xs text-ink-soft">
            A one-time password is generated and shown once, for you to hand over.
          </p>
          <button onClick={createAccount} disabled={busy}
                  className="btn-primary">
            {busy ? "Creating…" : "Create account"}
          </button>
        </section>
      )}

      {/* create a school */}
      <section className="rounded-lg border border-line bg-card p-4 space-y-3">
        <p className="text-sm font-medium">Onboard a new school</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <input data-field="school-name" value={form.name} placeholder="School name"
                 onChange={(e) => setName(e.target.value)}
                 className="rounded border border-line px-2 py-1.5 text-sm sm:col-span-2" />
          <input data-field="school-slug" value={form.slug} placeholder="Web name (automatic)"
                 onChange={(e) => { setSlugTouched(true); setForm({ ...form, slug: e.target.value }); }}
                 className="rounded border border-line px-2 py-1.5 text-sm font-mono" />
          <input value={form.state} placeholder="State (e.g. Adamawa)"
                 onChange={(e) => setForm({ ...form, state: e.target.value })}
                 className="rounded border border-line px-2 py-1.5 text-sm" />
          <input value={form.phone} placeholder="School phone (optional)"
                 onChange={(e) => setForm({ ...form, phone: e.target.value })}
                 className="rounded border border-line px-2 py-1.5 text-sm sm:col-span-2" />
        </div>

        <p className="text-xs font-medium text-ink-soft pt-1">The school&apos;s first admin</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <input data-field="admin-first" value={form.admin_first_name} placeholder="First name"
                 onChange={(e) => setForm({ ...form, admin_first_name: e.target.value })}
                 className="rounded border border-line px-2 py-1.5 text-sm" />
          <input data-field="admin-last" value={form.admin_last_name} placeholder="Last name"
                 onChange={(e) => setForm({ ...form, admin_last_name: e.target.value })}
                 className="rounded border border-line px-2 py-1.5 text-sm" />
          <input data-field="admin-email" value={form.admin_email} placeholder="Admin email" type="email"
                 onChange={(e) => setForm({ ...form, admin_email: e.target.value })}
                 className="rounded border border-line px-2 py-1.5 text-sm" />
          <div className="flex flex-wrap gap-2">
            <input data-field="admin-password" value={form.admin_password} placeholder="Temporary password"
                   onChange={(e) => setForm({ ...form, admin_password: e.target.value })}
                   className="flex-1 basis-52 rounded border border-line px-2 py-1.5 text-sm font-mono" />
            <button onClick={generatePassword}
                    className="rounded-md border border-line px-3 py-1.5 text-xs hover:border-ink">
              Generate
            </button>
          </div>
        </div>

        <button onClick={createSchool} disabled={busy}
                className="btn-primary">
          {busy ? "Creating…" : "Create school + admin"}
        </button>
      </section>

      {/* the estate */}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">
          All schools {schools ? `(${schools.length})` : ""}
        </h2>
        {schools === null && <p className="text-sm text-ink-soft">Loading…</p>}
        {schools && schools.length === 0 && (
          <p className="text-sm text-ink-soft">No schools yet — create the first above.</p>
        )}
        {schools && schools.length > 0 && (
          <div className="overflow-x-auto rounded-lg border border-line bg-card">
            <table className="table-premium min-w-[860px] w-full text-sm">
              <thead>
                <tr className="bg-ink text-white text-left">
                  <th className="px-3 py-2 font-medium">School</th>
                  <th className="px-3 py-2 font-medium text-right">Students</th>
                  <th className="px-3 py-2 font-medium text-right">Teachers</th>
                  <th className="px-3 py-2 font-medium text-right">Parents</th>
                  <th className="px-3 py-2 font-medium text-right">Admins</th>
                  <th className="px-3 py-2 font-medium text-right">Bursars</th>
                  <th className="px-3 py-2 font-medium">AI comments</th>
                  <th className="px-3 py-2 font-medium">Onboarded</th>
                  <th className="px-3 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {schools.map((s, i) => (
                  <tr key={s.id} className={i % 2 ? "bg-paper/50" : ""}>
                    <td className="px-3 py-2">
                      <div className="font-medium">{s.name}</div>
                      <div className="text-xs text-ink-soft font-mono">
                        {s.slug}{s.state ? ` · ${s.state}` : ""}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right tabular">{s.students}</td>
                    <td className="px-3 py-2 text-right tabular">{s.teachers}</td>
                    <td className="px-3 py-2 text-right tabular">{s.parents}</td>
                    <td className="px-3 py-2 text-right tabular">{s.admins}</td>
                    <td className="px-3 py-2 text-right tabular">{s.bursars}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <button type="button" role="switch" onClick={() => toggleAi(s)} disabled={busy}
                              aria-checked={!!s.ai_comments_enabled}
                              aria-label={`AI report card comments for ${s.name}`}
                              className="inline-flex items-center gap-2 text-xs disabled:opacity-50">
                        <span className={`relative shrink-0 h-5 w-9 rounded-full transition-colors ${s.ai_comments_enabled ? "bg-ledger" : "bg-ink-soft/40"}`}>
                          <span className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white transition-transform ${s.ai_comments_enabled ? "translate-x-4" : ""}`} />
                        </span>
                        {s.ai_comments_enabled ? "On" : "Off"}
                      </button>
                    </td>
                    <td className="px-3 py-2 text-xs text-ink-soft">{s.created_at ?? "—"}</td>
                    <td className="px-3 py-2 text-right">
                      <button onClick={() => openAsAdmin(s)} disabled={busy}
                              className="text-ledger underline underline-offset-2 hover:opacity-70 disabled:opacity-50 text-xs mr-3 whitespace-nowrap">
                        Open as admin
                      </button>
                      <button onClick={() => { setAccountFor(s); setNotice(null); }} disabled={busy}
                              className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50 text-xs mr-3 whitespace-nowrap">
                        Add account
                      </button>
                      <button onClick={() => openAsAdmin(s, "/users")} disabled={busy}
                              title="Change an email or name, reset a password or close an account"
                              className="text-ink underline underline-offset-2 hover:text-ink-soft disabled:opacity-50 text-xs mr-3 whitespace-nowrap">
                        Manage accounts
                      </button>
                      <button onClick={() => offboardSchool(s)} disabled={busy}
                              className="text-sanction underline underline-offset-2 hover:opacity-70 disabled:opacity-50 text-xs">
                        Offboard
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <SchoolPayouts schools={schools} />

      {/* schools that have left: delete their records, keep the proof */}
      {departed && (departed.closed.length > 0 || departed.erased.length > 0) && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">
            Closed schools ({departed.closed.length})
          </h2>
          {departed.closed.length > 0 && (
            <>
              <p className="text-sm text-ink-soft">
                Nobody can sign in to these schools, but their records are still stored. You can reopen a school until its records are deleted.
              </p>
              <ul className="rounded-lg border border-line bg-card divide-y divide-line">
                {departed.closed.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                    <div className="min-w-0">
                      <p className="text-sm font-medium">{s.name}</p>
                      <p className="text-xs text-ink-soft mt-0.5">
                        Closed {longDate(s.closed_at)} · {s.records.toLocaleString("en-GB")} records stored
                        {s.erasable === false && s.erasable_from && ` · Can be deleted from ${longDate(s.erasable_from)}`}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                    <button onClick={() => reopenSchool(s)} disabled={busy}
                            className="shrink-0 rounded-md border border-line px-3 py-1.5 text-xs font-medium text-ink hover:border-ledger hover:text-ledger disabled:opacity-50">
                      Reopen school
                    </button>
                    <button onClick={() => eraseSchool(s)} disabled={busy || s.erasable === false}
                            className="shrink-0 rounded-md border border-sanction/50 px-3 py-1.5 text-xs font-medium text-sanction hover:bg-sanction/10 disabled:opacity-50">
                      Delete records permanently
                    </button>
                    </div>
                  </li>
                ))}
              </ul>
            </>
          )}
          {departed.erased.length > 0 && (
            <>
              <h3 className="pt-2 text-sm font-medium">Deletion confirmations</h3>
              <ul className="space-y-2">
                {departed.erased.map((s) => (
                  <li key={s.id} className="rounded-lg border border-line bg-paper/50 p-3">
                    <p className="text-sm">{erasureLetter(s)}</p>
                    <button onClick={() => copyLetter(s)}
                            className="mt-2 text-xs underline underline-offset-2 text-ink-soft hover:text-ink">
                      Copy for the school
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}

      {/* demo requests from the landing page */}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">
          Demo requests {demoReqs ? `(${demoReqs.filter((d) => !d.handled).length} new)` : ""}
        </h2>
        {demoReqs && demoReqs.length === 0 && (
          <p className="text-sm text-ink-soft">No demo requests yet.</p>
        )}
        {demoReqs && demoReqs.length > 0 && (
          <div className="space-y-2">
            {demoReqs.map((r) => (
              <div key={r.id}
                   className={`rounded-lg border p-3 ${r.handled ? "border-line bg-paper/50 opacity-70" : "border-brass/40 bg-brass/5"}`}>
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div className="font-medium">
                    {r.school_name}
                    <span className="ml-2 text-xs font-normal text-ink-soft">{r.created_at}</span>
                  </div>
                  <button onClick={() => toggleHandled(r)} disabled={busy}
                          className="text-xs underline underline-offset-2 text-ink-soft hover:text-ink disabled:opacity-50">
                    {r.handled ? "Mark as new" : "Mark handled"}
                  </button>
                </div>
                <div className="mt-1 text-sm">
                  {r.contact_name} · <a href={`mailto:${r.email}`} className="text-ink underline underline-offset-2">{r.email}</a>
                  {r.phone ? ` · ${r.phone}` : ""}
                </div>
                {r.message && <p className="mt-1 text-sm text-ink-soft">{r.message}</p>}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
