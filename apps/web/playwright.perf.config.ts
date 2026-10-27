// The speed check (e2e/perf/), apart from the end-to-end tests: one test, alone on the machine, so
// nothing else competes for the frames it measures.
import { defineConfig } from "@playwright/test"
import base from "./playwright.config.ts"

export default defineConfig({
  ...base,
  testDir: "e2e/perf",
  testMatch: "**/*.perf.ts",
  workers: 1,
  fullyParallel: false,
  // A trace records the page on every action, which would land in the frames measured.
  use: { ...base.use, trace: "off" }
})
