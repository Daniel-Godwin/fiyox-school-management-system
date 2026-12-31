import { api, me } from "@/lib/api";

/** Who last chose "Remember me" on this device: what the sign-in page greets
 *  them with. Never a password or a token. */
export type Remembered = { fullName: string; email: string; schoolName?: string; photo?: string };
const KEY = "fiyox-remembered";

let last: string | null = null;
let read: Remembered | null = null;
/** The same object until it changes, as useSyncExternalStore needs. */
export function remembered(): Remembered | null {
  let raw: string | null = null;
  try { raw = localStorage.getItem(KEY); } catch { /* storage unavailable */ }
  if (raw !== last) {
    last = raw;
    try {
      const r = raw ? (JSON.parse(raw) as Remembered) : null;
      read = r?.email && r.fullName ? r : null;
    } catch { read = null; }
  }
  return read;
}
export function watchRemembered(tell: () => void) {
  window.addEventListener("fiyox-remembered", tell);
  window.addEventListener("storage", tell);
  return () => { window.removeEventListener("fiyox-remembered", tell); window.removeEventListener("storage", tell); };
}
export function forget() {
  try { localStorage.removeItem(KEY); } catch { /* storage unavailable */ }
  window.dispatchEvent(new Event("fiyox-remembered"));
}

/** After signing in. Not worth waiting for: a failure only means no greeting. */
export async function remember() {
  try {
    const u = await me();
    // parents and students have no access to the school's settings, so no name for them
    const school = u.school_id ? await api<{ name: string }>("/api/schools/me").catch(() => null) : null;
    const photo = await api<{ image: string | null }>("/api/auth/me/photo").catch(() => null);
    keep({ fullName: `${u.first_name} ${u.last_name}`.trim(), email: u.email, schoolName: school?.name, photo: photo?.image ?? undefined });
  } catch { /* no greeting next time */ }
}

function keep(r: Remembered) {
  try { localStorage.setItem(KEY, JSON.stringify(r)); } catch { /* storage full or unavailable */ }
}

/** The picture was changed: the greeting follows, if this device keeps one for this person. */
export function rememberPhoto(image: string | null) {
  const r = remembered();
  if (!r) return;
  void me().then((u) => { if (u.email === r.email) keep({ ...r, photo: image ?? undefined }); }).catch(() => {});
}
