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
      {/* brand panel (desktop) — flat, solid navy with a slim brass edge */}
      <aside className="relative hidden lg:flex flex-col justify-between bg-ink text-white p-14 xl:p-20">
        <span aria-hidden className="absolute inset-y-0 right-0 w-px bg-white/10" />

        <img src="/fiyox-logo-white.png" alt="Fiyox School Management System"
             style={{ height: 44, width: "auto" }} />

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
