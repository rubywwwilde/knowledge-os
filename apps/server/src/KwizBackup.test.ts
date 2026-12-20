import { assert, describe, it } from "@effect/vitest"
import { spawnSync } from "node:child_process"
import * as fs from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { recovering, unmarked, type Profile } from "./KwizProfile.ts"
import { lockStores } from "./KwizSetup.ts"

const python = fileURLToPath(new URL("../../mdfy-pipeline/.venv/bin/python", import.meta.url))
const script = fileURLToPath(new URL("KwizBackup.py", import.meta.url))

function withProfile(check: (profile: Profile) => void) {
  const dir = fs.mkdtempSync(join(tmpdir(), "backup-"))
  try {
    const stores = (prefix: string) => {
      const make = (name: string) => {
        const root = join(dir, prefix + name)
        fs.mkdirSync(root)
        return root
      }
      return { data: make("data"), graph: make("graph"), blob: make("blob") }
    }
    check({
      ...stores("app"), pilot: stores("pilot"), version: 1,
      owner: { name: "Synthetic", aliases: [] },
      inputs: [join(dir, "in")], outputs: [join(dir, "out")], backups: [join(dir, "backup")]
    })
  } finally {
    fs.rmSync(dir, { force: true, recursive: true })
  }
}

describe("Stopped restore", () => {
  it("an ordinary launch refuses even the first interrupted step", () => {
    withProfile(({ data, graph, blob }) => {
      fs.writeFileSync(join(data, recovering), "")
      assert.throws(() => unmarked(data, {}))
      assert.throws(() => unmarked(blob, { GRAPH_DATA_DIR: data }))
      assert.throws(() => unmarked(graph, { BLOB_DIR: data }))
    })
  })

  it.skipIf(!fs.existsSync(python))("holds all three stores without creating files", () => {
    withProfile((profile) => {
      const close = lockStores(profile)
      try {
        for (const key of ["data", "blob", "graph"] as const) {
          assert.throws(() => lockStores({ ...profile, ...profile.pilot, [key]: profile[key] }))
          assert.deepEqual(fs.readdirSync(profile[key]), [])
        }
      } finally {
        close()
      }
      lockStores(profile)()
    })
  })

  it.skipIf(!fs.existsSync(python))("rejects a path instead of an ID without echoing arguments", () => {
    const result = spawnSync(python, ["-IB", script, "restore", "0", "../private", "0".repeat(64), "1"], { env: {}, encoding: "utf8" })
    assert.equal(result.status, 1)
    assert.notInclude(result.stdout + result.stderr, "private")
    assert.equal(JSON.parse(result.stdout).block, "KWIZ_RESTORE")
    assert.equal(JSON.parse(result.stdout).outcome, "refused")
  })
})
