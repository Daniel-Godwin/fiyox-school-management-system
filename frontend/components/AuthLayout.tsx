import { ReactNode } from "react";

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
      {/* brand panel (desktop) */}
      <aside className="relative hidden lg:flex flex-col justify-between overflow-hidden bg-ink text-white p-12 xl:p-16">
        {/* a single quiet brass glow for depth — no photo, flat and bold */}
        <div aria-hidden className="pointer-events-none absolute -top-32 -left-24 h-[28rem] w-[28rem] rounded-full bg-brass/10 blur-3xl" />
        <div aria-hidden className="pointer-events-none absolute bottom-0 right-0 h-[22rem] w-[22rem] rounded-full bg-ledger/10 blur-3xl" />

        <img src="/fiyox-logo-white.png" alt="Fiyox School Management System"
             className="relative" style={{ height: 56, width: "auto" }} />

        <div className="relative max-w-xl">
          <h2 className="display text-4xl xl:text-5xl font-bold leading-[1.06]">
            Run your whole school from one place.
          </h2>
          <p className="mt-6 text-lg text-white/65 leading-relaxed max-w-md">
            Results, fees, attendance and parent communication — built for the way
            Nigerian schools really work.
          </p>
        </div>

        <p className="relative text-sm text-white/40">
          © {year} Fiyox · School Management System
        </p>
      </aside>

      {/* form panel */}
      <section className="flex min-h-screen flex-col bg-card">
        <div className="flex flex-1 items-center justify-center px-6 py-10 sm:px-12">
          <div className="w-full max-w-sm">
            {/* brand mark (mobile only) */}
            <div className="lg:hidden mb-8 flex flex-col items-center text-center">
              <img src="/fiyox-logo.png" alt="Fiyox School Management System"
                   style={{ height: 48, width: "auto" }} />
            </div>
            {children}
            {footer && <div className="mt-6 text-center">{footer}</div>}
          </div>
        </div>

        <footer className="border-t border-line px-6 py-4">
          <div className="mx-auto flex max-w-md items-center justify-center gap-x-4 gap-y-1 flex-wrap text-xs text-ink-soft/60">
            <span>© {year} Fiyox</span>
            <span aria-hidden>·</span>
            <span>{tagline}</span>
            <span aria-hidden>·</span>
            <span>fiyox.app</span>
          </div>
        </footer>
      </section>
    </main>
  );
}
