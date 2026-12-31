// The graph run, the inbox and the watched folders as the MCP endpoint's tests see them when nothing is going on: no run, no module, no folder. The inbox tools are
// tested against a stub of the module's MCP server in McpInbox.test.ts.
import { Effect, Layer } from "effect"
import { FolderWatches } from "./FolderWatches.ts"
import { GraphInbox, GraphInboxRefused } from "./GraphInbox.ts"
import { GraphRun } from "./GraphRun.ts"

export const idleGraph = Layer.mergeAll(
  Layer.mock(GraphRun)({ status: Effect.succeed({ available: false, reason: "module_missing" }) }),
  Layer.mock(GraphInbox)({ call: () => Effect.fail(new GraphInboxRefused({ reason: "module_missing" })) }),
  Layer.mock(FolderWatches)({ states: Effect.succeed([]) })
)
