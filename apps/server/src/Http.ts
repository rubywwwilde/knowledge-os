import { Api } from "@knowledge-os/domain/Api"
import { Effect, Layer } from "effect"
import { HttpApiBuilder } from "effect/http-api"
import { Caller } from "./Caller.ts"
import { Lake } from "./Lake.ts"
import * as LocalOnly from "./LocalOnly.ts"

export const SystemHandlers = HttpApiBuilder.group(
  Api,
  "system",
  Effect.fn(function*(handlers) {
    return handlers.handleAll({
      health: () => Effect.void
    })
  })
)

// The HTTP API is the web app's channel, `ui`. Any other local program that calls it is
// logged as `ui` too (see "Channel" in docs/glossary.md).
const asWebApp = Effect.provideService(Caller, { channel: "ui", client: null })

export const SchemaHandlers = HttpApiBuilder.group(
  Api,
  "schema",
  Effect.fn(function*(handlers) {
    const lake = yield* Lake
    return handlers.handleAll({
      create_type: ({ payload }) => lake.createType(payload).pipe(asWebApp),
      rename_type: ({ payload }) => lake.renameType(payload).pipe(asWebApp),
      create_property: ({ payload }) => lake.createProperty(payload).pipe(asWebApp),
      rename_property: ({ payload }) => lake.renameProperty(payload).pipe(asWebApp),
      set_property_cardinality: ({ payload }) => lake.setPropertyCardinality(payload).pipe(asWebApp),
      set_reference_target_type: ({ payload }) => lake.setReferenceTargetType(payload).pipe(asWebApp),
      add_option: ({ payload }) => lake.addOption(payload).pipe(asWebApp),
      rename_option: ({ payload }) => lake.renameOption(payload).pipe(asWebApp),
      attach_property: ({ payload }) => lake.attachProperty(payload).pipe(asWebApp),
      detach_property: ({ payload }) => lake.detachProperty(payload).pipe(asWebApp),
      reorder_type_properties: ({ payload }) => lake.reorderTypeProperties(payload).pipe(asWebApp),
      get_schema: () => lake.getSchema
    })
  })
)

// The HTTP routes without the Lake, so tests and main.ts can provide it. Only requests
// from this machine reach them (see LocalOnly.ts).
export const ApiRoutes = HttpApiBuilder.layer(Api).pipe(
  Layer.provide([SystemHandlers, SchemaHandlers, LocalOnly.layer])
)
