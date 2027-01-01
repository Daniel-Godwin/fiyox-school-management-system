"use client";

import { useRef, useState } from "react";
import { api, ApiError, downloadFile } from "@/lib/api";
import { useNotice } from "@/components/Toast";
import Panel from "@/components/Panel";

type Row = { row: number; admission_number: string; status: "created" | "skipped" | "error"; reason?: string };
type Report = {
  dry_run: boolean; total_rows: number; created: number; skipped: number; errors: number;
  classes_created: number; arms_created: number; results: Row[];
};

const SHOWN = 50;
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** Bring a whole class list in from Excel. The file is always checked first and
 *  nothing is saved until the admin has seen the result and confirmed. */
export default function StudentImport({ onImported }: { onImported: () => void }) {
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [createClasses, setCreateClasses] = useState(false);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState<"check" | "import" | "template" | null>(null);
  const setNotice = useNotice();
  const input = useRef<HTMLInputElement>(null);

  function send(f: File, dryRun: boolean, create: boolean) {
    const form = new FormData();
    form.append("file", f);
    return api<Report>(
      `/api/import/students?dry_run=${dryRun}&auto_create_classes=${create}`,
      { method: "POST", body: form });
  }

  async function check(f: File, create: boolean) {
    setBusy("check"); setNotice(null); setReport(null);
    try {
      setReport(await send(f, true, create));
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not check the file. Please try again." });
    } finally { setBusy(null); }
  }

  async function run() {
    if (!file) return;
    setBusy("import"); setNotice(null);
    try {
      const r = await send(file, false, createClasses);
      setNotice({ kind: "ok", text: `${count(r.created, "student")} added.` });
      reset(); setOpen(false);
      onImported();
    } catch (e) {
      setNotice({ kind: "err", text: e instanceof ApiError ? e.message
        : "The connection dropped. Check the list before you try again: students already added will be skipped." });
      onImported();
    } finally { setBusy(null); }
  }

  function reset() {
    setFile(null); setReport(null);
    if (input.current) input.current.value = "";
  }

  async function template() {
    setBusy("template"); setNotice(null);
    try { await downloadFile("/api/import/students/template?format=xlsx", "Fiyox student list.xlsx"); }
    catch (e) { setNotice({ kind: "err", text: e instanceof ApiError ? e.message : "Could not download the template." }); }
    finally { setBusy(null); }
  }

  const attention = report?.results.filter((r) => r.status !== "created" || r.reason) ?? [];

  // the choice is only asked when the file names a class or arm Fiyox does not know
  const unknown = createClasses || attention.some((r) => /^no class called | has no arm /.test(r.reason ?? ""));

  return (
    <>
      <button onClick={() => setOpen(true)} className="btn-secondary">Import a class list</button>
      {open && (
        <Panel wide title="Import a class list" onClose={() => { if (busy !== "import") { setOpen(false); reset(); } }}>
        <div className="space-y-4">
          <p className="text-sm text-ink-soft">
            Add many students at once from an Excel file. Download the template, fill in one student
            per row, then choose the file. Fiyox checks it first and saves nothing until you confirm.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <button onClick={template} disabled={busy !== null} className="btn-secondary">
              {busy === "template" ? "Preparing…" : "Download template"}
            </button>
            <label className={`btn-secondary cursor-pointer focus-within:ring-2 focus-within:ring-brass ${busy ? "opacity-50 pointer-events-none" : ""}`}>
              {file ? "Choose another file" : "Choose file"}
              <input ref={input} type="file" accept=".xlsx,.csv" className="sr-only"
                     onChange={(e) => {
                       const f = e.target.files?.[0];
                       e.target.value = "";     // so a corrected file with the same name is read again
                       if (f) { setFile(f); void check(f, createClasses); }
                     }} />
            </label>
            {file && <span className="text-sm text-ink-soft break-all">{file.name}</span>}
          </div>

          {busy === "check" && <p role="status" className="text-sm text-ink-soft">Checking the file…</p>}

          {report && (
            <div className="space-y-3">
              <p role="status" className="text-sm">
                <b>{count(report.created, "student")} ready to add.</b>
                {report.skipped > 0 && ` ${report.skipped} skipped.`}
                {report.errors > 0 && ` ${report.errors} with a problem.`}
                {report.classes_created + report.arms_created > 0 &&
                  ` ${[report.classes_created > 0 && `${report.classes_created} new class${report.classes_created === 1 ? "" : "es"}`,
                       report.arms_created > 0 && count(report.arms_created, "new arm")].filter(Boolean).join(" and ")} will be created.`}
              </p>
              {attention.length > 0 && (
                <ul className="max-h-60 overflow-y-auto rounded-md border border-line divide-y divide-line text-sm">
                  {attention.slice(0, SHOWN).map((r) => (
                    <li key={r.row} className="px-3 py-2">
                      <span className="font-medium">Row {r.row}</span>
                      {r.admission_number && <span className="text-ink-soft"> · {r.admission_number}</span>}
                      <span className={r.status === "error" ? "text-sanction" : "text-ink-soft"}>: {r.reason}</span>
                    </li>
                  ))}
                  {attention.length > SHOWN && (
                    <li className="px-3 py-2 text-ink-soft">and {attention.length - SHOWN} more</li>
                  )}
                </ul>
              )}
              {unknown && <label className="flex items-start gap-2 text-sm">
                <input type="checkbox" checked={createClasses} disabled={busy !== null} className="mt-0.5 h-4 w-4"
                       onChange={(e) => {
                         setCreateClasses(e.target.checked);
                         if (file) void check(file, e.target.checked);
                       }} />
                <span>Create the classes and arms that are in the file but not yet in Fiyox<span className="block text-ink-soft">Check the spelling first. A name typed wrongly would become a new class.</span></span>
              </label>}
              <div className="flex flex-wrap gap-3">
                <button onClick={run} disabled={busy !== null || report.created === 0} className="btn-primary">
                  {busy === "import" ? "Adding…" : `Add ${count(report.created, "student")}`}
                </button>
                <button onClick={reset} disabled={busy !== null} className="btn-secondary">Cancel</button>
              </div>
            </div>
          )}

        </div>
        </Panel>
      )}
    </>
  );
}
