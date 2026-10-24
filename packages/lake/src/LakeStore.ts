// The LiveStore store that holds the Knowledge Lake on this device.
// The package index of @effect/opentelemetry pulls in the Node SDK and its
// optional peers. Only the tracer service is needed here.
import * as OtelTracer from "@effect/opentelemetry/OtelTracer"
import type { Adapter } from "@livestore/livestore"
import { Store } from "@livestore/livestore/effect"
import { trace } from "@opentelemetry/api"
import { Effect, Layer } from "effect"
import { zero } from "./Hlc.ts"
import { events, type Meta, objects, schema } from "./Schema.ts"
import { systemRelationClasses, systemRelations, systemTypes, SystemTypeId } from "./SystemObjects.ts"

// One store, so one history, for the whole Lake. There are no spaces yet.
// A constant, not a subclass: the layer LiveStore builds provides the tag
// itself, and a subclass would be a different service the layer doesn't give.
export const LakeStore = Store.Tag(schema, "lake")
export type LakeStore = typeof LakeStore

// Every device stamps the built-in objects the same way, so their creation
// events are the same everywhere and lose to any real change. They come from no
// channel a person or an agent uses, so the channel says "system".
const systemMeta: Meta = { at: zero, channel: "system", client: null }

// Every device creates the built-in objects it doesn't have yet when its store
// boots, before it has synced: the system types, then the relation classes
// *fields* and *expected types* with their properties, then the built-in
// relations between them. Two devices that both create one end up with one
// object, because creating an object that exists changes nothing. Checking each
// one, not only `#object`, also brings a built-in object added in a later
// version into a store made before it.
const createSystemObjects = (store: LakeStore["Service"]["store"]) =>
  Effect.sync(() => {
    const missing = (id: string) => store.query(objects.where({ id }).first()) === undefined
    const created = [
      ...systemTypes.filter((type) => missing(type.id))
        .map((type) => events.objectCreated({ ...type, typeId: SystemTypeId.type, ...systemMeta })),
      ...systemRelationClasses.filter((relationClass) => missing(relationClass.id))
        .map((relationClass) => events.objectCreated({ ...relationClass, typeId: SystemTypeId.relationClass, ...systemMeta })),
      ...systemRelations.filter((relation) => missing(relation.id))
        .map((relation) => events.objectCreated({ ...relation, ...systemMeta }))
    ]
    if (created.length > 0) store.commit(...created)
  })

// LiveStore hangs its spans on an OpenTelemetry tracer. None is registered, so
// this is the API's no-op tracer until Knowledge OS exports traces.
const NoTracer = Layer.succeed(OtelTracer.OtelTracer, trace.getTracer("knowledge-os"))

export interface Options {
  // Runs the updates LiveStore sends its subscribers after a commit, so a UI
  // framework can coalesce them into one render. Solid passes its `batch`.
  readonly batchUpdates?: ((run: () => void) => void) | undefined
}

// The store on `adapter`. The server passes a file system adapter, the web
// app a browser one, tests an in-memory one.
export const layer = (adapter: Adapter, options: Options = {}) =>
  LakeStore.layer({
    adapter,
    boot: createSystemObjects,
    // Devtools would start a Vite server.
    disableDevtools: true,
    batchUpdates: options.batchUpdates ?? ((run) => run())
  }).pipe(Layer.provide(NoTracer))
