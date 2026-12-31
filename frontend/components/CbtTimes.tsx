"use client";

import { toBox } from "@/lib/when";

export type Times = { opens: string; closes: string; pin: string };
export const timesFrom = (e: { opens_at: string | null; closes_at: string | null; pin?: string | null }): Times =>
  ({ opens: toBox(e.opens_at), closes: toBox(e.closes_at), pin: e.pin ?? "" });
export const goodPin = (p: string) => p === "" || /^\d{4,6}$/.test(p);
const newPin = () => String(1000 + crypto.getRandomValues(new Uint16Array(1))[0] % 9000);

/** When students can start, and the PIN that lets them. */
export default function CbtTimes({ value, onChange, started = false }: { value: Times; onChange: (t: Times) => void; started?: boolean }) {
  const box = "w-full rounded-md border border-line bg-white px-3 py-2 text-sm disabled:bg-paper disabled:text-ink-soft";
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block text-sm"><span className="mb-1 block font-medium">Opens</span>
          <input type="datetime-local" data-field="opens" className={box} value={value.opens} disabled={started} onChange={(e) => onChange({ ...value, opens: e.target.value })} />
          <span className="mt-1 block text-xs text-ink-soft">{started ? "Students have already started." : "Empty: as soon as you publish."}</span></label>
        <label className="block text-sm"><span className="mb-1 block font-medium">Closes</span>
          <input type="datetime-local" data-field="closes" className={box} value={value.closes} min={value.opens || undefined} onChange={(e) => onChange({ ...value, closes: e.target.value })} />
          <span className="mt-1 block text-xs text-ink-soft">Empty: until you close it. Everyone stops at this time.</span></label>
      </div>
      <p className="text-xs text-ink-soft">These are Nigerian times.</p>
      <div className="text-sm">
        <label htmlFor="cbt-pin" className="mb-1 block font-medium">PIN to start</label>
        <div className="flex flex-wrap items-center gap-2">
          <input id="cbt-pin" data-field="pin" inputMode="numeric" autoComplete="off" maxLength={6} placeholder="No PIN" value={value.pin}
                 onChange={(e) => onChange({ ...value, pin: e.target.value.replace(/\D/g, "") })} className={`${box} !w-32 tabular`} />
          <button type="button" onClick={() => onChange({ ...value, pin: newPin() })} className="btn-secondary btn-sm">Make a PIN</button>
          {value.pin && <button type="button" onClick={() => onChange({ ...value, pin: "" })} className="btn-ghost btn-sm">Remove</button>}
        </div>
        <p className="mt-1 text-xs text-ink-soft">4 to 6 numbers. Say it in the room, so nobody starts from home.</p>
      </div>
    </div>
  );
}
