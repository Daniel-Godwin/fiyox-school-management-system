/** Temporary address until Kyshlox has its own domain. Change it here only. */
const KYSHLOX_URL = "https://kyshlox-web.netlify.app";

/**
 * "A product of Kyshlox" credit line. Fiyox stays the lead brand, so this is
 * for footers only: not the menu bar, the dashboard, or a school's printed
 * documents. The logo links to the Kyshlox website in a new tab.
 *
 *   variant="light"  → for navy / dark backgrounds
 *   variant="dark"   → for white / light backgrounds
 */
export default function KyshloxCredit({
  variant = "light", height = 24, className = "",
}: { variant?: "light" | "dark"; height?: number; className?: string }) {
  const src = variant === "light" ? "/brand/kyshlox-horizontal-white.svg" : "/brand/kyshlox-horizontal.svg";
  return (
    <span className={`inline-flex items-center gap-2 whitespace-nowrap ${className}`}>
      <span>A product of</span>
      <a href={KYSHLOX_URL} target="_blank" rel="noopener" aria-label="Kyshlox website (opens in a new tab)"
         className="inline-flex shrink-0 rounded-sm py-1 transition-opacity hover:opacity-80">
        <img src={src} alt="Kyshlox" width={Math.round((height * 3190) / 685)} height={height}
             className="shrink-0" style={{ height, width: "auto" }} />
      </a>
    </span>
  );
}
