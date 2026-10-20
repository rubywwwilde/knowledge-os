// Calls the Knowledge OS HTTP API with the client derived from packages/domain/src/Api.ts.
import { Api } from "@knowledge-os/domain/Api"
import { Effect } from "effect"
import { FetchHttpClient, HttpClientError } from "effect/http"
import { HttpApiClient } from "effect/http-api"

export type Client = HttpApiClient.ForApi<typeof Api>

// The outcome of a call. Every error the API returns has a message written for
// people ("The name ... is taken"), so the page shows it as it is. When the server
// didn't answer, the message says so instead of describing the failed request.
export type Result<A> =
  | { readonly ok: true; readonly value: A }
  | { readonly ok: false; readonly message: string }

const unreachableMessage = "Can't reach the server. Is it running?"

// A proxy answers 502, 503 or 504 when the server behind it doesn't; in development
// that proxy is Vite, which forwards `/api` (see vite.config.ts). Without a proxy the
// request itself fails, which is a transport error.
const gatewayStatuses: ReadonlySet<number> = new Set([502, 503, 504])

const serverDidNotAnswer = (error: unknown): boolean =>
  HttpClientError.isHttpClientError(error) &&
  (error.reason._tag === "TransportError" ||
    (error.response !== undefined && gatewayStatuses.has(error.response.status)))

export const callApi = <A, E extends { readonly message: string }>(
  use: (client: Client) => Effect.Effect<A, E>
): Promise<Result<A>> =>
  HttpApiClient.make(Api, { baseUrl: window.location.origin }).pipe(
    Effect.flatMap(use),
    Effect.provide(FetchHttpClient.layer),
    Effect.match({
      onFailure: (error): Result<A> => ({
        ok: false,
        message: serverDidNotAnswer(error) ? unreachableMessage : error.message
      }),
      onSuccess: (value): Result<A> => ({ ok: true, value })
    }),
    Effect.runPromise
  )
