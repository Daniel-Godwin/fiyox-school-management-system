"use client";

import { useEffect, useState } from "react";
import type { User } from "@/lib/api";
import { cachedGet } from "@/lib/offline/offlineApi";

/** May this person change fees and finance, or only look? The principal and proprietor look.
 *  The server enforces it; this only keeps controls that would be refused off
 *  the page. null until known, so nothing flashes up and disappears. */
export function useCanEditMoney(): boolean | null {
  const [can, setCan] = useState<boolean | null>(null);
  useEffect(() => {
    cachedGet<User>("/api/auth/me")
      .then((u) => setCan(!["principal", "proprietor"].includes(u.data.role)))
      .catch(() => setCan(true));
  }, []);
  return can;
}

/** Changing, removing or re-issuing fees is the school admin's alone; the bursar
 *  sets new fees, bills and collects. The server enforces this too. */
export function useIsSchoolAdmin(): boolean | null {
  const [is, setIs] = useState<boolean | null>(null);
  useEffect(() => {
    cachedGet<User>("/api/auth/me")
      .then((u) => setIs(u.data.role === "school_admin"))
      .catch(() => setIs(false));
  }, []);
  return is;
}

/** The final word on money: approving requests, signing and reopening the day. */
export function useDecidesMoney(): boolean {
  const [does, setDoes] = useState(false);
  useEffect(() => {
    cachedGet<User>("/api/auth/me")
      .then((u) => setDoes(["principal", "proprietor"].includes(u.data.role))).catch(() => {});
  }, []);
  return does;
}

/** The proprietor sees every salary; the principal sees payroll totals only. */
export function useIsProprietor(): boolean {
  const [is, setIs] = useState(false);
  useEffect(() => {
    cachedGet<User>("/api/auth/me").then((u) => setIs(u.data.role === "proprietor")).catch(() => {});
  }, []);
  return is;
}
