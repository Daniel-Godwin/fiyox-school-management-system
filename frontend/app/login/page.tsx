"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { login, verifyTwoFactor, ApiError } from "@/lib/api";
import FiyoxLoader from "@/components/FiyoxLoader";

const ICON = "h-[18px] w-[18px]";
const MailIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
       strokeLinecap="round" strokeLinejoin="round" className={ICON} aria-hidden="true">
    <rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" />
  </svg>
);
const LockIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
       strokeLinecap="round" strokeLinejoin="round" className={ICON} aria-hidden="true">
    <rect x="4" y="11" width="16" height="10" rx="2" /><path d="M8 11V7a4 4 0 0 1 8 0v4" />
  </svg>
);
const KeyIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
       strokeLinecap="round" strokeLinejoin="round" className={ICON} aria-hidden="true">
    <circle cx="7.5" cy="15.5" r="3.5" /><path d="m10 13 8-8M16 3l3 3-3 3" />
  </svg>
);
const Eye = ({ off }: { off?: boolean }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
       strokeLinecap="round" strokeLinejoin="round" className={ICON} aria-hidden="true">
    {off
      ? <><path d="M9.9 4.24A9.1 9.1 0 0 1 12 4c7 0 10 8 10 8a18 18 0 0 1-2.16 3.19M6.6 6.6A18 18 0 0 0 2 12s3 8 10 8a9 9 0 0 0 5.4-1.6" /><path d="m2 2 20 20" /></>
      : <><path d="M2 12s3-8 10-8 10 8 10 8-3 8-10 8-10-8-10-8Z" /><circle cx="12" cy="12" r="3" /></>}
  </svg>
);

const INPUT =
  "w-full rounded-lg border border-line bg-white pl-11 pr-3 py-2.5 text-sm " +
  "placeholder:text-ink-soft/50";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [challenge, setChallenge] = useState<string | null>(null);
  const [code, setCode] = useState("");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r = await login(email.trim().toLowerCase(), password);
      if (r.twoFactor) {
        setChallenge(r.challenge);
        setBusy(false);
        return;
      }
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server");
      setBusy(false);
    }
  }

  async function onVerify(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await verifyTwoFactor(challenge!, code.trim());
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server");
      setBusy(false);
    }
  }

  return (
    <main className="relative min-h-screen flex items-center justify-center p-4 overflow-hidden bg-gradient-to-br from-paper via-white to-[#e9edf3]">
      <div className="fiyox-float pointer-events-none absolute -top-28 -left-24 h-72 w-72 rounded-full bg-ink/5 blur-3xl" />
      <div className="fiyox-float--2 pointer-events-none absolute -bottom-28 -right-20 h-80 w-80 rounded-full bg-brass/10 blur-3xl" />

      <div className="relative w-full max-w-sm">
        <div className="rounded-2xl overflow-hidden bg-card ring-1 ring-ink/5 shadow-[0_28px_80px_-28px_rgba(11,31,58,0.45)]">
          {/* brass top accent */}
          <div className="h-1 w-full bg-gradient-to-r from-brass/60 via-brass to-brass/60" />

          {/* header */}
          <div className="bg-ink text-white px-7 pt-7 pb-6">
            <img src="/fiyox-logo-white.png" alt="Fiyox School Management System"
                 style={{ height: 56, width: "auto" }} />
            <p className="mt-3 text-sm text-white/65">Results · Fees · Attendance</p>
          </div>

          {/* form */}
          {challenge ? (
            <form onSubmit={onVerify} className="px-7 py-7 space-y-5">
              <div>
                <h1 className="text-lg font-semibold text-ink">Check your email</h1>
                <p className="mt-1 text-sm text-ink-soft">
                  We sent a 6-digit code to{" "}
                  <span className="font-medium text-ink break-all">{email}</span>.
                </p>
              </div>
              <div>
                <label htmlFor="code" className="block text-sm font-medium text-ink mb-1.5">
                  Sign-in code
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute inset-y-0 left-0 grid w-11 place-items-center text-ink-soft/55">
                    <KeyIcon />
                  </span>
                  <input id="code" inputMode="numeric" maxLength={6} required autoFocus
                         value={code} onChange={(e) => setCode(e.target.value)}
                         className={`${INPUT} tracking-[0.4em] text-center font-medium`} />
                </div>
              </div>
              {error && <p role="alert" className="text-sanction text-sm">{error}</p>}
              <button type="submit" disabled={busy} className="btn-primary btn-lg w-full">
                {busy ? (<><FiyoxLoader size={18} tone="dark" /> Verifying…</>) : "Verify & sign in"}
              </button>
              <button type="button"
                      onClick={() => { setChallenge(null); setCode(""); setError(null); }}
                      className="w-full text-sm text-ink-soft hover:text-ink">
                ← Back to sign in
              </button>
            </form>
          ) : (
            <form onSubmit={onSubmit} className="px-7 py-7 space-y-5">
              <div>
                <h1 className="text-lg font-semibold text-ink">Sign in</h1>
                <p className="mt-1 text-sm text-ink-soft">Welcome back — sign in to your school.</p>
              </div>

              <div>
                <label htmlFor="email" className="block text-sm font-medium text-ink mb-1.5">
                  Email
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute inset-y-0 left-0 grid w-11 place-items-center text-ink-soft/55">
                    <MailIcon />
                  </span>
                  <input id="email" type="email" suppressHydrationWarning required
                         autoComplete="email" autoCapitalize="none" autoCorrect="off"
                         spellCheck={false} inputMode="email" value={email}
                         onChange={(e) => setEmail(e.target.value)}
                         className={INPUT} placeholder="you@school.ng" />
                </div>
              </div>

              <div>
                <label htmlFor="password" className="block text-sm font-medium text-ink mb-1.5">
                  Password
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute inset-y-0 left-0 grid w-11 place-items-center text-ink-soft/55">
                    <LockIcon />
                  </span>
                  <input id="password" type={showPassword ? "text" : "password"}
                         suppressHydrationWarning required autoComplete="current-password"
                         value={password} onChange={(e) => setPassword(e.target.value)}
                         className={`${INPUT} pr-11`} placeholder="••••••••" />
                  <button type="button" onClick={() => setShowPassword((s) => !s)}
                          aria-label={showPassword ? "Hide password" : "Show password"}
                          className="absolute inset-y-0 right-0 grid w-11 place-items-center text-ink-soft/60 hover:text-ink">
                    <Eye off={showPassword} />
                  </button>
                </div>
                <div className="mt-2 text-right">
                  <a href="/forgot-password"
                     className="text-sm text-ink-soft hover:text-ink underline underline-offset-2 decoration-ink/20 hover:decoration-ink">
                    Forgot password?
                  </a>
                </div>
              </div>

              {error && <p role="alert" className="text-sanction text-sm">{error}</p>}

              <button type="submit" disabled={busy} className="btn-primary btn-lg w-full">
                {busy ? (<><FiyoxLoader size={18} tone="dark" /> Signing in…</>) : "Sign in"}
              </button>
            </form>
          )}
        </div>

        {!challenge && (
          <p className="text-center text-sm text-ink-soft/70 mt-5 px-4">
            Your school admin creates accounts. Use “Forgot password?” to reset yours by email.
          </p>
        )}
      </div>
    </main>
  );
}
