import type { HTMLAttributes } from "react";

interface TelemetryNumberProps extends HTMLAttributes<HTMLSpanElement> {
  value: string | number;
  unit?: string;
  tone?: "default" | "signal" | "warn" | "critical";
}

export function TelemetryNumber({
  value,
  unit,
  tone = "default",
  className = "",
  ...rest
}: TelemetryNumberProps) {
  const toneClass =
    tone === "signal"
      ? "text-signal"
      : tone === "warn"
        ? "text-warn"
        : tone === "critical"
          ? "text-critical"
          : "text-ink";

  return (
    <span
      className={`tabular-telemetry font-mono ${toneClass} ${className}`}
      {...rest}
    >
      {value}
      {unit ? <span className="ml-1 text-xs text-muted">{unit}</span> : null}
    </span>
  );
}
