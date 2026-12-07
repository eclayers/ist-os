import { withSerwist } from "@serwist/turbopack";
import type { NextConfig } from "next";

const API_ORIGIN = process.env.IST_API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@ist-os/contracts", "@ist-os/ui-tokens"],
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API_ORIGIN}/api/:path*`,
      },
      {
        source: "/sse/:path*",
        destination: `${API_ORIGIN}/sse/:path*`,
      },
    ];
  },
  async headers() {
    return [
      {
        source: "/serwist/:path*",
        headers: [
          {
            key: "Cache-Control",
            value: "no-store, no-cache, must-revalidate",
          },
          {
            key: "Service-Worker-Allowed",
            value: "/",
          },
        ],
      },
    ];
  },
};

export default withSerwist(nextConfig);
