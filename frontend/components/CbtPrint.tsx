"use client";

import { useState } from "react";
import { downloadFile } from "@/lib/api";
import { failure } from "@/lib/approvals";
import Panel from "@/components/Panel";
import { useToast } from "@/components/Toast";

const LETTERS = ["A", "B", "C", "D"];

/** The test on paper, for a day without light or internet. The answers are a
 *  file of their own, so they are never copied for the class by mistake. */
export default function CbtPrint({ examId, title }: { examId: string; title: string }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [letter, setLetter] = useState("A");
  const [space, setSpace] = useState(true);
  const [busy, setBusy] = useState<"paper" | "answers" | null>(null);
  async function get(what: "paper" | "answers") {
    setBusy(what);
    try { await downloadFile(`/api/cbt/exams/${examId}/${what}.pdf?version=${letter}${what === "paper" ? `&space=${space}` : ""}`, `${title} - ${what} ${letter}.pdf`); }
    catch (e) { toast.err(failure(e)); }
    setBusy(null);
  }
  return (
    <>
      <button onClick={() => setOpen(true)} className="btn-secondary">Print</button>
      {open && (
        <Panel title="Print this test" sub="For a class without computers, or when there is no light." onClose={() => setOpen(false)}>
          <div className="space-y-5 text-sm">
            <fieldset><legend className="mb-1.5 font-medium">Paper</legend>
              <div className="grid grid-cols-4 gap-2">{LETTERS.map((l) => (
                <label key={l} className={`cursor-pointer rounded-lg border py-2.5 text-center text-base font-semibold has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ink ${letter === l ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>
                  <input type="radio" name="paper" className="sr-only" checked={letter === l} onChange={() => setLetter(l)} />{l}</label>))}</div>
              <p className="mt-1.5 text-ink-soft">Paper A is in your order. B, C and D have the same questions in another order, for students who sit close together.</p>
            </fieldset>
            <label className="flex items-start gap-2.5"><input type="checkbox" className="mt-0.5" checked={space} onChange={(e) => setSpace(e.target.checked)} />Leave lines to write theory answers on</label>
            <div className="flex flex-col gap-2 sm:flex-row">
              <button onClick={() => get("paper")} disabled={!!busy} className="btn-primary">{busy === "paper" ? "Making it…" : `Question paper ${letter}`}</button>
              <button onClick={() => get("answers")} disabled={!!busy} className="btn-secondary">{busy === "answers" ? "Making it…" : `Answers to paper ${letter}`}</button>
            </div>
            <p className="text-ink-soft">Each paper has its own answers. The code at the foot of both sheets must be the same. Type the scores in Score Entry after you mark.</p>
          </div>
        </Panel>
      )}
    </>
  );
}
