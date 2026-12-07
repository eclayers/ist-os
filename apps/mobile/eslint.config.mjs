import { appBoundaryConfig } from "@ist-os/eslint-config/base";

export default [
  ...appBoundaryConfig,
  {
    files: ["src/__tests__/**/*.ts"],
    rules: {
      "no-restricted-globals": "off",
      "no-restricted-syntax": "off",
    },
  },
];
