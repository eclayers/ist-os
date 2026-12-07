"use client";

import type { RoleTier } from "@ist-os/contracts";
import { Command } from "cmdk";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { getAuthorizedRooms, useUpdatePreferencesMutation } from "../../lib/queries";
import { useSpatialStore } from "../../stores/spatialStore";

export function OmniCommandBar({
  role,
  activeJitScopes = [],
}: {
  role: RoleTier | undefined;
  activeJitScopes?: readonly string[];
}) {
  const router = useRouter();
  const cmdkOpen = useSpatialStore((s) => s.cmdkOpen);
  const setCmdkOpen = useSpatialStore((s) => s.setCmdkOpen);
  const setActiveLens = useSpatialStore((s) => s.setActiveLens);
  const setAnonModalOpen = useSpatialStore((s) => s.setAnonModalOpen);
  const setTheme = useSpatialStore((s) => s.setTheme);
  const theme = useSpatialStore((s) => s.theme);

  const [query, setQuery] = useState("");
  const prefMutation = useUpdatePreferencesMutation();
  const allowedRooms = getAuthorizedRooms(role, activeJitScopes);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        const t0 = performance.now();
        const nextOpen = !useSpatialStore.getState().cmdkOpen;
        setCmdkOpen(nextOpen);
        if (nextOpen) {
          requestAnimationFrame(() => {
            (
              window as unknown as { __istCmdkOpenMs?: number }
            ).__istCmdkOpenMs = performance.now() - t0;
          });
        }
      } else if (event.key === "Escape" && useSpatialStore.getState().cmdkOpen) {
        event.preventDefault();
        setCmdkOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setCmdkOpen]);

  if (!cmdkOpen) {
    return null;
  }

  const navigateAndClose = (href: string) => {
    setCmdkOpen(false);
    setQuery("");
    router.push(href);
  };

  const applyLens = (lens: "DEFAULT" | "EXAM_FOCUS" | "BUILDER") => {
    setActiveLens(lens);
    prefMutation.mutate({ active_lens: lens });
    setCmdkOpen(false);
    setQuery("");
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Omni Command Bar"
      data-testid="omni-command-bar"
      className="fixed inset-0 z-50 flex items-start justify-center pt-[14vh] px-4 bg-black/60 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) setCmdkOpen(false);
      }}
    >
      <div className="w-full max-w-xl border border-crisp bg-elevated text-ink overflow-hidden">
        <Command
          label="IST OS Omni-Command Bar"
          shouldFilter={true}
          className="w-full"
        >
          <div className="flex items-center border-b border-crisp px-4">
            <span className="font-mono text-xs text-signal mr-2">⌘K</span>
            <Command.Input
              autoFocus
              value={query}
              onValueChange={setQuery}
              data-testid="cmdk-input"
              placeholder="Jump to room or run /book, /od, /ticket, /lens exam, /anon..."
              className="w-full bg-transparent py-3.5 text-sm text-ink placeholder:text-muted focus:outline-none"
            />
            <button
              type="button"
              onClick={() => setCmdkOpen(false)}
              className="font-mono text-[11px] text-muted border border-crisp px-2 py-0.5 hover:text-ink"
            >
              ESC
            </button>
          </div>

          <Command.List className="max-h-80 overflow-y-auto p-2 space-y-1">
            <Command.Empty className="px-3 py-6 text-center text-xs font-mono text-muted">
              No matching room or deterministic slash command.
            </Command.Empty>

            <Command.Group
              heading="Spatial Rooms"
              className="text-[11px] font-mono uppercase tracking-wider text-muted px-2 py-1"
            >
              {allowedRooms.includes("horizon") ? (
                <Command.Item
                  value="my horizon schedule timetable"
                  onSelect={() => navigateAndClose("/horizon")}
                  className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
                >
                  <span>01. My Horizon</span>
                  <span className="font-mono text-xs text-muted">/horizon</span>
                </Command.Item>
              ) : null}
              {allowedRooms.includes("attendance") ? (
                <Command.Item
                  value="attendance qr safe bunk simulator"
                  onSelect={() => navigateAndClose("/attendance")}
                  className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
                >
                  <span>02. Attendance Studio</span>
                  <span className="font-mono text-xs text-muted">/attendance</span>
                </Command.Item>
              ) : null}
              {allowedRooms.includes("arena") ? (
                <Command.Item
                  value="arena studio events venue /book"
                  onSelect={() => navigateAndClose("/arena")}
                  className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
                >
                  <span>03. Arena Studio (/book)</span>
                  <span className="font-mono text-xs text-muted">/arena</span>
                </Command.Item>
              ) : null}
              {allowedRooms.includes("ops") ? (
                <Command.Item
                  value="ops radar sla tickets /ticket"
                  onSelect={() => navigateAndClose("/ops")}
                  className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
                >
                  <span>04. Ops Radar (/ticket)</span>
                  <span className="font-mono text-xs text-muted">/ops</span>
                </Command.Item>
              ) : null}
              {allowedRooms.includes("ecosystem") ? (
                <Command.Item
                  value="forge pulse live rooms ecosystem build karaoke gaming study"
                  onSelect={() => navigateAndClose("/ecosystem")}
                  className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
                >
                  <span>05. Forge, Pulse &amp; Live Rooms</span>
                  <span className="font-mono text-xs text-muted">/ecosystem</span>
                </Command.Item>
              ) : null}
            </Command.Group>

            <Command.Group
              heading="Deterministic Slash Commands"
              className="text-[11px] font-mono uppercase tracking-wider text-muted px-2 py-1"
            >
              <Command.Item
                value="/od exemption medical"
                onSelect={() => navigateAndClose("/attendance?tab=exemption")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>/od — File Event OD or Medical Exemption</span>
                <span className="font-mono text-xs text-muted">ATTENDANCE</span>
              </Command.Item>
              <Command.Item
                value="/lens default"
                onSelect={() => applyLens("DEFAULT")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>/lens default — Balanced Spatial Surface</span>
                <span className="font-mono text-xs text-muted">LENS</span>
              </Command.Item>
              <Command.Item
                value="/lens exam"
                onSelect={() => applyLens("EXAM_FOCUS")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>/lens exam — Suppress Social &amp; Focus Exams</span>
                <span className="font-mono text-xs text-muted">LENS</span>
              </Command.Item>
              <Command.Item
                value="/lens builder"
                onSelect={() => applyLens("BUILDER")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>/lens builder — Builder &amp; Innovation Mode</span>
                <span className="font-mono text-xs text-muted">LENS</span>
              </Command.Item>
              <Command.Item
                value="/anon pulse whistleblower blind"
                onSelect={() => {
                  setCmdkOpen(false);
                  setAnonModalOpen(true);
                }}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-warn flex justify-between"
              >
                <span>/anon — Air-Gapped Anonymous Pulse (RSABSSA)</span>
                <span className="font-mono text-xs text-warn">AIR-GAPPED</span>
              </Command.Item>
              <Command.Item
                value="toggle theme obsidian alabaster light dark"
                onSelect={() => {
                  const next = theme === "dark" ? "light" : "dark";
                  setTheme(next);
                  prefMutation.mutate({ ui_preferences: { theme: next } });
                  setCmdkOpen(false);
                }}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>Switch Theme ({theme === "dark" ? "Alabaster Light" : "Obsidian Dark"})</span>
                <span className="font-mono text-xs text-muted">THEME</span>
              </Command.Item>
            </Command.Group>
          </Command.List>
        </Command>
      </div>
    </div>
  );
}
