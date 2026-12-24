/**
 * Crisp Fiyox brand lockup: the icon mark + "Fiyox" set in the display face as
 * vector text (sharp at any size), with an optional small-caps subtitle. Use
 * this instead of the flattened logo PNG, which goes jagged when scaled.
 *
 *   variant="light"  → white mark + white text (for navy / dark backgrounds)
 *   variant="dark"   → colour mark + ink text (for light backgrounds)
 */
export default function BrandLockup({
  variant = "light",
  markHeight = 36,
  subtitle = false,
  className = "",
}: {
  variant?: "light" | "dark";
  markHeight?: number;
  subtitle?: boolean;
  className?: string;
}) {
  const mark = variant === "light" ? "/fiyox-mark-white.png" : "/fiyox-mark.png";
  const titleColor = variant === "light" ? "text-white" : "text-ink";
  const subColor = variant === "light" ? "text-white/55" : "text-ink-soft/70";
  const titleSize = markHeight >= 38 ? "text-2xl" : "text-xl";

  return (
    <div className={`flex items-center gap-2.5 ${className}`}>
      <img src={mark} alt="" aria-hidden
           style={{ height: markHeight, width: "auto" }}
           className="transition-all duration-300 ease-out" />
      <div className="leading-none">
        <div className={`display font-bold tracking-tight ${titleSize} ${titleColor}`}>Fiyox</div>
        {subtitle && (
          <div className={`mt-1 text-[0.6rem] uppercase tracking-[0.16em] ${subColor}`}>
            School Management System
          </div>
        )}
      </div>
    </div>
  );
}
