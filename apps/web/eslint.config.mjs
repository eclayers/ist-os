import { appBoundaryConfig } from "@ist-os/eslint-config/base";

export default [
  {
    ignores: ["test-results/**", "playwright-report/**"],
  },
  ...appBoundaryConfig,
  {
    files: [
      "src/app/sw.ts",
      "tests/**/*.ts",
      "tests/**/*.mjs",
      "scripts/**/*.mjs",
      "src/__tests__/**/*.ts",
    ],
    languageOptions: {
      globals: {
        AbortController: "readonly",
        clearTimeout: "readonly",
        console: "readonly",
        document: "readonly",
        fetch: "readonly",
        getComputedStyle: "readonly",
        process: "readonly",
        setTimeout: "readonly",
        window: "readonly",
      },
    },
    rules: {
      "no-restricted-globals": "off",
      "no-restricted-syntax": "off",
    },
  },
];
