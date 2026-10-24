// LiveStore's leader worker for this browser: it alone writes the history and the tables to
// the browser's private file system (OPFS), and every tab reads through it. It loads only the
// schema, because a worker can't import code that needs the page.
//
// It also syncs the history with the server's sync server, at `/sync` on the page's own host
// (Vite passes it on to the server, see vite.config.ts). Changes are committed here first and
// sent when the server can be reached, so the app works the same offline.
import { schema } from "@knowledge-os/lake/Schema"
import { makeWorker } from "@livestore/adapter-web/worker"
import { makeWsSync } from "@livestore/sync-cf/client"

makeWorker({
  schema,
  sync: {
    backend: makeWsSync({ url: `${self.location.origin.replace(/^http/, "ws")}/sync` }),
    // When the server's history is replaced, LiveStore would otherwise delete this browser's
    // copy, with the changes it hasn't sent yet. Stopping keeps them.
    onBackendIdMismatch: "shutdown"
  }
})
