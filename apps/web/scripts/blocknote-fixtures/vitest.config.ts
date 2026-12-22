import { defineConfig } from "vitest/config";

// Separate config: the fixture generator never runs as part of `pnpm test`.
export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["scripts/blocknote-fixtures/**/*.fixture-gen.test.ts"],
    testTimeout: 60000,
  },
});
