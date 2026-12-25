import { ReactNode } from "react";
import KyshloxCredit from "@/components/KyshloxCredit";

/**
 * Split-screen auth layout. A solid navy brand panel on the left (flat, bold
 * headline, no photo) and a clean, vertically-centred form on the right with a
 * footer bar. On phones the brand panel is hidden and the form sits in one
 * compact, centred column.
 */
export default function AuthLayout({
  children, footer, tagline = "Results · Fees · Attendance",
}: { children: ReactNode; footer?: ReactNode; tagline?: string }) {
  const year = new Date().getFullYear();
  return (
    <main className="min-h-screen lg:grid lg:grid-cols-2">
      {/* brand panel (desktop) — flat, solid navy with a slim brass edge */}
      <aside className="relative hidden lg:flex flex-col justify-between bg-ink text-white p-14 xl:p-20">
        <span aria-hidden className="absolute inset-y-0 right-0 w-px bg-white/10" />

        <div className="flex items-center gap-3">
          <img src="/fiyox-mark-white.png" alt="" aria-hidden
               style={{ height: 40, width: "auto" }} />
          <div className="leading-none">
            <div className="display text-2xl font-bold tracking-tight">Fiyox</div>
            <div className="mt-1 text-[0.6rem] uppercase tracking-[0.18em] text-white/55">
              School Management System
            </div>
          </div>
        </div>

        <div className="max-w-xl">
          <span className="inline-block h-1 w-12 rounded-full bg-brass" />
          <h2 className="display mt-6 text-[2.75rem] xl:text-5xl font-bold leading-[1.04]">
            Run your whole school from one place.
          </h2>
          <p className="mt-6 text-lg text-white/60 leading-relaxed max-w-md">
            Results, fees, attendance and parent communication — built for the way
            Nigerian schools really work.
          </p>
        </div>

        <p className="text-sm text-white/35">
          © {year} Fiyox · School Management System
        </p>
      </aside>

      {/* form panel */}
      <section className="flex min-h-screen flex-col bg-card">
        <div className="flex flex-1 items-center justify-center px-6 py-10 sm:px-12">
          <div className="w-full max-w-sm">
            {/* brand mark (mobile only) */}
            <div className="lg:hidden mb-8 flex items-center justify-center gap-2.5">
              <img src="/fiyox-mark.png" alt="" aria-hidden
                   style={{ height: 38, width: "auto" }} />
              <div className="leading-none text-left">
                <div className="display text-xl font-bold tracking-tight text-ink">Fiyox</div>
                <div className="mt-1 text-[0.55rem] uppercase tracking-[0.16em] text-ink-soft/70">
                  School Management System
                </div>
              </div>
            </div>
            {children}
            {footer && <div className="mt-6 text-center">{footer}</div>}
          </div>
        </div>

        <footer className="border-t border-line px-6 py-4">
          <div className="mx-auto flex max-w-md items-center justify-center gap-x-2 gap-y-1 flex-wrap text-xs text-ink-soft/60">
            <span className="whitespace-nowrap">© {year} Fiyox</span>
            <span className="whitespace-nowrap"><span aria-hidden className="mr-2 text-ink-soft/40">·</span>{tagline}</span>
            <span className="whitespace-nowrap"><span aria-hidden className="mr-2 text-ink-soft/40">·</span>fiyox.app</span>
          </div>
          <div className="mt-3 flex justify-center text-xs text-ink-soft/70">
            <KyshloxCredit variant="dark" height={20} />
          </div>
        </footer>
      </section>
    </main>
  );
}
