import { ngn, nice, type DuePosition } from "@/lib/due";

/** The dates on one bill, for the parent: what is late, what is next. */
export default function DueParts({ bill }: { bill: DuePosition }) {
  const parts = bill.schedule ?? [];
  if (parts.length === 0) return null;
  return (
    <div className="mt-3 border-t border-line pt-3">
      <p className="text-xs font-medium text-ink-soft">{bill.dates_from === "agreement" ? "Dates the school agreed with you" : "When it is due"}</p>
      <ul className="mt-1 space-y-1 text-sm">
        {parts.map((p) => (
          <li key={p.due} className="flex flex-wrap justify-between gap-x-4">
            <span><b className="tabular">{ngn(p.amount)}</b> by {nice(p.due)}</span>
            <span className={p.state === "overdue" ? "font-medium text-sanction" : p.state === "paid" ? "text-ledger" : "text-ink-soft"}>
              {p.state === "paid" ? "Paid" : p.state === "overdue" ? `Overdue${p.left < p.amount ? `, ${ngn(p.left)} left` : ""}`
                : p.left < p.amount ? `${ngn(p.left)} left` : "Not due yet"}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
