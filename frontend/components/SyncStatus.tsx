"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { flush, isOnline, onSyncChange, pendingOps } from "@/lib/offline/sync";

/** A small chip showing offline state and any unsynced changes, with a manual sync.
    It sits on the navy sidebar and mobile header, so its text is light. */
export default function SyncStatus() {
  const [online, setOnline] = useState(true);
  const [pending, setPending] = useState(0);
  const [refused, setRefused] = useState(0);
  const [syncing, setSyncing] = useState(false);

  const refresh = useCallback(() => {
    setOnline(isOnline());
    pendingOps().then((ops) => {
      setPending(ops.length);
      setRefused(ops.filter((o) => o.refused).length);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const off = onSyncChange(refresh);
    const on = () => refresh();
    window.addEventListener("online", on);
    window.addEventListener("offline", on);
    // try to clear anything left from a previous session
    void flush().finally(refresh);
    const t = setInterval(refresh, 8000);
    // coming back after a server restart raises no "online" event, so keep trying
    const retry = setInterval(() => { void flush(); }, 30_000);
    return () => { clearInterval(retry); off(); window.removeEventListener("online", on); window.removeEventListener("offline", on); clearInterval(t); };
  }, [refresh]);

  async function syncNow() {
    setSyncing(true);
    try { await flush(); } finally { setSyncing(false); refresh(); }
  }

  // nothing to show when online and everything is synced
  if (online && pending === 0) return null;

  if (!online) {
    return (
      <div className="flex items-center gap-2 rounded-full border border-brass/50 bg-brass/20 text-white px-3 py-1 text-xs font-medium">
        <span className="h-1.5 w-1.5 rounded-full bg-brass" />
        Offline{pending > 0 ? ` · ${pending} to sync` : ""}
      </div>
    );
  }
  if (refused > 0) {
    return (
      <Link href="/dashboard/pending"
            className="flex items-center gap-2 rounded-full border border-brass/50 bg-brass/20 text-white px-3 py-1 text-xs font-medium hover:bg-brass/35">
        <span className="h-1.5 w-1.5 rounded-full bg-brass" />
        {refused} to review
      </Link>
    );
  }
  return (
    <button onClick={syncNow} disabled={syncing}
            className="flex items-center gap-2 rounded-full border border-brass/50 bg-brass/20 text-white px-3 py-1 text-xs font-medium hover:bg-brass/35 disabled:opacity-60">
      <span className="h-1.5 w-1.5 rounded-full bg-brass animate-pulse" />
      {syncing ? "Syncing…" : `${pending} unsynced · Sync now`}
    </button>
  );
}
