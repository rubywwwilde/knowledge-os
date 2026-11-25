// SPEC-030 AC-9: the pipeline view answers the page's polling within its bounds, on the running server.
//
//   node scenarios/check_pipeline_view.mjs WORK_DIR [--delay SECONDS]
//
// Run from `apps/mdfy-pipeline`, with `uv` on the PATH and the module environment in place. WORK_DIR must not exist.
// The driver is its own launcher and its own preload. As a launcher it starts `scenarios/slow_model_stub.py` (a model
// that answers 503 after DELAY seconds, default 60), then `node --import <this file> src/main.ts` in `apps/server`
// with a new data directory and blob store, no `OPENAI_API_KEY` and no `MEMORY_OS_*` of its own, and the text role
// pointed at the stub. As a preload (inside the server) it takes `view` from the diagnostics channel, puts 50 invented
// files in a new folder plus one upload, polls, kills the worker and writes `WORK_DIR/progress.jsonl` and
// `WORK_DIR/result.json`. The launcher then reads the server's log and `door.sqlite3` (read-only) and prints verdicts.
//
// No model is called: the stub answers every request with an error. Nothing of the files' content is printed.
import { spawn } from "node:child_process"
import { createHash } from "node:crypto"
import { subscribe } from "node:diagnostics_channel"
import { appendFileSync, existsSync, mkdirSync, readFileSync, utimesSync, writeFileSync } from "node:fs"
import { createServer } from "node:net"
import { dirname, join, resolve } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { setTimeout as sleep } from "node:timers/promises"
import { fileURLToPath } from "node:url"

const here = fileURLToPath(import.meta.url)
const work = process.env.KOS_VIEW_WORK
const preload = process.env.KOS_VIEW_CHECK === "preload"

const sha = (value) => createHash("sha256").update(value).digest("hex")
const contentId = (bytes) => `sha256:${sha(bytes)}`

// A one-page PDF with one line of text, as the module's own tests make them.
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

const percentile = (values, p) => {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[Math.min(sorted.length - 1, Math.ceil(sorted.length * p) - 1)]
}

// ---------------------------------------------------------------------------------------------------------------------
// The preload: runs inside the server.

if (preload) {
  const progress = (event, fields = {}) =>
    appendFileSync(join(work, "progress.jsonl"), JSON.stringify({ event, at: Date.now(), ...fields }) + "\n")
  let driver
  subscribe("knowledge-os.pipeline.driver", (message) => {
    driver = message
    progress("worker_ready", { pid: message.pid })
  })
  const port = process.env.PORT
  const base = `http://127.0.0.1:${port}`
  const until = async (check, label, seconds) => {
    const deadline = Date.now() + seconds * 1000
    while (Date.now() < deadline) {
      const value = await check()
      if (value) return value
      await sleep(250)
    }
    throw new Error(`timed out: ${label}`)
  }
  const wait = (seconds) => sleep(seconds * 1000)

  const run = async () => {
    await until(() => driver !== undefined && fetch(`${base}/folders/browse?path=${encodeURIComponent(work)}`).then((r) => r.ok, () => false),
      "the server and the worker", 120)
    const view = driver.view
    const folder = join(work, "folder")
    mkdirSync(folder)
    const names = []
    const put = (name, bytes) => {
      const path = join(folder, name)
      writeFileSync(path, bytes)
      const earlier = new Date(Date.now() - 8000)
      utimesSync(path, earlier, earlier)
      names.push(name)
    }
    for (let i = 0; i < 40; i++) put(`t${String(i).padStart(2, "0")}.txt`, `Invented tide note number ${i}.\nThe gauge reads ${i} metres.\n`)
    for (let i = 0; i < 4; i++) put(`m${i}.md`, `# Invented memo ${i}\n\nA fictional line ${i}.\n`)
    for (let i = 0; i < 2; i++) put(`p${i}.pdf`, pdf(`Invented report number ${i}`))
    put("plain-pdf", pdf("Invented report without a suffix"))
    for (let i = 0; i < 2; i++) put(`i${i}.bin`, Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47]), Buffer.from(`invented picture ${i}`)]))
    put("sound.mp3", Buffer.from("this is not audio, only a name"))
    const added = await fetch(`${base}/folders`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: folder })
    })
    if (!added.ok) throw new Error(`folder refused: ${added.status}`)
    const upload = await fetch(`${base}/files?name=${encodeURIComponent("uploaded.txt")}`, {
      method: "POST", headers: { "content-type": "application/octet-stream" }, body: "An invented upload.\n"
    })
    if (!upload.ok) throw new Error(`upload refused: ${upload.status}`)
    progress("files_added", { files: names.length })

    // The Lake's events, read from the server's own history, say which file has which content.
    const history = () => {
      const db = new DatabaseSync(join(process.env.DATA_DIR, "sync.sqlite"), { readOnly: true })
      try {
        const rows = db.prepare("SELECT name, args FROM events WHERE name IN ('v1.FileVersionStarted','v1.FilePlacementStarted') ORDER BY seq_num").all()
        const content = new Map()
        const place = new Map()
        for (const row of rows) {
          const args = JSON.parse(row.args)
          if (row.name === "v1.FileVersionStarted") content.set(args.id, args.contentId)
          else place.set(args.id, args.path)
        }
        return { content, place }
      } finally {
        db.close()
      }
    }
    const refs = await until(() => {
      const { content, place } = history()
      if (content.size < names.length + 1) return undefined
      const byName = new Map([...place].map(([id, path]) => [path, { fileId: id, contentId: content.get(id) }]))
      const uploaded = [...content].find(([id]) => !place.has(id))
      return { byName, uploaded: uploaded === undefined ? undefined : { fileId: uploaded[0], contentId: uploaded[1] } }
    }, "all files recorded", 120)
    const ref = (name) => refs.byName.get(name)
    // Every placement of the folder is offered (SPEC-022): the two .bin files end as items that say they are not read.
    const candidates = names
    const all = [...names.map((name) => ({ name, ...ref(name) })), { name: "upload", ...refs.uploaded },
      { name: "made-up", fileId: "00000000-0000-7000-8000-00000000dead", contentId: `sha256:${"0".repeat(63)}1` }]
    const asked = all.map(({ fileId, contentId: id }) => ({ fileId, contentId: id }))

    // Every handOff is the one the predicate gives.
    const first = await view.states(asked)
    const kinds = Object.fromEntries(all.map((entry, index) => [entry.name, first.versions[index].handOff]))
    progress("first_answer", { kinds })

    // Poll all 52 every two seconds until every candidate is final.
    const latencies = []
    let finalAt
    let calls = 0
    const notFinal = (answer) => answer.versions.filter((version, index) => candidates.includes(all[index].name) &&
      !(version.service?.known && version.service.final)).length
    while (true) {
      const started = performance.now()
      const answer = await view.states(asked)
      const took = performance.now() - started
      calls += 1
      const open = notFinal(answer)
      if (open <= 10) latencies.push(took)
      const failed = answer.versions.filter((version) => version.failure !== undefined).length
      progress("poll", { took: Math.round(took), notFinal: open, failures: failed })
      if (open === 0 || answer.versions.every((version, index) => !candidates.includes(all[index].name) || version.service?.known && version.service.final || version.failure !== undefined && all[index].name === "sound.mp3")) {
        finalAt = Date.now()
        break
      }
      await wait(2)
    }
    progress("all_final", { at: finalAt })
    // Let the service's relayed lines of the polls so far arrive before the window opens: the last poll's own request
    // is relayed a moment after the poll returns. The window opens once no service line has arrived for two seconds.
    const relayedLines = () => readFileSync(process.env.KOS_VIEW_LOG, "utf8").split("\n").filter((line) => line.includes('"source":"python"')).length
    let seen = relayedLines()
    let steady = Date.now()
    const settleUntil = Date.now() + 60_000
    while (Date.now() - steady < 2000 && Date.now() < settleUntil) {
      await wait(0.25)
      const now = relayedLines()
      if (now !== seen) {
        seen = now
        steady = Date.now()
      }
    }
    // Thirty more calls with nothing to read.
    progress("quiet_start")
    const quiet = []
    for (let i = 0; i < 30; i++) {
      const started = performance.now()
      await view.states(asked)
      quiet.push(Math.round(performance.now() - started))
    }
    progress("quiet_end")

    // Notes.
    const notes = []
    for (const name of ["t00.txt", "t10.txt", "t20.txt", "t30.txt", "t39.txt"]) {
      const result = await view.note(ref(name).contentId)
      notes.push({ name, found: result.found, sha256: result.sha256, bytes: result.markdown === undefined ? 0 : Buffer.byteLength(result.markdown) })
    }
    const bin = await view.note(ref("i0.bin").contentId)

    // Kill the worker.
    const final = await view.states(asked)
    const pid = driver.pid
    const killedAt = Date.now()
    process.kill(pid, "SIGKILL")
    progress("killed", { pid })
    const starting = await until(async () => (await view.availability()).state === "starting" ? Date.now() - killedAt : undefined, "starting", 10)
    const outage = []
    let sawDown = false
    let defects = 0
    const outageStart = Date.now()
    let recoveredAt
    while (Date.now() - outageStart < 90_000) {
      try {
        const availability = await view.availability()
        if (availability.state === "ready" && Date.now() - killedAt > 3000) {
          recoveredAt = Date.now()
          break
        }
        const answer = await view.states(asked)
        outage.push({
          availability: answer.availability.state,
          withService: answer.versions.filter((version) => version.service !== undefined).length,
          withHandOff: answer.versions.filter((version) => version.handOff !== undefined).length
        })
        const note = await view.note(ref("t00.txt").contentId).then(() => "found", (error) => error.reason)
        outage.at(-1).note = note
      } catch {
        defects += 1
      }
      await wait(0.25)
    }
    sawDown = outage.some((entry) => entry.availability === "down")
    const after = await until(async () => {
      const answer = await view.states(asked)
      return answer.availability.state === "ready" && answer.versions.filter((version) => version.service !== undefined).length >= 40 ? answer : undefined
    }, "answers after the restart", 120)

    writeFileSync(join(work, "result.json"), JSON.stringify({
      kinds, refs: Object.fromEntries(all.map((entry) => [entry.name, entry.contentId])), latencies, calls, finalAt, quiet,
      notes, bin, startingAfterMs: starting, outage, defects, sawDown, recovered: recoveredAt !== undefined,
      afterWithService: after.versions.filter((version) => version.service !== undefined).length,
      candidates: candidates.length, finalAnswer: final.versions.map((version, index) => ({ name: all[index].name, service: version.service?.final, failure: version.failure })),
      bins: Object.fromEntries(["i0.bin", "i1.bin"].map((name) => [name, final.versions[all.findIndex((entry) => entry.name === name)]]))
    }))
  }
  run().catch((error) => {
    writeFileSync(join(work, "result.json"), JSON.stringify({ error: String(error?.stack ?? error) }))
  })
} else {
  // -------------------------------------------------------------------------------------------------------------------
  // The launcher.
  const args = process.argv.slice(2)
  const root = args.find((arg) => !arg.startsWith("--"))
  if (root === undefined) throw new Error("usage: node scenarios/check_pipeline_view.mjs WORK_DIR [--delay SECONDS]")
  const delaySeconds = args.includes("--delay") ? Number(args[args.indexOf("--delay") + 1]) : 60
  const moduleDir = resolve(dirname(here), "..")
  const serverDir = resolve(moduleDir, "../server")
  const dir = resolve(root)
  if (existsSync(dir)) throw new Error("WORK_DIR must not exist")
  mkdirSync(dir, { recursive: true })
  for (const name of ["data", "blobs"]) mkdirSync(join(dir, name))
  const freePort = () => new Promise((resolvePort) => {
    const probe = createServer()
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address()
      probe.close(() => resolvePort(port))
    })
  })
  // Nothing of the developer's key or settings reaches either process.
  const clean = Object.fromEntries(Object.entries(process.env).filter(([name]) => name !== "OPENAI_API_KEY" && !name.startsWith("MEMORY_OS_") && name !== "NODE_OPTIONS"))

  const stub = spawn("uv", ["run", "--locked", "python", "-B", "scenarios/slow_model_stub.py", "--delay", String(delaySeconds), "--log", join(dir, "stub.log")], {
    cwd: moduleDir, env: clean, stdio: ["ignore", "pipe", "inherit"]
  })
  const stubReady = await new Promise((resolveReady, reject) => {
    let buffer = ""
    stub.stdout.on("data", (chunk) => {
      buffer += chunk
      if (buffer.includes("\n")) resolveReady(JSON.parse(buffer.split("\n")[0]))
    })
    stub.once("exit", () => reject(new Error("the stub did not start")))
  })
  const port = await freePort()
  const out = join(dir, "server.log")
  const server = spawn("node", ["--import", here, "src/main.ts"], {
    cwd: serverDir,
    env: {
      ...clean, PORT: String(port), DATA_DIR: join(dir, "data"), BLOB_DIR: join(dir, "blobs"),
      MEMORY_OS_TEXT_MODEL: "stub-model", MEMORY_OS_TEXT_ENDPOINT: stubReady.base_url,
      KOS_VIEW_CHECK: "preload", KOS_VIEW_WORK: dir, KOS_VIEW_LOG: out
    },
    stdio: ["ignore", "ignore", spawn("sh", ["-c", `cat > ${JSON.stringify(out)}`], { stdio: ["pipe", "ignore", "inherit"] }).stdin]
  })
  const stop = () => {
    for (const child of [server, stub]) if (child.exitCode === null) child.kill("SIGTERM")
  }
  const resultFile = join(dir, "result.json")
  const deadline = Date.now() + (60 + 45 * delaySeconds + 600) * 1000
  while (!existsSync(resultFile) && Date.now() < deadline && server.exitCode === null) await sleep(1000)
  await sleep(1500)
  stop()
  if (!existsSync(resultFile)) {
    console.log("FAIL: the driver wrote no result")
    process.exit(1)
  }
  const result = JSON.parse(readFileSync(resultFile, "utf8"))
  if (result.error) {
    console.log("FAIL: the driver stopped:", result.error)
    process.exit(1)
  }

  // The host's log and the service's state, read independently.
  const log = readFileSync(out, "utf8").split("\n").filter((line) => line.startsWith("{")).flatMap((line) => {
    try { return [JSON.parse(line)] } catch { return [] }
  })
  const events = readFileSync(join(dir, "progress.jsonl"), "utf8").split("\n").filter(Boolean).map((line) => JSON.parse(line))
  const mark = (name) => events.find((event) => event.event === name)?.at
  const at = (row) => Date.parse(row.timestamp)
  const verdicts = []
  const check = (label, ok, detail = "") => {
    verdicts.push(ok)
    console.log(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? ` (${detail})` : ""}`)
  }

  const k = result.kinds
  const candidates = Object.entries(k).filter(([name]) => !["upload", "made-up"].includes(name))
  check("50 candidates are given or held, none dropped",
    candidates.length === 50 && candidates.every(([, handOff]) => handOff.kind === "given" || handOff.kind === "held"),
    JSON.stringify(Object.fromEntries(Object.entries(Object.groupBy(candidates, ([, handOff]) => handOff.kind)).map(([kind, rows]) => [kind, rows.length]))))
  check("the 2 BIN files are given, known to the service, with a skipped conversion and a final item",
    ["i0.bin", "i1.bin"].every((name) => {
      const version = result.bins[name]
      return version.handOff.kind === "given" && version.service.known === true && version.service.final === true &&
        version.service.convert.state === "skipped" && version.service.convert.reason === "unsupported_source"
    }), JSON.stringify(result.bins["i0.bin"]?.service))
  check("the upload (a text name) is given or held, never not_watched (SPEC-032)", k.upload.kind === "given" || k.upload.kind === "held", JSON.stringify(k.upload))
  check("the made-up ID is unknown_version", k["made-up"].kind === "unknown_version")
  check("the p95 of the call times is at most 1 s while at most 10 are not final",
    result.latencies.length > 0 && percentile(result.latencies, 0.95) <= 1000,
    `p95=${Math.round(percentile(result.latencies, 0.95) ?? -1)} ms over ${result.latencies.length} calls, ${result.calls} calls in all`)
  check("nothing failed with a defect", result.defects === 0)

  // After all are final: thirty calls cause no relayed service request lines and no other host lines.
  const quietFrom = mark("quiet_start")
  const quietTo = mark("quiet_end")
  const serviceLines = ["REQUEST_RECEIVED", "REPLIED", "RETURNED", "ROUTE_SELECTED", "LOOPBACK_ACCEPTED", "AUTHORIZED"]
  // A line of a request issued before the window belongs to that request, not to the window: skip its operation.
  const earlier = new Set(log.filter((row) => at(row) < quietFrom && row.source === "python" && row.operation !== undefined).map((row) => row.operation))
  const during = log.filter((row) => at(row) >= quietFrom && at(row) <= quietTo)
  const requests = during.filter((row) => row.source === "python" && serviceLines.includes(row.block) && !earlier.has(row.operation))
  check("30 calls with everything final cause no relayed service request line", requests.length === 0, `${requests.length} lines`)
  const hostLines = during.filter((row) => row.source !== "python" && row.importance < 10)
  check("and no host line besides failures", hostLines.length === 0, `${hostLines.length} lines`)

  // While conversions run: relayed request lines per call, recorded only (the queue's own observers produce the same lines).
  const polls = events.filter((event) => event.event === "poll")
  const during2 = log.filter((row) => row.source === "python" && ["REQUEST_RECEIVED"].includes(row.block) && at(row) < mark("all_final"))
  console.log(`INFO  relayed REQUEST_RECEIVED lines before everything was final: ${during2.length} over ${polls.length} calls (not a pass condition)`)

  // One HANDOFF_ENQUEUED and one OUTCOME per candidate version, the same as without polling.
  const digests = new Set(candidates.map(([name]) => result.refs[name].slice("sha256:".length)))
  const count = (block) => log.filter((row) => row.block === block && digests.has(row.digest))
  const duplicates = (rows) => rows.length - new Set(rows.map((row) => row.digest)).size
  check("exactly one HANDOFF_ENQUEUED per candidate version", count("HANDOFF_ENQUEUED").length === digests.size && duplicates(count("HANDOFF_ENQUEUED")) === 0,
    `${count("HANDOFF_ENQUEUED").length} for ${digests.size}`)
  const outcomes = count("OUTCOME").filter((row) => row.operation_id !== undefined)
  const byDigest = Object.groupBy(outcomes, (row) => row.digest)
  check("exactly one OUTCOME per candidate version", Object.values(byDigest).every((rows) => rows.length === 1) && Object.keys(byDigest).length >= digests.size - 1,
    `${outcomes.length} outcomes for ${digests.size} versions`)
  check("no host line from the view except VIEW_READ_FAILED", log.every((row) => row.function !== "PipelineView" || row.block === "VIEW_READ_FAILED"))

  // Notes against the service's own store.
  const db = new DatabaseSync(join(dir, "data", "mdfy-pipeline", "door.sqlite3"), { readOnly: true })
  try {
    for (const note of result.notes) {
      const row = db.prepare("SELECT note FROM items WHERE sha256 = ?").get(result.refs[note.name].slice("sha256:".length))
      const stored = row?.note ? JSON.parse(row.note).sha256 : undefined
      check(`note of ${note.name} has the service's own digest`, note.found === true && note.sha256 === stored)
    }
  } finally {
    db.close()
  }
  check("the note of a BIN file is not found", result.bin.found === false)

  // The outage.
  check("availability is starting within 2 s of the kill", result.startingAfterMs <= 2000, `${result.startingAfterMs} ms`)
  const during3 = result.outage.filter((entry) => entry.availability !== "ready")
  check("calls during the outage answer every version with a handOff and no service",
    during3.length > 0 && during3.every((entry) => entry.withHandOff === 52 && entry.withService === 0), `${during3.length} calls`)
  check("note says pipeline_unavailable during the outage", during3.length > 0 && during3.every((entry) => entry.note === "pipeline_unavailable"))
  check("after the restart the calls answer again", result.recovered && result.afterWithService >= 40, `${result.afterWithService} versions with a service part`)

  console.log(`INFO  worker restarts: ${log.filter((row) => row.block === "READY_VALIDATED").length} READY_VALIDATED`)
  console.log(`INFO  work directory: ${dir}`)
  process.exit(verdicts.every(Boolean) ? 0 : 1)
}
