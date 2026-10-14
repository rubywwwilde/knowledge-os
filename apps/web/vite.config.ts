import { defineConfig } from "vite"
import solid from "vite-plugin-solid"

export default defineConfig({
  plugins: [solid()],
  server: {
    port: 5173,
    // In development the browser talks only to Vite, and Vite forwards `/api` to the
    // server. The port must match the server's default port in apps/server/src/main.ts.
    proxy: { "/api": "http://127.0.0.1:8100" }
  }
})
