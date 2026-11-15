// The data directory holds the sync history, the server's copy of the Lake, its
// list of the folders it has watched, what it remembers of their files
// (WatchedFiles.ts), the uploads on their way in (Upload.ts) and, unless
// BLOB_DIR names another place, the blob store. It defaults to `data/` at the
// repository root, which is gitignored, and is set with the DATA_DIR
// environment variable.
import { Config, Effect, FileSystem } from "effect"
import { fileURLToPath } from "node:url"

const defaultDataDir = fileURLToPath(new URL("../../../data", import.meta.url))

export const dataDir = Config.String("DATA_DIR").pipe(Config.withDefault(defaultDataDir))

// The data directory, created on first start.
export const ensured = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const dir = yield* dataDir
  yield* fs.makeDirectory(dir, { recursive: true })
  return dir
})
