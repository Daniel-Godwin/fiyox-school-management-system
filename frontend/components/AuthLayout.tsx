import { ReactNode } from "react";

/**
 * Split-screen shell for the auth pages: a navy brand panel (photo + glows) on
 * the left at lg+, and a vertically-centred form column on the right. The form
 * column is min-h-screen and centred, so a compact form always fits the
 * viewport without the old tall stacked card running off the bottom. On mobile
 * the brand panel collapses to a small logo above the form.
 */
export default function AuthLayout({
  children, footer, tagline = "Results · Fees · Attendance",
}: { children: ReactNode; footer?: ReactNode; tagline?: string }) {
  return (
    <main className="min-h-screen lg:grid lg:grid-cols-[1.05fr_1fr]">
      {/* brand panel (desktop) */}
      <aside className="relative hidden lg:flex flex-col justify-between overflow-hidden bg-ink text-white p-12">
        <div aria-hidden className="absolute inset-0">
          <img src="/Photo3.jpeg" alt="" className="h-full w-full object-cover object-center opacity-25" />
          <div className="absolute inset-0 bg-gradient-to-br from-ink via-ink/95 to-[#132A46]/85" />
        </div>
        <div aria-hidden className="pointer-events-none absolute inset-0">
          <div className="fiyox-float absolute -top-24 -left-20 h-80 w-80 rounded-full bg-brass/15 blur-3xl" />
          <div className="fiyox-float--2 absolute bottom-0 right-0 h-96 w-96 rounded-full bg-ledger/15 blur-3xl" />
        </div>

        <div className="relative">
          <img src="/fiyox-logo-white.png" alt="Fiyox School Management System"
               style={{ height: 60, width: "auto" }} />
        </div>
        <div className="relative max-w-md">
          <h2 className="display text-3xl font-bold leading-[1.15]">
            The whole school, in one place your staff can actually run.
          </h2>
          <p className="mt-4 text-white/70 leading-relaxed">
            Results, fees, attendance and parent communication — built for the way
            Nigerian schools really work.
          </p>
        </div>
        <p className="relative text-sm tracking-wide text-white/45">{tagline}</p>
      </aside>

      {/* form panel */}
      <section className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden
                          bg-gradient-to-br from-paper via-white to-[#e9edf3] px-6 py-10">
        <span aria-hidden className="absolute left-0 right-0 top-0 h-1 bg-gradient-to-r from-brass/60 via-brass to-brass/60 lg:hidden" />
        <div className="w-full max-w-sm">
          {/* brand (mobile only) */}
          <div className="lg:hidden mb-8 flex flex-col items-center text-center">
            <div className="rounded-xl bg-ink px-5 py-3">
              <img src="/fiyox-logo-white.png" alt="Fiyox" style={{ height: 44, width: "auto" }} />
            </div>
          </div>
          {children}
        </div>
        {footer && <div className="mt-6 w-full max-w-sm text-center">{footer}</div>}
      </section>
    </main>
  );
}
