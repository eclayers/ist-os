import type { HTMLAttributes, ReactNode } from "react";

interface NeoCardProps extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  accent?: "none" | "signal" | "warn" | "critical";
}

export function NeoCard({
  children,
  accent = "none",
  className = "",
  ...rest
}: NeoCardProps) {
  const accentBorder =
    accent === "signal"
      ? "border-signal/60"
      : accent === "warn"
        ? "border-warn/60"
        : accent === "critical"
          ? "border-critical/60"
          : "border-crisp";

  return (
    <div
      className={`border ${accentBorder} bg-elevated p-5 ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
}
