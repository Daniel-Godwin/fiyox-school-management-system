import Link from "next/link";
import KyshloxCredit from "@/components/KyshloxCredit";
import { Icon } from "@/components/public/ui";

/**
 * The frame of the sign-in and password pages. Laptop: a navy panel beside a
 * white one. Tablet: a white card. Phone: no card at all, so the form has the
 * whole width.
 */
export default function AuthLayout({ children, note, back }: {
  children: React.ReactNode; note?: React.ReactNode; back: { href: string; label: string };
}) {
  const year = new Date().getFullYear();
  return (
    <main className="public min-h-dvh bg-slate-50 text-slate-900 lg:grid lg:grid-cols-2 lg:bg-white">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-ink p-12 text-white lg:flex xl:p-16">
        <div aria-hidden className="public-grid public-grid--dark absolute inset-0" />
        <div className="relative flex items-center gap-3">
          <img src="/fiyox-mark-white.png" alt="" loading="lazy" width={43} height={36} style={{ height: 36, width: "auto" }} />
          <span className="display text-xl font-bold">Fiyox</span>
        </div>
        <div className="relative max-w-lg">
          <h2 className="display text-4xl font-bold leading-[1.1] xl:text-[2.75rem]">Run your whole school from one place.</h2>
          <p className="mt-4 max-w-md text-base leading-relaxed text-white/70">
            Results, fees, attendance and parent communication — built for the way Nigerian schools really work.
          </p>
          <TodayCard />
        </div>
        <p className="relative text-sm text-white/50">© {year} Fiyox · School Management System</p>
      </aside>

      <section className="flex min-h-dvh flex-col">
        <div className="flex h-16 shrink-0 items-center px-5 sm:px-8 lg:justify-end">
          <Link href={back.href} className="-mx-2 flex h-11 items-center rounded-lg px-2 text-sm font-medium text-slate-600 hover:text-slate-900">← {back.label}</Link>
        </div>
        <div className="flex flex-1 items-start justify-center px-5 pb-8 pt-2 sm:items-center sm:py-8">
          <div className="w-full sm:max-w-md sm:rounded-2xl sm:border sm:border-slate-200 sm:bg-white sm:p-8 sm:shadow-sm lg:max-w-sm lg:border-0 lg:p-0 lg:shadow-none">
            <div className="mb-6 flex items-center justify-center gap-2.5">
              <img src="/fiyox-mark.png" alt="" width={38} height={32} style={{ height: 32, width: "auto" }} />
              <p className="text-sm text-slate-600"><span className="display text-base font-bold text-ink">Fiyox</span> · School Management System</p>
            </div>
            {children}
            {note && <div className="mt-6 text-center text-sm leading-relaxed text-slate-600">{note}</div>}
          </div>
        </div>
        <footer className="flex flex-col items-center gap-1.5 px-5 pb-6 pt-2 text-xs text-slate-500">
          <KyshloxCredit variant="dark" height={18} />
          <p>© {year} Fiyox</p>
        </footer>
      </section>
    </main>
  );
}

export function Secure() {
  return (
    <p className="flex items-center justify-center gap-1.5 text-xs font-medium text-slate-500">
      <Icon name="shield" className="h-4 w-4 text-ledger" />Encrypted School Portal · Secure Login
    </p>
  );
}

/** The round picture above a form's title. */
export function Medal({ children, tone = "plain" }: { children: React.ReactNode; tone?: "plain" | "ink" | "good" }) {
  return (
    <span aria-hidden className={`mx-auto grid h-14 w-14 place-items-center rounded-full border ${
      tone === "ink" ? "border-ink bg-ink text-lg font-semibold text-white"
        : tone === "good" ? "border-emerald-200 bg-emerald-50 text-emerald-600"
        : "border-slate-200 bg-slate-100 text-slate-500"}`}>{children}</span>
  );
}

function TodayCard() {
  return (
    <figure className="mt-8 max-w-sm rounded-xl border border-white/15 bg-white/[0.06] p-4 text-sm">
      <figcaption className="flex justify-between text-white/60"><span>Today at school</span><span>Example</span></figcaption>
      <dl className="mt-3 space-y-3">
        {([["Present", "412 of 436", "94%"], ["Fees collected", "₦1,240,000", "68%"], ["Results approved", "9 of 12 classes", "75%"]] as const).map(([k, v, w]) => (
          <div key={k}>
            <div className="flex justify-between"><dt className="text-white/75">{k}</dt><dd className="font-medium tabular">{v}</dd></div>
            <div className="mt-1.5 h-1 rounded-full bg-white/10"><div className="h-full rounded-full bg-emerald-400" style={{ width: w }} /></div>
          </div>
        ))}
      </dl>
    </figure>
  );
}
