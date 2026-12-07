import js from "@eslint/js";
import tseslint from "typescript-eslint";

/** @type {import("eslint").Linter.Config[]} */
export const baseConfig = [
  {
    ignores: ["dist/**", ".next/**", ".expo/**", "node_modules/**", "src/gen/**", "src/gen-anon/**"],
  },
  js.configs.recommended,
  ...tseslint.configs.strict,
  {
    rules: {
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/consistent-type-imports": [
        "error",
        { prefer: "type-imports" },
      ],
    },
  },
];

/**
 * Architectural boundary rules for frontend apps (apps/web, apps/mobile).
 * Enforces Zero-Drift Contracts and token storage prohibitions from AGENTS.md.
 * @type {import("eslint").Linter.Config[]}
 */
export const appBoundaryConfig = [
  ...baseConfig,
  {
    rules: {
      "no-restricted-globals": [
        "error",
        {
          name: "fetch",
          message:
            "Direct fetch() is forbidden in apps. Use generated SDK clients from @ist-os/contracts.",
        },
        {
          name: "localStorage",
          message:
            "localStorage is strictly prohibited in apps (AGENTS.md Rule 3).",
        },
        {
          name: "sessionStorage",
          message:
            "sessionStorage is strictly prohibited in apps for auth/token storage.",
        },
      ],
      "no-restricted-syntax": [
        "error",
        {
          selector:
            "CallExpression[callee.object.name=/^(localStorage|sessionStorage)$/][callee.property.name=/^(setItem|getItem)$/]",
          message:
            "Storing JWTs or refresh tokens in localStorage/sessionStorage is strictly prohibited (AGENTS.md Rule 3).",
        },
        {
          selector:
            "MemberExpression[object.name=/^(window|globalThis)$/][property.name=/^(fetch|localStorage|sessionStorage)$/]",
          message:
            "Direct window/globalThis fetch, localStorage, or sessionStorage access is forbidden in apps.",
        },
      ],
    },
  },
];

export default baseConfig;
