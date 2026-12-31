"use client";

import { useEffect, useState } from "react";
import { api, me, ApiError, User, ROLE_LABEL } from "@/lib/api";
import PasswordStrength from "@/components/PasswordStrength";
import { PageHeader, Badge } from "@/components/ui";
import NavIcon from "@/components/NavIcons";
import { useNotice, missing } from "@/components/Toast";
import TextSize from "@/components/TextSize";
import Avatar from "@/components/Avatar";
import ProfilePicture from "@/components/ProfilePicture";
import { impersonationInfo } from "@/lib/api";

type Availability = { phone: boolean; email: boolean; online_payments: boolean };

export default function AccountPage() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [saving, setSaving] = useState(false);
  const setNotice = useNotice();
  const support = impersonationInfo() !== null;     // a picture is the person's own to choose

  // --- email verification ---
  const [user, setUser] = useState<User | null>(null);
  const [avail, setAvail] = useState<Availability | null>(null);
  const [codeSent, setCodeSent] = useState(false);
  const [code, setCode] = useState("");
  const [vBusy, setVBusy] = useState(false);

  useEffect(() => {
    me().then(setUser).catch(() => {});
    api<Availability>("/api/verify/availability").then(setAvail).catch(() => {});
  }, []);

  // --- two-factor ---
  const [tfaBusy, setTfaBusy] = useState(false);

  async function toggleTwoFactor(enable: boolean) {
    setTfaBusy(true); setNotice(null);
    try {
      await api(`/api/auth/2fa/${enable ? "enable" : "disable"}`, { method: "POST" });
      setUser((u) => (u ? { ...u, two_factor_enabled: enable } : u));
      setNotice({
        kind: "ok",
        text: enable
          ? "Two-factor sign-in is on. You'll enter an emailed code at each login."
          : "Two-factor sign-in is off.",
      });
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not update two-factor." });
    } finally { setTfaBusy(false); }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (missing([
      [!current, "current-password", "Enter your current password."],
      [next.length < 8, "new-password", "Use at least 8 characters."],
      [next !== confirm, "confirm-password", "This is not the same as the new password."],
    ])) return;
    setSaving(true); setNotice(null);
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: current, new_password: next }),
      });
      setNotice({ kind: "ok", text: "Password changed. Use it the next time you sign in." });
      setCurrent(""); setNext(""); setConfirm("");
    } catch (e) {
      setNotice({
        kind: "err",
        text: e instanceof ApiError ? e.message : "Could not change the password.",
      });
    } finally { setSaving(false); }
  }

  async function sendCode() {
    setVBusy(true); setNotice(null);
    try {
      const r = await api<{ sent: boolean; note: string }>("/api/verify/request", {
        method: "POST", body: JSON.stringify({ channel: "email" }),
      });
      setCodeSent(r.sent);
      setNotice({ kind: r.sent ? "ok" : "err", text: r.note });
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not send the code." });
    } finally { setVBusy(false); }
  }

  async function confirmCode() {
    if (!code.trim()) return;
    setVBusy(true); setNotice(null);
    try {
      await api("/api/verify/confirm", {
        method: "POST", body: JSON.stringify({ channel: "email", code: code.trim() }),
      });
      setNotice({ kind: "ok", text: "Email verified. Thank you." });
      setCodeSent(false); setCode("");
      setUser((u) => (u ? { ...u, email_verified: true } : u));
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not verify the code." });
    } finally { setVBusy(false); }
  }

  return (
    <div className="space-y-5 max-w-md">
      <PageHeader icon={<NavIcon name="account" className="h-5 w-5" />}
        title="Account"
        subtitle="Your picture, email, text size and password." />

      {/* ---- profile header ---- */}
      {user && (
        <div className="rounded-xl bg-ink text-white p-5 flex items-center gap-4 relative overflow-hidden fiyox-rise">
          <div className="absolute top-0 right-0 w-20 h-20 bg-brass/80 [clip-path:polygon(100%_0,0_0,100%_100%)]" />
          <Avatar first={user.first_name} last={user.last_name} className="h-20 w-20 bg-brass text-2xl text-ink ring-2 ring-white/20" />
          <div className="min-w-0">
            <p className="text-lg font-semibold leading-snug break-words">{user.first_name} {user.last_name}</p>
            <p className="text-sm text-white/70 break-all">{user.email}</p>
            <span className="inline-block mt-1 rounded-full bg-white/10 px-2.5 py-0.5 text-xs text-brass">
              {ROLE_LABEL[user.role] ?? user.role}
            </span>
            {user.role !== "student" && !support && <ProfilePicture />}
            {user.last_login_at && (
              <p className="text-[0.75rem] text-white/50 mt-1.5">
                Last signed in: {new Date(user.last_login_at).toLocaleString()}
              </p>
            )}
          </div>
        </div>
      )}

      {/* ---- email verification ---- */}
      {user && (
        <section className="rounded-lg border border-line bg-card p-4 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm font-medium">Email address</p>
              <p className="text-sm text-ink-soft break-all">{user.email}</p>
            </div>
            {user.email_verified ? (
              <Badge tone="success" dot className="shrink-0">Verified</Badge>
            ) : (
              <Badge tone="warning" dot className="shrink-0">Not verified</Badge>
            )}
          </div>

          {!user.email_verified && avail && !avail.email && (
            <p className="text-xs text-ink-soft border border-dashed border-line rounded-md p-3">
              Email verification isn&apos;t switched on yet. It becomes available once
              your school connects an email service. If this address is wrong, ask
              your school admin to correct it.
            </p>
          )}

          {!user.email_verified && avail && avail.email && (
            <div className="space-y-3">
              {!codeSent ? (
                <button onClick={sendCode} disabled={vBusy}
                        className="btn-primary">
                  {vBusy ? "Sending…" : "Send verification code"}
                </button>
              ) : (
                <div className="flex flex-wrap items-end gap-2">
                  <label className="block">
                    <span className="block text-xs text-ink-soft mb-1">6-digit code from your email</span>
                    <input inputMode="numeric" value={code} maxLength={6}
                           onChange={(e) => setCode(e.target.value)}
                           className="w-32 rounded border border-line px-3 py-2 text-sm tracking-widest text-center" />
                  </label>
                  <button onClick={confirmCode} disabled={vBusy || !code.trim()}
                          className="btn-primary">
                    {vBusy ? "Checking…" : "Verify"}
                  </button>
                  <button onClick={sendCode} disabled={vBusy}
                          className="text-sm text-ink-soft underline underline-offset-2">
                    Resend
                  </button>
                </div>
              )}
            </div>
          )}

        </section>
      )}

      <TextSize />

      {/* ---- two-factor authentication ---- */}
      {user && user.role !== "super_admin" && (
        <section className="rounded-lg border border-line bg-card p-4 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm font-medium">Two-factor sign-in</p>
              <p className="text-sm text-ink-soft mt-0.5">
                Adds a one-time code, emailed at each login, on top of your password.
              </p>
            </div>
            {user.two_factor_enabled ? (
              <Badge tone="success" dot className="shrink-0">On</Badge>
            ) : (
              <Badge tone="neutral" dot className="shrink-0">Off</Badge>
            )}
          </div>

          {!user.email_verified ? (
            <p className="text-xs text-ink-soft border border-dashed border-line rounded-md p-3">
              Verify your email above first — two-factor codes are sent there.
            </p>
          ) : user.two_factor_enabled ? (
            <button onClick={() => toggleTwoFactor(false)} disabled={tfaBusy}
                    className="btn-secondary">
              {tfaBusy ? "Saving…" : "Turn off"}
            </button>
          ) : (
            <button onClick={() => toggleTwoFactor(true)} disabled={tfaBusy}
                    className="btn-primary">
              {tfaBusy ? "Saving…" : "Turn on two-factor"}
            </button>
          )}

        </section>
      )}

      {/* ---- change password ---- */}
      <form noValidate onSubmit={submit} className="rounded-lg border border-line bg-card p-4 space-y-3">
        <p className="text-sm font-medium">Change password</p>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Current password</span>
          <input data-field="current-password" type="password" required value={current} autoComplete="current-password"
                 onChange={(e) => setCurrent(e.target.value)}
                 className="w-full rounded border border-line px-3 py-2 text-sm" />
        </label>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">New password</span>
          <input data-field="new-password" type="password" required value={next} autoComplete="new-password"
                 onChange={(e) => setNext(e.target.value)}
                 className="w-full rounded border border-line px-3 py-2 text-sm" />
          <PasswordStrength value={next} />
        </label>
        <label className="block">
          <span className="block text-xs text-ink-soft mb-1">Confirm new password</span>
          <input data-field="confirm-password" type="password" required value={confirm} autoComplete="new-password"
                 onChange={(e) => setConfirm(e.target.value)}
                 className="w-full rounded border border-line px-3 py-2 text-sm" />
        </label>
        <div className="flex items-center gap-3">
          <button type="submit" disabled={saving}
                  className="btn-primary">
            {saving ? "Saving…" : "Change password"}
          </button>
        </div>
      </form>
    </div>
  );
}
