import { assert, describe, it } from "@effect/vitest"
import * as fs from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { fileURLToPath } from "node:url"
import { afterEach, beforeEach, vi } from "vitest"
import { conversion } from "./KwizConversion.ts"
import { disabledPipelineProcess } from "./PipelineProcess.ts"
import { ItemHistory } from "./PipelineResult.ts"
import { assertKwizOffline, checkStoragePaths, readProfile, recordName, stampName, unmarked } from "./KwizProfile.ts"

const offline = { PIPELINE_DISABLED: "true", SEARCH_DISABLED: "true" }
let root: string
beforeEach(() => {
  root = fs.mkdtempSync(join(fs.realpathSync(tmpdir()), "profile-"))
})
afterEach(() => fs.rmSync(root, { recursive: true, force: true }))

function fixture() {
  const dir = (name: string) => {
    const path = join(root, name)
    fs.mkdirSync(path)
    return path
  }
  const data = dir("data"), blob = dir("blobs"), graph = dir("graph"), input = dir("input")
  const pilot = { data: dir("old"), graph: dir("index"), blob: dir("storage") }
  const profile = {
    version: 1, data, blob, graph, owner: { name: "Synthetic", aliases: [] },
    inputs: [input], backups: [dir("copy")], outputs: [dir("output")], pilot
  }
  const env = { ...offline, KWIZ_PROFILE: join(root, "inventory.json"), DATA_DIR: data, GRAPH_DATA_DIR: graph, BLOB_DIR: blob }
  const save = (value: unknown) => fs.writeFileSync(env.KWIZ_PROFILE, JSON.stringify(value), { mode: 0o600 })
  save(profile)
  return { env, input, profile, save }
}

describe("Private intake", () => {
  it("requires literal disable settings and no exposed host or diagnostics", () => {
    assertKwizOffline(offline)
    for (const override of [{ PIPELINE_DISABLED: "1" }, { SEARCH_DISABLED: "TRUE" }, { ALLOWED_HOST: "example.com" },
      { MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS: "1" }]) {
      assert.throws(() => assertKwizOffline({ ...offline, ...override }))
    }
  })
  it("rejects missing settings, alias paths and nested or overlapping roots", () => {
    const { env, input, profile, save } = fixture()
    assert.throws(() => readProfile({ ...env, DATA_DIR: "" }))
    assert.throws(() => readProfile({ ...env, WEB_DIR: input }))
    const link = join(root, "alias")
    fs.symlinkSync(input, link)
    for (const inputs of [[], [profile.blob], [root], [link], [input + "/../input"], [input, input]]) {
      save({ ...profile, inputs })
      assert.throws(() => readProfile(env))
    }
  })
  it("rejects active configuration and second workspaces", () => {
    const { env, profile } = fixture()
    const file = join(profile.data, "models.toml")
    fs.writeFileSync(file, 'version = 1\n[instance]\nlayer = "synthetic"\n')
    readProfile(env)
    fs.appendFileSync(file, "[jobs]\n")
    assert.throws(() => readProfile(env))
    fs.unlinkSync(file)
    fs.writeFileSync(join(profile.data, "workspaces.json"), "{}")
    assert.throws(() => readProfile(env))
  })
  it("checks the exact input and its identity anew and recovers on return", () => {
    const { env, input, profile } = fixture()
    const { check } = readProfile(env)
    assert.isUndefined(check(input))
    assert.equal(check(input + "/"), "profile_conflict")
    fs.renameSync(input, input + "-held")
    assert.equal(check(input), "profile_lookup_failed")
    fs.mkdirSync(input)
    assert.equal(check(input), "profile_conflict")
    fs.rmdirSync(input)
    fs.symlinkSync(profile.pilot.data, input)
    assert.equal(check(input), "profile_conflict")
    fs.unlinkSync(input)
    fs.renameSync(input + "-held", input)
    assert.isUndefined(check(input))
  })
  it("refuses a stamp without its profile and a redirect at a cleanup path", () => {
    const { env, profile } = fixture()
    unmarked(profile.data, env)
    fs.writeFileSync(join(profile.graph, stampName), "claimed")
    assert.throws(() => unmarked(profile.data, env))
    fs.symlinkSync(profile.pilot.blob, join(profile.blob, "incoming"))
    assert.throws(() => checkStoragePaths(readProfile(env).profile))
  })
})

describe("Private conversion", () => {
  it("requires an explicit matching launch and ignores unrelated launcher settings", () => {
    const { env } = fixture()
    const active = { ...env, KWIZ_CONVERSION: "text", PIPELINE_DISABLED: "false" }
    readProfile({ ...active, HTTPS_PROXY: "ignored", UV_INDEX_URL: "ignored" })
    for (const override of [{ KWIZ_CONVERSION: "" }, { KWIZ_CONVERSION: "all" }, { KWIZ_PROFILE: "" },
      { PIPELINE_DISABLED: "true" }, { SEARCH_DISABLED: "false" }, { MEMORY_OS_DOOR_TOKEN: "override" },
      { ALLOWED_HOST: "example.invalid" }, { KOS_MODELS_CONFIG: "override" }, { MEMORY_OS_WHISPER_MODEL: "override" }]) {
      assert.throws(() => readProfile({ ...active, ...override }))
    }
  })

  function prepared() {
    const { profile } = readProfile(fixture().env)
    for (const dir of [profile.data, profile.graph, profile.blob]) fs.writeFileSync(join(dir, stampName), "stamp")
    fs.writeFileSync(join(profile.data, recordName), "record")
    const launch = (enabled = true) => conversion(profile, "setup", enabled, () => {})
    const dir = join(profile.data, "mdfy-pipeline")
    return { launch, dir, data: profile.data, db: join(dir, "door.sqlite3") }
  }

  it("resumes the pre-migration step but refuses a database without a recorded identity", () => {
    const { launch, db, dir } = prepared()
    assert.isUndefined(launch(false))
    assert.isFalse(fs.existsSync(dir))
    const plan = launch()!
    assert.equal(fs.statSync(plan.config).mode & 0o777, 0o600)
    assert.equal(plan.hash, launch()!.hash)
    assert.throws(() => plan.verify("serve"))
    plan.verify("migrate")
    fs.writeFileSync(db, "new")
    assert.throws(() => launch())
    plan.verify("migrated")
    launch()!.verify("serve")
    assert.isUndefined(launch(false))
    assert.equal(fs.readFileSync(db, "utf8"), "new")
  })

  const module = fileURLToPath(new URL("../../mdfy-pipeline/", import.meta.url))
  it.skipIf(!fs.existsSync(join(module, ".venv/bin/python")))("still knows the store of an earlier release after a paused start brought it to this one's schema", async () => {
    const { launch, data, db } = prepared()
    const plan = launch()!
    const store = new DatabaseSync(db, { enableForeignKeyConstraints: false })
    store.exec(fs.readFileSync(join(module, "tests/fixtures/door-schema-10.sql"), "utf8"))
    store.close()
    plan.verify("migrated")
    assert.isUndefined(launch(false))
    const said: Array<string> = []
    const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk) => said.push(String(chunk)) > 0)
    const paused = disabledPipelineProcess(undefined, { dataDir: data })
    for (let n = 0; n < 400 && !said.some((line) => /"block":"MIGRAT(ED|E_EXIT)"/.test(line)); n += 1) {
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
    await paused.close()
    spy.mockRestore()
    const now = new DatabaseSync(db, { readOnly: true })
    assert.equal(now.prepare("PRAGMA user_version").get()?.user_version, 11)
    now.close()
    assert.isUndefined(launch(false))
    launch()!.verify("serve")
  }, 30_000)

  it("rejects orphaned workers, changed bindings, SQLite links and same-byte substitutions", () => {
    const { launch, dir, data, db } = prepared()
    fs.mkdirSync(dir)
    assert.throws(() => launch())
    fs.rmdirSync(dir)
    const plan = launch()!
    fs.writeFileSync(db, "new")
    plan.verify("migrated")
    const binding = join(data, ".kwiz-conversion.json")
    fs.renameSync(binding, binding + ".saved")
    assert.throws(() => launch(false))
    fs.renameSync(binding + ".saved", binding)
    for (const entry of [db + "-shm", db + "-journal", db + "-wal", join(dir, "other")]) {
      fs.symlinkSync(db, entry)
      assert.throws(() => plan.verify("check"))
      assert.throws(() => launch(false))
      fs.unlinkSync(entry)
    }
    for (const entry of [plan.config, db]) {
      fs.renameSync(entry, entry + ".saved")
      assert.throws(() => launch())
      fs.copyFileSync(entry + ".saved", entry)
      assert.throws(() => plan.verify("check"))
      assert.throws(() => launch())
      fs.renameSync(entry + ".saved", entry)
    }
    fs.appendFileSync(plan.config, "\n")
    assert.throws(() => plan.verify("serve"))
  })

  it("proves the waiting epoch, including the acknowledged receipt or a reconciled received event", () => {
    const item_id = "item"
    const receipt = { kind: "media" as const, item_id, event: 1, epoch: 0 }
    for (const source of [receipt, undefined]) {
      const history = new ItemHistory(item_id, undefined, source)
      assert.throws(() => history.verifyWaiting(0))
      history.append({ items: [{ item_id, seq: 1, change: "received" }], next_event: 1, more_items: false })
      history.verifyWaiting(0)
      assert.throws(() => history.verifyWaiting(2))
      history.append({ items: [{ item_id, seq: 2, change: "step_started", epoch: 0, unit: "attempt", step: "convert" }],
        next_event: 2, more_items: false })
      assert.throws(() => history.verifyWaiting(0))
    }
    const mismatch = new ItemHistory(item_id, undefined, { ...receipt, event: 2 })
    mismatch.append({ items: [{ item_id, seq: 1, change: "received" }], next_event: 1, more_items: false })
    assert.throws(() => mismatch.verifyWaiting(0))
  })
})
