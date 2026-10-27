// The schema this browser's Lake runs on: the Lake's own, with the client documents that hold what
// the screen shows (src/screen/tables.ts). The page (runtime.ts) and the leader worker (worker.ts)
// must load the same one.
import { makeLakeSchema } from "@knowledge-os/lake/Schema"
import { screenTables } from "../screen/tables.ts"

export const schema = makeLakeSchema(screenTables)
