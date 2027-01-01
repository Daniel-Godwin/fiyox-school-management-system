import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Question pictures by id. A picture never changes, so each is fetched once. */
const have = new Map<string, string>();
export const keepImages = (images: Record<string, string>) => Object.entries(images).forEach(([k, v]) => have.set(k, v));

export function useImages(ids: (string | null | undefined)[]): Record<string, string> {
  const [, again] = useState(0);
  const want = [...new Set(ids.filter((i): i is string => !!i))];
  const missing = want.filter((i) => !have.has(i)).slice(0, 100).join(",");
  useEffect(() => {
    if (!missing) return;
    let live = true;
    api<Record<string, string>>(`/api/cbt/images?ids=${missing}`).then((r) => { keepImages(r); if (live) again((n) => n + 1); }).catch(() => {});
    return () => { live = false; };
  }, [missing]);
  return Object.fromEntries(want.filter((i) => have.has(i)).map((i) => [i, have.get(i)!]));
}
export async function sendImage(file: File): Promise<{ id: string; image: string }> {
  const form = new FormData();
  form.append("file", file);
  const r = await api<{ id: string; image: string }>("/api/cbt/images", { method: "POST", body: form });
  keepImages({ [r.id]: r.image });
  return r;
}
