import Link from "next/link";
import KyshloxCredit from "@/components/KyshloxCredit";
import PhotoRow from "@/components/public/PhotoRow";
import PilotForm from "@/components/public/PilotForm";
import ProductPreview from "@/components/public/ProductPreview";
import RoleTabs from "@/components/public/RoleTabs";
import { AccountLink, PilotLink } from "@/components/public/links";

const CONTACT_EMAIL = process.env.NEXT_PUBLIC_CONTACT_EMAIL ?? "";
const CONTACT_PHONE = process.env.NEXT_PUBLIC_CONTACT_PHONE ?? "";

const MODULES = [
  { title: "Results & Broadsheets",
    body: "Teachers enter CA and exam scores once. Totals, grades and positions work themselves out, and report cards and class broadsheets are ready to print.",
    icon: <path d="M6 3h9l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm9 0v5h5M8 13h8M8 17h5" /> },
  { title: "Fees & Bursary Accountability",
    body: "Every payment has a numbered receipt. See who has paid and who still owes, and let no discount or cancelled payment pass without the principal or proprietor.",
    icon: <path d="M3 7h18v11H3V7Zm0 4h18M7 15h4" /> },
  { title: "Attendance & Class Registers",
    body: "Teachers call the roll on a phone in a minute, even when the network is down. Absences are counted for the day and carried to the report card.",
    icon: <path d="M4 5h16v16H4V5Zm0 5h16M9 3v4m6-4v4m-6 9 2 2 4-4" /> },
  { title: "Parent Communication",
    body: "Parents sign in to see published results, attendance and what is owed. Fee reminders go to them by email, so fewer calls come to the office.",
    icon: <path d="M4 5h16v11H9l-5 4V5Zm4 4h8m-8 3h5" /> },
];

const STEPS = [
  ["Tell us about your school", "Fill the short form below. We call or WhatsApp you to agree a day that suits you."],
  ["We set it up with you", "Your classes, subjects, fees and student list go in from an Excel file, and we train your staff live."],
  ["Run one full term free", "Registers, scores, fees and report cards, on the phones and laptops you already have. Then you decide."],
] as const;

const TRUST = [
  ["Built for Nigerian schools", "Three terms, class arms, CA and exam grading and WAEC-style bands: the way your school already works."],
  ["Every change is accountable", "Who changed a score, who took a payment, and when. Each one is written down for the proprietor to see."],
  ["Your records stay yours", "Take every student, result and payment out in one Excel file whenever you like."],
] as const;

const wrap = "mx-auto w-full max-w-6xl px-5";

export default function Landing() {
  return (
    <div className="public landing min-h-dvh bg-white text-slate-900">
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className={`${wrap} flex h-16 items-center justify-between gap-3`}>
          <Link href="/" aria-label="Fiyox home" className="flex h-11 items-center gap-2">
            <img src="/fiyox-mark.png" alt="" width={36} height={30} style={{ height: 30, width: "auto" }} />
            <span className="display text-lg font-bold text-ink">Fiyox</span>
          </Link>
          <nav aria-label="Main" className="flex items-center gap-1 text-sm font-medium sm:gap-2">
            <a href="#modules" className="hidden rounded-lg px-3 py-2 text-slate-600 hover:text-slate-900 md:block">Modules</a>
            <a href="#how" className="hidden rounded-lg px-3 py-2 text-slate-600 hover:text-slate-900 md:block">How It Works</a>
            <a href="#pilot" className="hidden rounded-lg px-3 py-2 text-slate-600 hover:text-slate-900 md:block">Pilot Program</a>
            <AccountLink className="flex h-10 items-center rounded-lg px-3 text-ink hover:bg-slate-50" />
            <PilotLink className="flex h-10 items-center whitespace-nowrap rounded-lg bg-ink px-3.5 font-semibold text-white hover:bg-ink-deep">
              <span className="sm:hidden">Free Pilot →</span><span className="hidden sm:inline">Request Free Pilot →</span>
            </PilotLink>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative overflow-hidden border-b border-slate-200 bg-slate-50">
          <div aria-hidden className="public-grid absolute inset-0" />
          <div className={`${wrap} relative grid items-center gap-10 py-10 sm:py-14 lg:grid-cols-[1.05fr_1fr] lg:gap-12 lg:py-16`}>
            <div>
              <p className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700">
                <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
                <span>Built for Nigerian Primary &amp; Secondary Schools · Free One-Term Pilot</span>
              </p>
              <h1 className="display mt-5 text-[2.125rem] font-bold leading-[1.1] text-ink sm:text-5xl">Run your whole school from one place.</h1>
              <p className="mt-4 max-w-xl text-base leading-relaxed text-slate-600 sm:text-lg">
                Results, fees, attendance and parent communication — built for the way Nigerian schools really work, even on low bandwidth.
              </p>
              <div className="mt-7 flex flex-col gap-3 sm:flex-row">
                <PilotLink className="flex h-12 items-center justify-center rounded-lg bg-ink px-5 text-base font-semibold text-white shadow-sm hover:bg-ink-deep">Start Free One-Term Pilot →</PilotLink>
                <Link href="/login" className="flex h-12 items-center justify-center rounded-lg border border-slate-300 bg-white px-5 text-base font-semibold text-ink hover:border-slate-400">Sign in to School Portal</Link>
              </div>
            </div>
            <div className="relative lg:pt-28">
              <img src="/photos/3.webp" alt="Students in uniform smiling together in a school hall" width={735} height={490} loading="lazy"
                   className="absolute inset-x-0 top-0 hidden h-60 w-full rounded-2xl object-cover object-[50%_35%] lg:block" />
              <div className="relative lg:mx-7"><ProductPreview /></div>
            </div>
          </div>
        </section>

        <section id="modules" className={`${wrap} py-14 lg:py-20`}>
          <h2 className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">The work of a term, in four modules.</h2>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_0.8fr]">
            {MODULES.map((m, i) => (
              <article key={m.title} className={`rounded-2xl border border-slate-200 bg-white p-5 ${i < 2 ? "lg:row-start-1" : "lg:row-start-2"}`}>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="h-7 w-7 text-ink">{m.icon}</svg>
                <h3 className="mt-4 text-base font-semibold text-slate-900">{m.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{m.body}</p>
              </article>
            ))}
            <img src="/photos/1.webp" alt="A teacher recording scores by hand" width={417} height={626} loading="lazy"
                 className="hidden h-full w-full rounded-2xl object-cover lg:col-start-3 lg:row-span-2 lg:row-start-1 lg:block" />
          </div>
        </section>

        <section className="border-y border-slate-200 bg-slate-50">
          <div className={`${wrap} py-14 lg:py-20`}>
            <h2 className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">What changes for you?</h2>
            <p className="mt-2 text-base text-slate-600">Choose your place in the school.</p>
            <RoleTabs />
          </div>
        </section>

        <section id="how" className={`${wrap} py-14 lg:py-20`}>
          <h2 className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">How it works</h2>
          <ol className="mt-8 grid gap-6 lg:grid-cols-3 lg:gap-8">
            {STEPS.map(([title, body], i) => (
              <li key={title} className="flex gap-4 lg:block">
                <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-ink text-sm font-semibold text-white">{i + 1}</span>
                <div className="lg:mt-4"><h3 className="text-base font-semibold text-slate-900">{title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">{body}</p></div>
              </li>
            ))}
          </ol>
        </section>

        <section className="overflow-hidden pb-14 lg:pb-20">
          <div className={wrap}>
            <h2 className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">One system, every kind of Nigerian school.</h2>
            <p className="mt-2 text-base text-slate-600">Nursery, primary and secondary: Fiyox fits the classrooms you already have.</p>
          </div>
          <PhotoRow />
        </section>

        <section className="relative overflow-hidden bg-ink text-white">
          <img src="/photos/8.webp" alt="" width={736} height={412} loading="lazy" className="absolute inset-0 h-full w-full object-cover opacity-[0.12]" />
          <div className={`${wrap} relative py-14 lg:py-16`}>
            <h2 className="display text-2xl font-bold sm:text-3xl">Safe to run a whole term on.</h2>
            <div className="mt-8 grid gap-6 lg:grid-cols-3 lg:gap-10">
              {TRUST.map(([title, body]) => (
                <div key={title} className="border-l border-white/20 pl-4">
                  <h3 className="text-base font-semibold">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-white/75">{body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section id="pilot" className="border-b border-slate-200 bg-slate-50">
          <div className={`${wrap} grid items-start gap-8 py-14 lg:grid-cols-2 lg:gap-14 lg:py-20`}>
            <div>
              <h2 className="display text-2xl font-bold text-ink sm:text-3xl">One full term, free.</h2>
              <p className="mt-3 max-w-md text-base leading-relaxed text-slate-600">Use Fiyox with your own students and staff for a whole term, then decide.</p>
              <ul className="mt-5 space-y-3 text-base text-slate-700">
                {["Nothing to pay for one full term", "We set it up and train your staff live", "Works on phones and laptops, nothing to install"].map((t) => (
                  <li key={t} className="flex items-start gap-3">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600"><path d="M20 6 9 17l-5-5" /></svg>{t}
                  </li>
                ))}
              </ul>
              {(CONTACT_EMAIL || CONTACT_PHONE) && (
                <p className="mt-5 text-sm text-slate-600">
                  {CONTACT_PHONE && <>Call or WhatsApp <a href={`tel:${CONTACT_PHONE.replace(/[^\d+]/g, "")}`} className="font-medium text-ink underline underline-offset-2">{CONTACT_PHONE}</a>. </>}
                  {CONTACT_EMAIL && <>Email <a href={`mailto:${CONTACT_EMAIL}`} className="font-medium text-ink underline underline-offset-2 break-all">{CONTACT_EMAIL}</a>.</>}
                </p>
              )}
              <img src="/photos/9.webp" alt="Students smiling around a globe" width={720} height={684} loading="lazy"
                   className="mt-8 hidden h-64 w-full rounded-2xl object-cover object-[50%_40%] lg:block" />
            </div>
            <PilotForm />
          </div>
        </section>
      </main>

      <footer className={`${wrap} py-8 text-sm text-slate-600`}>
        <div className="flex flex-col items-center justify-between gap-4 sm:flex-row">
          <span className="flex items-center gap-2"><img src="/fiyox-mark.png" alt="" width={34} height={28} loading="lazy" style={{ height: 28, width: "auto" }} /><span className="display text-base font-bold text-ink">Fiyox</span></span>
          <nav aria-label="Footer" className="flex flex-wrap justify-center gap-x-5">
            <Link href="/login" className="flex h-11 items-center hover:text-slate-900">Sign in</Link>
            <Link href="/forgot-password" className="flex h-11 items-center hover:text-slate-900">Forgot Password</Link>
            <PilotLink className="flex h-11 items-center hover:text-slate-900">Pilot Program</PilotLink>
          </nav>
        </div>
        <div className="mt-4 flex flex-col items-center justify-between gap-3 border-t border-slate-200 pt-5 text-xs sm:flex-row">
          <p>© {new Date().getFullYear()} Fiyox · School Management System</p>
          <KyshloxCredit variant="dark" height={20} />
        </div>
      </footer>
    </div>
  );
}
