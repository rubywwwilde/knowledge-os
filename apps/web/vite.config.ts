import tailwindcss from "@tailwindcss/vite"
import { defineConfig, loadEnv } from "vite"
import solid from "vite-plugin-solid"

export default defineConfig(({ mode }) => {
  // The server's port. Vite reads the same `PORT` as the server, so `PORT=8101 pnpm dev`
  // moves both; 8100 is the server's default in apps/server/src/main.ts.
  const serverPort = loadEnv(mode, import.meta.dirname, "")["PORT"] ?? "8100"
  return {
    plugins: [solid(), tailwindcss()],
    server: {
      port: 5173,
      // In development the browser talks only to Vite, and Vite forwards `/api` to the server.
      proxy: { "/api": `http://127.0.0.1:${serverPort}` }
    }
  }
})
