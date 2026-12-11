// The LiveStore store that holds the Lake on this device, as LiveStore gives it. Internal: its
// `commit` takes any event, so outside this package only tests reach it (testing.ts). Apps get
// the store's reads, client documents and lifecycle through LakeStore.ts, and change the Lake
// through the operations.
import type { LiveStoreSchema, Store as LiveStore } from "@livestore/livestore"
import { Context } from "effect"

// The schema can be wider than the Lake's: the web app adds its client documents (Schema.ts,
// `makeLakeSchema`). The Lake's own code only touches the Lake's tables and events.
export class Store extends Context.Service<Store, LiveStore<LiveStoreSchema>>()("knowledge-os/lake/Store") {}

// Whether the store has stopped, or begun to: LakeStore.ts makes it from the store's own shutdown
// and its reason to stop, so a commit can tell that the store will never apply or save it.
export class StoreStopped extends Context.Service<StoreStopped, {
  readonly isStopped: () => boolean
}>()("knowledge-os/lake/StoreStopped") {}
