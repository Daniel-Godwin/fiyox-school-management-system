/** Signing out of a shared computer: end the session AND remove what Fiyox
 *  saved on the device, so the next person cannot open the last one's pupils.
 *
 *  Work entered offline and not sent yet is the one thing kept. It is marked
 *  with its owner (see sync.ts) and is only shown to, and sent by, that person
 *  the next time they sign in on the device. */
import { ApiError, clearToken, currentUserId, exitImpersonation, getToken, impersonateSchool, me,
         type ActingAs, type User } from "./api";
import { fdb } from "./offline/db";
import { putCache } from "./offline/offlineApi";
import { isOnline, flush, pendingCount } from "./offline/sync";

/** Remove saved pupil data, the background-sync credentials and saved
 *  dashboard pages. Best-effort per store: one failing must not stop the rest. */
export async function clearSavedPages(): Promise<void> {
  try { await (await fdb()).clear("cache"); } catch { /* storage unavailable */ }
  try { await (await fdb()).clear("meta"); } catch { /* storage unavailable */ }
  try {
    if (typeof caches === "undefined") return;
    for (const name of await caches.keys()) {
      const cache = await caches.open(name);
      for (const req of await cache.keys()) {
        if (new URL(req.url).pathname.startsWith("/dashboard")) await cache.delete(req);
      }
    }
  } catch { /* storage unavailable */ }
}

const ME = "/api/auth/me";

export type SessionCheck =
  | { state: "live"; user: User }        // the server confirmed who this is
  | { state: "saved"; user: User }       // no answer: carry on with the saved profile
  | { state: "unreachable" }             // no answer, and nothing saved to show
  | { state: "ended" }                   // the server says this session is over
  | { state: "changed" };                // signed out or switched while we waited

/** Who is signed in? Only a clear "no" from the server ends a session. A dropped
 *  connection or a server that is restarting says nothing about it, so the
 *  person stays signed in and their saved pages stay where they are. */
export async function checkSession(): Promise<SessionCheck> {
  const token = getToken();
  try {
    const user = await me();
    if (getToken() !== token) return { state: "changed" };
    await putCache(ME, user);
    return { state: "live", user };
  } catch (e) {
    if (getToken() !== token) return { state: "changed" };
    if (e instanceof ApiError && (e.status === 401 || e.status === 403)) return { state: "ended" };
    try {
      const saved = (await (await fdb()).get("cache", ME))?.data as User | undefined;
      if (saved && saved.id === currentUserId()) return { state: "saved", user: saved };
    } catch { /* storage unavailable */ }
    return { state: "unreachable" };
  }
}

/** End the session on this device. The token goes first, so nothing still
 *  loading can save pupil data again after the clear. */
export async function endSession(): Promise<void> {
  clearToken();
  await clearSavedPages();
}

/** Sign out at the person's request. Sends waiting work first if it can, and
 *  asks before leaving any behind. Returns false if they chose to stay. */
export async function signOut(askFirst: (text: string) => Promise<boolean>): Promise<boolean> {
  try {
    if (isOnline() && (await pendingCount()) > 0) await flush();
    const left = await pendingCount();
    if (left > 0 && !await askFirst(
      `Sign out and leave ${left} change${left === 1 ? "" : "s"} unsent?\n\n${left === 1 ? "It stays" : "They stay"} on this device and will be sent the next time you sign in here.`
    )) return false;
  } catch { /* storage unavailable, so nothing is waiting */ }
  await endSession();
  return true;
}

/** Owner support tool: entering or leaving a school is a change of person. */
export async function openSchoolAsAdmin(schoolId: string): Promise<ActingAs> {
  const acting = await impersonateSchool(schoolId);
  await clearSavedPages();
  return acting;
}

export async function leaveSchoolAsOwner(): Promise<void> {
  exitImpersonation();
  await clearSavedPages();
}
