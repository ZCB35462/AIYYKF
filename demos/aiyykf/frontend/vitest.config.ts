import { defineConfig } from "vitest/config";

// Playwright specs live in tests/*.spec.ts and are run by @playwright/test;
// vitest only runs unit tests (*.test.ts).
export default defineConfig({
  test: {
    include: ["src/**/*.test.ts", "src/**/*.test.tsx"],
    exclude: ["tests/**", "node_modules/**", "dist/**"],
  },
});
