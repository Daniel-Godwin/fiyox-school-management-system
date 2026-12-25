/**
 * "A product of Kyshlox" credit line. Fiyox stays the lead brand, so this is
 * for footers only: not the menu bar, the dashboard, or a school's printed
 * documents. Kyshlox has no website yet; once it does, wrap the logo in a link.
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
      <img src={src} alt="Kyshlox" width={Math.round((height * 3190) / 685)} height={height}
           className="shrink-0" style={{ height, width: "auto" }} />
    </span>
  );
}
