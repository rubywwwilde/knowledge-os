// End-to-end tests of the web app (e2e/): a real Chrome drives the production build, which syncs
// with a real server. They drive only the page, as a person does, so they hold whatever the code
// behind the page looks like. e2e/fixtures.ts starts the servers; docs/architecture.md says
// what the tests cover.
import { defineConfig } from "@playwright/test"

export default defineConfig({
  testDir: "e2e",
  // Builds the app once, so every worker serves the same files.
  globalSetup: "./e2e/build.ts",
  // Each test starts its own server with an empty Lake; a few seconds is the norm.
  timeout: 30_000,
  expect: { timeout: 5_000 },
  fullyParallel: true,
  // Each worker runs Chrome, Vite and a server. CI runs `pnpm test:ci`, one package after another,
  // on few cores, so two workers there; plain `pnpm test` still runs the packages together, and
  // locally the workers are one per two cores.
  // @effect-diagnostics-next-line processEnv:off
  workers: process.env["CI"] === undefined ? "50%" : 2,
  retries: 0,
  reporter: [["list"]],
  use: {
    // The Chrome installed on the machine, rather than a browser Playwright downloads. GitHub's
    // Ubuntu runners have it too.
    channel: "chrome",
    // Headless Chrome still draws the page as a visible one (e2e/fixtures.ts checks it), so
    // timers and frames run at full speed, unlike in a background tab.
    headless: true,
    trace: "retain-on-failure"
  }
})
