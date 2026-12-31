"use client";

import { useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { badEmail, BOX, EMAIL, FormAlert, Icon, showWrong, SubmitButton, TextField } from "@/components/public/ui";
import { Arrow } from "@/components/public/Arrow";

const ROLES = ["Proprietor", "Principal", "School admin", "Bursar", "Teacher", "Other"];
/** 080…, 081…, 070…, 090… (11 numbers), or +234 and 10 numbers. */
const nigerian = (raw: string) => /^(0\d{10}|\+?234\d{10})$/.test(raw.replace(/[\s()-]/g, ""));

export default function PilotForm() {
  const [f, setF] = useState({ school: "", name: "", role: "", phone: "", email: "" });
  const [problem, setProblem] = useState<{ text: string; at?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<{ emailed: boolean } | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => { setF({ ...f, [k]: e.target.value }); setProblem(null); };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const bad = ([
      [f.school.trim().length < 2, "pilot-school", "Enter the name of your school."],
      [f.name.trim().length < 2, "pilot-name", "Enter your name."],
      [!f.role, "pilot-role", "Choose your role in the school."],
      [!nigerian(f.phone), "pilot-phone", "Enter a Nigerian phone number, like 0803 123 4567."],
      [badEmail(f.email), "pilot-email", "Enter an email address, like name@example.com."],
    ] as const).find((c) => c[0]);
    if (bad) { setProblem({ text: bad[2], at: bad[1] }); showWrong(form.current, bad[1]); return; }
    setProblem(null); setBusy(true);
    try {
      const r = await api<{ confirmation_email?: boolean }>("/api/demo-requests", { method: "POST", body: JSON.stringify({
        school_name: f.school.trim(), contact_name: f.name.trim(), email: f.email.trim(), phone: f.phone.trim(), message: `[Free one-term pilot, role: ${f.role}]` }) });
      setSent({ emailed: !!r?.confirmation_email });
      requestAnimationFrame(() => { card.current?.scrollIntoView({ block: "start" }); card.current?.focus({ preventScroll: true }); });
    } catch (err) {
      setProblem({ text: err instanceof ApiError && err.status < 500 ? err.message : "Your request was not sent. Check your internet connection and try again." });
      form.current?.scrollIntoView({ block: "start" });
    } finally { setBusy(false); }
  }

  const frame = "scroll-mt-28 rounded-2xl border border-slate-200 bg-white p-5 shadow-lg shadow-ink/5 outline-none sm:p-6";
  if (sent) {
    return (
      <div id="pilot-form" ref={card} tabIndex={-1} role="status" className={`${frame} fiyox-swap`}>
        <div className="flex items-start gap-3 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-emerald-900">
          <Icon name="check" className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
          <div className="min-w-0">
            <p className="font-semibold">Request received</p>
            <p className="mt-1 text-sm leading-relaxed">Thank you, {f.name.trim()}. We will call or WhatsApp {f.phone.trim()} to agree a day for {f.school.trim()}.</p>
            {sent.emailed && <p className="mt-2 text-sm leading-relaxed">A confirmation is on its way to <b className="break-all font-medium">{f.email.trim()}</b>. If you do not see it, check your spam folder.</p>}
          </div>
        </div>
      </div>
    );
  }
  return (
    <form id="pilot-form" ref={form} noValidate onSubmit={submit} className={`${frame} space-y-3`}>
      <h3 className="display text-lg font-bold text-ink">Request your free pilot</h3>
      <FormAlert>{problem?.text}</FormAlert>
      <TextField id="pilot-school" label="School name" value={f.school} onChange={set("school")} autoComplete="organization" placeholder="e.g. Greenfield College" maxLength={200} wrong={problem?.at === "pilot-school"} />
      <div className="grid grid-cols-2 gap-3">
        <TextField id="pilot-name" label="Your name" value={f.name} onChange={set("name")} autoComplete="name" maxLength={120} wrong={problem?.at === "pilot-name"} />
        <div>
          <label htmlFor="pilot-role" className="mb-1 block text-sm font-medium text-slate-900">Your role</label>
          <select id="pilot-role" value={f.role} onChange={set("role")} aria-invalid={problem?.at === "pilot-role" || undefined} className={`${BOX} px-3`}>
            <option value="">Choose…</option>{ROLES.map((r) => <option key={r}>{r}</option>)}
          </select>
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
      <TextField id="pilot-phone" label="Phone / WhatsApp" icon="phone" type="tel" inputMode="tel" autoComplete="tel" value={f.phone} onChange={set("phone")} placeholder="0803 123 4567" maxLength={40} wrong={problem?.at === "pilot-phone"} />
      <TextField id="pilot-email" label="School email" icon="mail" {...EMAIL} value={f.email} onChange={set("email")} placeholder="you@school.ng" wrong={problem?.at === "pilot-email"} />
      </div>
      <SubmitButton busy={busy} busyLabel="Sending...">Request Free Pilot<Arrow /></SubmitButton>
      <p className="text-center text-xs text-slate-500">We use your details only to contact you about Fiyox.</p>
    </form>
  );
}
