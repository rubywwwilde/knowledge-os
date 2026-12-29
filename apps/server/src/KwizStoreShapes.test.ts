// The backup names the shape of every store it copies (KwizBackup.py, SCHEMAS). An update takes its snapshot by the names of the build
// that is installed and is checked by those of the build that comes; a rollback and a restore read copies of either. So a store must have
// the named shape however it came to be: made by this code, or made by the published build and opened by this code.
// `fixtures/published-stores.json` holds the empty stores of the published build, statement by statement.
import * as NodeCrypto from "@effect/platform-node/NodeCrypto"
import * as NodeServices from "@effect/platform-node/NodeServices"
import { assert, describe, it } from "@effect/vitest"
import { Effect, Layer } from "effect"
import { execFileSync } from "node:child_process"
import * as fs from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { fileURLToPath } from "node:url"
import published from "./fixtures/published-stores.json" with { type: "json" }
import { SyncHistory } from "./SyncHistory.ts"
import { makeUploadNames } from "./UploadNames.ts"
import { WatchedFiles } from "./WatchedFiles.ts"

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url))
const python = here("../../mdfy-pipeline/.venv/bin/python")
const run = (code: string, ...args: ReadonlyArray<string>) => execFileSync(python, ["-IB", "-c", code, ...args], { encoding: "utf8" })

// Each store opened by the code that owns it, and used as far as it takes to make one that is not there.
const owners: Record<keyof typeof published.stores, (dir: string, file: string) => Promise<unknown> | unknown> = {
  "sync.sqlite": (_, file) =>
    Effect.runPromise(SyncHistory.use((history) => history.backendId("store")).pipe(
      Effect.provide(SyncHistory.layerChecked(file).pipe(Layer.provide([NodeCrypto.layer, NodeServices.layer])))
    )),
  "upload-names.sqlite": async (_, file) => {
    const names = makeUploadNames(file, { currentName: () => undefined })
    await names.whenRead
    names.remember("file", "invented.txt")
    names.write("file")
    names.close()
  },
  "watched-files.sqlite": (_, file) =>
    Effect.runPromise(WatchedFiles.use((files) => files.inFolder("folder")).pipe(Effect.provide(WatchedFiles.layer(file)))),
  "door.sqlite3": (dir) =>
    run("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from memory_os.door_store import DoorStore; DoorStore(Path(sys.argv[2])).close()",
      here("../../mdfy-pipeline/src"), dir),
  "graph.sqlite": (dir) =>
    run("import sys; sys.path.insert(0, sys.argv[1]); from kos_graph.store import Store; Store.open(sys.argv[2], write=True).close()",
      here("../../graph/src"), dir)
}

// By the backup's own function and names, never a second copy of them here.
const shapes = (file: string): { named: string; earlier: string | null; found: string } =>
  JSON.parse(run(
    "import importlib.util as u, json, sqlite3, sys; s = u.spec_from_file_location('backup', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); "
      + "print(json.dumps({'named': m.SCHEMAS[sys.argv[3]], 'earlier': m.EARLIER.get(sys.argv[3]), 'found': m.shape(sqlite3.connect(sys.argv[2]))}))",
    here("KwizBackup.py"), file, file.split("/").at(-1)!
  ))

async function inFolder(check: (dir: string) => Promise<void>) {
  const dir = fs.mkdtempSync(join(tmpdir(), "store-shapes-"))
  try {
    await check(dir)
  } finally {
    fs.rmSync(dir, { force: true, recursive: true })
  }
}

describe.skipIf(!fs.existsSync(python))("The shapes the backup names", () => {
  it("are those of every store the backup copies", () => {
    const named = run("import importlib.util as u, sys; s = u.spec_from_file_location('backup', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); print(*sorted(m.SCHEMAS))",
      here("KwizBackup.py")).trim().split(" ")
    assert.deepStrictEqual(Object.keys(owners).sort(), named)
    assert.deepStrictEqual(Object.keys(published.stores).sort(), named)
  })

  for (const [name, open] of Object.entries(owners)) {
    it(`${name}: a store made by this code`, () =>
      inFolder(async (dir) => {
        await open(dir, join(dir, name))
        const { found, named } = shapes(join(dir, name))
        assert.strictEqual(found, named)
      }))

    it(`${name}: a store of the published build, as it is and opened by this code`, () =>
      inFolder(async (dir) => {
        const { statements, shape, version } = published.stores[name as keyof typeof published.stores]
        const file = join(dir, name)
        const db = new DatabaseSync(file)
        for (const statement of statements) db.exec(statement)
        db.exec(`PRAGMA user_version = ${version}`)
        db.close()
        // The fixture is the published store. Where the name moves on, a copy made before the update still has this shape, and the backup
        // takes both. The check after an update takes the new one alone: the server's start brings a store in place to it.
        const before = shapes(file)
        assert.strictEqual(before.found, shape)
        assert.strictEqual(before.found, before.earlier ?? before.named)
        await open(dir, file)
        const after = shapes(file)
        assert.strictEqual(after.found, after.named)
      }))
  }
})
