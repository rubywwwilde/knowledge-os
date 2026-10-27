// The unit tests of the web app (src/**/*.test.ts): the screen commands on an in-memory Lake, in
// Node. The end-to-end tests are Playwright's (playwright.config.ts).
import { defineConfig } from "vitest/config"

export default defineConfig({
  test: { include: ["src/**/*.test.ts"] }
})
