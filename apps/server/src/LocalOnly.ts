// Only this machine may use the server; there is no authentication yet. Listening on
// 127.0.0.1 keeps other machines out, but a web page open in a browser on this machine
// can still send requests here, in two ways:
//
// - Cross-site: the page sends a request to 127.0.0.1. The browser marks it with the
//   page's origin in the `Origin` header.
// - DNS rebinding: the page's own domain is pointed at 127.0.0.1, so to the browser the
//   request is same-origin and may carry no `Origin` at all. The `Host` header still
//   names that domain.
//
// So every route checks both: `Host` must be a loopback name, and `Origin`, when there is
// one, must be a page on a loopback name. The web app passes, because Vite's proxy keeps
// the browser's `localhost:5173` in both. Claude Code passes: it sends no `Origin`.
import { Effect } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"

const loopbackNames = new Set(["localhost", "127.0.0.1", "[::1]"])

const isLoopbackUrl = (url: string): boolean => URL.canParse(url) && loopbackNames.has(new URL(url).hostname)

// `headers` as the server gets them, names in lower case.
export const isLocalRequest = (headers: Readonly<Record<string, string | undefined>>): boolean => {
  const host = headers["host"]
  const origin = headers["origin"]
  return host !== undefined && isLoopbackUrl(`http://${host}`) && (origin === undefined || isLoopbackUrl(origin))
}

const forbidden = HttpServerResponse.text("Knowledge OS answers only requests from pages and programs on this machine.", {
  status: 403
})

// Route middleware: provide it to the routes it guards.
export const layer = HttpRouter.middleware((handler) =>
  Effect.flatMap(
    HttpServerRequest.HttpServerRequest,
    (request) => isLocalRequest(request.headers) ? handler : Effect.succeed(forbidden)
  )
).layer
