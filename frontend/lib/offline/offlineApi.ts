/** Offline-aware helpers over the plain api() client. */
import { fdb } from "./db";
import { api, ApiError, getToken } from "../api";
import { enqueue, flush, pendingOps, serverUnavailable } from "./sync";

/** Save a page's data, unless the person who asked for it has since signed out:
 *  a slow reply must not put pupil records back on a cleared device. */
async function save(path: string, data: unknown, token: string | null): Promise<void> {
  try {
    const db = await fdb();
    if (token && getToken() === token) await db.put("cache", { data, savedAt: Date.now() }, path);
  } catch { /* best-effort */ }
}

/** GET that caches on success and falls back to the last cached copy offline. */
export async function cachedGet<T>(path: string): Promise<{ data: T; stale: boolean }> {
  const token = getToken();
  try {
    const data = await api<T>(path);
    await save(path, data, token);
    return { data, stale: false };
  } catch (e) {
    // only fall back to cache on a network failure, not a real server error
    if (e instanceof ApiError) throw e;
    const hit = await (await fdb()).get("cache", path);
    if (hit) return { data: hit.data as T, stale: true };
    throw e;
  }
}

/** Overwrite a cached GET entry (used for optimistic local updates). */
export async function putCache(path: string, data: unknown): Promise<void> {
  await save(path, data, getToken());
}

async function earlierWorkSent(): Promise<boolean> {
  try {
    const waits = async () => (await pendingOps()).some((op) => !op.refused);
    if (!(await waits())) return true;
    await flush();
    return !(await waits());
  } catch { return true; }   // no storage on this device: nothing can be waiting
}

/**
 * POST that goes straight to the server when online, or is queued to the outbox
 * when offline, when the network drops mid-request, or when the server is down
 * or restarting. Genuine rejections are surfaced, never silently queued.
 */
export async function queuedPost<T>(path: string, body: unknown, label: string): Promise<{ queued: boolean; result: T | null }> {
  // work saved offline goes first: sent afterwards, it would replace this
  if ((typeof navigator === "undefined" || navigator.onLine) && await earlierWorkSent()) {
    try {
      const result = await api<T>(path, {
        method: "POST", body: JSON.stringify(body),
        headers: { "X-Op-Id": (crypto as Crypto).randomUUID() },
      });
      return { queued: false, result };
    } catch (e) {
      // real error — let the caller show it
      if (e instanceof ApiError && !serverUnavailable(e.status)) throw e;
      // no network though we looked online, or no server — queue it
    }
  }
  await enqueue(path, body, label);
  return { queued: true, result: null };
}
