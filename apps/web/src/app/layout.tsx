import type { ReactNode } from "react";
import { NEO_SWISS_PALETTE, TYPOGRAPHY_SCALES } from "@ist-os/ui-tokens";

export const metadata = {
  title: "IST OS — Spatial Campus Shell",
  description: "Phase 0 spatial shell placeholder",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          backgroundColor: NEO_SWISS_PALETTE.canvas,
          color: NEO_SWISS_PALETTE.inkPrimary,
          fontFamily: TYPOGRAPHY_SCALES.fontSans,
        }}
      >
        {children}
      </body>
    </html>
  );
}
