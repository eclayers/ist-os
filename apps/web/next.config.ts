import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@ist-os/contracts", "@ist-os/ui-tokens"],
};

export default nextConfig;
