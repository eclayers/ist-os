import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "IST OS — Spatial Campus OS",
    short_name: "IST OS",
    description:
      "Neo-Swiss spatial campus operating system for attendance, events, operations, and builder ecosystems.",
    start_url: "/horizon",
    scope: "/",
    display: "standalone",
    orientation: "any",
    background_color: "#0A0A0C",
    theme_color: "#0A0A0C",
    icons: [
      {
        src: "/icon-192.png",
        sizes: "192x192",
        type: "image/png",
        purpose: "any",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
      {
        src: "/icon.svg",
        sizes: "any",
        type: "image/svg+xml",
        purpose: "any",
      },
    ],
  };
}
