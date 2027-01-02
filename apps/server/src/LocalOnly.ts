// Only the owner's devices may use the server. Until the owner turns access keys on
// (Access.ts), this is all that keeps others out, and with them it stays the first check. By default
// that means this machine alone: listening on 127.0.0.1 keeps other machines out, but a web
// page open in a browser on this machine can still send requests here, in two ways:
//
// - Cross-site: the page sends a request to 127.0.0.1. The browser marks it with the
//   page's origin in the `Origin` header.
// - DNS rebinding: the page's own domain is pointed at 127.0.0.1, so to the browser the
//   request is same-origin and may carry no `Origin` at all. The `Host` header still
//   names that domain.
//
// So every route checks both: `Host` must be an allowed name, and `Origin`, when there is
// one, must be a page on an allowed name. The web app passes, because Vite's proxy keeps
// the browser's `localhost:5173` in both. Claude Code passes: it sends no `Origin`.
//
// ALLOWED_HOST adds one more name, the address under which the owner's other devices reach
// this machine, such as its Tailscale Serve name (docs/development.md, "Other devices").
// Without access keys, whoever can reach that name can read and change everything, so it must
// be one that only the owner's devices can reach.
import { Config, Effect } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"

const loopbackNames = ["localhost", "127.0.0.1", "[::1]"]

// The extra host name, or the empty string for none.
export const allowedHost = Config.String("ALLOWED_HOST").pipe(Config.withDefault(""))

// `headers` as the server gets them, names in lower case. `extraHost` is ALLOWED_HOST.
export const isAllowedRequest = (
  headers: Readonly<Record<string, string | undefined>>,
  extraHost = ""
): boolean => {
  const names = new Set(extraHost === "" ? loopbackNames : [...loopbackNames, extraHost.toLowerCase()])
  const isAllowedUrl = (url: string) => URL.canParse(url) && names.has(new URL(url).hostname)
  const host = headers["host"]
  const origin = headers["origin"]
  return host !== undefined && isAllowedUrl(`http://${host}`) && (origin === undefined || isAllowedUrl(origin))
}

export const forbidden = HttpServerResponse.text("Knowledge OS answers only requests from pages and programs on this machine.", {
  status: 403
})

// Route middleware: provide it to the routes it guards.
export const layer = HttpRouter.middleware(Effect.gen(function*() {
  const extraHost = yield* allowedHost
  return (handler) =>
    Effect.flatMap(
      HttpServerRequest.HttpServerRequest,
      (request) => isAllowedRequest(request.headers, extraHost) ? handler : Effect.succeed(forbidden)
    )
})).layer

/** Narrower than `layer`: the owner's other devices (ALLOWED_HOST) are refused too. An update or a restore asks for somebody at this Mac, and so do
 * the access keys (Access.ts). */
export const ThisMacOnly = HttpRouter.middleware(Effect.succeed((handler) =>
  Effect.flatMap(HttpServerRequest.HttpServerRequest, (request) => isAllowedRequest(request.headers) ? handler : Effect.succeed(forbidden))
)).layer
