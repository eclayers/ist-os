import js from "@eslint/js";
import tseslint from "typescript-eslint";

/** @type {import("eslint").Linter.Config[]} */
export const baseConfig = [
  {
    ignores: ["dist/**", ".next/**", ".expo/**", "node_modules/**", "src/gen/**"],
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
      ],
      "no-restricted-syntax": [
        "error",
        {
          selector:
            "CallExpression[callee.object.name='localStorage'][callee.property.name=/^(setItem|getItem)$/]",
          message:
            "Storing JWTs or refresh tokens in localStorage is strictly prohibited (AGENTS.md Rule 3).",
        },
      ],
    },
  },
];

export default baseConfig;
