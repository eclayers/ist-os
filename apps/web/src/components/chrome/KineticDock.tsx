"use client";

import type { RoleTier } from "@ist-os/contracts";
import { MOTION_SPRINGS, type RoomId } from "@ist-os/ui-tokens";
import {
  Activity,
  CalendarClock,
  Command,
  Compass,
  QrCode,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { getAuthorizedRooms } from "../../lib/queries";
import { useSpatialStore } from "../../stores/spatialStore";

const ROOM_META: Record<
  RoomId,
  { href: string; label: string; icon: ReactNode }
> = {
  horizon: {
    href: "/horizon",
    label: "My Horizon",
    icon: <Compass className="h-4 w-4" aria-hidden="true" />,
  },
  attendance: {
    href: "/attendance",
    label: "Attendance",
    icon: <QrCode className="h-4 w-4" aria-hidden="true" />,
  },
  arena: {
    href: "/arena",
    label: "Arena Studio",
    icon: <CalendarClock className="h-4 w-4" aria-hidden="true" />,
  },
  ops: {
    href: "/ops",
    label: "Ops Radar",
    icon: <Activity className="h-4 w-4" aria-hidden="true" />,
  },
  ecosystem: {
    href: "/ecosystem",
    label: "Forge & Pulse",
    icon: <Sparkles className="h-4 w-4" aria-hidden="true" />,
  },
};

export function KineticDock({
  role,
  activeJitScopes = [],
}: {
  role: RoleTier | undefined;
  activeJitScopes?: readonly string[];
}) {
  const pathname = usePathname();
  const prefersReduced = useReducedMotion();
  const setCmdkOpen = useSpatialStore((s) => s.setCmdkOpen);
  const setAnonModalOpen = useSpatialStore((s) => s.setAnonModalOpen);
  const [hidden, setHidden] = useState(false);

  const allowedRooms = getAuthorizedRooms(role, activeJitScopes);

  useEffect(() => {
    let lastY = window.scrollY;
    const onScroll = () => {
      const y = window.scrollY;
      if (y > lastY + 24 && y > 120) {
        setHidden(true);
      } else if (y < lastY - 12 || y < 80) {
        setHidden(false);
      }
      lastY = y;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <motion.nav
      aria-label="Kinetic Floating Dock"
      data-testid="kinetic-dock"
      initial={false}
      animate={
        prefersReduced
          ? { opacity: hidden ? 0.85 : 1, y: 0 }
          : { opacity: hidden ? 0.2 : 1, y: hidden ? 72 : 0 }
      }
      transition={
        prefersReduced
          ? { duration: 0.01 }
          : { ...MOTION_SPRINGS.dock, type: "spring" }
      }
      onMouseEnter={() => setHidden(false)}
      onFocus={() => setHidden(false)}
      className="fixed bottom-5 left-1/2 -translate-x-1/2 z-40 max-w-[96vw] overflow-x-auto border border-crisp bg-elevated/95 backdrop-blur-md px-1.5 sm:px-2 py-1.5 flex items-center gap-0.5 sm:gap-1"
    >
      {allowedRooms.map((roomId) => {
        const meta = ROOM_META[roomId];
        const isActive = pathname === meta.href || pathname.startsWith(`${meta.href}/`);
        return (
          <Link
            key={roomId}
            href={meta.href}
            aria-label={meta.label}
            data-testid={`dock-link-${roomId}`}
            aria-current={isActive ? "page" : undefined}
            className={`flex items-center gap-2 px-2.5 sm:px-3 py-2 text-xs font-medium whitespace-nowrap border transition-colors ${
              isActive
                ? "border-signal/60 bg-subtle text-signal"
                : "border-transparent text-muted hover:text-ink hover:bg-subtle/60"
            }`}
          >
            {meta.icon}
            <span className="sr-only sm:not-sr-only">{meta.label}</span>
          </Link>
        );
      })}

      <span aria-hidden="true" className="mx-0.5 sm:mx-1 h-5 w-px bg-crisp shrink-0" />

      <button
        type="button"
        onClick={() => setAnonModalOpen(true)}
        aria-label="Anon Pulse"
        data-testid="dock-anon-pulse-btn"
        className="flex items-center gap-1.5 px-2.5 sm:px-3 py-2 text-xs font-mono text-muted hover:text-warn border border-transparent hover:border-warn/40 whitespace-nowrap transition-colors"
      >
        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="sr-only sm:not-sr-only">Anon Pulse</span>
      </button>

      <button
        type="button"
        onClick={() => setCmdkOpen(true)}
        data-testid="dock-cmdk-btn"
        aria-label="Open Omni Command Bar"
        className="flex items-center gap-1.5 px-2.5 sm:px-3 py-2 text-xs font-mono text-ink bg-subtle border border-crisp hover:border-signal whitespace-nowrap transition-colors"
      >
        <Command className="h-3.5 w-3.5 text-signal" aria-hidden="true" />
        <span className="sr-only sm:not-sr-only">K</span>
      </button>
    </motion.nav>
  );
}
