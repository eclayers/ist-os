/**
 * IST OS Neo-Swiss Design Tokens
 * Spatial Monochrome Surfaces, JetBrains Mono Numeric Scales, and Spring Physics.
 */

export const NEO_SWISS_PALETTE = {
  canvas: "#0A0A0B",
  surface: "#121215",
  surfaceElevated: "#19191E",
  inkPrimary: "#F5F5F7",
  inkMuted: "#9A9AA3",
  hairline: "#27272E",
  signalGreen: "#10B981",
  signalAmber: "#F59E0B",
  signalRed: "#EF4444",
} as const;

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
  tactile: { type: "spring", stiffness: 420, damping: 32, mass: 0.9 },
  spatialZoom: { type: "spring", stiffness: 280, damping: 28, mass: 1.0 },
  radialSnap: { type: "spring", stiffness: 520, damping: 36, mass: 0.7 },
} as const;
