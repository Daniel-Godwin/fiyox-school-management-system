"use client";

import { useState } from "react";

/* The boxes, button and messages shared by the landing, sign-in and password pages. */

const svg = { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
const PATHS = {
  mail: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 7 9 6 9-6" /></>,
  lock: <><rect x="4" y="11" width="16" height="10" rx="2" /><path d="M8 11V7a4 4 0 0 1 8 0v4" /></>,
  key: <><circle cx="7.5" cy="15.5" r="3.5" /><path d="m10 13 8-8M16 3l3 3-3 3" /></>,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></>,
  school: <path d="M12 3 2 8l10 5 10-5-10-5ZM6 10.5V16c0 1 2.7 2.5 6 2.5s6-1.5 6-2.5v-5.5M22 8v6" />,
  phone: <path d="M6 3h3l2 5-2.5 1.5a11 11 0 0 0 6 6L16 13l5 2v3a3 3 0 0 1-3 3A15 15 0 0 1 3 6a3 3 0 0 1 3-3Z" />,
  check: <path d="M20 6 9 17l-5-5" />,
  shield: <><path d="M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6l-7-3Z" /><path d="m9 12 2 2 4-4" /></>,
  alert: <><circle cx="12" cy="12" r="9" /><path d="M12 8v5M12 16h.01" /></>,
  eye: <><path d="M2 12s3-8 10-8 10 8 10 8-3 8-10 8-10-8-10-8Z" /><circle cx="12" cy="12" r="3" /></>,
  eyeOff: <><path d="M9.9 4.24A9.1 9.1 0 0 1 12 4c7 0 10 8 10 8a18 18 0 0 1-2.16 3.19M6.6 6.6A18 18 0 0 0 2 12s3 8 10 8a9 9 0 0 0 5.4-1.6" /><path d="m2 2 20 20" /></>,
};
export type IconName = keyof typeof PATHS;
export function Icon({ name, className = "h-[18px] w-[18px]" }: { name: IconName; className?: string }) {
  return <svg {...svg} className={className}>{PATHS[name]}</svg>;
}

export const BOX = "h-11 w-full rounded-lg border border-slate-300 bg-white text-[0.9375rem] text-slate-900 placeholder:text-slate-400";

export function TextField({ id, label, icon, wrong, className = "", ...input }: {
  id: string; label: string; icon?: IconName; wrong?: boolean;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-900">{label}</label>
      <div className="relative">
        {icon && <span className="pointer-events-none absolute inset-y-0 left-0 grid w-11 place-items-center text-slate-400"><Icon name={icon} /></span>}
        <input id={id} suppressHydrationWarning aria-invalid={wrong || undefined}
               className={`${BOX} ${icon ? "pl-11" : "pl-3.5"} pr-3.5`} {...input} />
      </div>
    </div>
  );
}

export const EMAIL = { type: "email", inputMode: "email", autoComplete: "email", autoCapitalize: "none", autoCorrect: "off", spellCheck: false } as const;

export function PasswordField({ id, label, wrong, ...input }: {
  id: string; label: string; wrong?: boolean;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  const [seen, setSeen] = useState(false);
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-900">{label}</label>
      <div className="relative">
        <span className="pointer-events-none absolute inset-y-0 left-0 grid w-11 place-items-center text-slate-400"><Icon name="lock" /></span>
        <input id={id} type={seen ? "text" : "password"} suppressHydrationWarning aria-invalid={wrong || undefined}
               className={`${BOX} pl-11 pr-12`} {...input} />
        <button type="button" onClick={() => setSeen(!seen)} aria-label={seen ? "Hide password" : "Show password"}
                className="absolute right-0 top-0 grid h-11 w-11 place-items-center rounded-lg text-slate-500 hover:text-slate-900">
          <Icon name={seen ? "eyeOff" : "eye"} />
        </button>
      </div>
    </div>
  );
}

/** What went wrong, at the top of the form where a keyboard cannot cover it. */
export function FormAlert({ children }: { children: React.ReactNode }) {
  if (!children) return null;
  return (
    <div role="alert" className="flex scroll-mt-24 items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">
      <Icon name="alert" className="mt-px h-5 w-5 shrink-0" /><span className="min-w-0 break-words">{children}</span>
    </div>
  );
}

export function SubmitButton({ busy, busyLabel, children }: { busy: boolean; busyLabel: string; children: React.ReactNode }) {
  return (
    <button type="submit" disabled={busy}
            className="cta flex h-11 w-full items-center justify-center rounded-lg bg-ink px-4 text-[0.9375rem] font-semibold text-white shadow-sm hover:bg-[#173b68] hover:shadow-md disabled:cursor-wait disabled:opacity-75">
      {busy ? <><span className="spinner" aria-hidden />{busyLabel}</> : children}
    </button>
  );
}

/** Show the top of a form, then put the cursor in the box that needs attention. */
export function showWrong(form: HTMLFormElement | null, id: string) {
  const box = document.getElementById(id);
  // the message is drawn first, so the form does not move afterwards
  requestAnimationFrame(() => {
    if (form && form.getBoundingClientRect().top < 72) form.scrollIntoView({ block: "start" });
    box?.focus({ preventScroll: true });
    const r = box?.getBoundingClientRect();
    if (box && r && r.bottom > (window.visualViewport?.height ?? window.innerHeight)) box.scrollIntoView({ block: "center" });
  });
}

export const badEmail = (v: string) => !/^\S+@\S+\.\S+$/.test(v.trim());
