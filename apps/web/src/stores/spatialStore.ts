"use client";

import { create } from "zustand";
import type { OperationalLens, RoomId } from "@ist-os/ui-tokens";

export interface RadialAnchorState {
  x: number;
  y: number;
  targetType: "slot" | "ticket" | "event";
  targetId: string;
  label: string;
}

interface SpatialUIState {
  activeRoom: RoomId;
  activeLens: OperationalLens;
  cmdkOpen: boolean;
  anonModalOpen: boolean;
  radialAnchorXY: RadialAnchorState | null;
  theme: "dark" | "light";
  suppressedNonAcademicCount: number;
  setActiveRoom: (room: RoomId) => void;
  setActiveLens: (lens: OperationalLens) => void;
  setCmdkOpen: (open: boolean) => void;
  setAnonModalOpen: (open: boolean) => void;
  setRadialAnchorXY: (anchor: RadialAnchorState | null) => void;
  setTheme: (theme: "dark" | "light") => void;
  incrementSuppressedCount: () => void;
}

export const useSpatialStore = create<SpatialUIState>((set) => ({
  activeRoom: "horizon",
  activeLens: "DEFAULT",
  cmdkOpen: false,
  anonModalOpen: false,
  radialAnchorXY: null,
  theme: "dark",
  suppressedNonAcademicCount: 0,
  setActiveRoom: (activeRoom) => set({ activeRoom }),
  setActiveLens: (activeLens) => set({ activeLens }),
  setCmdkOpen: (cmdkOpen) => set({ cmdkOpen }),
  setAnonModalOpen: (anonModalOpen) => set({ anonModalOpen }),
  setRadialAnchorXY: (radialAnchorXY) => set({ radialAnchorXY }),
  setTheme: (theme) => set({ theme }),
  incrementSuppressedCount: () =>
    set((s) => ({ suppressedNonAcademicCount: s.suppressedNonAcademicCount + 1 })),
}));
