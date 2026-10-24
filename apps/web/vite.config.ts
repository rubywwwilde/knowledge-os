import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"
import solid from "vite-plugin-solid"

// The web app keeps the Knowledge Lake in the browser (src/lake.ts) and doesn't call the server.
export default defineConfig({
  plugins: [solid(), tailwindcss()],
  server: { port: 5173 },
  // LiveStore's leader worker is an ES module.
  worker: { format: "es" },
  optimizeDeps: {
    // SQLite's WebAssembly is loaded by URL relative to its module, which pre-bundling breaks.
    exclude: ["@livestore/wa-sqlite"]
  }
})
