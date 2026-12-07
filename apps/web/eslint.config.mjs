import { appBoundaryConfig } from "@ist-os/eslint-config/base";

export default [
  {
    ignores: ["test-results/**", "playwright-report/**"],
  },
  ...appBoundaryConfig,
  {
    files: ["src/app/sw.ts", "tests/**/*.ts", "tests/**/*.mjs", "src/__tests__/**/*.ts"],
    languageOptions: {
      globals: {
        console: "readonly",
        process: "readonly",
      },
    },
    rules: {
      "no-restricted-globals": "off",
      "no-restricted-syntax": "off",
    },
  },
];
