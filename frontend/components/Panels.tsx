/**
 * Small shared presentational pieces for the dashboards — a KPI tile and a
 * titled card — so CBT, Timetable, Attendance and Admissions share one look.
 */
export const BRAND = {
  ink: "#0b1f3a", inkSoft: "#274264", ledger: "#1e7a4f", brass: "#c8a24b", sanction: "#b4232a",
};

/** A headline figure that always stays inside its card: it keeps its normal size
 *  while there is room and steps down when the amount is long or the card narrow. */
export function FitNumber({
  children, max = "1.5rem", className = "", style,
}: { children: React.ReactNode; max?: string; className?: string; style?: React.CSSProperties }) {
  const text = typeof children === "string" || typeof children === "number" ? String(children) : null;
  return (
    <div className="[container-type:inline-size]">
      <p className={`display font-bold tabular ${text ? "whitespace-nowrap" : ""} ${className}`}
         style={{ fontSize: text ? `min(${max}, calc(100cqi / ${Math.max(1, text.length * 0.66).toFixed(2)}))` : max, lineHeight: `calc(${max} * 1.25)`, ...style }}>
        {children}
      </p>
    </div>
  );
}

export function Kpi({
  label, value, hint, accent = BRAND.ink, href,
}: { label: string; value: string; hint?: string; accent?: string; href?: string }) {
  const inner = (
    <>
      <span className="absolute left-0 top-0 h-full w-1.5"
            style={{ backgroundImage: `linear-gradient(180deg, ${accent}, ${accent}66)` }} />
      <span aria-hidden className="pointer-events-none absolute -right-7 -top-7 h-20 w-20 rounded-full blur-2xl opacity-[0.14]"
            style={{ background: accent }} />
      <p className="relative text-xs uppercase tracking-wide text-ink-soft">{label}</p>
      <div className="relative mt-1"><FitNumber style={{ color: accent }}>{value}</FitNumber></div>
      {hint && <p className="relative text-xs text-ink-soft mt-1">{hint}</p>}
    </>
  );
  const cls = "group relative bg-card border border-line rounded-xl p-3 sm:p-4 overflow-hidden card " +
    (href ? "card-interactive " : "") +
    "transition-all duration-200 hover:-translate-y-0.5 hover:shadow-lg";
  return href
    ? <a href={href} className={`${cls} block`}>{inner}</a>
    : <div className={cls}>{inner}</div>;
}

export function Card({
  title, children, className = "", right,
}: { title?: string; children: React.ReactNode; className?: string; right?: React.ReactNode }) {
  return (
    <div className={`bg-card border border-line rounded-xl p-5 card ${className}`}>
      {(title || right) && (
        <div className="flex items-center justify-between gap-3 mb-3 w-full">
          {title && <p className="text-xs text-ink-soft uppercase tracking-wide">{title}</p>}
          {right}
        </div>
      )}
      {children}
    </div>
  );
}
