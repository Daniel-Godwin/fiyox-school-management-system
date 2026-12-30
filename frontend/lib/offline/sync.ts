/** The outbox sync engine: queue writes offline, replay them when back online.
 *
 * Writes are idempotent on the server (score/attendance upserts keyed by their
 * natural keys), so replaying a queued op twice is harmless — which makes retry
 * safe. Each op also carries an X-Op-Id for future server-side de-duplication.
 * A shared lock keeps the page and the worker from sending the same op together.
 *
 * Replay happens three ways, so nothing is lost: immediately when online, on the
 * browser "online" event, and — even with no tab open — via the service worker's
 * Background Sync, which reads the token/apiBase mirrored into the meta store.
 */
import { fdb, getMeta, setMeta, type OutboxOp } from "./db";
import { api, ApiError, currentUserId, getToken } from "../api";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const SYNC_TAG = "fiyox-outbox";

type Listener = () => void;
const listeners = new Set<Listener>();
export function onSyncChange(l: Listener): () => void {
  listeners.add(l);
  return () => { listeners.delete(l); };
}
function emit() { listeners.forEach((l) => l()); }

export function isOnline(): boolean {
  return typeof navigator === "undefined" ? true : navigator.onLine;
}

/** The signed-in person's own unsent work. On a shared computer the outbox can
 *  also hold a colleague's; that waits until they sign in themselves. */
export async function pendingOps(): Promise<OutboxOp[]> {
  const me = currentUserId();
  const ops = await (await fdb()).getAllFromIndex("outbox", "by-created");
  return ops.filter((op) => !op.userId || op.userId === me);
}

export async function pendingCount(): Promise<number> {
  return (await pendingOps()).length;
}

/** Remove a single queued op (used by the Pending-changes screen). */
export async function discard(id: string): Promise<void> {
  await (await fdb()).delete("outbox", id);
  emit();
}

/** Mirror the current credentials so the service worker can replay with no tab. */
async function mirrorCreds(): Promise<void> {
  const token = getToken();
  if (token) await setMeta("token", token);
  const me = currentUserId();
  if (me) await setMeta("userId", me);
  await setMeta("apiBase", API_BASE);
}

/** Ask the browser to drain the outbox in the background when it next can. */
async function requestBackgroundSync(): Promise<void> {
  try {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return;
    const reg = await navigator.serviceWorker.ready;
    // SyncManager is not in every browser; guard it.
    const sm = (reg as unknown as { sync?: { register(tag: string): Promise<void> } }).sync;
    if (sm) await sm.register(SYNC_TAG);
  } catch { /* background sync simply unavailable — the online-event flush covers it */ }
}

export async function enqueue(path: string, body: unknown, label: string): Promise<void> {
  const op: OutboxOp = {
    id: (crypto as Crypto).randomUUID(),
    path, method: "POST", body: JSON.stringify(body), label,
    createdAt: Date.now(), tries: 0,
    userId: currentUserId() ?? undefined,
  };
  await (await fdb()).put("outbox", op);
  await mirrorCreds();
  emit();
  void flush();
  void requestBackgroundSync();
}

/** The server is down, restarting or overloaded: it has not looked at the work,
 *  so this says nothing about whether the work is acceptable. */
export function serverUnavailable(status: number): boolean {
  return [408, 429, 502, 503, 504].includes(status);
}

/** A 500 is usually a passing fault. After this many, set the change aside so it
 *  cannot hold up the rest. */
const MAX_FAULTS = 5;

type Flushed = { sent: number; pending: number; blocked: "offline" | "auth" | "server" | null };
let current: Promise<Flushed> | null = null;

/** One sender at a time across every tab and the background worker. Without it
 *  the page and the worker both send the same change when the internet returns,
 *  and the later copy can land on top of newer work. The name is shared with
 *  public/sw.js. Browsers without locks behave as before. */
function alone<T>(work: () => Promise<T>): Promise<T> {
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
  return locks ? locks.request("fiyox-outbox", work) as Promise<T> : work();
}

/** Drain the outbox. Returns how many sent, how many remain, and why it stopped.
 *
 *  A change leaves the device only when the server has accepted it or the person
 *  discards it. One the server refuses is kept with the reason, and is not sent
 *  again until the person asks (`retryRefused`): by then newer work for the same
 *  class may have been saved, and it must not be overwritten behind their back. */
export async function flush(retryRefused = false): Promise<Flushed> {
  if (!isOnline()) return { sent: 0, pending: await pendingCount(), blocked: "offline" };
  if (current && !retryRefused) return current;
  const mine = alone(() => drain(retryRefused)).finally(() => { if (current === mine) current = null; });
  current = mine;
  return mine;
}

async function drain(retryRefused: boolean): Promise<Flushed> {
  let sent = 0;
  let blocked: "offline" | "auth" | "server" | null = null;
  try {
    const db = await fdb();
    const ops = (await pendingOps()).filter((op) => retryRefused || !op.refused);
    const me = currentUserId();
    for (const op of ops) {
      if (currentUserId() !== me) { blocked = "auth"; break; }   // signed out part-way
      try {
        await api(op.path, { method: op.method, body: op.body, headers: { "X-Op-Id": op.id } });
        await db.delete("outbox", op.id);
        sent++;
        emit();
      } catch (e) {
        if (e instanceof ApiError) {
          if (e.status === 401) { blocked = "auth"; break; }      // session expired — stop, keep the op
          if (serverUnavailable(e.status)) { blocked = "server"; break; }   // try again later
          op.tries += 1;
          const fault = e.status >= 500;
          if (!fault || op.tries >= MAX_FAULTS) {
            op.refused = fault ? "The server had a problem saving this." : e.message;
          }
          // discarded meanwhile by the person: do not bring it back
          if (await db.get("outbox", op.id)) await db.put("outbox", op);
          emit();
          if (!op.refused) { blocked = "server"; break; }   // keep the order; retry later
        } else {
          blocked = "offline"; break;   // network dropped mid-flush — retry later
        }
      }
    }
  } finally {
    emit();
  }
  return { sent, pending: await pendingCount(), blocked };
}

if (typeof window !== "undefined") {
  window.addEventListener("online", () => { void flush(); emit(); });
  window.addEventListener("offline", () => { emit(); });
  // the service worker tells us when it drained the queue in the background
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (e: MessageEvent) => {
      if (e.data && e.data.type === "fiyox-synced") emit();
    });
  }
}
