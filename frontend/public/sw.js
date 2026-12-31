/* Fiyox service worker — makes the app installable and gracefully offline.
 *
 * - Navigations: network-first (so new deploys are picked up), falling back to
 *   the cached page, then a friendly offline page.
 * - Static assets (Next build output, images, fonts): stale-while-revalidate.
 * - API calls (/api/*) are never cached — data must always be live.
 */
const VERSION = "fiyox-v6";
const SYNC_TAG = "fiyox-outbox";
const PRECACHE = [
  "/offline.html",
  "/icon-192.png",
  "/icon-512.png",
  "/fiyox-logo-white.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(VERSION)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;   // only same-origin
  if (url.pathname.startsWith("/api/")) return;       // never cache data

  // page navigations: network-first with an offline fallback
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(req, copy));
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || caches.match("/offline.html")))
    );
    return;
  }

  // static assets: serve from cache, refresh in the background
  const isAsset = url.pathname.startsWith("/_next/") ||
    /\.(png|jpg|jpeg|gif|svg|ico|webp|woff2?|ttf|css|js)$/.test(url.pathname);
  if (isAsset) {
    event.respondWith(
      caches.match(req).then((hit) => {
        const network = fetch(req)
          .then((res) => {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(req, copy));
            return res;
          })
          .catch(() => hit);
        return hit || network;
      })
    );
  }
});

/* ---- Background Sync: drain the write outbox even with no tab open ----
 *
 * The app mirrors the auth token and API base into the "meta" store when it
 * queues a write, so the worker can replay queued POSTs here. Writes are
 * idempotent on the server, so a replay is harmless.
 */
function openFiyoxDB() {
  return new Promise((resolve, reject) => {
    // no version → open whatever the app already created; never triggers upgrade
    const r = indexedDB.open("fiyox");
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

function idbReq(req) {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

// one sender at a time: the name is shared with lib/offline/sync.ts, so an open
// page and this worker never send the same change together
function drainOutbox() {
  const locks = self.navigator && self.navigator.locks;
  return locks ? locks.request("fiyox-outbox", drainAlone) : drainAlone();
}

async function drainAlone() {
  let db;
  try { db = await openFiyoxDB(); } catch { return; }
  if (!db.objectStoreNames.contains("outbox") || !db.objectStoreNames.contains("meta")) return;

  const meta = db.transaction("meta", "readonly").objectStore("meta");
  const token = await idbReq(meta.get("token")).catch(() => undefined);
  const userId = await idbReq(meta.get("userId")).catch(() => undefined);
  const apiBase = await idbReq(meta.get("apiBase")).catch(() => undefined);
  if (!apiBase || !token) return;   // signed out: unsent work waits for its owner

  // only the signed-in person's own work: a shared computer may hold a colleague's
  const ops = (await idbReq(db.transaction("outbox", "readonly").objectStore("outbox").getAll())
    .catch(() => [])).filter((op) => !op.refused && (!op.userId || op.userId === userId));
  ops.sort((a, b) => a.createdAt - b.createdAt);

  // Same rules as flush() in lib/offline/sync.ts: a change is deleted only once the
  // server has accepted it. Refused ones are kept, with the reason, for the person.
  let synced = 0;
  let retryLater = false;
  for (const op of ops) {
    // stop if they signed out, or someone else signed in, part-way through
    const current = await idbReq(db.transaction("meta", "readonly").objectStore("meta").get("token"));
    if (current !== token) break;
    try {
      const headers = { "Content-Type": "application/json", "X-Op-Id": op.id };
      if (token) headers["Authorization"] = `Bearer ${token}`;
      const res = await fetch(`${apiBase}${op.path}`, { method: op.method, body: op.body, headers });
      if (res.ok) {
        await idbReq(db.transaction("outbox", "readwrite").objectStore("outbox").delete(op.id));
        synced++;
      } else if (res.status === 401) {
        break;                       // token expired — leave the queue for the app to re-auth
      } else if ([408, 429, 502, 503, 504].includes(res.status)) {
        retryLater = true;           // server down or restarting: nothing was judged
        break;
      } else {
        op.tries = (op.tries || 0) + 1;
        const fault = res.status >= 500;
        if (!fault || op.tries >= 5) {
          const detail = fault ? null : (await res.json().catch(() => ({}))).detail;
          op.refused = typeof detail === "string" ? detail
            : detail && detail.message ? detail.message
            : fault ? "The server had a problem saving this." : "The server did not accept this.";
        }
        const store = db.transaction("outbox", "readwrite").objectStore("outbox");
        if (await idbReq(store.get(op.id))) await idbReq(store.put(op));
        if (!op.refused) { retryLater = true; break; }
      }
    } catch {
      throw new Error("offline");    // reject so the browser retries this sync later
    }
  }

  if (synced > 0) {
    const clients = await self.clients.matchAll({ includeUncontrolled: true });
    for (const c of clients) c.postMessage({ type: "fiyox-synced", synced });
  }
  if (retryLater) throw new Error("server unavailable");   // the browser tries this sync again
}

self.addEventListener("sync", (event) => {
  if (event.tag === SYNC_TAG) event.waitUntil(drainOutbox());
});

// lets an open tab ask the worker to try a drain (e.g. a manual "Sync now")
self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "fiyox-drain") event.waitUntil(drainOutbox());
  // a student has started a test: keep that page, so a refresh works offline.
  // Moving inside the app does not load a page, so it would not be saved.
  if (event.data && event.data.type === "fiyox-keep-page") {
    const url = new URL(event.data.url, self.location.origin);
    if (url.origin !== self.location.origin || !url.pathname.startsWith("/dashboard/cbt/take/")) return;
    event.waitUntil(fetch(url).then(async (res) => {
      if (res.ok) await (await caches.open(VERSION)).put(url, res);
    }).catch(() => {}));
  }
});
