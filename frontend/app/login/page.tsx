"use client";

import { FormEvent, useEffect, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getToken, login, verifyTwoFactor, ApiError } from "@/lib/api";
import { clearSavedPages } from "@/lib/session";
import { forget, remember, remembered, watchRemembered } from "@/lib/remember";
import AuthLayout, { Medal, Secure } from "@/components/AuthLayout";
import { badEmail, EMAIL, FormAlert, Icon, PasswordField, showWrong, SubmitButton, TextField } from "@/components/public/ui";
import { Arrow } from "@/components/public/Arrow";

const reason = (e: unknown) => (e instanceof ApiError ? e.message : "Could not reach Fiyox. Check your internet connection and try again.");

export default function LoginPage() {
  const router = useRouter();
  const known = useSyncExternalStore(watchRemembered, remembered, () => null);
  const [typedEmail, setTypedEmail] = useState<string | null>(null);   // null: nothing typed yet
  const [password, setPassword] = useState("");
  const [ticked, setTicked] = useState<boolean | null>(null);
  const [problem, setProblem] = useState<{ text: string; at?: "email" | "password" } | null>(null);
  const [busy, setBusy] = useState(false);
  const [challenge, setChallenge] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const form = useRef<HTMLFormElement>(null);

  const email = typedEmail ?? known?.email ?? "";
  const keep = ticked ?? !!known;

  // nobody is signed in, so nothing should be saved here: covers a browser that
  // was closed without signing out, and devices last used before this existed
  useEffect(() => {
    if (!getToken()) void clearSavedPages();
    if (remembered()) document.getElementById("password")?.focus({ preventScroll: true });
  }, []);

  function wrong(text: string, at: "email" | "password") {
    setProblem({ text, at });
    showWrong(form.current, at);
  }

  async function enter() {
    await clearSavedPages();   // whoever used this device before is not this person
    if (keep) void remember(); else forget();
    router.replace("/dashboard");
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (badEmail(email)) return wrong("Enter your email address, like name@example.com.", "email");
    if (!password) return wrong("Enter your password.", "password");
    setProblem(null);
    setBusy(true);
    try {
      const r = await login(email.trim().toLowerCase(), password);
      if (r.twoFactor) {
        setChallenge(r.challenge);
        setBusy(false);
        return;
      }
      await enter();
    } catch (err) {
      setProblem({ text: reason(err) });
      setBusy(false);
      showWrong(form.current, "password");
    }
  }

  async function onVerify(e: FormEvent) {
    e.preventDefault();
    if (code.trim().length !== 6) { setProblem({ text: "Enter the 6 numbers from the email." }); return showWrong(form.current, "code"); }
    setProblem(null);
    setBusy(true);
    try {
      await verifyTwoFactor(challenge!, code.trim());
      await enter();
    } catch (err) {
      setProblem({ text: reason(err) });
      setBusy(false);
      showWrong(form.current, "code");
    }
  }

  function switchAccount() {
    forget();
    setTypedEmail(""); setPassword(""); setTicked(false); setProblem(null);
    document.getElementById("email")?.focus();
  }

  if (challenge) {
    return (
      <AuthLayout back={{ href: "/", label: "Back to Home" }} note={<Secure />}>
        <form ref={form} noValidate onSubmit={onVerify} className="flex flex-col gap-[var(--gap)]">
          <div className="text-center">
            <Medal><Icon name="mail" className="h-6 w-6" /></Medal>
            <h1 className="display mt-2 text-[1.375rem] leading-7 font-bold text-ink">Check your email</h1>
            <p className="mt-0.5 text-sm text-slate-600">We sent a 6-digit code to <b className="break-all font-medium text-slate-900">{email}</b>.</p>
          </div>
          <FormAlert>{problem?.text}</FormAlert>
          <TextField id="code" label="Sign-in code" icon="key" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus
                     value={code} onChange={(e) => { setCode(e.target.value); setProblem(null); }} wrong={!!problem} />
          <SubmitButton busy={busy} busyLabel="Checking...">Verify and sign in<Arrow /></SubmitButton>
          <button type="button" onClick={() => { setChallenge(null); setCode(""); setProblem(null); }}
                  className="h-11 w-full rounded-lg text-sm font-medium text-slate-600 hover:text-slate-900">Use a different account</button>
        </form>
      </AuthLayout>
    );
  }

  const initials = known?.fullName.split(/\s+/).map((w) => w[0]).filter((_, i, a) => i === 0 || i === a.length - 1).join("").toUpperCase();

  return (
    <AuthLayout back={{ href: "/", label: "Back to Home" }} note={
      <div className="space-y-1.5">
        <Secure />
        {/* one place for both, so ticking the box moves nothing */}
        <p>{keep && !known ? "Next time your name, email and picture show here, never your password. Not for shared computers."
          : "Your school admin creates accounts. Use “Forgot password?” to reset yours by email."}</p>
      </div>}>
      <form ref={form} noValidate onSubmit={onSubmit} className="flex flex-col gap-[var(--gap)]">
        {/* one height for both greetings, so the boxes below stay where they are */}
        <div className="greet min-h-[8.75rem] text-center">
          {known?.photo ? <img src={known.photo} alt="" className="mx-auto h-12 w-12 rounded-full object-cover ring-2 ring-white shadow" />
            : known ? <Medal tone="ink">{initials}</Medal> : <Medal><Icon name="user" className="h-6 w-6" /></Medal>}
          <h1 className="display mt-2 text-[1.375rem] leading-7 font-bold text-ink break-words">{known ? `Welcome back, ${known.fullName.split(" ")[0]}` : "Sign in"}</h1>
          <p className="mt-0.5 text-sm text-slate-600">{known ? known.schoolName ?? "Sign in to your school." : "Welcome back — sign in to your school."}</p>
          {known && (
            <button type="button" onClick={switchAccount} className="switch rounded-full px-3 text-sm font-medium text-ink underline decoration-ink/30 underline-offset-2 hover:bg-ink/[0.07] hover:decoration-ink">
              Not you? Switch account
            </button>
          )}
        </div>

        <FormAlert>{problem?.text}</FormAlert>

        <TextField id="email" label="Email" icon="mail" {...EMAIL} placeholder="you@school.ng" wrong={problem?.at === "email"}
                   value={email} onChange={(e) => { setTypedEmail(e.target.value); setProblem(null); }} />
        <div>
          <PasswordField id="password" label="Password" autoComplete="current-password" placeholder="••••••••" wrong={problem?.at === "password"}
                         value={password} onChange={(e) => { setPassword(e.target.value); setProblem(null); }} />
          <div className="flex items-center justify-between gap-x-3 text-sm">
            <label className="flex min-h-11 items-center gap-2 text-slate-600">
              <input type="checkbox" checked={keep} onChange={(e) => setTicked(e.target.checked)} className="h-4 w-4 shrink-0 accent-ink" />
              <span className="!min-h-0">Remember me</span>
            </label>
            <Link href="/forgot-password" className="flex min-h-11 items-center font-medium text-ink underline-offset-2 hover:underline">Forgot password?</Link>
          </div>
        </div>

        <SubmitButton busy={busy} busyLabel="Signing in...">Sign in<Arrow /></SubmitButton>
      </form>
    </AuthLayout>
  );
}
