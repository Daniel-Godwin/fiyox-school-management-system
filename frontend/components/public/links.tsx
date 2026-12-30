"use client";

import Link from "next/link";
import { useEffect, useSyncExternalStore } from "react";
import { getToken } from "@/lib/api";

const still = () => () => {};

/** "Sign in", or the way back for somebody already signed in. */
export function AccountLink({ className }: { className?: string }) {
  const inside = useSyncExternalStore(still, () => !!getToken(), () => false);
  return <Link href={inside ? "/dashboard" : "/login"} className={className}>{inside ? "Dashboard" : "Sign in"}</Link>;
}

function openPilot() {
  const first = document.getElementById("pilot-school");
  if (!first) return;
  document.getElementById("pilot-form")?.scrollIntoView({ block: "start" });
  // focus has to happen inside the tap, or a phone does not open its keyboard
  first.focus({ preventScroll: true });
}

/** Straight to the request form, with the cursor in its first box. */
export function PilotLink({ className, children }: { className?: string; children: React.ReactNode }) {
  useEffect(() => { if (window.location.hash === "#pilot") openPilot(); }, []);
  return (
    <a href="#pilot" className={className} onClick={(e) => {
      e.preventDefault();
      window.history.replaceState(window.history.state, "", "#pilot");
      openPilot();
    }}>{children}</a>
  );
}
