// The built web app, served by the server itself, so that one address carries the pages,
// sync and MCP. An installed copy works this way (docs/deployment.md): WEB_DIR names the
// build, which `pnpm build` writes to apps/web/dist. In development WEB_DIR stays unset,
// and Vite serves the pages and passes `/sync` on to the server.
//
// Every path that sync and MCP don't take is a file of the build. A path without a file
// extension, such as `/types/…`, is a page of the app: a browser asking for one gets
// index.html, and the app's router shows the page.
//
// Every file goes out with `Cache-Control: no-cache`: the browser keeps it but asks each
// time whether it changed, so after an update every device loads the new version on its
// next reload.
import { Config, Effect, FileSystem, Layer, Option, Path, Schema } from "effect"
import { HttpStaticServer } from "effect/http"
import * as LocalOnly from "./LocalOnly.ts"

export const webDir = Config.option(Config.String("WEB_DIR"))

// The server was told to serve a build that isn't there, most likely because `pnpm build`
// didn't run. It refuses to start rather than answer every page with 404.
export class WebAppNotBuilt extends Schema.TaggedError<WebAppNotBuilt>()("WebAppNotBuilt", {
  message: Schema.String
}) {}

// The pages from `directory`, a build of the web app. Only the owner's devices reach them,
// as with sync and MCP (LocalOnly.ts).
export const layer = (directory: string) =>
  Layer.unwrap(Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path
    const root = path.resolve(directory)
    if (!(yield* fs.exists(path.join(root, "index.html")))) {
      return yield* new WebAppNotBuilt({ message: `${root} holds no index.html. Run pnpm build first.` })
    }
    return HttpStaticServer.layer({ root, spa: true, cacheControl: "no-cache" })
  })).pipe(Layer.provide(LocalOnly.layer))

// The pages from WEB_DIR, or none when it is unset.
export const layerConfig = Layer.unwrap(Effect.map(webDir, Option.match({ onNone: () => Layer.empty, onSome: layer })))
