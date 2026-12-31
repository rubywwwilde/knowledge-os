// The server's log holds no name, path, text or question of a person: ordinary work and failures on the app as the server
// builds it (Workspaces.ts), with one marker in every place where a person gives a name or a text. The pipeline is off, so
// no child is started and no model is asked. The storage of the app stands under a marked folder too.
// @effect-diagnostics anyUnknownInErrorContext:off
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, Context, Effect, Exit, Layer, Scope } from "effect"
import { HttpServer } from "effect/http"
import { chmodSync, cpSync, mkdirSync, mkdtempSync, realpathSync, renameSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { format } from "node:util"
import { afterEach, beforeEach, vi } from "vitest"
import * as Workspaces from "./Workspaces.ts"

vi.setConfig({ testTimeout: 90_000 })

const serving: Layer.Layer<HttpServer.HttpServer, unknown, NodeServices.NodeServices> = Workspaces.serve(
  Workspaces.app, NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 })
)
const marker = "Marker-Kobyz"

let root: string
let logged: string
let close: (() => Promise<void>) | undefined
beforeEach(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), "server-log-")))
  logged = ""
  for (const stream of [process.stderr, process.stdout]) {
    vi.spyOn(stream, "write").mockImplementation((chunk: string | Uint8Array) => { logged += String(chunk); return true })
  }
  for (const method of ["log", "info", "warn", "error"] as const) {
    vi.spyOn(console, method).mockImplementation((...parts) => { logged += format(...parts) + "\n" })
  }
})
afterEach(async () => {
  await close?.()
  close = undefined
  vi.restoreAllMocks()
  rmSync(root, { recursive: true, force: true })
})

const started = async () => {
  const scope = await Effect.runPromise(Scope.make())
  close = () => Effect.runPromise(Scope.close(scope, Exit.void))
  const config = ConfigProvider.layer(ConfigProvider.fromUnknown({
    DATA_DIR: join(root, `${marker}-app`, "data"), SEARCH_DISABLED: "true", PIPELINE_DISABLED: "true"
  }))
  const context = await Effect.runPromise(
    Layer.buildWithScope(serving.pipe(Layer.provide(Layer.mergeAll(NodeServices.layer, config))), scope)
  )
  const { address } = Context.get(context, HttpServer.HttpServer)
  const origin = `http://127.0.0.1:${new URL(HttpServer.formatAddress(address)).port}`
  const sent = (path: string, body?: unknown, headers: Record<string, string> = {}) =>
    fetch(origin + path, body === undefined ? { headers } : {
      method: "POST", headers: { "content-type": "application/json", accept: "application/json, text/event-stream", ...headers },
      body: typeof body === "string" ? body : JSON.stringify(body)
    })
  return sent
}

describe("the server's log", () => {
  it.skipIf(process.getuid?.() === 0)("names no file, folder, library, text or path of a person", async () => {
    const watched = join(root, `${marker}-folder`)
    mkdirSync(join(watched, `${marker}-inside`), { recursive: true })
    writeFileSync(join(watched, `${marker}.md`), `text ${marker}`)
    writeFileSync(join(watched, `${marker}-refused.md`), "not for the server")
    chmodSync(join(watched, `${marker}-refused.md`), 0o000)
    symlinkSync(join(root, "nowhere"), join(watched, `${marker}-link.md`))

    const sent = await started()
    assert.strictEqual((await sent("/folders", { path: watched })).status, 200)
    await vi.waitFor(() => {
      assert.match(logged, /The server isn't allowed to read it\./)
    }, { timeout: 30_000, interval: 200 })
    // A folder that isn't there. (A file still being written, and one from a wrong clock: FolderWatch.test.ts.)
    assert.strictEqual((await sent("/folders", { path: join(watched, "none") })).status, 400)
    // An upload, a second library, and texts typed as an address, a question and a body.
    await sent(`/files?name=${marker}.txt`, `text ${marker}`)
    await sent("/workspaces", { name: marker })
    for (const path of [`/${marker}`, `/notes/${marker}`, `/content/${marker}`, `/w/${marker}/files`, `/folders/browse?path=/${marker}`, `/graph/inbox/entries/${marker}`,
      `/operations/copies/${marker}`, `/operations/restore/${marker}`, `/operations/update/${marker}`]) {
      await (await sent(path)).text()
    }
    for (const path of ["/operations/copies/disk", "/operations/restore/look"]) await sent(path, { uuid: marker, copy: marker })
    await sent("/notes/search", { query: marker })
    await sent("/folders", `{ "path": "${marker}`)
    // The folder moved to another disk, so to say, and said to be the same one.
    const moved = join(root, `${marker}-disk`, `${marker}-folder`)
    cpSync(join(watched, `${marker}.md`), join(moved, `${marker}.md`))
    renameSync(watched, `${watched}-gone`)
    const question = await sent("/folders", { path: moved })
    assert.strictEqual(question.status, 409)
    const { away } = await question.json() as { readonly away: ReadonlyArray<{ readonly folderId: string }> }
    assert.strictEqual((await sent("/folders", { path: moved, sameAs: away[0]!.folderId })).status, 200)
    // The list of folders damaged, and then without the folder: whoever asks is told where it lies and which folder it lacks,
    // the log has the reason without either.
    const list = join(root, `${marker}-app`, "data", "watched-folders.json")
    const other = join(root, `${marker}-other`)
    mkdirSync(other)
    for (const [text, answered, told] of [[marker, list, /watched-folders\.json, can't be read\./], [`{ "folders": [] }`, `"${marker}-folder" (`, /doesn't name [0-9a-f-]{36},/]] as const) {
      writeFileSync(list, text)
      const answer = await sent("/folders", { path: other })
      const { message } = await answer.json() as { readonly message: string }
      assert.strictEqual(answer.status, 500)
      assert.include(message, answered)
      assert.match(logged, told)
    }
    await close?.()
    close = undefined

    const told = logged.split("\n").filter((line) => line.toLowerCase().replace("_", "-").includes(marker.toLowerCase()) || line.includes(root))
    assert.deepStrictEqual(told, [])
    assert.match(logged, /http\.url[^\n]*\/w\/\*\/files/)
    assert.match(logged, /FOLDER_REBOUND/)
    assert.match(logged, /not read: The server isn't allowed to read it\. \{\s+workspace: 'default',\s+folder_id: '[0-9a-f-]{36}'/)
  })
})
