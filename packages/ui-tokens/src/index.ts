/**
 * IST OS Neo-Swiss Design Tokens
 * Spatial Monochrome Surfaces (Obsidian Dark & Alabaster Light),
 * JetBrains Mono Tabular Numeric Scales, and GPU-Composited Spring Physics.
 */

export const NEO_SWISS_THEMES = {
  dark: {
    canvas: "#0A0A0C",
    surface: "#121418",
    surfaceElevated: "#121418",
    surfaceSubtle: "#191C22",
    inkPrimary: "#F5F5F7",
    inkMuted: "#9A9AA3",
    hairline: "#232730",
    signalGreen: "#10B981",
    signalAmber: "#F59E0B",
    signalRed: "#EF4444",
  },
  light: {
    canvas: "#F8F7F4",
    surface: "#FFFFFF",
    surfaceElevated: "#FFFFFF",
    surfaceSubtle: "#F0EFEA",
    inkPrimary: "#0F172A",
    inkMuted: "#475569",
    hairline: "#E2E8F0",
    signalGreen: "#059669",
    signalAmber: "#D97706",
    signalRed: "#DC2626",
  },
} as const;

export const NEO_SWISS_PALETTE = NEO_SWISS_THEMES.dark;

export const TYPOGRAPHY_SCALES = {
  fontSans: '"Inter", system-ui, -apple-system, sans-serif',
  fontMono: '"JetBrains Mono", ui-monospace, SFMono-Regular, monospace',
  scalePx: {
    micro: 11,
    caption: 12,
    body: 14,
    subheading: 16,
    heading: 22,
    display: 32,
  },
} as const;

export const MOTION_SPRINGS = {
  dock: { type: "spring", stiffness: 380, damping: 32 },
  tactile: { type: "spring", stiffness: 420, damping: 32, mass: 0.9 },
  spatialZoom: { type: "spring", stiffness: 280, damping: 28, mass: 1.0 },
  radialSnap: { type: "spring", stiffness: 520, damping: 36, mass: 0.7 },
} as const;

export type RoomId = "horizon" | "attendance" | "arena" | "ops" | "ecosystem";
export type OperationalLens = "DEFAULT" | "EXAM_FOCUS" | "BUILDER";
