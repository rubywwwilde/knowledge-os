// LiveStore's leader worker for this browser: it alone writes the history and the tables to
// the browser's private file system (OPFS), and every tab reads through it. It loads only the
// schema, because a worker can't import code that needs the page.
//
// It also syncs the history with the server's sync server, at `/sync` on the page's own host, or
// at `/w/<id>/sync` for a workspace other than the default, which the store's sync payload names
// (src/workspace.ts; Vite passes both on to the server, see vite.config.ts). Changes are committed here first and
// sent when the server can be reached, so the app works the same offline.
import { schema } from "./schema.ts"
import { makeWorker } from "@livestore/adapter-web/worker"
import { makeWsSync } from "@livestore/sync-cf/client"
import { Effect, Predicate } from "effect"
import { resumingBackend } from "./resume.ts"

// The sync address for the payload the store was opened with: `{"workspace": "<id>"}` names a
// workspace, no payload is the default workspace.
const syncUrl = (payload: unknown): string => {
  const origin = self.location.origin.replace(/^http/, "ws")
  const id = typeof payload === "object" && payload !== null && "workspace" in payload ? payload.workspace : undefined
  return typeof id === "string" && /^[a-z0-9-]{1,32}$/.test(id) ? `${origin}/w/${id}/sync` : `${origin}/sync`
}

makeWorker({
  schema,
  sync: {
    // The pull and the push made to resume after the connection they run on is lost (resume.ts).
    backend: (args) => {
      const storeId = Predicate.hasProperty(args.payload, "store") && Predicate.isString(args.payload.store)
        ? args.payload.store : args.storeId
      return makeWsSync({ url: syncUrl(args.payload) })({ ...args, storeId }).pipe(Effect.map(resumingBackend))
    },
    // When the server's history is replaced, LiveStore would otherwise delete this browser's
    // copy, with the changes it hasn't sent yet. Stopping keeps them.
    onBackendIdMismatch: "shutdown"
  }
})
