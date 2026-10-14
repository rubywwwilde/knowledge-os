import { assert, layer } from "@effect/vitest"
import { Api } from "@knowledge-os/domain/Api"
import { Effect, Layer } from "effect"
import { HttpServer } from "effect/http"
import { HttpApiTest } from "effect/http-api"
import { SystemHandlers } from "./Http.ts"

layer(Layer.mergeAll(SystemHandlers, HttpServer.layerServices))("system API", (it) => {
  it.effect("health answers with no content", () =>
    Effect.gen(function*() {
      const client = yield* HttpApiTest.groups(Api, ["system"])
      const result = yield* client.health()
      assert.isUndefined(result)
    }))
})
