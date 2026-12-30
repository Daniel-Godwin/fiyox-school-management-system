"use client";

import { useState } from "react";
import Panel from "@/components/Panel";

/** Sign-in details that are shown once. Only "I have copied it" or × closes this. */
export default function OneTimePassword({ title, email, password, site, note, onClose }: {
  title: string; email: string; password: string; site?: string; note?: string; onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const words = [site && `Site: ${site}`, `Email: ${email}`, `Password: ${password}`].filter(Boolean).join("\n");
  async function copy() {
    try { await navigator.clipboard.writeText(words); setCopied(true); }
    catch { setCopied(false); }
  }
  return (
    <Panel title={title} hold onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm">Send these to the person. They are shown <b>only this once</b>.</p>
        <dl className="select-all space-y-2 rounded-lg border border-brass bg-brass/10 p-4 text-sm">
          {site && <div><dt className="text-ink-soft">Site</dt><dd className="font-medium break-all">{site}</dd></div>}
          <div><dt className="text-ink-soft">Email</dt><dd className="font-medium break-all">{email}</dd></div>
          <div><dt className="text-ink-soft">Temporary password</dt><dd className="font-mono text-lg font-semibold break-all">{password}</dd></div>
        </dl>
        <p className="text-sm text-ink-soft">They choose their own password at the first sign-in.{note && ` ${note}`}</p>
        <div className="flex flex-col gap-2 sm:flex-row">
          <button type="button" onClick={copy} className="btn-primary">{copied ? "Copied" : "Copy all"}</button>
          <button type="button" onClick={onClose} className="btn-secondary">I have copied it, close</button>
        </div>
      </div>
    </Panel>
  );
}
