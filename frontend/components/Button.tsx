"use client";

import { ButtonHTMLAttributes } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  busy?: boolean;
  busyLabel?: string;
};

// Thin wrapper over the global .btn-* system (see globals.css) so markup can
// use <Button variant=…> instead of repeating utility strings.
const VARIANT: Record<Variant, string> = {
  primary: "btn-primary",
  secondary: "btn-secondary",
  ghost: "btn-ghost",
  danger: "btn-danger",
};

const SIZE: Record<Size, string> = { sm: "btn-sm", md: "" };

export function Button({
  variant = "primary", size = "md", busy = false, busyLabel,
  children, className = "", disabled, ...rest
}: Props) {
  return (
    <button
      {...rest}
      disabled={disabled || busy}
      aria-busy={busy}
      className={`btn ${VARIANT[variant]} ${SIZE[size]} ${className}`.trim()}
    >
      {busy && <span className="spinner" aria-hidden="true" />}
      {busy ? (busyLabel ?? "Working…") : children}
    </button>
  );
}
