import { defineConfig } from "@hey-api/openapi-ts";

export default defineConfig({
  input: "./openapi-anon.json",
  output: {
    path: "./src/gen-anon",
  },
  plugins: [
    "@hey-api/typescript",
    "@hey-api/sdk",
    "zod",
  ],
});
