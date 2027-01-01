/** Fiyox API client — one place for base URL, token handling, and fetch. */

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type User = {
  id: string;
  email: string;
  role: "super_admin" | "school_admin" | "proprietor" | "principal" | "bursar" | "teacher" | "student" | "parent";
  first_name: string;
  last_name: string;
  school_id: string | null;
  phone?: string | null;
  phone_verified?: boolean;
  email_verified?: boolean;
  must_change_password?: boolean;
  last_login_at?: string | null;
  two_factor_enabled?: boolean;
};

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("fiyox_token");
}

/** The signed-in person's id, read from the token itself so it is available
 *  offline. Used to keep one person's unsent work apart from another's. */
export function currentUserId(): string | null {
  const token = getToken();
  if (!token) return null;
  try {
    const part = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return (JSON.parse(atob(part)) as { sub?: string }).sub ?? null;
  } catch { return null; }
}

export function setToken(token: string) {
  localStorage.setItem("fiyox_token", token);
}

export function clearToken() {
  localStorage.removeItem("fiyox_token");
  try {
    localStorage.removeItem("fiyox_owner_token");
    localStorage.removeItem("fiyox_impersonating");
  } catch { /* ignore */ }
}

export type ActingAs = { id: string; name: string; email: string; school: string };

/** Owner support tool: open a school as its admin. Stashes the owner's token so
 * the session can be restored, then swaps in the admin session. */
export async function impersonateSchool(schoolId: string): Promise<ActingAs> {
  const data = await api<{ access_token: string; acting_as: ActingAs }>(
    `/api/schools/${schoolId}/impersonate`, { method: "POST" });
  try {
    const owner = getToken();
    if (owner) localStorage.setItem("fiyox_owner_token", owner);
    localStorage.setItem("fiyox_impersonating", JSON.stringify(data.acting_as));
  } catch { /* ignore */ }
  setToken(data.access_token);
  return data.acting_as;
}

export function impersonationInfo(): ActingAs | null {
  try {
    const s = localStorage.getItem("fiyox_impersonating");
    return s ? (JSON.parse(s) as ActingAs) : null;
  } catch { return null; }
}

/** Restore the owner's session after impersonating. */
export function exitImpersonation() {
  try {
    const owner = localStorage.getItem("fiyox_owner_token");
    if (owner) localStorage.setItem("fiyox_token", owner);
    localStorage.removeItem("fiyox_owner_token");
    localStorage.removeItem("fiyox_impersonating");
  } catch { /* ignore */ }
}

export class ApiError extends Error {
  status: number;
  /** set when the server names the problem, so a screen can offer the answer */
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** Authenticated JSON fetch. Throws ApiError with the API's detail message. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type") && !(init.body instanceof FormData)) {
    // FormData must set its own multipart boundary — never override it
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API}${path}`, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    let code: string | undefined;
    try {
      const body = await res.json();
      const d = body.detail;
      code = d?.code;
      detail = typeof d === "string" ? d : d?.message ?? JSON.stringify(d);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, code);
  }
  if (res.status === 204) return undefined as T;   // done, with nothing to say
  return res.json() as Promise<T>;
}

export type LoginResult =
  | { twoFactor: false }
  | { twoFactor: true; challenge: string };

/** Login uses OAuth2 form encoding (username = email), per the backend.
 * If the account has 2FA on, no token is set — the caller must collect the
 * emailed code and call verifyTwoFactor with the returned challenge. */
export async function login(email: string, password: string): Promise<LoginResult> {
  const body = new URLSearchParams({ username: email, password });
  const res = await fetch(`${API}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({ detail: "Login failed" }));
    throw new ApiError(res.status, data.detail ?? "Login failed");
  }
  const data = (await res.json()) as
    | { access_token: string; token_type: string }
    | { two_factor_required: true; challenge: string };
  if ("two_factor_required" in data && data.two_factor_required) {
    return { twoFactor: true, challenge: data.challenge };
  }
  setToken((data as { access_token: string }).access_token);
  return { twoFactor: false };
}

/** Second step of a 2FA login: exchange the emailed code for a token. */
export async function verifyTwoFactor(challenge: string, code: string): Promise<void> {
  const res = await fetch(`${API}/api/auth/login/2fa`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ challenge, code }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({ detail: "Verification failed" }));
    throw new ApiError(res.status, data.detail ?? "Verification failed");
  }
  const data = (await res.json()) as { access_token: string };
  setToken(data.access_token);
}

export function me(): Promise<User> {
  return api<User>("/api/auth/me");
}

/** Fetch a binary (e.g. a report-card PDF) with the auth token and open it. */
/** Open a PDF in a new tab. The tab is opened at the press itself and filled
 *  when the file arrives: a browser blocks a tab that opens seconds later, and
 *  the person sees nothing at all. Where no tab may open, the file downloads. */
export async function openPdf(path: string, what = "document"): Promise<void> {
  const tab = window.open("", "_blank");
  if (tab) {
    tab.opener = null;
    tab.document.title = `Preparing the ${what}…`;
    const p = tab.document.createElement("p");
    p.textContent = `Preparing the ${what}. It opens here by itself.`;
    p.style.cssText = "font:18px/1.5 system-ui,sans-serif;color:#0b1f3a;text-align:center;margin:30vh 24px 0";
    tab.document.body.append(p);
  }
  try {
    await fillPdf(path, tab);
  } catch (e) {
    tab?.close();
    throw e;
  }
}

async function fillPdf(path: string, tab: Window | null): Promise<void> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API}${path}`, { headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : detail;
    } catch { /* non-JSON */ }
    throw new ApiError(res.status, detail);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  if (tab && !tab.closed) tab.location.replace(url);
  else if (!tab) {
    const a = document.createElement("a");
    a.href = url;
    a.download = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "document.pdf";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  // long enough to read, save or print it
  setTimeout(() => URL.revokeObjectURL(url), 30 * 60_000);
}

export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`${API}${path}`, { headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : detail;
    } catch { /* non-JSON */ }
    throw new ApiError(res.status, detail);
  }
  // honour the server's filename if it sent one
  const dispo = res.headers.get("content-disposition") ?? "";
  const match = /filename="?([^";]+)"?/.exec(dispo);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export const ROLE_LABEL: Record<User["role"], string> = {
  super_admin: "Platform owner",
  school_admin: "School admin",
  proprietor: "Proprietor",
  principal: "Principal",
  bursar: "Bursar",
  teacher: "Teacher",
  student: "Student",
  parent: "Parent",
};
