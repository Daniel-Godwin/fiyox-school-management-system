"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import FiyoxLoader from "@/components/FiyoxLoader";
import PasswordStrength from "@/components/PasswordStrength";
import AuthLayout from "@/components/AuthLayout";

type Stage = "request" | "reset" | "done";

const INPUT =
  "w-full rounded-lg border border-line bg-white px-3.5 py-2.5 text-sm placeholder:text-ink-soft/50";
const LABEL = "block text-sm font-medium text-ink mb-1.5";

export default function ForgotPasswordPage() {
  const router = useRouter();
  const [stage, setStage] = useState<Stage>("request");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function requestCode(e: FormEvent) {
    e.preventDefault();
    setError(null); setBusy(true);
    try {
      const r = await api<{ sent: boolean; note: string }>("/api/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      });
      setNote(r.note);
      setStage("reset");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server");
    } finally { setBusy(false); }
  }

  async function doReset(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (next.length < 8) { setError("New password must be at least 8 characters."); return; }
    if (next !== confirm) { setError("New passwords do not match."); return; }
    setBusy(true);
    try {
      await api("/api/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({
          email: email.trim().toLowerCase(), code: code.trim(), new_password: next,
        }),
      });
      setStage("done");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reset the password");
    } finally { setBusy(false); }
  }

  const footer = stage !== "done" ? (
    <p className="text-sm text-ink-soft/70">
      Remembered it? <a href="/login" className="underline underline-offset-2 hover:text-ink">Sign in</a>
    </p>
  ) : undefined;

  return (
    <AuthLayout footer={footer} tagline="Reset your password">
      {stage === "request" && (
        <form onSubmit={requestCode} className="space-y-5">
          <div>
            <h1 className="display text-2xl font-bold text-ink">Forgot your password?</h1>
            <p className="mt-1.5 text-sm text-ink-soft">
              Enter your email and we&apos;ll send a 6-digit reset code.
            </p>
          </div>
          <div>
            <label htmlFor="email" className={LABEL}>Email</label>
            <input id="email" type="email" required autoComplete="email" autoCapitalize="none"
                   autoCorrect="off" spellCheck={false} inputMode="email"
                   value={email} onChange={(e) => setEmail(e.target.value)}
                   className={INPUT} placeholder="you@school.ng" />
          </div>
          {error && <p role="alert" className="text-sanction text-sm">{error}</p>}
          <button type="submit" disabled={busy} className="btn-primary btn-lg w-full">
            {busy ? (<><FiyoxLoader size={18} tone="dark" /> Sending…</>) : "Send reset code"}
          </button>
        </form>
      )}

      {stage === "reset" && (
        <form onSubmit={doReset} className="space-y-4">
          <div>
            <h1 className="display text-2xl font-bold text-ink">Set a new password</h1>
            {note && <p className="mt-1.5 text-sm text-ink-soft">{note}</p>}
          </div>
          <div>
            <label htmlFor="code" className={LABEL}>6-digit code</label>
            <input id="code" inputMode="numeric" maxLength={6} required value={code}
                   onChange={(e) => setCode(e.target.value)}
                   className={`${INPUT} tracking-[0.4em] text-center font-medium`} />
          </div>
          <div>
            <label htmlFor="new" className={LABEL}>New password</label>
            <input id="new" type="password" required autoComplete="new-password" value={next}
                   onChange={(e) => setNext(e.target.value)} className={INPUT} />
            <PasswordStrength value={next} />
          </div>
          <div>
            <label htmlFor="confirm" className={LABEL}>Confirm new password</label>
            <input id="confirm" type="password" required autoComplete="new-password" value={confirm}
                   onChange={(e) => setConfirm(e.target.value)} className={INPUT} />
          </div>
          {error && <p role="alert" className="text-sanction text-sm">{error}</p>}
          <button type="submit" disabled={busy} className="btn-primary btn-lg w-full">
            {busy ? (<><FiyoxLoader size={18} tone="dark" /> Resetting…</>) : "Set new password"}
          </button>
          <button type="button" onClick={() => { setStage("request"); setError(null); }}
                  className="w-full text-sm text-ink-soft hover:text-ink">
            Use a different email
          </button>
        </form>
      )}

      {stage === "done" && (
        <div className="space-y-5 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-ledger/10">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
                 strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6 text-ledger">
              <path d="M20 6 9 17l-5-5" />
            </svg>
          </div>
          <div>
            <h1 className="display text-xl font-bold text-ink">Password reset</h1>
            <p className="mt-1.5 text-sm text-ink-soft">
              You can now sign in with your new password.
            </p>
          </div>
          <button onClick={() => router.replace("/login")} className="btn-primary btn-lg w-full">
            Back to sign in
          </button>
        </div>
      )}
    </AuthLayout>
  );
}
