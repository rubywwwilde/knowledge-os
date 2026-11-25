// SPEC-032 AC-1 to AC-8 (T-047): a file uploaded in the app is handed to the pipeline, on the running server.
//
//   node scenarios/check_uploads.mjs WORK_DIR
//
// Run from `apps/mdfy-pipeline`, with `uv` on the PATH and the module environment in place. WORK_DIR must not exist.
// No model is configured (no `OPENAI_API_KEY`, no `MEMORY_OS_*`): a text file converts and its description is skipped.
// The driver is its own launcher and its own preload, as `check_pipeline_view.mjs` is. As a launcher it starts
// `node --import <this file> src/main.ts` in `apps/server` several times, one phase each, with the same data
// directory; as a preload (inside the server) a phase uploads invented files through `POST /files`, renames and
// trashes through the MCP tools `rename` and `trash`, reads the view of the pipeline, and writes `WORK_DIR/<phase>.json`.
// The launcher then judges the phases against each server's log and the service's `door.sqlite3` (read-only).
//
//   A  `uv` missing from the PATH (the worker cannot start): uploads, a trash, renames before take-in.
//   B  with `uv`: take-in, more uploads, renames after take-in, duplicates of a watched file's bytes.
//   C  restart: nothing is converted twice.
//   D  new data directory, `uv` missing: one upload renamed.   E  its record deleted, with `uv`.
//
// Nothing of the files' content is printed.
import { spawn } from "node:child_process"
import { createHash } from "node:crypto"
import { subscribe } from "node:diagnostics_channel"
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { setTimeout as sleep } from "node:timers/promises"
import { fileURLToPath } from "node:url"

const here = fileURLToPath(import.meta.url)
const work = process.env.KOS_UP_WORK
const phase = process.env.KOS_UP_PHASE
const sha = (value) => createHash("sha256").update(value).digest("hex")
const contentOf = (bytes) => `sha256:${sha(bytes)}`

const pdf = (text) => {
  const stream = `BT /F1 12 Tf 25 100 Td (${text}) Tj ET`
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
  ]
  let body = "%PDF-1.4\n"
  const offsets = []
  objects.forEach((object, index) => {
    offsets.push(body.length)
    body += `${index + 1} 0 obj\n${object}\nendobj\n`
  })
  const start = body.length
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`
  for (const offset of offsets) body += `${String(offset).padStart(10, "0")} 00000 n \n`
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`
  return Buffer.from(body, "latin1")
}
const png = (text) => Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47]), Buffer.from(`invented picture ${text}`)])
const text = (label) => Buffer.from(`Invented note ${label}.\nThe gauge reads ${label.length} metres.\n`)

// ---------------------------------------------------------------------------------------------------------------------
// The preload: runs inside the server.

if (phase !== undefined) {
  let early
  let driver
  subscribe("knowledge-os.pipeline.driver.early", (message) => { early = message })
  subscribe("knowledge-os.pipeline.driver", (message) => { driver = message })
  const base = `http://127.0.0.1:${process.env.PORT}`
  const until = async (check, label, seconds) => {
    const deadline = Date.now() + seconds * 1000
    while (Date.now() < deadline) {
      const value = await check()
      if (value) return value
      await sleep(250)
    }
    throw new Error(`timed out: ${label}`)
  }
  const logLines = () => readFileSync(process.env.KOS_UP_LOG, "utf8").split("\n").filter((line) => line.startsWith("{")).flatMap((line) => {
    try { return [JSON.parse(line)] } catch { return [] }
  })

  const upload = async (name, bytes) => {
    const response = await fetch(`${base}/files${name === undefined ? "" : `?name=${encodeURIComponent(name)}`}`, {
      method: "POST", headers: { "content-type": "application/octet-stream" }, body: bytes
    })
    if (!response.ok) throw new Error(`upload refused: ${response.status}`)
    return { fileId: (await response.json()).id, contentId: contentOf(bytes), name }
  }

  // The MCP tools `rename` and `trash`, over the server's own endpoint.
  let session
  let nextId = 1
  const rpc = async (message) => {
    const response = await fetch(`${base}/mcp`, {
      method: "POST",
      headers: {
        "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18",
        ...(session === undefined ? {} : { "mcp-session-id": session })
      },
      body: JSON.stringify({ jsonrpc: "2.0", ...message })
    })
    session ??= response.headers.get("mcp-session-id") ?? undefined
    const raw = await response.text()
    if (message.id === undefined) return undefined
    const body = response.headers.get("content-type")?.includes("event-stream")
      ? raw.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).at(-1)
      : raw
    return JSON.parse(body)
  }
  const tool = async (name, args) => {
    if (session === undefined) {
      await rpc({ id: nextId++, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "check-uploads", version: "1" } } })
      await rpc({ method: "notifications/initialized" })
    }
    const answer = await rpc({ id: nextId++, method: "tools/call", params: { name, arguments: args } })
    if (answer.error !== undefined || answer.result?.isError) throw new Error(`${name} refused`)
  }

  const states = async (refs) => {
    const answer = await early.view.states(refs.map(({ fileId, contentId }) => ({ fileId, contentId })))
    return Object.fromEntries(refs.map((ref, index) => {
      const version = answer.versions[index]
      const service = version.service
      return [ref.label, {
        handOff: version.handOff, failure: version.failure,
        service: service?.known ? { known: true, final: service.final, kind: service.kind, itemId: service.itemId, epoch: service.epoch, note: service.note?.sha256,
          convert: service.convert } : service
      }]
    }))
  }
  const finalOrDone = (entry) => entry.handOff.kind === "not_handed_over" || (entry.service?.known === true && entry.service.final)
  const settled = (refs, label, seconds = 180) => until(async () => {
    const now = await states(refs)
    return Object.values(now).every(finalOrDone) ? now : undefined
  }, label, seconds)
  const firstReconciled = () => until(() => logLines().find((row) => row.block === "RECONCILED"), "RECONCILED", 120)

  const run = async () => {
    await until(() => early !== undefined && fetch(`${base}/folders/browse?path=${encodeURIComponent(work)}`).then((r) => r.ok, () => false), "the server", 120)
    const out = {}
    const label = (ref, name) => ({ ...ref, label: name })
    const saved = JSON.parse(existsSync(join(work, "refs.json")) ? readFileSync(join(work, "refs.json"), "utf8") : "{}")
    const keep = (name, ref) => { saved[name] = ref; writeFileSync(join(work, "refs.json"), JSON.stringify(saved)) }
    const refsOf = (...names) => names.map((name) => label(saved[name], name))

    if (phase === "A") {
      // AC-3 run A: three text files, one of them in the trash. AC-4: three uploads renamed before take-in.
      for (const name of ["t1.txt", "t2.txt", "t3.txt"]) keep(name, await upload(name, text(name)))
      await tool("trash", { id: saved["t3.txt"].fileId })
      keep("r", await upload("r.txt", text("r")))
      keep("s", await upload("s.bin", png("s")))
      keep("t", await upload(undefined, png("t")))
      await tool("rename", { id: saved.r.fileId, name: "r.png" })
      await tool("rename", { id: saved.s.fileId, name: "s.txt" })
      await tool("rename", { id: saved.t.fileId, name: "t.txt" })
      out.beforeTakeIn = await states(refsOf("r", "s", "t"))
    }

    if (phase === "B") {
      await until(() => driver !== undefined, "the worker", 180)
      // The restart's own reconciliation walks what phase A left; the uploads below come after it.
      await firstReconciled()
      const first = await settled(refsOf("t1.txt", "t2.txt", "t3.txt", "r", "s", "t"), "phase A's uploads")
      out.fromA = first
      // AC-1: four kinds the pipeline reads.
      keep("a.txt", await upload("a.txt", text("a")))
      keep("b.md", await upload("b.md", Buffer.from("# Invented memo b\n\nA fictional line.\n")))
      keep("c.pdf", await upload("c.pdf", pdf("Invented report c")))
      keep("pdf-nameless", await upload(undefined, pdf("Invented report without a name")))
      // AC-2: kinds it does not read; `notes` is renamed to a text name.
      keep("p.png", await upload("p.png", png("p")))
      keep("png-nameless", await upload(undefined, png("nameless")))
      keep("notes", await upload("notes", text("notes")))
      await tool("rename", { id: saved.notes.fileId, name: "notes.txt" })
      // AC-5: a converted upload renamed after take-in.
      keep("d", await upload("d.txt", text("d")))
      out.read = await settled(refsOf("a.txt", "b.md", "c.pdf", "pdf-nameless", "p.png", "png-nameless", "notes", "d"), "the new uploads")
      out.dBefore = (await states(refsOf("d"))).d
      await tool("rename", { id: saved.d.fileId, name: "d.png" })
      out.dAfter = (await states(refsOf("d"))).d
      out.afterRename = await states(refsOf("p.png", "png-nameless", "notes"))
      // AC-6: a watched file's bytes uploaded three times.
      const folder = join(work, "folder")
      mkdirSync(folder)
      const same = text("w")
      writeFileSync(join(folder, "w.txt"), same)
      const added = await fetch(`${base}/folders`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: folder }) })
      if (!added.ok) throw new Error(`folder refused: ${added.status}`)
      keep("u1", await upload("w.txt", same))
      keep("u2", await upload("w.bin", same))
      keep("u3", await upload("w.txt", same))
      // The watched file's own ID: the file in the Lake with this content and a path (read from the server's history).
      const history = new DatabaseSync(join(process.env.DATA_DIR, "sync.sqlite"), { readOnly: true })
      const watchedId = await until(() => {
        const rows = history.prepare("SELECT name, args FROM events WHERE name IN ('v1.FileVersionStarted','v1.FilePlacementStarted') ORDER BY seq_num").all()
        const place = new Set(rows.filter((row) => row.name === "v1.FilePlacementStarted").map((row) => JSON.parse(row.args).id))
        return rows.map((row) => JSON.parse(row.args)).find((args) => place.has(args.id) && args.contentId === contentOf(same))?.id
      }, "the watched file", 60)
      history.close()
      keep("w", { fileId: watchedId, contentId: contentOf(same) })
      out.w = await settled(refsOf("w", "u1", "u2", "u3"), "the duplicates")
      out.wLog = (await early.view.log(contentOf(same))).units.filter((unit) => unit.step === "convert").length
      out.all = await states(refsOf(...Object.keys(saved).filter((name) => name !== "w")).concat(refsOf("w")))
    }

    if (phase === "C") {
      await until(() => driver !== undefined, "the worker", 180)
      await firstReconciled()
      await sleep(3000)
      out.all = await states(refsOf(...Object.keys(saved)))
    }

    if (phase === "D") {
      keep("r2", await upload("r2.txt", text("r2")))
      await tool("rename", { id: saved.r2.fileId, name: "r2.png" })
    }

    if (phase === "E") {
      await until(() => driver !== undefined, "the worker", 180)
      await firstReconciled()
      await sleep(2000)
      out.all = await states(refsOf("r2"))
    }
    writeFileSync(join(work, `${phase}.json`), JSON.stringify(out))
  }
  run().catch((error) => writeFileSync(join(work, `${phase}.json`), JSON.stringify({ error: String(error?.stack ?? error) })))
} else {
  // -------------------------------------------------------------------------------------------------------------------
  // The launcher.
  const root = process.argv.slice(2).find((arg) => !arg.startsWith("--"))
  if (root === undefined) throw new Error("usage: node scenarios/check_uploads.mjs WORK_DIR")
  const moduleDir = resolve(dirname(here), "..")
  const serverDir = resolve(moduleDir, "../server")
  const dir = resolve(root)
  if (existsSync(dir)) throw new Error("WORK_DIR must not exist")
  mkdirSync(dir, { recursive: true })
  const clean = Object.fromEntries(Object.entries(process.env).filter(([name]) => name !== "OPENAI_API_KEY" && !name.startsWith("MEMORY_OS_") && name !== "NODE_OPTIONS"))
  // "uv missing": a PATH with nothing in it. The server is started by its absolute path.
  const emptyBin = mkdtempSync(join(tmpdir(), "no-uv-"))
  const freePort = () => new Promise((resolvePort) => {
    const probe = createServer()
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address()
      probe.close(() => resolvePort(port))
    })
  })
  const phases = []
  const runPhase = async (name, base, { uv }) => {
    const phaseDir = join(dir, base)
    for (const sub of ["data", "blobs"]) mkdirSync(join(phaseDir, sub), { recursive: true })
    const logFile = join(dir, `${base}-${name}.log`)
    const fd = openSync(logFile, "w")
    const port = await freePort()
    const server = spawn(process.execPath, ["--import", here, process.env.KOS_UP_ENTRY ?? "src/main.ts"], {
      cwd: serverDir,
      env: {
        ...clean, ...(uv ? {} : { PATH: emptyBin }), PORT: String(port), DATA_DIR: join(phaseDir, "data"), BLOB_DIR: join(phaseDir, "blobs"),
        KOS_UP_PHASE: name, KOS_UP_WORK: phaseDir, KOS_UP_LOG: logFile
      },
      stdio: ["ignore", "ignore", fd]
    })
    const resultFile = join(phaseDir, `${name}.json`)
    const deadline = Date.now() + 600_000
    while (!existsSync(resultFile) && Date.now() < deadline && server.exitCode === null) await sleep(500)
    await sleep(1000)
    if (server.exitCode === null) {
      server.kill("SIGTERM")
      await new Promise((resolveExit) => server.once("exit", resolveExit))
    }
    closeSync(fd)
    if (!existsSync(resultFile)) throw new Error(`phase ${name} wrote no result`)
    const result = JSON.parse(readFileSync(resultFile, "utf8"))
    if (result.error) throw new Error(`phase ${name} stopped: ${result.error}`)
    const log = readFileSync(logFile, "utf8").split("\n").filter((line) => line.startsWith("{")).flatMap((line) => {
      try { return [JSON.parse(line)] } catch { return [] }
    })
    phases.push({ name, base, result, log })
    return { result, log }
  }

  let A, B, C, D, E
  try {
    A = await runPhase("A", "main", { uv: false })
    B = await runPhase("B", "main", { uv: true })
    C = await runPhase("C", "main", { uv: true })
    D = await runPhase("D", "record", { uv: false })
    rmSync(join(dir, "record", "data", "upload-names.sqlite"))
    E = await runPhase("E", "record", { uv: true })
  } catch (error) {
    console.log("FAIL:", String(error?.message ?? error))
    process.exit(1)
  }

  const verdicts = []
  const check = (label, ok, detail = "") => {
    verdicts.push(ok)
    console.log(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? ` (${detail})` : ""}`)
  }
  const refs = JSON.parse(readFileSync(join(dir, "main", "refs.json"), "utf8"))
  const refs2 = JSON.parse(readFileSync(join(dir, "record", "refs.json"), "utf8"))
  const digestOf = (ref) => ref.contentId.slice("sha256:".length)
  const count = (log, block, digest, extra = () => true) => log.filter((row) => row.block === block && row.digest === digest && extra(row)).length
  const reconciled = (log) => log.filter((row) => row.block === "RECONCILED")
  const itemOf = (name) => {
    const db = new DatabaseSync(join(dir, "main", "data", "mdfy-pipeline", "door.sqlite3"), { readOnly: true })
    try { return db.prepare("SELECT * FROM items WHERE sha256 = ?").all(digestOf(refs[name])) } finally { db.close() }
  }
  const all = [A, B, C].flatMap(({ result }) => Object.values(result.all ?? {}).concat(Object.values(result.beforeTakeIn ?? {})))
  const handOffs = [...Object.values(A.result.beforeTakeIn), ...Object.values(B.result.all), ...Object.values(C.result.all)]

  // AC-1
  const ac1 = ["a.txt", "b.md", "c.pdf", "pdf-nameless"]
  check("AC-1 each upload of a kind the pipeline reads: one HANDOFF_ENQUEUED origin=upload and one OUTCOME ok=true",
    ac1.every((name) => count(B.log, "HANDOFF_ENQUEUED", digestOf(refs[name]), (row) => row.origin === "upload") === 1
      && count(B.log, "OUTCOME", digestOf(refs[name]), (row) => row.ok === true) === 1))
  check("AC-1 each ends given, known and final", ac1.every((name) => {
    const entry = B.result.read[name]
    return entry.handOff.kind === "given" && entry.service?.known === true && entry.service.final === true
  }))
  // AC-2
  const ac2 = ["p.png", "png-nameless", "notes"]
  // Every upload is offered (SPEC-022): a kind the service does not read ends as its own skipped item, and the app
  // shows "Not supported" from that answer, never from a host verdict.
  check("AC-2 each: one HANDOFF_ENQUEUED origin=upload and one SUBMITTED to the service",
    ac2.every((name) => count(B.log, "HANDOFF_ENQUEUED", digestOf(refs[name]), (row) => row.origin === "upload") === 1
      && count(B.log, "SUBMITTED", digestOf(refs[name])) === 1))
  check("AC-2 each ends given, known and final: an image by its name, or an item of no kind skipped as unsupported_source",
    ac2.every((name) => [B.result.read[name], B.result.afterRename[name], C.result.all[name]].every((entry) =>
      entry.handOff.kind === "given" && entry.service?.known === true && entry.service.final === true
      && (name === "p.png"
        ? entry.service.kind === "image" && entry.service.convert?.state === "unsupported"
          && entry.service.convert?.reason === "picture_unsupported"
        : entry.service.kind === "unknown" && entry.service.convert?.state === "skipped"
          && entry.service.convert?.reason === "unsupported_source"))))
  check("AC-2 the service holds one item for each, the same before the rename and after the restart, and the host logged its refusal",
    ac2.every((name) => itemOf(name).length === 1 && B.result.read[name].service.itemId === C.result.all[name].service.itemId
      && count(B.log, "OUTCOME", digestOf(refs[name])) === 1
      && count(B.log, "OUTCOME", digestOf(refs[name]), (row) => row.ok === false
        && row.reason === (name === "p.png" ? "picture_unsupported" : "unsupported_source")) === 1))
  const lastC = reconciled(C.log)[0]
  check("AC-2 after the restart they are final and nothing of them is submitted again",
    lastC !== undefined && lastC.submitted === 0 && ac2.every((name) => C.result.all[name].service.final === true),
    JSON.stringify(lastC && { skipped: lastC.skipped, submitted: lastC.submitted }))
  // AC-3
  const firstB = reconciled(B.log).find((row) => row.uploads > 0)
  check("AC-3 run B: RECONCILED uploads=6 submitted=6 (every upload of phase A, offered at the worker's first start)", firstB?.uploads === 6 && firstB?.submitted === 6,
    JSON.stringify(firstB && { uploads: firstB.uploads, submitted: firstB.submitted, skipped: firstB.skipped }))
  check("AC-3 the three text files, the trashed one included, end given known final",
    ["t1.txt", "t2.txt", "t3.txt"].every((name) => B.result.fromA[name].service?.known === true && B.result.fromA[name].service.final === true))
  const firstC = reconciled(C.log)[0]
  check("AC-3 run C: submitted=0 and every candidate final", firstC?.submitted === 0 && firstC?.final >= 4 + 4 + 1, JSON.stringify(firstC && { final: firstC.final, submitted: firstC.submitted }))
  const converted = ["t1.txt", "t2.txt", "t3.txt", "r", ...ac1, "d"]
  check("AC-3 no second OUTCOME for any converted upload, in any run", converted.every((name) =>
    [A, B, C].reduce((sum, { log }) => sum + count(log, "OUTCOME", digestOf(refs[name]), (row) => row.operation_id !== undefined), 0) === 1))
  // AC-4
  check("AC-4 before take-in all three read held intake", Object.values(A.result.beforeTakeIn).every((entry) => entry.handOff.kind === "held" && entry.handOff.where === "intake"),
    JSON.stringify(Object.values(A.result.beforeTakeIn).map((entry) => entry.handOff)))
  check("AC-4 r.png is converted as text; s and t keep the name they were uploaded with, and the service refuses their bytes",
    B.result.fromA.r.service?.kind === "text" && B.result.fromA.r.service.final === true
    && ["s", "t"].every((name) => B.result.fromA[name].handOff.kind === "given" && B.result.fromA[name].service?.kind === "unknown"
      && B.result.fromA[name].service.convert?.reason === "unsupported_source"
      && count(B.log, "SUBMITTED", digestOf(refs[name])) === 1))
  // AC-5
  const same = (a, b) => a.service?.itemId === b.service?.itemId && a.service?.epoch === b.service?.epoch && a.service?.note === b.service?.note
  check("AC-5 a rename after take-in changes nothing, before and after the restart",
    B.result.dBefore.service?.known === true && same(B.result.dBefore, B.result.dAfter) && same(B.result.dBefore, C.result.all.d) && C.result.all.d.handOff.kind === "given")
  // AC-6
  const w = B.result.w
  check("AC-6 the four versions read given with the same itemId; w.bin is given, not not_a_candidate",
    Object.values(w).every((entry) => entry.handOff.kind === "given" && entry.service?.itemId === w.w.service?.itemId) && w.u2.handOff.kind === "given")
  check("AC-6 the service holds one item for the digest, one convert unit, epoch unchanged",
    itemOf("w").length === 1 && B.result.wLog === 1 && w.w.service.epoch === C.result.all.w.service.epoch, `items=${itemOf("w").length} convert units=${B.result.wLog}`)
  // AC-7
  check("AC-7 no upload reads not_watched in any run", handOffs.every((entry) => entry.handOff.reason !== "not_watched") && all.length > 0)
  // AC-8
  const e = reconciled(E.log).find((row) => row.uploads > 0)
  const doorE = new DatabaseSync(join(dir, "record", "data", "mdfy-pipeline", "door.sqlite3"), { readOnly: true })
  const inService = doorE.prepare("SELECT count(*) AS n FROM items WHERE sha256 = ?").get(digestOf(refs2.r2)).n
  doorE.close()
  check("AC-8 with the record deleted: RECONCILED by_current_name=1, and the host skips nothing of its own", e?.by_current_name === 1 && e?.skipped === 0, JSON.stringify(e && { by_current_name: e.by_current_name, skipped: e.skipped }))
  check("AC-8 r2.png is decided by its current name, an image, so the record was the truth", E.result.all.r2.handOff.kind === "given"
    && E.result.all.r2.service?.kind === "image" && inService === 1, JSON.stringify({ kind: E.result.all.r2.service?.kind, items: inService }))
  console.log(`INFO  work directory: ${dir}`)
  rmSync(emptyBin, { recursive: true, force: true })
  process.exit(verdicts.every(Boolean) ? 0 : 1)
}
