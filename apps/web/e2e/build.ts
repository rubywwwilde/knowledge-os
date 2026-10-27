// Builds the web app once before the tests, into e2e's own directory, so a test run never
// overwrites `dist/` while something else serves it.
import { execFileSync } from "node:child_process"
import { createRequire } from "node:module"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

export const outDir = fileURLToPath(new URL("../node_modules/.e2e-dist", import.meta.url))

// Vite's own script, run with this Node rather than through pnpm, so that stopping the process
// stops Vite.
export const vite = join(dirname(createRequire(import.meta.url).resolve("vite/package.json")), "bin", "vite.js")

export default function build() {
  execFileSync(process.execPath, [vite, "build", "--outDir", outDir, "--emptyOutDir", "--logLevel", "warn"], {
    cwd: fileURLToPath(new URL("..", import.meta.url)),
    stdio: "inherit"
  })
}
