// LiveStore's leader worker for this browser: it alone writes the history and the tables to
// the browser's private file system (OPFS), and every tab reads through it. It loads only the
// schema, because a worker can't import code that needs the page.
import { schema } from "@knowledge-os/lake/Schema"
import { makeWorker } from "@livestore/adapter-web/worker"

makeWorker({ schema })
