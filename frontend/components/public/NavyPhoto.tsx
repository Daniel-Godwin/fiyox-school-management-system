/** A school photo behind a navy area: faint enough for the words over it, and
 *  a small file on phones. The area itself is `relative overflow-hidden`. */
export default function NavyPhoto({ n, strong = false, at = "50% 40%" }: { n: number; strong?: boolean; at?: string }) {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      <img src={`/photos/${n}-s.webp`} srcSet={`/photos/${n}-s.webp 440w, /photos/${n}.webp 736w`} sizes="(min-width: 768px) 736px, 440px"
           alt="" loading="lazy" decoding="async" style={{ objectPosition: at }}
           className={`h-full w-full object-cover ${strong ? "opacity-55" : "opacity-[0.2] grayscale"}`} />
      <div className={`absolute inset-0 ${strong ? "navy-veil" : ""}`} />
    </div>
  );
}
