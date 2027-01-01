"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { APPROVALS_CHANGED } from "@/lib/approvals";
import { CBT_CHANGED } from "@/lib/cbt";
import { api, me, getToken, ROLE_LABEL, User, impersonationInfo, ActingAs } from "@/lib/api";
import { checkSession, endSession, leaveSchoolAsOwner, signOut as signOutDevice } from "@/lib/session";
import { ToastProvider } from "@/components/Toast";
import { ask, AskHost } from "@/components/Ask";
import Avatar from "@/components/Avatar";
import SyncStatus from "@/components/SyncStatus";
import FiyoxLoader from "@/components/FiyoxLoader";
import ForcePasswordChange from "@/components/ForcePasswordChange";
import NavIcon from "@/components/NavIcons";

type NavItem = { href: string; label: string; icon: string; group: string; roles: User["role"][] };

// grouped so a long list reads as a few short sections instead of one wall
const GROUP_ORDER = ["Main", "People", "Academics", "Insight", "Money", "Settings"];

const NAV: NavItem[] = [
  { href: "/dashboard", label: "Overview", icon: "overview", group: "Main",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "bursar", "teacher", "student", "parent"] },
  { href: "/dashboard/wards", label: "My wards", icon: "wards", group: "Main",
    roles: ["parent", "student"] },

  { href: "/dashboard/schools", label: "Schools", icon: "schools", group: "People",
    roles: ["super_admin"] },
  { href: "/dashboard/students", label: "Students", icon: "students", group: "People",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "teacher", "bursar"] },
  { href: "/dashboard/admissions", label: "Admissions", icon: "admissions", group: "People",
    roles: ["proprietor", "super_admin", "school_admin", "principal"] },
  { href: "/dashboard/users", label: "Users", icon: "users", group: "People",
    roles: ["proprietor", "super_admin", "school_admin"] },
  { href: "/dashboard/assignments", label: "Assignments", icon: "assignments", group: "People",
    roles: ["super_admin", "school_admin"] },

  { href: "/dashboard/scores", label: "Score entry", icon: "scores", group: "Academics",
    roles: ["super_admin", "school_admin", "teacher"] },
  { href: "/dashboard/attendance", label: "Attendance", icon: "attendance", group: "Academics",
    roles: ["super_admin", "school_admin", "teacher"] },
  { href: "/dashboard/results", label: "Results", icon: "results", group: "Academics",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "teacher"] },
  { href: "/dashboard/annual", label: "Annual reports", icon: "annual", group: "Academics",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "teacher"] },
  { href: "/dashboard/cbt", label: "CBT tests", icon: "cbt", group: "Academics",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "teacher", "student"] },
  { href: "/dashboard/timetable", label: "Timetable", icon: "timetable", group: "Academics",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "teacher", "parent", "student"] },
  { href: "/dashboard/pending", label: "Pending changes", icon: "pending", group: "Academics",
    roles: ["super_admin", "school_admin", "teacher"] },
  { href: "/dashboard/end-of-term", label: "End of term", icon: "endterm", group: "Academics",
    roles: ["super_admin", "school_admin"] },

  { href: "/dashboard/analytics", label: "Analytics", icon: "analytics", group: "Insight",
    roles: ["proprietor", "super_admin", "school_admin", "principal"] },

  { href: "/dashboard/activity", label: "Activity log", icon: "activity", group: "Insight",
    roles: ["proprietor", "school_admin", "principal"] },

  { href: "/dashboard/fees", label: "Fees", icon: "fees", group: "Money",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "bursar"] },
  { href: "/dashboard/finance", label: "Finance", icon: "finance", group: "Money",
    roles: ["proprietor", "school_admin", "principal", "bursar"] },
  { href: "/dashboard/daily", label: "Daily summary", icon: "daily", group: "Money",
    roles: ["principal"] },
  { href: "/dashboard/approvals", label: "Approvals", icon: "approvals", group: "Money",
    roles: ["proprietor", "school_admin", "principal", "bursar"] },
  { href: "/dashboard/delivery", label: "Delivery log", icon: "delivery", group: "Money",
    roles: ["school_admin", "bursar"] },

  { href: "/dashboard/setup", label: "School setup", icon: "setup", group: "Settings",
    roles: ["super_admin", "school_admin"] },
  { href: "/dashboard/account", label: "Account", icon: "account", group: "Settings",
    roles: ["proprietor", "super_admin", "school_admin", "principal", "bursar", "teacher", "student", "parent"] },
];

/** Pages reached by a link or an email, for roles whose menu does not list them. */
const ALSO: Pick<NavItem, "href" | "roles">[] = [
  { href: "/dashboard/finance/payroll", roles: ["proprietor", "school_admin", "bursar"] },
  { href: "/dashboard/daily", roles: ["principal", "proprietor"] },
  { href: "/dashboard/pending", roles: ["super_admin", "school_admin", "teacher", "bursar", "principal", "proprietor"] },
];

/** An address typed or shared by someone else: say so, instead of an empty page.
 *  The server refuses the data in any case. */
function mayOpen(path: string, role: User["role"]): boolean {
  const on = (n: { href: string }) => path === n.href || path.startsWith(`${n.href}/`);
  const rule = ALSO.find(on) ?? NAV.find((n) => n.href !== "/dashboard" && on(n));
  return !rule || rule.roles.includes(role);
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [acting, setActing] = useState<ActingAs | null>(null);
  const [unreachable, setUnreachable] = useState(false);

  useEffect(() => { setActing(impersonationInfo()); }, [user]);

  async function exitAsOwner() {
    await leaveSchoolAsOwner();
    window.location.href = "/dashboard/schools";
  }

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    let stopped = false;
    let settled = false;   // the server has answered, so stop asking
    let busy = false;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      if (stopped || settled || busy) return;
      busy = true;
      clearTimeout(timer);
      const r = await checkSession();
      busy = false;
      if (stopped) return;
      if (r.state === "ended") {
        settled = true;
        await endSession();
        router.replace("/login");
        return;
      }
      if (r.state === "live") settled = true;
      if (r.state === "live" || r.state === "saved") { setUser(r.user); setUnreachable(false); }
      if (r.state === "unreachable") setUnreachable(true);
      if (!settled) timer = setTimeout(check, 10_000);
    }
    check();
    window.addEventListener("online", check);
    return () => {
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener("online", check);
    };
  }, [router]);

  // how many requests wait for this person's yes or no
  const [waiting, setWaiting] = useState(0);
  const [tests, setTests] = useState(0);     // CBT scores to approve, or returned to this teacher
  const decides = user?.role === "proprietor" || user?.role === "principal";
  const marks = user?.role === "principal" || user?.role === "school_admin" || user?.role === "teacher";
  useEffect(() => {
    if (!marks) return;
    const look = () => {
      if (document.visibilityState === "visible")
        api<{ count: number }>("/api/cbt/waiting").then((r) => setTests(r.count)).catch(() => {});
    };
    look();
    const timer = setInterval(look, 5 * 60_000);
    window.addEventListener(CBT_CHANGED, look);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(timer);
      window.removeEventListener(CBT_CHANGED, look);
      document.removeEventListener("visibilitychange", look);
    };
  }, [marks]);
  useEffect(() => {
    if (!decides) return;
    const look = () => {
      if (document.visibilityState === "visible")
        api<{ count: number }>("/api/approvals/count").then((r) => setWaiting(r.count)).catch(() => {});
    };
    look();
    const timer = setInterval(look, 5 * 60_000);
    window.addEventListener(APPROVALS_CHANGED, look);
    document.addEventListener("visibilitychange", look);
    return () => {
      clearInterval(timer);
      window.removeEventListener(APPROVALS_CHANGED, look);
      document.removeEventListener("visibilitychange", look);
    };
  }, [decides]);

  async function signOut() {
    if (await signOutDevice((text) => ask(text, { yes: "Sign out" }))) router.replace("/login");
  }

  // signing out in one tab signs out the others, so no tab is left showing pupils
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if ((e.key === "fiyox_token" || e.key === null) && !getToken()) window.location.replace("/login");
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  // reload the session (e.g. after the password gate is cleared) so the flag updates
  function refreshUser() {
    me().then(setUser).catch(() => {});
  }

  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);

  // remember the desktop sidebar's collapsed state per browser
  useEffect(() => {
    try { setCollapsed(localStorage.getItem("fiyox:nav-collapsed") === "1"); } catch { /* ignore */ }
  }, []);
  function toggleCollapsed() {
    setCollapsed((c) => {
      const next = !c;
      try { localStorage.setItem("fiyox:nav-collapsed", next ? "1" : "0"); } catch { /* ignore */ }
      return next;
    });
  }

  // close the drawer whenever the route changes (i.e. a nav item was tapped)
  useEffect(() => { setMenuOpen(false); }, [pathname]);

  // lock the background page from scrolling while the mobile drawer is open
  useEffect(() => {
    if (!menuOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [menuOpen]);

  // idle auto-logout: schools often share a computer, so sign out after a spell
  // of no activity to protect whoever's data is on screen
  useEffect(() => {
    if (!user) return;
    const IDLE_MS = 30 * 60 * 1000; // 30 minutes
    let timer: ReturnType<typeof setTimeout>;
    const reset = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        await endSession();
        router.replace("/login");
      }, IDLE_MS);
    };
    const events = ["mousemove", "mousedown", "keydown", "touchstart", "scroll"];
    events.forEach((e) => window.addEventListener(e, reset, { passive: true }));
    reset();
    return () => {
      clearTimeout(timer);
      events.forEach((e) => window.removeEventListener(e, reset));
    };
  }, [user, router]);

  if (!user && unreachable) {
    return (
      <main className="min-h-screen flex items-center justify-center bg-paper p-6">
        <div className="max-w-sm text-center" role="status">
          <h1 className="font-display text-xl font-semibold text-ink">Cannot reach Fiyox</h1>
          <p className="mt-2 text-sm text-ink-soft leading-relaxed">
            Check your internet connection. You are still signed in, and any work waiting to be
            sent is safe on this device. We will keep trying.
          </p>
          <button onClick={() => window.location.reload()} className="btn-primary mt-5">Try again</button>
        </div>
      </main>
    );
  }

  if (!user) {
    return <FiyoxLoader fullScreen label="Loading your workspace…" />;
  }

  const items = NAV.filter((n) => n.roles.includes(user.role));

  function renderNav(mini: boolean) {
    return GROUP_ORDER.map((group) => {
      const groupItems = items.filter((n) => n.group === group);
      if (groupItems.length === 0) return null;
      return (
        <div key={group} className={mini ? "" : "mb-1"}>
          {!mini && group !== "Main" && (
            <p className="px-3 pt-4 pb-1 text-[0.7rem] font-semibold uppercase tracking-[0.12em] text-white/35">
              {group}
            </p>
          )}
          <div className="flex flex-col gap-0.5">
            {groupItems.map((n) => {
              const active = pathname === n.href;
              const badge = n.icon === "approvals" ? waiting : n.icon === "cbt" ? tests : 0;
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  onClick={() => setMenuOpen(false)}
                  title={mini ? n.label : undefined}
                  className={`group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-[0.95rem] lg:text-sm transition-colors ${
                    mini ? "lg:justify-center lg:px-0 lg:py-2.5" : ""
                  } ${
                    active
                      ? "bg-white text-ink font-semibold shadow-sm"
                      : "text-white/70 hover:bg-white/10 hover:text-white"
                  }`}
                >
                  {active && !mini && (
                    <span className="absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r bg-brass" />
                  )}
                  <NavIcon name={n.icon} className={active ? "text-ledger" : ""} />
                  {!mini && <span className="truncate">{n.label}</span>}
                  {badge > 0 && (
                    <span className={`flex h-5 min-w-5 items-center justify-center rounded-full bg-brass px-1.5 text-xs font-semibold text-ink tabular ${mini ? "absolute right-1 top-0.5" : "ml-auto"}`}>
                      {badge > 99 ? "99+" : badge}<span className="sr-only"> waiting for you</span>
                    </span>
                  )}
                </Link>
              );
            })}
          </div>
        </div>
      );
    });
  }

  return (
    <>
    {acting && (
      <div className="flex items-center justify-between gap-3 bg-brass text-ink px-4 py-2 text-sm">
        <span className="truncate">
          Support mode — viewing <strong>{acting.school}</strong> as {acting.name}
        </span>
        <button onClick={exitAsOwner}
                className="shrink-0 btn-primary btn-sm">
          Exit to owner
        </button>
      </div>
    )}
    <div className="min-h-screen lg:h-screen lg:overflow-hidden lg:flex bg-paper">
      {/* ---- desktop sidebar ---- */}
      <aside
        className="dash-rail hidden lg:flex lg:flex-col shrink-0 lg:h-screen text-white transition-[width] duration-200 ease-out"
        style={{ width: collapsed ? 72 : 244 }}
      >
        <div className={`flex items-center gap-2 py-5 ${collapsed ? "justify-center px-2" : "px-5"}`}>
          <img src="/fiyox-logo-white.png" alt="Fiyox"
               style={{ height: collapsed ? 30 : 40, width: "auto" }} />
        </div>
        {!collapsed && <div className="px-5 pb-3"><SyncStatus /></div>}
        <nav className="flex-1 overflow-y-auto overscroll-contain px-3 pb-4">
          {renderNav(collapsed)}
        </nav>
        <div className={`border-t border-white/10 ${collapsed ? "px-2 py-3" : "px-4 py-4"}`}>
          {!collapsed && (
            <Link href="/dashboard/account" title="Your account" className="-mx-1 mb-2 flex items-center gap-2.5 rounded-lg p-1 hover:bg-white/10">
              <Avatar first={user.first_name} last={user.last_name} className="h-9 w-9 bg-white/10 text-xs" />
              <div className="min-w-0">
                <p className="truncate text-xs font-medium text-white">{user.first_name} {user.last_name}</p>
                <p className="truncate text-[0.75rem] text-white/55">{ROLE_LABEL[user.role]}</p>
              </div>
            </Link>
          )}
          <div className={`flex items-center ${collapsed ? "flex-col gap-2" : "justify-between"}`}>
            <button onClick={signOut} title="Sign out"
                    className="flex items-center gap-2 rounded-md whitespace-nowrap px-2 py-1.5 text-xs text-brass hover:bg-white/10">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"
                   strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" />
              </svg>
              {!collapsed && "Sign out"}
            </button>
            <button onClick={toggleCollapsed} aria-label="Toggle sidebar"
                    className="flex h-8 w-8 items-center justify-center rounded-md text-white/60 hover:bg-white/10 hover:text-white">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
                   strokeLinecap="round" strokeLinejoin="round"
                   className={`h-4 w-4 transition-transform ${collapsed ? "rotate-180" : ""}`}>
                <path d="M15 18l-6-6 6-6" />
              </svg>
            </button>
          </div>
        </div>
      </aside>

      {/* ---- content column ---- */}
      <div className="flex-1 min-w-0 flex flex-col lg:h-screen lg:min-h-0 lg:overflow-hidden">
        {/* phone/tablet top bar */}
        <header className="dash-topbar lg:hidden sticky top-0 z-40 flex items-center justify-between text-white px-4 py-2">
          <div className="flex items-center gap-3">
            <img src="/fiyox-logo-white.png" alt="Fiyox" style={{ height: 30, width: "auto" }} />
            <SyncStatus />
          </div>
          <div className="flex items-center gap-1">
          <Link href="/dashboard/account" aria-label="Your account" className="flex h-11 w-11 items-center justify-center rounded-full">
            <Avatar first={user.first_name} last={user.last_name} className="h-8 w-8 bg-white/15 text-xs" />
          </Link>
          <button
            onClick={() => setMenuOpen((o) => !o)}
            aria-label={menuOpen ? "Close menu" : "Open menu"}
            aria-expanded={menuOpen}
            className="flex h-11 w-11 items-center justify-center rounded-md hover:bg-white/10"
          >
            <span className="relative block h-4 w-6">
              <span className={`absolute left-0 top-0 h-0.5 w-6 bg-white transition-transform ${menuOpen ? "translate-y-[7px] rotate-45" : ""}`} />
              <span className={`absolute left-0 top-[7px] h-0.5 w-6 bg-white transition-opacity ${menuOpen ? "opacity-0" : ""}`} />
              <span className={`absolute left-0 top-[14px] h-0.5 w-6 bg-white transition-transform ${menuOpen ? "-translate-y-[7px] -rotate-45" : ""}`} />
            </span>
          </button>
          </div>
        </header>

        <main className="dash-canvas relative flex-1 lg:min-h-0 p-4 sm:p-5 lg:p-7 max-w-full overflow-x-hidden lg:overflow-y-auto">
          {user.must_change_password && !acting ? (
            <ForcePasswordChange onDone={refreshUser} />
          ) : (
            <>
              {user.email && !user.email_verified &&
                ["school_admin", "proprietor", "principal", "bursar", "teacher"].includes(user.role) && (
                <Link href="/dashboard/account"
                      className="mb-4 flex items-center gap-2 rounded-md border border-brass/40 bg-brass/10 px-4 py-2.5 text-sm text-brass-ink hover:bg-brass/20">
                  <span className="h-1.5 w-1.5 rounded-full bg-brass shrink-0" />
                  Your email isn&apos;t verified yet — tap to verify {user.email}.
                </Link>
              )}
              {mayOpen(pathname, user.role) ? <ToastProvider>{children}<AskHost /></ToastProvider> : (
                <div className="max-w-md space-y-3">
                  <h1 className="text-2xl font-bold">This page is not part of your account</h1>
                  <p className="text-sm text-ink-soft">
                    You are signed in as {user.first_name} {user.last_name} ({ROLE_LABEL[user.role]}). If you need this page, ask your school.
                  </p>
                  <Link href="/dashboard" className="btn-secondary inline-block">Go to your overview</Link>
                </div>
              )}
            </>
          )}
        </main>
      </div>
    </div>

    {/* ---- phone/tablet slide-out drawer (from the left) ---- */}
    <div className={`lg:hidden fixed inset-0 z-50 ${menuOpen ? "" : "pointer-events-none"}`}
         aria-hidden={!menuOpen}>
      <div className={`absolute inset-0 bg-black/50 transition-opacity duration-200 ${menuOpen ? "opacity-100" : "opacity-0"}`}
           onClick={() => setMenuOpen(false)} />
      <nav className={`dash-rail absolute left-0 top-0 h-full w-[82%] max-w-[300px] text-white flex flex-col shadow-2xl transition-transform duration-200 ease-out ${menuOpen ? "translate-x-0" : "-translate-x-full"}`}>
        <div className="flex items-center justify-between px-5 py-4">
          <img src="/fiyox-logo-white.png" alt="Fiyox" style={{ height: 32, width: "auto" }} />
          <button onClick={() => setMenuOpen(false)} aria-label="Close menu"
                  className="flex h-9 w-9 items-center justify-center rounded-md hover:bg-white/10 text-white/80">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
                 strokeLinecap="round" className="h-5 w-5"><path d="M18 6L6 18M6 6l12 12" /></svg>
          </button>
        </div>
        <div className="flex-1 overflow-y-auto overscroll-contain px-3 pb-4">
          {renderNav(false)}
        </div>
        <div className="border-t border-white/10 px-4 py-3 flex items-center justify-between">
          <p className="min-w-0 truncate text-xs text-white/60">
            {user.first_name} {user.last_name} · {ROLE_LABEL[user.role]}
          </p>
          <button onClick={signOut} className="shrink-0 text-sm text-brass tap-target px-2">Sign out</button>
        </div>
      </nav>
    </div>
    </>
  );
}
