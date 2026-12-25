"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, getToken, ApiError } from "@/lib/api";
import Reveal from "@/components/Reveal";
import BrandLockup from "@/components/BrandLockup";
import KyshloxCredit from "@/components/KyshloxCredit";

const CONTACT_EMAIL = process.env.NEXT_PUBLIC_CONTACT_EMAIL ?? "";
const CONTACT_PHONE = process.env.NEXT_PUBLIC_CONTACT_PHONE ?? "";

// photos the school supplied, used for the gallery carousel
const GALLERY = [
  "/Photo5.jpeg", "/Photo7.jpeg", "/Photo8.jpeg", "/Photo2.jpeg",
  "/Photo11.jpeg", "/Photo10.jpeg", "/Photo6.jpeg", "/Photo4.jpeg",
];

const FEATURES: { title: string; body: React.ReactNode; icon: React.ReactNode }[] = [
  {
    title: "Results & report cards",
    body: (<>Teachers enter scores <strong className="font-semibold text-ink">once</strong>. Totals, averages, positions and grades compute themselves, and branded report cards print at the click of a button.</>),
    icon: (<path d="M6 3h9l5 5v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm9 1.5V8h3.5M8 13h8M8 16h8M8 10h3" />),
  },
  {
    title: "Fees & receipts",
    body: (<>Record payments, print itemised receipts with the school&apos;s stamp, and see at a glance <strong className="font-semibold text-ink">who has paid and who still owes</strong>.</>),
    icon: (<path d="M3 7h18v10H3V7Zm0 3h18M7 14h4M17 14h.01" />),
  },
  {
    title: "Attendance",
    body: (<>A daily register that <strong className="font-semibold text-ink">takes seconds to mark</strong> and rolls up into each student&apos;s report card automatically.</>),
    icon: (<path d="M4 5h16v16H4V5Zm0 4h16M9 3v4M15 3v4m-7 8 2 2 4-4" />),
  },
  {
    title: "Parent portal",
    body: (<>Parents sign in to see their children&apos;s published results and outstanding fees — <strong className="font-semibold text-ink">no calls to the office</strong>.</>),
    icon: (<path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0" />),
  },
  {
    title: "Daily reconciliation",
    body: (<>When both the admin and bursar take cash, the day&apos;s takings are counted against the system — <strong className="font-semibold text-ink">every naira named, timed and referenced</strong>.</>),
    icon: (<path d="M4 4h16v16H4V4Zm4 4h8M8 12h8M8 16h5" />),
  },
  {
    title: "Your records, yours",
    body: (<>Export every student, result and payment to <strong className="font-semibold text-ink">one Excel file</strong> whenever you like. The school&apos;s records belong to the school.</>),
    icon: (<path d="M12 3v12m0 0 4-4m-4 4-4-4M5 21h14" />),
  },
];

const TRUST: { title: string; body: React.ReactNode; icon: React.ReactNode }[] = [
  {
    title: "Built for Nigerian schools",
    body: (<>Sessions, three terms, class arms, CA-and-exam grading and WAEC-style bands — <strong className="font-semibold text-white">the way your school already works</strong>, not a foreign template bent to fit.</>),
    icon: (<path d="M12 3 2 8l10 5 10-5-10-5Zm0 10v6M6 10v5c0 1 2.7 2.5 6 2.5s6-1.5 6-2.5v-5" />),
  },
  {
    title: "Every change is accountable",
    body: (<>Who changed a score, who took a payment, and when — <strong className="font-semibold text-white">each action is logged</strong>. Accountability your proprietor can see.</>),
    icon: (<path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Zm0 5v5l3 2" />),
  },
  {
    title: "Works on the phones you have",
    body: (<>Teachers, bursars and parents use it from an <strong className="font-semibold text-white">ordinary phone browser</strong>. Nothing to install.</>),
    icon: (<path d="M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Zm4 17h2" />),
  },
];

export default function Landing() {
  const [signedIn, setSignedIn] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => { setSignedIn(!!getToken()); }, []);

  // frosted-glass navbar once the page has scrolled past the hero top
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 16);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div className="landing min-h-screen scroll-smooth bg-paper text-ink">
      {/* top bar */}
      <header className={`sticky top-0 z-40 border-b text-white transition-all duration-300 ease-out ${
        scrolled
          ? "border-white/10 bg-ink/95 backdrop-blur-xl shadow-lg shadow-black/30"
          : "border-white/10 bg-ink/95 backdrop-blur"}`}>
        <div className={`mx-auto max-w-6xl compact:max-w-[82rem] flex items-center justify-between px-5 transition-all duration-300 ease-out ${
          scrolled ? "py-1.5" : "py-2.5"}`}>
          <Link href="/" aria-label="Fiyox home">
            <BrandLockup variant="light" markHeight={scrolled ? 30 : 34} />
          </Link>
          <nav className="flex items-center gap-5 text-sm">
            <a href="#features" className="hidden sm:inline text-white/75 hover:text-white transition-colors duration-150 ease-out">What it does</a>
            <a href="#demo" className="hidden sm:inline text-white/75 hover:text-white transition-colors duration-150 ease-out">Request a demo</a>
            <Link href={signedIn ? "/dashboard" : "/login"}
                  className="rounded-md border border-brass/70 text-brass px-3.5 py-1.5 font-medium hover:bg-brass hover:text-ink active:scale-95 transition-all duration-200 ease-out">
              {signedIn ? "Go to dashboard" : "Sign in"}
            </Link>
          </nav>
        </div>
      </header>

      {/* hero */}
      <section className="relative text-white overflow-hidden flex items-center lg:min-h-[calc(100dvh-3.8rem)]">
        {/* background photo + navy overlay */}
        <div aria-hidden className="absolute inset-0">
          <img src="/Photo3.jpeg" alt="" className="h-full w-full object-cover object-center" />
          {/* navy tint + left-weighted darkening so the copy stays crisp */}
          <div className="absolute inset-0 bg-gradient-to-r from-[#0F2137]/97 via-[#0F2137]/88 to-[#132A46]/70" />
          <div className="absolute inset-0 bg-[#0F2137]/35" />
        </div>
        {/* drifting brand glows */}
        <div aria-hidden className="pointer-events-none absolute inset-0">
          <div className="fiyox-float absolute -top-24 -left-20 h-80 w-80 rounded-full bg-brass/20 blur-3xl" />
          <div className="fiyox-float fiyox-float--2 absolute top-10 right-0 h-96 w-96 rounded-full bg-ledger/20 blur-3xl" />
        </div>
        <div className="relative mx-auto w-full max-w-6xl grid lg:grid-cols-[1.05fr_0.95fr] gap-10 px-5 py-12 lg:py-10 compact:max-w-[82rem] compact:py-6 items-center">
          <div>
            <span className="fiyox-in fiyox-in-1 inline-block rounded-full border border-white/15 bg-white/5 px-3 py-1 text-xs tracking-wide text-brass">
              School management for Nigerian schools
            </span>
            <h1 className="fiyox-in fiyox-in-2 mt-5 text-4xl sm:text-5xl font-extrabold leading-[1.04] tracking-tight">
              The whole school, in one place your staff can actually run.
            </h1>
            <p className="fiyox-in fiyox-in-3 mt-5 text-base sm:text-lg text-white/80 max-w-xl leading-relaxed">
              Fiyox keeps results, fees, attendance and parent communication together —
              built for the way Nigerian schools really work, from continuous
              assessment to WAEC-style grades and term report cards.
            </p>
            <div className="fiyox-in fiyox-in-4 mt-8 flex flex-wrap gap-3">
              <a href="#demo" className="btn-brass btn-lg">
                Request a demo
              </a>
              <Link href="/login" className="btn-on-dark btn-lg">
                Sign in
              </Link>
            </div>
            <p className="fiyox-in fiyox-in-4 mt-6 text-sm text-white/55">
              Set up for your school, with staff trained live. Free to pilot for a term.
            </p>
          </div>

          {/* hero visual: the report card, the product's signature artifact */}
          <div className="fiyox-in fiyox-in-4 relative">
            <div className="absolute -inset-3 rounded-2xl bg-brass/10 blur-xl" aria-hidden />
            <ReportCardPreview />
          </div>
        </div>
      </section>

      {/* features */}
      <section id="features" className="landing-screen mx-auto max-w-6xl px-5 py-16 lg:py-14 compact:max-w-[82rem] compact:py-5 lg:flex lg:flex-col lg:justify-center">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <Reveal>
            <h2 className="text-2xl sm:text-3xl font-bold tracking-tight max-w-2xl">
              Everything a term asks of your office, handled in one system.
            </h2>
          </Reveal>
          <Reveal delay={100}>
            {/* Results accent — a teacher recording scores */}
            <div className="shrink-0 w-full lg:w-96 overflow-hidden rounded-xl ring-1 ring-ink/10 shadow-sm
                            transition-transform duration-200 ease-out hover:-translate-y-1 hover:shadow-lg">
              <img src="/Photo1.jpeg" alt="A teacher recording scores by hand"
                   className="w-full h-44 compact:h-32 object-cover object-center" />
            </div>
          </Reveal>
        </div>
        <div className="mt-8 compact:mt-4 grid sm:grid-cols-2 lg:grid-cols-3 gap-5 compact:gap-3.5">
          {FEATURES.map((f, i) => (
            <Reveal key={f.title} delay={(i % 3) * 80}>
              <div className="group h-full rounded-xl border border-line bg-card p-5 compact:p-3.5
                              transition-all duration-200 ease-out
                              hover:-translate-y-1.5 hover:shadow-xl hover:shadow-ink/5 hover:border-brass/50
                              active:scale-[0.98] active:shadow-md">
                <div className="compact:flex compact:items-center compact:gap-2.5">
                <span className="grid shrink-0 h-11 w-11 compact:h-8 compact:w-8 place-items-center rounded-lg bg-brass/10 text-brass
                                 ring-1 ring-transparent
                                 transition-all duration-200 ease-out
                                 group-hover:bg-brass group-hover:text-ink group-hover:scale-110
                                 group-hover:ring-brass/40 group-hover:shadow-lg group-hover:shadow-brass/30
                                 group-active:scale-95">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
                       strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6 compact:h-5 compact:w-5">
                    {f.icon}
                  </svg>
                </span>
                <h3 className="mt-4 compact:mt-0 font-semibold">{f.title}</h3>
                </div>
                <p className="mt-1.5 text-sm text-ink-soft leading-relaxed">{f.body}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </section>

      {/* gallery carousel */}
      <section className="landing-screen bg-paper lg:flex lg:flex-col lg:justify-center">
        <div className="mx-auto w-full max-w-screen-2xl px-5 py-16 lg:py-14 compact:py-4">
          <Reveal>
            <h2 className="text-2xl sm:text-3xl font-bold tracking-tight max-w-2xl">
              One system, every kind of Nigerian school.
            </h2>
            <p className="mt-3 text-ink-soft max-w-xl leading-relaxed">
              Nursery, primary and secondary — Fiyox fits the classrooms you already have.
            </p>
          </Reveal>
          <Reveal delay={100}>
            <div className="mt-8 compact:mt-4"><Carousel images={GALLERY} /></div>
          </Reveal>
        </div>
      </section>

      {/* trust band */}
      <section className="relative bg-ink text-white overflow-hidden landing-screen lg:flex lg:flex-col lg:justify-center">
        <div aria-hidden className="absolute inset-0">
          <img src="/Photo8.jpeg" alt="" className="h-full w-full object-cover object-center opacity-[0.14]" />
          <div className="absolute inset-0 bg-gradient-to-b from-ink via-ink/95 to-ink" />
        </div>
        <div className="relative mx-auto w-full max-w-6xl px-5 py-16 compact:max-w-[82rem] compact:py-6 grid lg:grid-cols-[0.85fr_1.15fr] gap-12 lg:gap-16 items-center">
          <Reveal>
            <div className="max-w-md">
              <span className="inline-block h-1 w-12 rounded-full bg-brass" />
              <h2 className="mt-6 text-3xl sm:text-4xl lg:text-5xl font-bold tracking-tight leading-[1.08]">
                Safe to run a whole term on.
              </h2>
              <p className="mt-6 text-lg text-white/70 leading-relaxed">
                When results, fees, attendance and records all live in one place,
                the details are what make it trustworthy.
              </p>
            </div>
          </Reveal>

          <div className="space-y-8 lg:space-y-10 compact:space-y-7">
            {TRUST.map((t, i) => (
              <Reveal key={t.title} delay={i * 90}>
                <div className="group flex gap-5 border-l border-white/10 pl-6">
                  <span className="shrink-0 grid h-14 w-14 place-items-center rounded-xl bg-brass/15 text-brass
                                   ring-1 ring-transparent
                                   transition-all duration-200 ease-out
                                   group-hover:bg-brass group-hover:text-ink group-hover:scale-110
                                   group-hover:ring-brass/40 group-hover:shadow-lg group-hover:shadow-brass/30
                                   group-active:scale-95">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
                         strokeLinecap="round" strokeLinejoin="round" className="h-7 w-7">
                      {t.icon}
                    </svg>
                  </span>
                  <div>
                    <h3 className="text-lg font-semibold text-brass">{t.title}</h3>
                    <p className="mt-2 text-base text-white/75 leading-relaxed">{t.body}</p>
                  </div>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* request a demo */}
      <section id="demo" className="landing-screen mx-auto max-w-6xl px-5 py-16 lg:py-14 compact:max-w-[82rem] compact:py-4 grid lg:grid-cols-[0.9fr_1.1fr] gap-10 items-start lg:content-center">
        <Reveal>
          <div>
            <h2 className="text-2xl sm:text-3xl font-bold tracking-tight">See it with your own school in mind.</h2>
            <p className="mt-4 text-ink-soft leading-relaxed max-w-md">
              Tell us about your school and we will arrange a short walkthrough. There is
              no cost and no obligation — the aim is simply to show you whether Fiyox would
              make your term lighter.
            </p>
            {(CONTACT_EMAIL || CONTACT_PHONE) && (
              <div className="mt-6 text-sm text-ink-soft space-y-1">
                {CONTACT_PHONE && <p>Call or WhatsApp: <span className="text-ink font-medium">{CONTACT_PHONE}</span></p>}
                {CONTACT_EMAIL && <p>Email: <span className="text-ink font-medium">{CONTACT_EMAIL}</span></p>}
              </div>
            )}
            <div className="mt-8 overflow-hidden rounded-xl ring-1 ring-ink/10 shadow-sm
                            transition-transform duration-200 ease-out hover:-translate-y-1 hover:shadow-lg">
              <img src="/Photo9.jpeg" alt="Students learning with Fiyox" className="w-full h-72 lg:h-[24rem] compact:h-[17rem] object-cover object-center" />
            </div>
          </div>
        </Reveal>
        <Reveal delay={120}><DemoForm /></Reveal>
      </section>

      {/* footer */}
      <footer className="bg-ink text-white/70">
        <div className="mx-auto max-w-6xl px-5 py-8 flex flex-col sm:flex-row items-center justify-between gap-3 text-sm">
          <BrandLockup variant="light" markHeight={32} />
          <span className="text-center">School management for Nigerian schools.</span>
          <Link href="/login" className="text-brass hover:underline transition-colors duration-150 ease-out">Sign in</Link>
        </div>
        <div className="border-t border-white/10">
          <div className="mx-auto max-w-6xl px-5 py-5 flex justify-center sm:justify-end text-sm">
            <KyshloxCredit variant="light" height={26} />
          </div>
        </div>
      </footer>
    </div>
  );
}

/* ----------------------------------------------------------------------- */
/* Interactive report-card preview: switch between a primary and a         */
/* secondary sample, with the rows animating in on each change.            */
/* ----------------------------------------------------------------------- */

type CardSample = {
  badge: string;
  school: string;
  subtitle: string;
  rows: [string, string, string, string][]; // subject, total, grade, position
  average: string;
  position: string;
  status: string;
};

const CARD: Record<"primary" | "secondary", CardSample> = {
  secondary: {
    badge: "GS",
    school: "Government Secondary School",
    subtitle: "Student report card · First term",
    rows: [
      ["Mathematics", "77", "A1", "2nd"],
      ["English Language", "63", "C4", "2nd"],
      ["Basic Science", "71", "B2", "3rd"],
      ["Civic Education", "87", "A1", "1st"],
    ],
    average: "74.5%",
    position: "1 of 42",
    status: "Promoted",
  },
  primary: {
    badge: "GM",
    school: "Greenfield Model Primary School",
    subtitle: "Primary report card · First term",
    rows: [
      ["Mathematics", "82", "A", "1st"],
      ["English Studies", "76", "B", "2nd"],
      ["Basic Science & Tech", "68", "C", "3rd"],
      ["National Values", "90", "A", "1st"],
    ],
    average: "79.0%",
    position: "2 of 35",
    status: "Promoted",
  },
};

function ReportCardPreview() {
  const [level, setLevel] = useState<"primary" | "secondary">("secondary");
  const data = CARD[level];

  return (
    <div className="relative">
      {/* pill toggle */}
      <div className="mb-3 flex justify-end">
        <div role="tablist" aria-label="Report card level"
             className="inline-flex items-center gap-0.5 rounded-full bg-white/10 p-0.5 text-xs font-medium ring-1 ring-white/15 backdrop-blur">
          {(["primary", "secondary"] as const).map((lvl) => (
            <button key={lvl} role="tab" aria-selected={level === lvl} onClick={() => setLevel(lvl)}
                    className={`rounded-full px-3.5 py-1.5 capitalize transition-all duration-200 ease-out active:scale-95 ${
                      level === lvl ? "bg-brass text-ink shadow" : "text-white/70 hover:text-white"}`}>
              {lvl}
            </button>
          ))}
        </div>
      </div>

      <div className="relative rounded-xl bg-white text-ink shadow-2xl ring-1 ring-black/5 overflow-hidden
                      transition-transform duration-200 ease-out hover:-translate-y-1 hover:shadow-[0_30px_60px_-15px_rgba(0,0,0,0.4)]">
        <div className="bg-ink text-white px-5 py-3 flex items-center gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brass text-ink font-bold">{data.badge}</span>
          <div className="leading-tight">
            {/* key on level so the heading re-animates when switching */}
            <div key={data.school} className="fiyox-swap text-sm font-semibold">{data.school}</div>
            <div className="text-[11px] text-white/70">{data.subtitle}</div>
          </div>
        </div>
        <div className="p-5">
          {/* key on level so the whole body fades + rises in on each toggle */}
          <div key={level} className="fiyox-swap">
            <div className="grid grid-cols-[1fr_auto_auto_auto] gap-x-3 text-[13px]">
              <div className="font-semibold text-ink-soft pb-1">Subject</div>
              <div className="font-semibold text-ink-soft pb-1 text-right">Total</div>
              <div className="font-semibold text-ink-soft pb-1 text-right">Grade</div>
              <div className="font-semibold text-ink-soft pb-1 text-right">Pos.</div>
              {data.rows.map((r) => (
                <div key={r[0]} className="group/row contents">
                  <div className="border-t border-line py-1.5 transition-colors duration-150 group-hover/row:bg-paper">{r[0]}</div>
                  <div className="border-t border-line py-1.5 text-right tabular-nums transition-colors duration-150 group-hover/row:bg-paper">{r[1]}</div>
                  <div className="border-t border-line py-1.5 text-right font-medium transition-colors duration-150 group-hover/row:bg-paper">{r[2]}</div>
                  <div className="border-t border-line py-1.5 text-right text-ink-soft transition-colors duration-150 group-hover/row:bg-paper">{r[3]}</div>
                </div>
              ))}
            </div>
            <div className="mt-4 flex items-center justify-between gap-2 whitespace-nowrap rounded-lg bg-paper px-3 sm:px-4 py-3">
              <div>
                <div className="text-[11px] text-ink-soft">Average</div>
                <div className="text-base sm:text-lg font-bold tabular-nums">{data.average}</div>
              </div>
              <div className="text-right">
                <div className="text-[11px] text-ink-soft">Position<span className="hidden sm:inline"> in class</span></div>
                <div className="text-base sm:text-lg font-bold">{data.position}</div>
              </div>
              <div className="text-right">
                <div className="text-[11px] text-ink-soft">Status</div>
                <div className="text-base sm:text-lg font-bold text-ledger">{data.status}</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Carousel({ images }: { images: string[] }) {
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const go = (n: number) => setI((p) => (p + n + images.length) % images.length);

  useEffect(() => {
    if (paused) return;
    const t = setInterval(() => setI((p) => (p + 1) % images.length), 4500);
    return () => clearInterval(t);
  }, [paused, images.length]);

  return (
    <div className="relative overflow-hidden rounded-2xl ring-1 ring-ink/10 shadow-lg bg-ink"
         onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
      <div className="flex transition-transform duration-500 ease-out"
           style={{ transform: `translateX(-${i * 100}%)` }}>
        {images.map((src, idx) => (
          <div key={src} className="aspect-[16/9] lg:aspect-auto lg:h-[clamp(300px,60vh,600px)]" style={{ flex: "0 0 100%" }}>
            <img src={src} alt="" loading={idx === 0 ? "eager" : "lazy"}
                 className="h-full w-full object-cover object-center" />
          </div>
        ))}
      </div>

      <button aria-label="Previous slide" onClick={() => go(-1)}
              className="absolute left-3 top-1/2 -translate-y-1/2 grid h-10 w-10 place-items-center rounded-full
                         bg-ink/55 text-white text-xl backdrop-blur hover:bg-ink active:scale-90
                         transition-all duration-200 ease-out">‹</button>
      <button aria-label="Next slide" onClick={() => go(1)}
              className="absolute right-3 top-1/2 -translate-y-1/2 grid h-10 w-10 place-items-center rounded-full
                         bg-ink/55 text-white text-xl backdrop-blur hover:bg-ink active:scale-90
                         transition-all duration-200 ease-out">›</button>

      <div className="absolute bottom-3 left-0 right-0 flex justify-center gap-2">
        {images.map((_, idx) => (
          <button key={idx} aria-label={`Go to slide ${idx + 1}`} onClick={() => setI(idx)}
                  className={`h-2 rounded-full transition-all duration-200 ease-out ${
                    idx === i ? "w-6 bg-brass" : "w-2 bg-white/60 hover:bg-white"}`} />
        ))}
      </div>
    </div>
  );
}

const LEVEL_OPTIONS = ["Primary", "Secondary", "Both"] as const;
const SIZE_OPTIONS = ["Under 200", "200–500", "500+"] as const;

// accepts 080…/081…/070…/090… (11 digits) or +234/234 followed by 10 digits
function isNigerianPhone(raw: string) {
  const v = raw.replace(/[\s()-]/g, "");
  return /^0\d{10}$/.test(v) || /^\+?234\d{10}$/.test(v);
}

function DemoForm() {
  const [form, setForm] = useState({ school_name: "", contact_name: "", email: "", phone: "", message: "" });
  const [level, setLevel] = useState<string>("");
  const [size, setSize] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [emailed, setEmailed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [k]: e.target.value });

  const phoneInvalid = form.phone.trim().length > 0 && !isNigerianPhone(form.phone);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!form.school_name.trim() || !form.contact_name.trim() || !form.email.trim()) {
      setError("Please give your school name, your name and an email."); return;
    }
    if (phoneInvalid) {
      setError("That phone number doesn't look right. Use a Nigerian format like 080…"); return;
    }
    setBusy(true);
    try {
      // fold the quick-select answers into the message so the endpoint shape is unchanged
      const prefixParts: string[] = [];
      if (level) prefixParts.push(`School level: ${level}`);
      if (size) prefixParts.push(`Students: ${size}`);
      const prefix = prefixParts.length ? `[${prefixParts.join(" · ")}]` : "";
      const message = [prefix, form.message.trim()].filter(Boolean).join("\n\n");
      const res = await api<{ confirmation_email?: boolean }>("/api/demo-requests", { method: "POST", body: JSON.stringify({ ...form, message }) });
      setEmailed(!!res?.confirmation_email);
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send your request. Please try again.");
    } finally { setBusy(false); }
  }

  if (done) {
    return (
      <div className="fiyox-swap rounded-xl border border-ledger/40 bg-ledger/5 p-6 sm:p-8">
        <span className="grid h-12 w-12 place-items-center rounded-full bg-ledger/15 text-ledger">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
               strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6">
            <path d="M20 6 9 17l-5-5" />
          </svg>
        </span>
        <h3 className="mt-4 text-lg font-semibold text-ledger">Request received.</h3>
        <p className="mt-2 text-sm text-ink-soft leading-relaxed">
          Thank you, {form.contact_name.trim() || "there"}. We will be in touch
          shortly to arrange a time that suits {form.school_name || "your school"} — no cost,
          no obligation. Your free one-term pilot includes live staff training.
        </p>
        {emailed && (
          <p className="mt-3 text-sm text-ink-soft leading-relaxed">
            We are sending a confirmation to{" "}
            <strong className="font-semibold text-ink break-words">{form.email.trim()}</strong>.
            If you do not see it, please check your spam folder.
          </p>
        )}
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="rounded-xl border border-line bg-card p-5 sm:p-6 compact:p-5 space-y-4 compact:space-y-3 shadow-sm">
      {/* trust badge */}
      <div className="flex items-center gap-2 rounded-lg bg-ledger/10 px-3 py-2 text-xs font-semibold text-ledger ring-1 ring-ledger/20">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"
             strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4 shrink-0">
          <path d="M20 6 9 17l-5-5" />
        </svg>
        <span>Free one-term pilot · live staff training included</span>
      </div>

      <div className="grid sm:grid-cols-2 gap-3">
        <Field label="School name" value={form.school_name} onChange={set("school_name")} placeholder="e.g. Greenfield College" />
        <Field label="Your name" value={form.contact_name} onChange={set("contact_name")} placeholder="Principal / proprietor" />
        <Field label="Email" type="email" value={form.email} onChange={set("email")} placeholder="you@example.com" />
        <Field label="Phone (optional)" type="tel" value={form.phone} onChange={set("phone")} placeholder="080…"
               invalid={phoneInvalid} hint={phoneInvalid ? "Use a Nigerian format, e.g. 08012345678" : undefined} />
      </div>

      {/* quick-selects */}
      <div className="grid lg:grid-cols-2 gap-4 lg:gap-3">
        <PillGroup label="School level" options={LEVEL_OPTIONS} value={level} onChange={setLevel} />
        <PillGroup label="Number of students" options={SIZE_OPTIONS} value={size} onChange={setSize} />
      </div>

      <label className="block">
        <span className="block text-xs font-semibold text-ink-soft mb-1">Message (optional)</span>
        <textarea value={form.message} onChange={set("message")} rows={2}
                  className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm outline-none
                             focus:border-ledger focus:ring-2 focus:ring-ledger/20 transition-all duration-150 ease-out"
                  placeholder="When your term starts, questions…" />
      </label>
      {error && (
        <p className="flex items-start gap-1.5 text-sm text-sanction">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="mt-0.5 h-4 w-4 shrink-0"
               strokeLinecap="round" strokeLinejoin="round"><path d="M12 8v5M12 16h.01M10.3 3.9 2 18a2 2 0 0 0 1.7 3h16.6a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" /></svg>
          {error}
        </p>
      )}
      <button type="submit" disabled={busy}
              className="w-full rounded-lg bg-ledger text-white px-4 py-3 text-sm font-semibold shadow-sm
                         hover:brightness-110 hover:-translate-y-0.5 hover:shadow active:scale-[0.98] disabled:opacity-50
                         disabled:hover:translate-y-0 transition-all duration-200 ease-out">
        {busy ? "Sending…" : "Request a demo"}
      </button>
      <p className="text-xs text-ink-soft text-center">We use your details only to contact you about Fiyox.</p>
    </form>
  );
}

function PillGroup({ label, options, value, onChange }: {
  label: string; options: readonly string[]; value: string; onChange: (v: string) => void;
}) {
  return (
    <div>
      <span className="block text-xs font-semibold text-ink-soft mb-1.5">{label}</span>
      <div className="flex flex-wrap gap-2">
        {options.map((opt) => {
          const active = value === opt;
          return (
            <button key={opt} type="button" aria-pressed={active}
                    onClick={() => onChange(active ? "" : opt)}
                    className={`flex-auto sm:flex-none whitespace-nowrap rounded-full px-2 py-2 sm:px-3.5 sm:py-1.5 text-xs font-medium ring-1 transition-all duration-150 ease-out active:scale-95 ${
                      active
                        ? "bg-ledger text-white ring-ledger shadow-sm"
                        : "bg-white text-ink-soft ring-line hover:text-ink hover:ring-ledger/50"}`}>
              {opt}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function Field({ label, value, onChange, placeholder, type = "text", invalid = false, hint }: {
  label: string; value: string; placeholder?: string; type?: string;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  invalid?: boolean; hint?: string;
}) {
  return (
    <label className="block">
      <span className="block text-xs font-semibold text-ink-soft mb-1">{label}</span>
      <input type={type} value={value} onChange={onChange} placeholder={placeholder}
             autoCapitalize={type === "email" ? "none" : undefined}
             aria-invalid={invalid || undefined}
             className={`w-full rounded-lg border bg-white px-3 py-2 text-sm outline-none
                        focus:ring-2 transition-all duration-150 ease-out ${
                          invalid
                            ? "border-sanction focus:border-sanction focus:ring-sanction/20"
                            : "border-line focus:border-ledger focus:ring-ledger/20"}`} />
      {hint && <span className="mt-1 block text-xs text-sanction">{hint}</span>}
    </label>
  );
}
