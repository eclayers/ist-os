"use client";

import { MOTION_SPRINGS } from "@ist-os/ui-tokens";
import { motion, useReducedMotion } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useSpatialStore } from "../../stores/spatialStore";

export function RadialMenu() {
  const router = useRouter();
  const prefersReduced = useReducedMotion();
  const radialAnchor = useSpatialStore((s) => s.radialAnchorXY);
  const setRadialAnchor = useSpatialStore((s) => s.setRadialAnchorXY);

  useEffect(() => {
    if (!radialAnchor) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setRadialAnchor(null);
    };
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest('[data-testid="radial-menu"]')) {
        setRadialAnchor(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("mousedown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("mousedown", onPointerDown);
    };
  }, [radialAnchor, setRadialAnchor]);

  if (!radialAnchor) return null;

  const clampedX = Math.min(Math.max(radialAnchor.x, 120), 1100);
  const clampedY = Math.min(Math.max(radialAnchor.y, 120), 680);

  return (
    <motion.div
      role="menu"
      aria-label={`Context actions for ${radialAnchor.label}`}
      data-testid="radial-menu"
      initial={prefersReduced ? { opacity: 1 } : { opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={
        prefersReduced
          ? { duration: 0.01 }
          : { ...MOTION_SPRINGS.radialSnap, type: "spring" }
      }
      style={{ left: clampedX, top: clampedY }}
      className="fixed -translate-x-1/2 -translate-y-1/2 z-50 w-64 border border-signal/60 bg-elevated p-2 grid grid-cols-2 gap-1.5"
    >
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setRadialAnchor(null);
          router.push("/attendance");
        }}
        className="px-2.5 py-2 text-xs font-mono text-left border border-crisp bg-subtle hover:border-signal"
      >
        ↖ Attendance
      </button>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setRadialAnchor(null);
          router.push("/arena");
        }}
        className="px-2.5 py-2 text-xs font-mono text-left border border-crisp bg-subtle hover:border-signal"
      >
        ↗ Book Venue
      </button>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          setRadialAnchor(null);
          router.push("/ops");
        }}
        className="px-2.5 py-2 text-xs font-mono text-left border border-crisp bg-subtle hover:border-warn"
      >
        ↙ Raise SLA
      </button>
      <button
        type="button"
        role="menuitem"
        onClick={() => {
          if (navigator.clipboard) {
            void navigator.clipboard.writeText(radialAnchor.targetId);
          }
          setRadialAnchor(null);
        }}
        className="px-2.5 py-2 text-xs font-mono text-left border border-crisp bg-subtle hover:border-signal"
      >
        ↘ Copy ID
      </button>
    </motion.div>
  );
}
