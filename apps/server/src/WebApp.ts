// The built web app, served by the server itself, so that one address carries the pages,
// sync and MCP. An installed copy works this way (docs/deployment.md): WEB_DIR names the
// build, which `pnpm build` writes to apps/web/dist. In development WEB_DIR stays unset,
// and Vite serves the pages and passes the server's own paths on to it: `/sync`, `/mcp`,
// `/content`, `/folders`, `/files`, `/processing`, `/notes`, `/graph` and `/access` (apps/web/vite.config.ts).
//
// Every path that the server's other routes don't take is looked up in the build. A missing path
// without a file extension, such as `/types/…`, is a page of the app: a request that accepts
// HTML, as a browser's does, gets index.html, and the app's router shows the page. Anything
// else missing gets 404.
//
// WEB_DIR must be a plain Vite build, written by `pnpm build`. Whoever reaches the server can
// read every file in it, and the server follows symbolic links, so a link in the build could
// expose files outside it.
//
// Every file goes out with `Cache-Control: no-cache`: the browser keeps it but asks each
// time whether it changed, so after an update every device loads the new version on its
// next reload.
//
// While access keys are on, the same files come from `pages` to whoever has no key (Workspaces.ts):
// a person signs in there. It knows the build and none of the server's routes.
import { NodeHttpServer } from "@effect/platform-node"
import { Config, Effect, FileSystem, Layer, Option, Path, Schema } from "effect"
import { HttpStaticServer } from "effect/http"
import * as LocalOnly from "./LocalOnly.ts"

export const webDir = Config.option(Config.String("WEB_DIR"))

// The server was told to serve a build that isn't there, most likely because `pnpm build`
// didn't run. It refuses to start rather than answer every page with 404.
export class WebAppNotBuilt extends Schema.TaggedError<WebAppNotBuilt>()("WebAppNotBuilt", {
  message: Schema.String
}) {}

const options = (directory: string) => ({ root: directory, spa: true, cacheControl: "no-cache" })

// The files of the build in `directory` and the page for its other addresses, outside any router.
// It fails for what the build doesn't have.
export const pages = (directory: string) =>
  HttpStaticServer.make(options(directory)).pipe(Effect.provide(NodeHttpServer.layerHttpServices))

// The pages from `directory`, a build of the web app. Only the owner's devices reach them,
// as with sync and MCP (LocalOnly.ts).
export const layer = (directory: string) =>
  Layer.unwrap(Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path
    const root = path.resolve(directory)
    const index = yield* fs.stat(path.join(root, "index.html")).pipe(
      Effect.catchReason("PlatformError", "NotFound", () => Effect.succeed(undefined))
    )
    if (index?.type !== "File") {
      return yield* new WebAppNotBuilt({ message: `${root} holds no index.html file. Run pnpm build first.` })
    }
    return HttpStaticServer.layer(options(root))
  })).pipe(Layer.provide(LocalOnly.layer))

// The pages from WEB_DIR, or none when it is unset.
export const layerConfig = Layer.unwrap(Effect.map(webDir, Option.match({ onNone: () => Layer.empty, onSome: layer })))
