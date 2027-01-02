import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"
import solid from "vite-plugin-solid"

// The web app keeps the Knowledge Lake in the browser (src/lake/) and syncs it through the
// server's sync endpoint, which Vite passes on, so the page needs no other address. Vite passes
// on `/mcp` too, so that, as on an installed copy, the web app's address is where an agent finds
// MCP (public/llms.txt says so). It passes on `/content` as well, where a file's page downloads
// the file's bytes (apps/server/src/Content.ts), and `/folders`, where the app lists the folders
// on the server's disk and has the server watch one (apps/server/src/FolderRoutes.ts), and
// `/files`, where it uploads a file (apps/server/src/Upload.ts), `/processing`, where it asks the
// pipeline's state of the files' versions, and `/notes`, where a file's page reads the version's
// note (apps/server/src/ProcessingRoutes.ts), and the search, `POST /notes/search`, which the search
// page asks (apps/server/src/SearchRoutes.ts), and `/graph`, where the Library's button runs the
// graph module once (apps/server/src/GraphRunRoutes.ts), and `/configuration`, where the Models page reads what each stage is set to
// (apps/server/src/ModelsRoutes.ts). `/access` holds the access keys, which the Models page turns on and makes
// (apps/server/src/Access.ts). `/workspaces` is the server's list of its workspaces; each
// workspace other than the default has the same routes under `/w/<id>/`, which the regular
// expression below passes on, while the pages under `/w/<id>/` stay with Vite (SPEC-102). None of this widens who can
// reach the server: the proxy keeps the request's `Host` and `Origin`, the server checks both on
// every route (LocalOnly.ts), and MCP refuses every request that has an `Origin`. PORT is the
// server's port,
// as in apps/server/src/main.ts. ALLOWED_HOST is the one more host name, as in
// apps/server/src/LocalOnly.ts, under which the owner's other devices open the web app; Vite
// refuses requests for any other name. This file is Vite's, not Effect code, so it reads the
// environment directly.
// @effect-diagnostics-next-line processEnv:off
const serverPort = process.env["PORT"] ?? "8100"
// @effect-diagnostics-next-line processEnv:off
const allowedHost = process.env["ALLOWED_HOST"] ?? ""
const proxy = {
  "/sync": { target: `ws://127.0.0.1:${serverPort}`, ws: true },
  "/mcp": { target: `http://127.0.0.1:${serverPort}` },
  "/content": { target: `http://127.0.0.1:${serverPort}` },
  "/folders": { target: `http://127.0.0.1:${serverPort}` },
  "/files": { target: `http://127.0.0.1:${serverPort}` },
  "/processing": { target: `http://127.0.0.1:${serverPort}` },
  "/notes": { target: `http://127.0.0.1:${serverPort}` },
  "/graph": { target: `http://127.0.0.1:${serverPort}` },
  "/configuration": { target: `http://127.0.0.1:${serverPort}` },
  "/access": { target: `http://127.0.0.1:${serverPort}` },
  "/workspaces": { target: `http://127.0.0.1:${serverPort}` },
  // A workspace's routes: the sync WebSocket (`ws`) and the rest. The pages (`/w/<id>/`, `/w/<id>/library`) are not here.
  "^/w/[a-z0-9-]+/(sync|mcp|content|folders|files|processing|notes|graph|configuration)(/|\\?|$)": {
    target: `http://127.0.0.1:${serverPort}`,
    ws: true
  }
}
const allowedHosts = allowedHost === "" ? [] : [allowedHost]
// No CORS: the web app calls only its own origin. Vite's default answers preflights from any
// localhost origin, which would let a page on another local port past the browser's
// preflight to `/mcp`, leaving MCP's Origin check as the only barrier.
const cors = false

export default defineConfig({
  plugins: [solid(), tailwindcss()],
  server: { port: 5173, proxy, allowedHosts, cors },
  preview: { proxy, allowedHosts, cors },
  // LiveStore's leader worker is an ES module.
  worker: { format: "es" },
  optimizeDeps: {
    // SQLite's WebAssembly is loaded by URL relative to its module, which pre-bundling breaks.
    exclude: ["@livestore/wa-sqlite"]
  }
})
