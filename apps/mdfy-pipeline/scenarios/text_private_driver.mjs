// In the synthetic rehearsal only, force the real BlobStore to exercise its full-copy path.
import fs from "node:fs/promises"
import { registerHooks, syncBuiltinESMExports } from "node:module"
import { basename } from "node:path"
import "./host_acceptance_driver.mjs"

// A normal utime only moves mtime. Keep this one synthetic file's two watch
// timestamps in the future so the real watch reliably emits its unsettled warning.
const lstat = fs.lstat
fs.lstat = async (path, options) => {
  const stats = await lstat(path, options)
  if (options?.bigint && typeof path === "string" && /^unsettled-[a-f0-9]{32}\.txt$/.test(basename(path))) {
    const future = BigInt(Date.now() + 300_000) * 1_000_000n
    stats.mtimeNs = future
    stats.ctimeNs = future
  }
  return stats
}
syncBuiltinESMExports()

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier !== "@reflink/reflink" || !context.parentURL?.endsWith("/src/BlobStore.ts")) {
      return nextResolve(specifier, context)
    }
    const source = `export async function reflinkFile(source) {
      throw new Error("Cross-device link (os error 18): " + source)
    }`
    return { url: "data:text/javascript," + encodeURIComponent(source), shortCircuit: true }
  }
})
