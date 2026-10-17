// Calls the Knowledge OS HTTP API with the client derived from packages/domain/src/Api.ts.
import { Api } from "@knowledge-os/domain/Api"
import { Effect } from "effect"
import { FetchHttpClient } from "effect/http"
import { HttpApiClient } from "effect/http-api"

export type Client = HttpApiClient.ForApi<typeof Api>

// The outcome of a call. Every error the API returns has a message written for
// people ("The name ... is taken"), so the page shows it as it is.
export type Result<A> =
  | { readonly ok: true; readonly value: A }
  | { readonly ok: false; readonly message: string }

export const callApi = <A, E extends { readonly message: string }>(
  use: (client: Client) => Effect.Effect<A, E>
): Promise<Result<A>> =>
  HttpApiClient.make(Api, { baseUrl: window.location.origin }).pipe(
    Effect.flatMap(use),
    Effect.provide(FetchHttpClient.layer),
    Effect.match({
      onFailure: (error): Result<A> => ({ ok: false, message: error.message }),
      onSuccess: (value): Result<A> => ({ ok: true, value })
    }),
    Effect.runPromise
  )
