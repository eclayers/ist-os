"use client";

import { logoutRouteApiV1IdentityAuthLogoutPost } from "@ist-os/contracts";
import { MOTION_SPRINGS } from "@ist-os/ui-tokens";
import { useQueryClient } from "@tanstack/react-query";
import { LogOut, Moon, Sun } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  apiClient,
  clearInMemorySession,
  getInMemorySession,
  getLastRefreshStatus,
  refreshAccessTokenSingleFlight,
} from "../../lib/apiClient";
import { useUpdatePreferencesMutation, useUserProfile } from "../../lib/queries";
import { useSpatialStore } from "../../stores/spatialStore";
import { LensSwitcher } from "../lenses/LensSwitcher";
import { AnonPulseModal } from "./AnonPulseModal";
import { KineticDock } from "./KineticDock";
import { OmniCommandBar } from "./OmniCommandBar";
import { RadialMenu } from "./RadialMenu";

export function SpatialShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const prefersReduced = useReducedMotion();

  const [bootstrapped, setBootstrapped] = useState(false);
  const activeLens = useSpatialStore((s) => s.activeLens);
  const setActiveLens = useSpatialStore((s) => s.setActiveLens);
  const theme = useSpatialStore((s) => s.theme);
  const setTheme = useSpatialStore((s) => s.setTheme);
  const suppressedCount = useSpatialStore((s) => s.suppressedNonAcademicCount);

  const prefMutation = useUpdatePreferencesMutation();

  useEffect(() => {
    let active = true;
    const ensureSession = async () => {
      if (!getInMemorySession()) {
        const refreshed = await refreshAccessTokenSingleFlight();
        const status = getLastRefreshStatus();
        if (!refreshed && (status === 401 || status === 403)) {
          if (active) {
            router.replace("/login");
          }
          return;
        }
      }
      if (active) {
        setBootstrapped(true);
      }
    };
    void ensureSession();
    return () => {
      active = false;
    };
  }, [router]);

  const profileQuery = useUserProfile(bootstrapped);

  useEffect(() => {
    if (!bootstrapped || !profileQuery.isError || getInMemorySession()) {
      return;
    }
    const errObj = profileQuery.error;
    const errStatus =
      typeof errObj === "object" && errObj !== null && "status" in errObj
        ? Number((errObj as { status: unknown }).status)
        : 0;
    if (errStatus === 401 || errStatus === 403) {
      router.replace("/login");
    }
  }, [bootstrapped, profileQuery.isError, profileQuery.error, router]);

  useEffect(() => {
    if (profileQuery.data) {
      setActiveLens(profileQuery.data.active_lens);
      const savedTheme = profileQuery.data.ui_preferences?.theme;
      if (savedTheme === "light" || savedTheme === "dark") {
        setTheme(savedTheme);
      }
    }
  }, [profileQuery.data, setActiveLens, setTheme]);

  const profile = profileQuery.data;

  const handleLogout = async () => {
    try {
      await logoutRouteApiV1IdentityAuthLogoutPost({
        client: apiClient,
        body: { device_id: "web-primary" },
      });
    } catch {
      // proceed to clear local state
    }
    clearInMemorySession();
    queryClient.clear();
    router.replace("/login");
  };

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    prefMutation.mutate({ ui_preferences: { theme: next } });
  };

  return (
    <div
      data-lens={activeLens}
      className="min-h-dvh w-full bg-canvas text-ink flex flex-col"
    >
      <a
        href="#spatial-main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-elevated focus:border focus:border-signal focus:px-3 focus:py-2 focus:text-xs"
      >
        Skip to room canvas
      </a>

      <header className="w-full border-b border-crisp bg-elevated/80 backdrop-blur-sm px-6 py-3 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span
            aria-hidden="true"
            className={`h-2 w-2 rounded-full ${
              activeLens === "EXAM_FOCUS" ? "bg-warn" : "bg-signal"
            }`}
          />
          <span className="font-mono text-xs uppercase tracking-widest text-ink">
            IST OS
          </span>
          {profile ? (
            <span className="font-mono text-xs text-muted">
              // {profile.campus_code} // {profile.role}
              {profile.is_minor ? " // MINOR_DPDP" : ""}
            </span>
          ) : null}
          {activeLens === "EXAM_FOCUS" ? (
            <span
              data-testid="exam-suppression-badge"
              className="font-mono text-[11px] border border-warn/50 bg-warn/10 px-2 py-0.5 text-warn"
            >
              EXAM_FOCUS: SOCIAL SUPPRESSED ({suppressedCount})
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-3">
          <LensSwitcher />
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            className="p-2 border border-crisp bg-canvas text-muted hover:text-ink transition-colors"
          >
            {theme === "dark" ? (
              <Sun className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Moon className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </button>
          <button
            type="button"
            onClick={handleLogout}
            aria-label="Sign out"
            data-testid="logout-btn"
            className="p-2 border border-crisp bg-canvas text-muted hover:text-critical transition-colors"
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      </header>

      <main
        id="spatial-main"
        tabIndex={-1}
        className="flex-1 w-full px-6 py-6 pb-28"
      >
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={pathname}
            initial={prefersReduced ? { opacity: 1 } : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={prefersReduced ? { opacity: 1 } : { opacity: 0, y: -8 }}
            transition={
              prefersReduced
                ? { duration: 0.01 }
                : { ...MOTION_SPRINGS.spatialZoom, type: "spring" }
            }
            className="w-full"
          >
            {children}
          </motion.div>
        </AnimatePresence>
      </main>

      <KineticDock
        role={profile?.role}
        activeJitScopes={profile?.active_jit_scopes}
      />
      <OmniCommandBar
        role={profile?.role}
        activeJitScopes={profile?.active_jit_scopes}
      />
      <RadialMenu />
      <AnonPulseModal campusCode={profile?.campus_code ?? "PNE-DYPU"} />
    </div>
  );
}
