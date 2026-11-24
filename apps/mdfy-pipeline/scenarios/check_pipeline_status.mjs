// SPEC-031 AC-8: a screen-like client follows a watched folder from queued to done, on the running server.
//
//   node scenarios/check_pipeline_status.mjs WORK_DIR [--delay SECONDS]
//
// Run from `apps/mdfy-pipeline`, with `uv` on the PATH and the module environment in place. WORK_DIR must not exist.
// Like `check_pipeline_view.mjs`, the driver is its own launcher and its own preload: it starts the slow model stub
// (DELAY seconds, default 20), then `node --import <this file> src/main.ts` with a new data directory, no key and no
// `MEMORY_OS_*` of its own, the text role at the stub, and `MEMORY_OS_FAULT` set to raise in the conversion of one
// poisoned text file. Inside the server it adds 30 invented files (20 TXT, 4 MD, 3 PDF, 2 PNG, 1 poisoned TXT), polls
// `items`, `queue` and `states` every 2 s, follows the `log` of three items, kills the worker once in the middle of a
// file, reprocesses one done item, and records every row it sees. The launcher then judges the record against the
// server's log and `door.sqlite3` (read-only). No model is called: the stub answers every request with an error.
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

// One invented text file whose conversion is made to fail: the launcher names its digest in `MEMORY_OS_FAULT`.
const POISON = "An invented note that the service is told to fail on.\n"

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

const ORDER = { queued: 0, taking_in: 1, waiting: 2, running: 3, idle: 4 }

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
  const wait = (seconds) => sleep(seconds * 1000)
  const until = async (check, label, seconds) => {
    const deadline = Date.now() + seconds * 1000
    while (Date.now() < deadline) {
      const value = await check()
      if (value) return value
      await sleep(250)
    }
    throw new Error(`timed out: ${label}`)
  }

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
    for (let i = 0; i < 20; i++) put(`t${String(i).padStart(2, "0")}.txt`, `Invented tide note number ${i}.\nThe gauge reads ${i} metres.\n`)
    for (let i = 0; i < 4; i++) put(`m${i}.md`, `# Invented memo ${i}\n\nA fictional line ${i}.\n`)
    for (let i = 0; i < 3; i++) put(`p${i}.pdf`, pdf(`Invented report number ${i}`))
    for (let i = 0; i < 2; i++) put(`i${i}.png`, Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47]), Buffer.from(`invented picture ${i}`)]))
    put("poisoned.txt", POISON)
    const added = await fetch(`${base}/folders`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: folder })
    })
    if (!added.ok) throw new Error(`folder refused: ${added.status}`)
    progress("files_added", { files: names.length })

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
      if (content.size < names.length) return undefined
      return new Map([...place].map(([id, path]) => [path, { fileId: id, contentId: content.get(id) }]))
    }, "all files recorded", 120)
    const all = names.map((name) => ({ name, ...refs.get(name) }))
    const candidates = all.filter((entry) => !entry.name.endsWith(".png"))
    const nameOf = new Map(all.map((entry) => [entry.contentId, entry.name]))
    const asked = all.map(({ fileId, contentId: id }) => ({ fileId, contentId: id }))

    // The record: every row seen, by name, with the poll it came in; the latencies; what the reads said at the outage.
    const seen = new Map(candidates.map((entry) => [entry.name, []]))
    const itemsLatency = []
    const statesLatency = []
    const logs = new Map()
    const logged = ["t05.txt", "t12.txt", "m1.md"]
    let killed
    let killedAt
    let reprocessed
    let reprocessAnswer
    let reprocessCalledAt
    // The worker exits the supervisor recorded, read from memory at every poll (the supervisor keeps the last 50 events).
    const exits = new Map()
    let firstQueue
    let outage = []
    let health
    let polls = 0
    const deadline = Date.now() + (Number(process.env.KOS_VIEW_BUDGET ?? 1500)) * 1000
    const finalRow = (row) => row.final && row.activity === "idle"

    while (Date.now() < deadline) {
      polls += 1
      let page
      let queue
      let states
      try {
        const started = performance.now()
        page = await view.items({ limit: 100 })
        itemsLatency.push(performance.now() - started)
        queue = await view.queue(200)
        const askedAt = performance.now()
        states = await view.states(asked)
        statesLatency.push(performance.now() - askedAt)
        for (const event of (await view.health()).events) if (event.event === "exited") exits.set(event.at, Date.parse(event.at))
      } catch (error) {
        outage.push({ at: Date.now(), reason: error?.reason ?? String(error), availability: (await view.availability()).state })
        await wait(0.5)
        continue
      }
      const rows = [...page.queued, ...page.rows]
      const observedAt = Date.now()
      for (const row of rows) {
        const name = nameOf.get(row.contentId)
        if (name === undefined || !seen.has(name)) continue
        seen.get(name).push({ poll: polls, at: observedAt, activity: row.activity, convertState: row.convert.state, epoch: row.epoch, position: row.position, lost: row.lost,
          final: row.final, state: row.state, describe: row.describe.state, describeReason: row.describe.reason,
          convertReason: row.convert.reason, note: row.note !== null, attempts: row.attempts, running: row.running })
      }
      const positions = rows.map((row) => row.position).filter((p) => p !== null)
      if (new Set(positions).size !== positions.length) progress("repeated_position", { positions })
      if (firstQueue === undefined && queue.entries.some((entry) => entry.where === "service")) {
        firstQueue = queue.entries.filter((entry) => entry.where === "service").map((entry) => nameOf.get(entry.contentId)).filter(Boolean)
        progress("first_queue", { order: firstQueue })
      }
      for (const name of logged) {
        const log = await view.log(refs.get(name).contentId).catch(() => undefined)
        if (log !== undefined) logs.set(name, { units: log.units.map((u) => [u.step, u.ended, u.epoch]), events: log.events.map((e) => e.change) })
      }
      const finals = rows.filter(finalRow).length
      // The worker is killed once, in the middle of a file, after some files are done.
      if (killed === undefined && finals >= 6) {
        const busy = rows.find((row) => row.activity === "running")
        if (busy !== undefined) {
          killed = nameOf.get(busy.contentId)
          killedAt = Date.now()
          process.kill(driver.pid, "SIGKILL")
          progress("killed", { name: killed, step: busy.running })
          await until(async () => (await view.availability()).state !== "ready", "outage", 10).catch(() => undefined)
        }
      }
      // One finished text item is reprocessed, after the restart.
      if (killed !== undefined && reprocessed === undefined && states.availability.state === "ready" && finals >= 14) {
        const candidate = rows.find((row) => finalRow(row) && nameOf.get(row.contentId)?.endsWith(".txt") &&
          nameOf.get(row.contentId) !== killed && nameOf.get(row.contentId) !== "poisoned.txt")
        if (candidate !== undefined) {
          reprocessed = nameOf.get(candidate.contentId)
          reprocessCalledAt = Date.now()
          reprocessAnswer = await view.reprocess(candidate.contentId, "full").catch((error) => ({ refused: error?.reason }))
          progress("reprocessed", { name: reprocessed, answer: reprocessAnswer })
        }
      }
      const done = candidates.every((entry) => { const last = seen.get(entry.name).at(-1); return last !== undefined && last.final && last.activity === "idle" })
      const reprocessDone = reprocessed === undefined ? false : (seen.get(reprocessed).at(-1).epoch > 0 && seen.get(reprocessed).at(-1).activity === "idle")
      if (done && killed !== undefined && reprocessDone) break
      await wait(2)
    }
    health = await Effect_runHealth(view)
    // The log of the file that was actually killed, read once at the end whatever its name.
    const killedLog = killed === undefined ? undefined : await view.log(refs.get(killed).contentId, { limit: 1000 }).then((log) => ({
      units: log.units.map((u) => [u.step, u.ended, u.epoch]), events: log.events.map((e) => e.change) }), () => undefined)
    const finalStates = await view.states(asked)
    const notes = finalStates.versions.map((version, index) => ({ name: all[index].name, handOff: version.handOff }))
    writeFileSync(join(work, "result.json"), JSON.stringify({
      seen: Object.fromEntries(seen), itemsLatency, statesLatency, logs: Object.fromEntries(logs), killedLog, killed, killedAt, reprocessed,
      reprocessCalledAt, exits: [...exits.values()], reprocessAnswer, firstQueue, outage, health, polls, notes, refs: Object.fromEntries(all.map((entry) => [entry.name, entry.contentId]))
    }))
  }
  const Effect_runHealth = async (view) => view.health()
  run().catch((error) => {
    writeFileSync(join(work, "result.json"), JSON.stringify({ error: String(error?.stack ?? error) }))
  })
} else {
  // -------------------------------------------------------------------------------------------------------------------
  // The launcher.
  const args = process.argv.slice(2)
  const root = args.find((arg) => !arg.startsWith("--"))
  if (root === undefined) throw new Error("usage: node scenarios/check_pipeline_status.mjs WORK_DIR [--delay SECONDS]")
  const delaySeconds = args.includes("--delay") ? Number(args[args.indexOf("--delay") + 1]) : 20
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
      MEMORY_OS_FAULT: `raise:${sha(POISON)}:convert`,
      KOS_VIEW_BUDGET: String(60 + 45 * delaySeconds + 400),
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
  const verdicts = []
  const check = (label, ok, detail = "") => {
    verdicts.push(ok)
    console.log(`${ok ? "PASS" : "FAIL"}  ${label}${detail ? ` (${detail})` : ""}`)
  }
  const names = Object.keys(result.seen)
  const poisoned = "poisoned.txt"

  // Labels move only forward (queued < taking_in < waiting < running < idle), judged between consecutive observations of
  // the same digest. SPEC-031 AC-8 allows exactly five steps to a lower label, for any file and never by name:
  //  (1) the first observation of a digest may be any label;
  //  (2) idle -> waiting for the item the client reprocessed, from the reprocess call on (old epoch, the restart waits in the queue);
  //  (3) any lower step across a recorded worker exit (an `exited` event between the two observations);
  //  (4) any step where the epoch grew;
  //  (5) running -> waiting at the same epoch when the earlier row ran the conversion and the later one has the
  //      conversion done and the description waiting (the worker took earlier work between the two units).
  const exitTimes = result.exits ?? []
  const lowerSteps = []
  const forward = names.every((name) => {
    const rows = result.seen[name]
    if (rows.length === 0) return false
    return rows.every((row, index) => {
      if (index === 0) return true // (1)
      const before = rows[index - 1]
      if (row.epoch < before.epoch) return false
      if (row.epoch > before.epoch) return true // (4)
      if (ORDER[row.activity] >= ORDER[before.activity]) return true
      const reprocessStep = name === result.reprocessed && before.activity === "idle" && row.activity === "waiting" &&
        result.reprocessCalledAt !== undefined && row.at >= result.reprocessCalledAt // (2)
      const acrossExit = exitTimes.some((at) => before.at <= at && at <= row.at) // (3)
      const betweenUnits = before.activity === "running" && before.running === "convert" && row.activity === "waiting" &&
        row.convertState === "done" && row.describe === "waiting" // (5)
      if (reprocessStep || acrossExit || betweenUnits) return true
      lowerSteps.push(`${name}: ${before.activity} -> ${row.activity} at poll ${row.poll}`)
      return false
    })
  })
  const allowed = "allowed: (1) first observation; (2) idle -> waiting of the reprocessed item from the reprocess call on; " +
    "(3) any lower step across a recorded worker exit; (4) a grown epoch; (5) running -> waiting at the same epoch when " +
    "the earlier row ran the conversion (running: convert) and the later row has convert done and describe waiting"
  check("every label moves only forward, but for the five allowed steps", forward, forward ? "" : `${lowerSteps.join("; ")} | ${allowed}`)
  check("no position repeats within one answer", !events.some((event) => event.event === "repeated_position"))

  // The queue's order is the order in which the worker started the files (read from door.sqlite3).
  const db = new DatabaseSync(join(dir, "data", "mdfy-pipeline", "door.sqlite3"), { readOnly: true })
  try {
    const started = db.prepare("SELECT i.sha256 AS sha, MIN(e.seq) AS seq FROM events e JOIN items i ON i.item_id = e.item_id WHERE e.change = 'step_started' GROUP BY i.sha256 ORDER BY seq").all()
    const rank = new Map(started.map((row, index) => [row.sha, index]))
    const shaOf = (name) => result.refs[name].slice("sha256:".length)
    const asked = (result.firstQueue ?? []).filter((name) => rank.has(shaOf(name)))
    const sorted = [...asked].sort((a, b) => rank.get(shaOf(a)) - rank.get(shaOf(b)))
    check("the queue's order is the order the worker took the files", asked.length > 5 && asked.every((name, index) => name === sorted[index]), `${asked.length} files compared`)

    // The end state of every candidate.
    const ends = names.map((name) => [name, result.seen[name].at(-1)])
    const good = ends.filter(([name]) => name !== poisoned)
    check("27 candidates end final with a note and a failed description (model_refused from the stub)",
      good.length === 27 && good.every(([, row]) => row.final && row.activity === "idle" && row.note && row.describe === "failed" && row.describeReason === "model_refused"),
      `${good.filter(([, row]) => row.final).length} final`)
    const poison = result.seen[poisoned].at(-1)
    check("the poisoned file ends failed with the reason unexpected", poison.final && poison.state === "failed" && poison.convertReason === "unexpected")
    check("the 2 PNG are not_a_candidate in states", result.notes.filter((entry) => entry.name.endsWith(".png")).every((entry) =>
      entry.handOff.kind === "not_handed_over" && entry.handOff.reason === "not_a_candidate"))

    // The killed file: lost 1, a lost unit in its log, then finished.
    const killedRows = result.seen[result.killed]
    const wasLost = killedRows.some((row) => row.lost >= 1)
    const unitsOfKilled = db.prepare("SELECT a.unit, a.released FROM attempts a JOIN items i ON i.item_id = a.item_id WHERE i.sha256 = ?").all(shaOf(result.killed))
    check("the killed file shows lost 1 and ends final", wasLost && killedRows.at(-1).final, `${killedRows.at(-1).lost} lost unit(s), ${unitsOfKilled.length} attempts`)
    check("the killed file's log has a lost run, then a finished one", result.killedLog !== undefined &&
      result.killedLog.units.some(([, ended]) => ended === "lost") && result.killedLog.units.some(([, ended]) => ended === "finished"),
      JSON.stringify(result.killedLog?.units))
    const exited = result.health.events.find((event) => event.event === "exited" && event.signal === "SIGKILL" && event.signalFrom === "exit_code" && event.exitCode === 137)
    check("health shows the exit with its signal and the restart", exited !== undefined &&
      result.health.events.filter((event) => event.event === "ready").length >= 2 && result.health.starts >= 2,
      `${result.health.starts} starts`)

    // The reprocessed item: a new epoch, running, then idle, with started_again in its log.
    const again = result.seen[result.reprocessed] ?? []
    const epochs = new Set(again.map((row) => row.epoch))
    check("the reprocessed item shows a new epoch, running, then idle",
      epochs.size >= 2 && again.at(-1).epoch > 0 && again.at(-1).activity === "idle" && again.some((row) => row.epoch > 0 && (row.activity === "waiting" || row.activity === "running")),
      JSON.stringify(result.reprocessAnswer))
    const changes = db.prepare("SELECT change FROM events e JOIN items i ON i.item_id = e.item_id WHERE i.sha256 = ?").all(shaOf(result.reprocessed)).map((row) => row.change)
    check("its feed shows started_again", changes.includes("restarted") || changes.includes("started_again"))
  } finally {
    db.close()
  }

  // Quiet polling: nothing of the client's reads is relayed from the service, and the view writes only failures.
  const reads = log.filter((row) => row.source === "python" && row.block === "ROUTE_SELECTED" && ["items", "lookup", "queue", "log"].includes(row.route))
  check("0 relayed ROUTE_SELECTED lines for items, lookup, queue or log", reads.length === 0, `${reads.length} lines`)
  check("no host line from the view except VIEW_READ_FAILED", log.every((row) => row.function !== "PipelineView" || row.block === "VIEW_READ_FAILED"))
  const p95 = (values) => percentile(values, 0.95)
  check("each poll of items and of states answers within 1 s at the 95th percentile",
    p95(result.itemsLatency) <= 1000 && p95(result.statesLatency) <= 1000,
    `items p95 ${Math.round(p95(result.itemsLatency))} ms, states p95 ${Math.round(p95(result.statesLatency))} ms over ${result.polls} polls`)
  check("the outage was seen as starting or down", result.outage.length > 0 || result.health.events.some((event) => event.event === "exited"))
  console.log(`INFO  work directory: ${dir}`)
  process.exit(verdicts.every(Boolean) ? 0 : 1)
}
