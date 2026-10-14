import { Api } from "@knowledge-os/domain/Api"
import { Effect } from "effect"
import { FetchHttpClient } from "effect/http"
import { HttpApiClient } from "effect/http-api"
import { createResource } from "solid-js"

const serverStatus = Effect.gen(function*() {
  const client = yield* HttpApiClient.make(Api, { baseUrl: window.location.origin })
  yield* client.health()
}).pipe(
  Effect.provide(FetchHttpClient.layer),
  Effect.match({
    onFailure: () => "unreachable",
    onSuccess: () => "ok"
  })
)

export function App() {
  const [status] = createResource(() => Effect.runPromise(serverStatus))
  return (
    <main>
      <h1>Knowledge OS</h1>
      <p>Server: {status() ?? "checking…"}</p>
    </main>
  )
}
