// The unit tests of the web app (src/**/*.test.ts): the screen commands on an in-memory Lake, in
// Node, and the text a component gives (`renderToString`, so the plugin compiles for the server).
// The end-to-end tests are Playwright's (playwright.config.ts).
import solid from "vite-plugin-solid"
import { defineConfig } from "vitest/config"

export default defineConfig({
  plugins: [solid({ ssr: true })],
  test: { include: ["src/**/*.test.ts"] }
})
