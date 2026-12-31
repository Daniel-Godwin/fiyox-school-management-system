import { useSyncExternalStore } from "react";
import { api, currentUserId } from "@/lib/api";
import { cachedGet, putCache } from "@/lib/offline/offlineApi";
import { rememberPhoto } from "@/lib/remember";

const PATH = "/api/auth/me/photo";
type Reply = { image: string | null };

/** The signed-in person's picture, asked for once and shared by every place that shows it. */
let held: { of: string | null; image: string | null } = { of: null, image: null };
const watching = new Set<() => void>();
function hold(image: string | null) {
  held = { of: currentUserId(), image };
  watching.forEach((tell) => tell());
}
function watch(tell: () => void) {
  watching.add(tell);
  const who = currentUserId();
  if (who && held.of !== who) {
    held = { of: who, image: null };
    cachedGet<Reply>(PATH).then((r) => { if (currentUserId() === who) hold(r.data.image); }).catch(() => { held = { of: null, image: null }; });
  }
  return () => { watching.delete(tell); };
}
export const usePhoto = () => useSyncExternalStore(watch, () => held.image, () => null);

function changed(image: string | null) {
  hold(image);
  void putCache(PATH, { image });
  rememberPhoto(image);
}
export async function savePhoto(picture: Blob) {
  const form = new FormData();
  form.append("file", picture, "picture.jpg");
  changed((await api<Reply>(PATH, { method: "PUT", body: form })).image);
}
export async function removePhoto() {
  await api(PATH, { method: "DELETE" });
  changed(null);
}
