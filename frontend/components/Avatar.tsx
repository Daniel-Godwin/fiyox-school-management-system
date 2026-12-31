"use client";

import { usePhoto } from "@/lib/photo";

/** The signed-in person: their picture, or their initials until they add one. */
export default function Avatar({ first, last, className }: { first: string; last: string; className: string }) {
  const photo = usePhoto();
  return photo
    ? <img src={photo} alt="" className={`${className} shrink-0 rounded-full object-cover`} />
    : <span aria-hidden className={`${className} grid shrink-0 place-items-center rounded-full font-semibold`}>{((first?.[0] ?? "") + (last?.[0] ?? "")).toUpperCase()}</span>;
}
