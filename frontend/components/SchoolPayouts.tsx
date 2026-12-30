"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useToast } from "@/components/Toast";
import { accountLine, ProblemCard, type Account, type OnlineRow } from "@/components/OnlinePayments";
import { ask } from "@/components/Ask";

type Row = { id: string; name: string; account: Account | null; enabled: boolean };
type View = {
  mode: "test" | "live" | null; schools: Row[]; unmatched: OnlineRow[];
  last_check: { day: string; transactions: number; total: number; problems: number } | null;
};
type Found = { code: string; name: string; business: string; bank: string; last4: string; kyshlox_percent: number; mode: string; verified: boolean | null };

const ngn = (n: number) =>
  new Intl.NumberFormat("en-NG", { style: "currency", currency: "NGN", maximumFractionDigits: 2 }).format(n);

/** The platform owner decides which bank account each school's online fees reach. */
export default function SchoolPayouts({ schools }: { schools: unknown }) {
  const toast = useToast();
  const [view, setView] = useState<View | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [bearer, setBearer] = useState("subaccount");
  const [found, setFound] = useState<Found | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setView(await api<View>("/api/online/platform")); } catch { /* non-fatal */ }
  }, []);
  useEffect(() => { load(); }, [load, schools]);

  function open(id: string | null) { setEditing(id); setCode(""); setFound(null); setBearer("subaccount"); }

  async function run(path: string, body: unknown): Promise<unknown> {
    setBusy(true);
    try {
      return await api(`/api/online/platform/${path}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
    } catch (e) {
      toast.err(e instanceof ApiError
        ? (e.status === 422 ? "A subaccount code looks like ACCT_ followed by letters and numbers." : e.message)
        : "Could not reach Fiyox. Check your connection.");
      return null;
    } finally { setBusy(false); }
  }

  if (!view) return null;
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold text-ink-soft uppercase tracking-wide">Online payment accounts</h2>
      <div className="rounded-lg border border-line bg-card p-4 space-y-4">
        <p className="text-sm">
          {view.mode === null ? "Fiyox has no Paystack key yet, so no school can take online payments."
            : view.mode === "test" ? <><b>Test mode.</b> Fiyox is using Paystack&apos;s test key. No real money moves, but test payments do appear on bills, so connect only your test school.</>
            : <><b>Live.</b> Online payments move real money.</>}
        </p>

        {view.unmatched.length > 0 && (
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-sanction">Money that belongs to no known school ({view.unmatched.length})</h3>
            <ul className="space-y-2">{view.unmatched.map((r) => <ProblemCard key={r.id} row={r} canAct onDone={load} />)}</ul>
          </div>
        )}

        <ul className="divide-y divide-line">
          {view.schools.map((s) => (
            <li key={s.id} className="py-3 first:pt-0 space-y-3 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
                <div className="min-w-0 grow basis-64">
                  <p className="font-medium">{s.name}</p>
                  <p className="text-xs text-ink-soft break-words">
                    {s.account ? <>{accountLine(s.account)}. {s.account.bearer === "subaccount" ? "The school" : "Kyshlox"} pays Paystack&apos;s fee. Online payment is {s.enabled ? "on" : "off"}.</>
                      : "No account connected, so parents cannot pay online."}
                  </p>
                  {s.account && !s.account.usable && (
                    <p className="text-xs text-sanction">Connected in {s.account.mode} mode, which does not work with the current key. Connect it again.</p>
                  )}
                </div>
                {editing !== s.id && (
                  <div className="flex gap-3">
                    <button onClick={() => open(s.id)} disabled={busy || view.mode === null} className="btn-secondary btn-sm">
                      {s.account ? "Change" : "Connect"}
                    </button>
                    {s.account && (
                      <button disabled={busy} className="text-xs text-sanction underline underline-offset-2"
                              onClick={async () => {
                                if (await ask(`Stop online payments for ${s.name}?\n\nParents will no longer see a pay button. Payments already made are not affected.`, { yes: "Stop payments", danger: true })
                                  && await run(`${s.id}/disconnect`, null)) { toast.ok("Disconnected."); load(); }
                              }}>Disconnect</button>
                    )}
                  </div>
                )}
              </div>

              {editing === s.id && (
                <div className="rounded-md border border-line bg-paper p-3 space-y-3 max-w-xl">
                  <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
                    e.preventDefault();
                    setFound(await run("look-up", { code }) as Found | null);
                  }}>
                    <label className="block grow basis-52">
                      <span className="block text-xs text-ink-soft mb-1">Subaccount code from Paystack</span>
                      <input autoFocus value={code} placeholder="ACCT_…" spellCheck={false} autoComplete="off"
                             onChange={(e) => { setCode(e.target.value); setFound(null); }}
                             className="w-full rounded border border-line bg-white px-3 py-2 text-sm font-mono" />
                    </label>
                    <button type="submit" disabled={busy || !code.trim()} className="btn-secondary">Look up</button>
                  </form>
                  {found && (
                    <div className="space-y-3">
                      <div className="rounded border border-brass bg-brass/10 p-3">
                        <p className="font-medium break-words">{found.name}</p>
                        <p>{found.bank}, account ending {found.last4}</p>
                        <p className="text-xs text-ink-soft mt-1">
                          Listed on Paystack as {found.business}. {found.kyshlox_percent > 0
                            ? <b className="text-sanction">Kyshlox keeps {found.kyshlox_percent}% of every payment. Set it to 0 on Paystack if that is not agreed.</b>
                            : "Kyshlox keeps nothing from these payments."}
                        </p>
                      </div>
                      {found.verified === false && (
                        <p role="alert" className="rounded border border-sanction/40 bg-sanction/5 p-3">
                          <b>Paystack marks this account as unverified.</b>{" "}
                          {found.mode === "test" ? "That is fine for a test."
                            : "Confirm with the school that the account is its own, then use Verify Subaccounts on Paystack before connecting it."}
                        </p>
                      )}
                      <label className="block">
                        <span className="block text-xs text-ink-soft mb-1">Who pays Paystack&apos;s fee</span>
                        <select value={bearer} onChange={(e) => setBearer(e.target.value)}
                                className="w-full rounded border border-line bg-white px-3 py-2 text-sm">
                          <option value="subaccount">The school (taken from each payment)</option>
                          <option value="account">Kyshlox</option>
                        </select>
                      </label>
                      <p>Check with the school that this is its own account. Fees paid online for <b>{s.name}</b> will go there.</p>
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {found && (
                      <button disabled={busy} className="btn-primary btn-sm" onClick={async () => {
                        if (await run(`${s.id}/connect`, { code: found.code, bearer })) {
                          toast.ok(`${s.name} is connected. Its admin can now switch online payment on.`);
                          open(null); load();
                        }
                      }}>Yes, connect this account</button>
                    )}
                    <button onClick={() => open(null)} disabled={busy} className="btn-secondary btn-sm">Close</button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>

        {view.mode !== null && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3 text-sm">
            <p className="text-ink-soft">
              {view.last_check
                ? <>Last compared with Paystack for {view.last_check.day}: {view.last_check.transactions} payments, {ngn(view.last_check.total)}, {view.last_check.problems === 0 ? "all agree" : `${view.last_check.problems} to look at`}.</>
                : "Not compared with Paystack yet. It happens every night by itself."}
            </p>
            <button disabled={busy} className="btn-secondary btn-sm"
                    onClick={async () => { if (await run("compare", null)) { toast.ok("Compared."); load(); } }}>
              {busy ? "Working…" : "Compare now"}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
