import { spawnSync } from "node:child_process";
import { createSerwistRoute } from "@serwist/turbopack";

const revision =
  spawnSync("git", ["rev-parse", "HEAD"], { encoding: "utf-8" }).stdout.trim() ||
  "phase3-v1";

const serwistRoute = createSerwistRoute({
  additionalPrecacheEntries: [
    { url: "/~offline", revision },
    { url: "/horizon", revision },
    { url: "/attendance", revision },
    { url: "/arena", revision },
    { url: "/ops", revision },
    { url: "/ecosystem", revision },
    { url: "/login", revision },
  ],
  swSrc: "src/app/sw.ts",
  useNativeEsbuild: true,
});

export const { dynamic, dynamicParams, revalidate, generateStaticParams } =
  serwistRoute;

export async function GET(
  request: Request,
  context: { params: Promise<{ path: string }> }
) {
  const response = await serwistRoute.GET(request, context);
  response.headers.set("Cache-Control", "no-store, no-cache, must-revalidate");
  response.headers.set("Service-Worker-Allowed", "/");
  return response;
}
