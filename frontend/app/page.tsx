import Link from "next/link";
import KyshloxCredit from "@/components/KyshloxCredit";
import PhotoRow from "@/components/public/PhotoRow";
import PilotForm from "@/components/public/PilotForm";
import ProductPreview from "@/components/public/ProductPreview";
import RoleTabs from "@/components/public/RoleTabs";
import { AccountLink, PilotLink } from "@/components/public/links";
import { Arrow } from "@/components/public/Arrow";
import NavyPhoto from "@/components/public/NavyPhoto";
import RevealAll from "@/components/public/RevealAll";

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
    <div className="public landing min-h-dvh bg-[#eef4fb] text-slate-900">
      <RevealAll />
      <header className="sticky top-0 z-40 border-b border-slate-200 bg-white/95 shadow-sm shadow-ink/5 backdrop-blur">
        <div className={`${wrap} flex h-16 items-center justify-between gap-3`}>
          <Link href="/" aria-label="Fiyox home" className="flex h-11 items-center gap-2">
            <img src="/fiyox-mark.png" alt="" width={36} height={30} style={{ height: 30, width: "auto" }} />
            <span className="display text-lg font-bold text-ink">Fiyox</span>
          </Link>
          <nav aria-label="Main" className="flex items-center gap-1 text-sm font-medium sm:gap-2">
            <a href="#modules" className="nav-line hidden px-3 py-2 text-slate-600 hover:text-ink md:block">Modules</a>
            <a href="#how" className="nav-line hidden px-3 py-2 text-slate-600 hover:text-ink md:block">How It Works</a>
            <a href="#pilot" className="nav-line hidden px-3 py-2 text-slate-600 hover:text-ink md:block">Pilot Program</a>
            <AccountLink className="flex h-10 items-center rounded-lg px-3 text-ink hover:bg-ink/[0.07]" />
            <PilotLink className="cta flex h-10 items-center whitespace-nowrap rounded-lg bg-ink px-3.5 font-semibold text-white hover:bg-[#173b68]">
              <span className="sm:hidden">Free Pilot<Arrow /></span><span className="hidden sm:inline">Request Free Pilot<Arrow /></span>
            </PilotLink>
          </nav>
        </div>
      </header>

      <main>
        <section className="hero-navy relative overflow-hidden text-white">
          <NavyPhoto n={11} strong at="60% 30%" />
          <div className={`${wrap} relative grid items-center gap-10 py-10 sm:py-14 lg:grid-cols-[1.05fr_1fr] lg:gap-12 lg:py-16`}>
            <div className="hero-in">
              <p className="inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-medium text-white/90">
                <span aria-hidden className="h-2 w-2 shrink-0 rounded-full bg-emerald-400" />
                <span>Built for Nigerian Primary &amp; Secondary Schools · Free One-Term Pilot</span>
              </p>
              <h1 className="display mt-5 text-[2.125rem] font-bold leading-[1.1] text-white sm:text-5xl">Run your whole school from one place.</h1>
              <p className="mt-4 max-w-xl text-base leading-relaxed text-white/75 sm:text-lg">
                Results, fees, attendance and parent communication — built for the way Nigerian schools really work, even on low bandwidth.
              </p>
              <div className="mt-7 flex flex-col gap-3 sm:flex-row">
                <PilotLink className="cta flex h-12 items-center justify-center rounded-lg bg-[#d3ae57] px-5 text-base font-semibold text-[#1d1704] shadow-lg shadow-black/20 hover:bg-[#e0be6e]">Start Free One-Term Pilot<Arrow /></PilotLink>
                <Link href="/login" className="cta flex h-12 items-center justify-center rounded-lg border border-white/30 px-5 text-base font-semibold text-white hover:border-white/60 hover:bg-white/10">Sign in to School Portal</Link>
              </div>
            </div>
            <div className="hero-in hero-in--2 relative text-slate-900 lg:pt-28">
              <img src="/photos/3.webp" alt="Students in uniform smiling together in a school hall" width={735} height={490} loading="lazy"
                   className="absolute inset-x-0 top-0 hidden h-60 w-full rounded-2xl object-cover ring-1 ring-white/15 object-[50%_35%] lg:block" />
              <div className="relative lg:mx-7"><ProductPreview /></div>
            </div>
          </div>
        </section>

        <section id="modules" className="bg-gradient-to-b from-[#e2ecf8] to-[#f0f5fc]">
          <div className={`${wrap} py-14 lg:py-20`}>
          <h2 data-reveal className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">The work of a term, in four modules.</h2>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_0.8fr]">
            {MODULES.map((m, i) => (
              <article key={m.title} data-reveal style={{ animationDelay: `${(i % 2) * 70}ms` }} className={`lift group rounded-2xl border border-slate-200 bg-white p-5 ${i < 2 ? "lg:row-start-1" : "lg:row-start-2"}`}>
                <span className="grid h-11 w-11 place-items-center rounded-xl bg-[#e2ecf8] text-ink transition-colors duration-200 group-hover:bg-ink group-hover:text-white">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="h-6 w-6">{m.icon}</svg>
                </span>
                <h3 className="mt-4 text-base font-semibold text-slate-900">{m.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{m.body}</p>
              </article>
            ))}
            <img src="/photos/1.webp" alt="A teacher recording scores by hand" width={417} height={626} loading="lazy"
                 data-reveal className="hidden h-full w-full rounded-2xl object-cover lg:col-start-3 lg:row-span-2 lg:row-start-1 lg:block" />
          </div>
          </div>
        </section>

        <section className="tint-roles">
          <div className={`${wrap} py-14 lg:py-20`}>
            <h2 data-reveal className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">What changes for you?</h2>
            <p className="mt-2 text-base text-slate-600">Choose your place in the school.</p>
            <div data-reveal><RoleTabs /></div>
          </div>
        </section>

        <section id="how" className="bg-gradient-to-b from-[#dbe7f5] to-[#e8f0fa]">
          <div className={`${wrap} pt-14 lg:pt-20`}>
          <h2 data-reveal className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">How it works</h2>
          <ol className="mt-8 grid gap-4 lg:grid-cols-3">
            {STEPS.map(([title, body], i) => (
              <li key={title} data-reveal style={{ animationDelay: `${i * 90}ms` }} className="lift group flex gap-4 rounded-2xl border border-white bg-white/70 p-5 lg:block">
                <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-ink text-sm font-semibold text-white transition-colors duration-200 group-hover:bg-[#d3ae57] group-hover:text-[#1d1704]">{i + 1}</span>
                <div className="lg:mt-4"><h3 className="text-base font-semibold text-slate-900">{title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">{body}</p></div>
              </li>
            ))}
          </ol>
          </div>
        </section>

        <section className="overflow-hidden bg-gradient-to-b from-[#e8f0fa] to-[#d5e3f3] py-14 lg:py-20">
          <div className={wrap}>
            <h2 data-reveal className="display max-w-2xl text-2xl font-bold text-ink sm:text-3xl">One system, every kind of Nigerian school.</h2>
            <p className="mt-2 text-base text-slate-600">Nursery, primary and secondary: Fiyox fits the classrooms you already have.</p>
          </div>
          <div data-reveal><PhotoRow /></div>
        </section>

        <section className="relative overflow-hidden bg-ink text-white">
          <NavyPhoto n={8} />
          <div className={`${wrap} relative py-14 lg:py-16`}>
            <h2 data-reveal className="display text-2xl font-bold sm:text-3xl">Safe to run a whole term on.</h2>
            <div className="mt-8 grid gap-6 lg:grid-cols-3 lg:gap-10">
              {TRUST.map(([title, body], i) => (
                <div key={title} data-reveal style={{ animationDelay: `${i * 90}ms` }} className="border-l-2 border-white/20 pl-4 transition-colors duration-200 hover:border-[#d3ae57]">
                  <h3 className="text-base font-semibold">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-white/75">{body}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section id="pilot" className="tint-pilot">
          <div className={`${wrap} grid items-start gap-8 py-14 lg:grid-cols-[1fr_30rem] lg:gap-14 lg:py-20`}>
            <div>
              <h2 data-reveal className="display text-2xl font-bold text-ink sm:text-3xl">One full term, free.</h2>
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
                   data-reveal className="mt-8 hidden h-60 w-full max-w-xl rounded-2xl object-cover object-[50%_40%] lg:block" />
            </div>
            <div data-reveal><PilotForm /></div>
          </div>
        </section>
      </main>

      <footer className="relative overflow-hidden bg-[#081a31] text-sm text-white/80">
        <NavyPhoto n={7} at="50% 30%" />
        <div className={`${wrap} relative py-8`}>
          <div className="flex flex-col items-center justify-between gap-4 sm:flex-row">
            <span className="flex items-center gap-2 text-white"><img src="/fiyox-mark-white.png" alt="" width={26} height={28} loading="lazy" style={{ height: 28, width: "auto" }} /><span className="display text-base font-bold">Fiyox</span></span>
            <nav aria-label="Footer" className="flex flex-wrap justify-center gap-x-6">
              <Link href="/login" className="nav-line flex h-11 items-center hover:text-white">Sign in</Link>
              <Link href="/forgot-password" className="nav-line flex h-11 items-center hover:text-white">Forgot Password</Link>
              <PilotLink className="nav-line flex h-11 items-center hover:text-white">Pilot Program</PilotLink>
            </nav>
          </div>
          <div className="mt-4 flex flex-col items-center justify-between gap-3 border-t border-white/15 pt-5 text-xs sm:flex-row">
            <p>© {new Date().getFullYear()} Fiyox · School Management System</p>
            <KyshloxCredit variant="light" height={20} />
          </div>
        </div>
      </footer>
    </div>
  );
}
