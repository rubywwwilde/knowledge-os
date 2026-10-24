import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"
import solid from "vite-plugin-solid"

// The web app keeps the Knowledge Lake in the browser (src/lake.ts) and syncs it through the
// server's sync endpoint, which Vite passes on, so the page needs no other address. PORT is the
// server's port, as in apps/server/src/main.ts. ALLOWED_HOST is the one more host name, as in
// apps/server/src/LocalOnly.ts, under which the owner's other devices open the web app; Vite
// refuses requests for any other name. This file is Vite's, not Effect code, so it reads the
// environment directly.
// @effect-diagnostics-next-line processEnv:off
const serverPort = process.env["PORT"] ?? "8100"
// @effect-diagnostics-next-line processEnv:off
const allowedHost = process.env["ALLOWED_HOST"] ?? ""
const proxy = { "/sync": { target: `ws://127.0.0.1:${serverPort}`, ws: true } }
const allowedHosts = allowedHost === "" ? [] : [allowedHost]

export default defineConfig({
  plugins: [solid(), tailwindcss()],
  server: { port: 5173, proxy, allowedHosts },
  preview: { proxy, allowedHosts },
  // LiveStore's leader worker is an ES module.
  worker: { format: "es" },
  optimizeDeps: {
    // SQLite's WebAssembly is loaded by URL relative to its module, which pre-bundling breaks.
    exclude: ["@livestore/wa-sqlite"]
  }
})
