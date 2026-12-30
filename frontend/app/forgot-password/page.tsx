"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, ApiError } from "@/lib/api";
import PasswordStrength from "@/components/PasswordStrength";
import AuthLayout, { Medal } from "@/components/AuthLayout";
import { badEmail, EMAIL, FormAlert, Icon, PasswordField, showWrong, SubmitButton, TextField } from "@/components/public/ui";
import { Arrow } from "@/components/public/Arrow";

type Stage = "request" | "reset" | "done";
const WAIT = 60;      // seconds between two codes; the server also allows only 5 an hour
const reason = (e: unknown) => (e instanceof ApiError ? e.message : "Could not reach Fiyox. Check your internet connection and try again.");

export default function ForgotPasswordPage() {
  const [stage, setStage] = useState<Stage>("request");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState<{ text: string; at?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const [resent, setResent] = useState(false);
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (wait <= 0) return;
    const t = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  const address = email.trim().toLowerCase();
  function wrong(text: string, at: string) { setProblem({ text, at }); showWrong(form.current, at); }
  const send = () => api("/api/auth/forgot-password", { method: "POST", body: JSON.stringify({ email: address }) });

  async function request(e: FormEvent) {
    e.preventDefault();
    if (badEmail(email)) return wrong("Enter your email address, like name@example.com.", "email");
    setProblem(null); setBusy(true);
    try {
      await send();
      setStage("reset"); setWait(WAIT); setResent(false);
      window.scrollTo(0, 0);
    } catch (err) { wrong(reason(err), "email"); }
    finally { setBusy(false); }
  }

  async function resend() {
    setProblem(null); setWait(WAIT); setResent(false);
    try { await send(); setResent(true); setCode(""); }
    catch (err) { setWait(0); wrong(reason(err), "code"); }
  }

  async function reset(e: FormEvent) {
    e.preventDefault();
    if (code.trim().length !== 6) return wrong("Enter the 6 numbers from the email.", "code");
    if (next.length < 8) return wrong("Use at least 8 characters for the new password.", "new");
    if (next !== again) return wrong("The two new passwords are not the same.", "again");
    setProblem(null); setBusy(true);
    try {
      await api("/api/auth/reset-password", {
        method: "POST", body: JSON.stringify({ email: address, code: code.trim(), new_password: next }),
      });
      setStage("done");
      window.scrollTo(0, 0);
    } catch (err) {
      const text = reason(err);
      wrong(text, /code/i.test(text) ? "code" : "new");
    } finally { setBusy(false); }
  }

  const note = stage === "done" ? undefined
    : <p>Didn’t receive an email? Check your spam folder or contact your school administrator.</p>;

  return (
    <AuthLayout back={{ href: "/login", label: "Back to Sign in" }} note={note}>
      {stage === "request" && (
        <form ref={form} noValidate onSubmit={request} className="flex flex-col gap-[var(--gap)]">
          <div className="text-center">
            <Medal><Icon name="key" className="h-6 w-6" /></Medal>
            <h1 className="display mt-2 text-[1.375rem] leading-7 font-bold text-ink">Reset your password</h1>
            <p className="mt-0.5 text-sm text-slate-600">Enter your school email address and we’ll send you a 6-digit reset code.</p>
          </div>
          <FormAlert>{problem?.text}</FormAlert>
          <TextField id="email" label="Email" icon="mail" {...EMAIL} placeholder="you@school.ng" wrong={problem?.at === "email"}
                     value={email} onChange={(e) => { setEmail(e.target.value); setProblem(null); }} />
          <SubmitButton busy={busy} busyLabel="Sending code...">Send reset code<Arrow /></SubmitButton>
        </form>
      )}

      {stage === "reset" && (
        <form ref={form} noValidate onSubmit={reset} className="flex flex-col gap-[var(--gap)]">
          <div className="text-center">
            <Medal tone="good"><Icon name="check" className="h-6 w-6" /></Medal>
            <h1 className="display mt-2 text-[1.375rem] leading-7 font-bold text-ink">Check your email</h1>
            <p className="mt-0.5 text-sm text-slate-600">
              If <b className="break-all font-medium text-slate-900">{address}</b> has a Fiyox account, a 6-digit code is on its way. It works for 15 minutes.
            </p>
          </div>
          <FormAlert>{problem?.text}</FormAlert>
          <div>
            <TextField id="code" label="6-digit code" icon="key" inputMode="numeric" autoComplete="one-time-code" maxLength={6} wrong={problem?.at === "code"}
                       value={code} onChange={(e) => { setCode(e.target.value); setProblem(null); }} />
            <p className="flex min-h-11 flex-wrap items-center justify-between gap-x-3 text-sm text-slate-600">
              <span role="status">{resent ? "A new code was sent." : "No code yet?"}</span>
              <button type="button" onClick={resend} disabled={wait > 0} className="h-11 font-medium text-ink underline-offset-2 hover:underline disabled:text-slate-500 disabled:no-underline tabular">
                {wait > 0 ? `Resend code in ${wait}s` : "Resend code"}
              </button>
            </p>
          </div>
          <div>
            <PasswordField id="new" label="New password" autoComplete="new-password" wrong={problem?.at === "new"}
                           value={next} onChange={(e) => { setNext(e.target.value); setProblem(null); }} />
            <PasswordStrength value={next} />
          </div>
          <PasswordField id="again" label="New password again" autoComplete="new-password" wrong={problem?.at === "again"}
                         value={again} onChange={(e) => { setAgain(e.target.value); setProblem(null); }} />
          <SubmitButton busy={busy} busyLabel="Saving...">Set new password<Arrow /></SubmitButton>
          <button type="button" onClick={() => { setStage("request"); setProblem(null); setCode(""); }}
                  className="h-11 w-full rounded-lg text-sm font-medium text-slate-600 hover:text-slate-900">Use a different email</button>
        </form>
      )}

      {stage === "done" && (
        <div className="space-y-5 text-center">
          <div role="status">
            <Medal tone="good"><Icon name="check" className="h-6 w-6" /></Medal>
            <h1 className="display mt-2 text-[1.375rem] leading-7 font-bold text-ink">Password changed</h1>
            <p className="mt-0.5 text-sm text-slate-600">Sign in with your new password.</p>
          </div>
          <Link href="/login" className="cta flex h-11 w-full items-center justify-center rounded-lg bg-ink text-[0.9375rem] font-semibold text-white hover:bg-[#173b68]"><Arrow back />Return to Sign in</Link>
        </div>
      )}
    </AuthLayout>
  );
}
