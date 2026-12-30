import Link from "next/link";
import KyshloxCredit from "@/components/KyshloxCredit";
import { Icon } from "@/components/public/ui";
import NavyPhoto from "@/components/public/NavyPhoto";
import { Arrow } from "@/components/public/Arrow";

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
    <main className="public min-h-dvh text-slate-900 lg:grid lg:grid-cols-2">
      <aside className="relative hidden flex-col justify-between panel-navy overflow-hidden p-10 text-white lg:flex xl:p-14">
        <NavyPhoto n={5} strong at="50% 40%" />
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
        <p className="relative text-sm text-white/65">© {year} Fiyox · School Management System</p>
      </aside>

      <section className="fit flex min-h-dvh flex-col bg-gradient-to-b from-[#e2ecf8] to-[#f6f9fd] lg:from-[#f3f7fc] lg:to-[#dfeaf7]">
        <div className="flex h-14 shrink-0 items-center justify-between gap-3 px-4 sm:px-6">
          <Link href={back.href} className="cta flex h-10 items-center rounded-full border border-[#a9c4e4] bg-[#cfe0f4] px-4 text-sm font-semibold text-ink shadow-sm hover:border-ink hover:bg-ink hover:text-white">
            <Arrow back />{back.label}
          </Link>
          <p className="flex items-center gap-2 text-sm text-slate-600">
            <img src="/fiyox-mark.png" alt="" width={26} height={28} style={{ height: 28, width: "auto" }} />
            <span><span className="display text-base font-bold text-ink">Fiyox</span><span className="hidden sm:inline"> · School Management System</span></span>
          </p>
        </div>
        <div className="flex flex-1 items-center justify-center px-5 py-1 sm:py-3">
          <div className="w-full max-w-sm sm:max-w-md sm:rounded-2xl sm:border sm:border-slate-200 sm:bg-white sm:p-7 sm:shadow-lg sm:shadow-ink/5 lg:max-w-sm lg:border-0 lg:bg-transparent lg:p-0 lg:shadow-none">
            {children}
            {note && <div className="fit-extra mt-3 text-center text-xs leading-relaxed text-slate-600">{note}</div>}
          </div>
        </div>
        <footer className="flex shrink-0 flex-wrap items-center justify-center gap-x-3 px-5 pb-2.5 pt-1 text-xs text-slate-500">
          <KyshloxCredit variant="dark" height={16} />
          <p>© {year} Fiyox</p>
        </footer>
      </section>
    </main>
  );
}

export function Secure() {
  return (
    <p className="flex items-center justify-center gap-1.5 text-xs font-medium text-slate-600">
      <Icon name="shield" className="h-4 w-4 text-ledger" />Encrypted School Portal · Secure Login
    </p>
  );
}

/** The round picture above a form's title. */
export function Medal({ children, tone = "plain" }: { children: React.ReactNode; tone?: "plain" | "ink" | "good" }) {
  return (
    <span aria-hidden className={`mx-auto grid h-12 w-12 place-items-center rounded-full border ${
      tone === "ink" ? "border-ink bg-ink text-lg font-semibold text-white"
        : tone === "good" ? "border-emerald-200 bg-emerald-50 text-emerald-600"
        : "border-slate-200 bg-slate-100 text-slate-500"}`}>{children}</span>
  );
}

function TodayCard() {
  return (
    <figure className="mt-6 max-w-sm rounded-xl border border-white/15 bg-[#0a1d36]/70 p-4 text-sm">
      <figcaption className="flex justify-between text-white/70"><span>Today at school</span><span>Example</span></figcaption>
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
