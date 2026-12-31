// SPEC-061 AC-1 to AC-17 (T-079): agents read the pipeline's processing and the note of a version over the app's /mcp.
//
//   node scenarios/check_mcp_notes.mjs BASE DATA_DIR BLOB_DIR WATCHED LOG WORK [phase]
//
//   BASE     http://127.0.0.1:PORT of a running server with an EMPTY data directory and blob directory, no OPENAI_API_KEY,
//            no MEMORY_OS_* variable (no model role: a text's note ends ready_base / model_not_configured)
//   DATA_DIR the server's data directory (the pipeline's store is DATA_DIR/mdfy-pipeline/door.sqlite3, the Lake's history
//            DATA_DIR/sync.sqlite), read here read-only
//   BLOB_DIR the server's blob directory (listed read-only)
//   WATCHED  an empty folder outside both directories; the script adds it with POST /folders and places invented files in it
//   LOG      the file the server's stderr is appended to (one JSON line per event)
//   WORK     a directory for the generated fixtures, the raw answers and the evidence (created if missing). `main` refuses
//            a WORK that already holds a state.json; `disabled` and `restarted` need the state.json `main` wrote
//   phase    main (default): AC-1..AC-7, AC-9..AC-14, AC-16 (stand part), AC-17, and the part of AC-8 that needs no restart
//            disabled: run once the server was restarted with PIPELINE_DISABLED=true (AC-8, AC-13's disabled pair)
//            restarted: run once the server was restarted again without the variable (AC-8's end; AC-15 over the whole log)
//
// Needs Node with `node:sqlite` and `curl` on the PATH (the foreign Host header of AC-16 cannot be set by `fetch`); no package.
// The data is invented and no model is called. The driver writes only: under WORK (fixtures, raw answers, state.json,
// evidence-<phase>.json) and into WATCHED (the fixtures and their overwrites AC-4 and AC-12 call for). Everything else goes
// through the server (POST /folders, POST /files, /mcp). The pipeline's store and the Lake's history are opened read-only;
// the blob directory is only listed; nothing is written into DATA_DIR or BLOB_DIR.
// Exit code: 0 when every check of the phase passed, 1 when a check failed or the phase stopped on an error.
import { createHash, randomBytes } from "node:crypto"
import { execFileSync } from "node:child_process"
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { setTimeout as sleep } from "node:timers/promises"

const [base, dataDir, blobDir, watched, logFile, work, phase = "main"] = process.argv.slice(2)
if (!work) throw new Error("usage: check_mcp_notes.mjs BASE DATA_DIR BLOB_DIR WATCHED LOG WORK [phase]")
mkdirSync(join(work, "raw"), { recursive: true })
mkdirSync(join(work, "fx"), { recursive: true })
const MARK = "QUOKKA-LANTERN-7"
const ZERO = "sha256:" + "0".repeat(64)
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g
const sha = (b) => createHash("sha256").update(b).digest("hex")
const cid = (b) => "sha256:" + sha(b)
const stateFile = join(work, "state.json")
if (phase === "main" && existsSync(stateFile)) throw new Error(`${stateFile} exists: main needs a new WORK directory`)
if (phase !== "main" && !existsSync(stateFile)) throw new Error(`${stateFile} is missing: run main first`)
const state = existsSync(stateFile) ? JSON.parse(readFileSync(stateFile, "utf8")) : { calls: [], ids: {}, results: {} }
const R = state.results
const ck = (ac, name, ok, detail) => {
  const e = (R[ac] ??= { checks: [], notes: [] })
  e.checks.push({ name, ok: !!ok, ...(ok ? {} : { detail }) })
  if (!ok) console.log("FAIL", ac, name, JSON.stringify(detail)?.slice(0, 600))
}
const note = (ac, text) => { (R[ac] ??= { checks: [], notes: [] }).notes.push(text); console.log("note", ac, text) }
const until = async (fn, secs, label) => {
  const end = Date.now() + secs * 1000
  for (;;) {
    const v = await fn()
    if (v) return v
    if (Date.now() > end) throw new Error("timed out: " + label)
    await sleep(200)
  }
}

// ---------------------------------------------------------------- fixtures
function fixtures() {
  const fx = (n) => join(work, "fx", n)
  if (existsSync(fx("big.txt"))) return fx
  const para = (n, s) => Array.from({ length: n }, (_, i) => `Invented line ${i} of ${s}: the gauge of the lantern shows ${i * 7} metres, marker ${MARK}.`).join("\n") + "\n"
  writeFileSync(fx("a.txt"), para(22, "a"))
  writeFileSync(fx("b.md"), "# Invented b\n\n" + para(22, "b"))
  writeFileSync(fx("b2.md"), "# Invented b, second text\n\n" + para(24, "b-two"))
  writeFileSync(fx("c.txt"), para(22, "c"))
  writeFileSync(fx("u.md"), "# Invented upload\n\n" + para(22, "u"))
  writeFileSync(fx("data.bin"), Buffer.from(Array.from({ length: 2048 }, (_, i) => (i * 37 + 11) & 0xff)))
  for (let i = 0; i < 30; i++) writeFileSync(fx(`small${String(i).padStart(2, "0")}.txt`), `Invented small file ${i}. Marker ${MARK}.\n` + "gauge ".repeat(20 + i) + "\n")
  const ascii = "The quokka carries a lantern across the invented meadow. "
  const cyr = "Квокка несёт фонарь через выдуманный луг. "
  const cjk = "袋鼠提灯穿过虚构的草地。"
  const emo = "🦘🏮🌾 "
  let head = `${MARK} big file\n`
  while (Buffer.byteLength(head) < 1_050_000) head += ascii + cyr + cjk + emo + "\n"
  head += "灯".repeat(23334) + "\n" // 70,002 bytes of 3-byte characters, no other character inside
  while (Buffer.byteLength(head) < 1_150_000) head += ascii + cyr + cjk + emo + "\n"
  let tail = ""
  let k = 0
  while (Buffer.byteLength(head) + Buffer.byteLength(tail) < 3_200_000) tail += emo + cjk + cyr + ascii + `row ${k++}\n`
  const b1 = Buffer.from(head + tail)
  const b2 = Buffer.from(head + tail.replaceAll("袋", "鼠")) // same UTF-8 length, different after the first 1,100,000 bytes
  if (b1.length !== b2.length || Buffer.compare(b1.subarray(0, 1_100_000), b2.subarray(0, 1_100_000)) !== 0) throw new Error("fixture")
  writeFileSync(fx("big.txt"), b1)
  writeFileSync(fx("big2.txt"), b2)
  return fx
}
const fx = fixtures()
const put = (name, to = name) => {
  const dest = join(watched, to)
  mkdirSync(join(dest, ".."), { recursive: true })
  copyFileSync(fx(name), dest)
}

// ---------------------------------------------------------------- MCP client
let sid
let nextId = 1
const post = (msg, headers = {}) =>
  fetch(base + "/mcp", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18", ...(sid ? { "mcp-session-id": sid } : {}), ...headers },
    body: JSON.stringify({ jsonrpc: "2.0", ...msg })
  })
const initResp = await post({ id: nextId++, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "verifier", version: "1" } } })
sid = initResp.headers.get("mcp-session-id")
const init = (await initResp.json()).result
await post({ method: "notifications/initialized" })
const rpc = async (method, params) => (await post({ id: nextId++, method, params })).json()
let rawN = 0
async function tool(ac, name, args, { save = true } = {}) {
  const resp = await rpc("tools/call", { name, arguments: args })
  const r = resp.result
  const texts = r?.content?.map((c) => c.text)
  let json, opId
  if (r?.structuredContent?.operationId) opId = r.structuredContent.operationId
  else if (name === "read_note" && r && !r.isError) { json = JSON.parse(texts[0]); opId = json.operationId }
  else if (r?.isError) opId = texts?.[0]?.match(UUID)?.at(-1)
  if (name === "read_note" && r && !r.isError && !json) json = JSON.parse(texts[0])
  state.calls.push({ ac, tool: name, opId, isError: r?.isError ?? null, rpcError: resp.error?.code ?? null, phase })
  if (save) writeFileSync(join(work, "raw", `${phase}-${ac}-${String(++rawN).padStart(4, "0")}-${name}.json`), JSON.stringify({ args, response: name === "read_note" && texts?.[1] ? { ...resp, result: { ...r, content: [r.content[0], { type: "text", text: `<page ${Buffer.byteLength(texts[1])} bytes>` }] } } : resp }, null, 1))
  return { resp, r, err: resp.error, sc: r?.structuredContent, texts, json, opId }
}
const files = async () => {
  const t = await tool("list", "list_objects", { typeId: "system:file" }, { save: false })
  return t.sc.objects.map((o) => ({ id: o.id, name: o.name, path: o.file.path, folderId: o.file.folderId, contentId: o.file.version?.contentId, size: o.file.version?.size, trashed: o.trashed }))
}
const byPath = async () => Object.fromEntries((await files()).map((f) => [f.path ?? `~${f.id}`, f]))

// ---------------------------------------------------------------- independent state
const door = () => new DatabaseSync(join(dataDir, "mdfy-pipeline", "door.sqlite3"), { readOnly: true })
const rowOf = (contentId) => {
  const db = door()
  try {
    return db.prepare("select sha256, epoch, convert, reason, describe, describe_reason, note_sha256, note_bytes, json_extract(note,'$.markdown') as md from items where sha256 = ?").get(contentId.replace("sha256:", ""))
  } finally { db.close() }
}
const maxSeq = () => { const db = door(); try { return db.prepare("select max(seq) m from events").get().m } finally { db.close() } }
const itemsHash = () => {
  const db = door()
  try {
    const rows = db.prepare("select item_id, sha256, epoch, convert, reason, stage_at, describe, describe_reason, describe_at, note_sha256, note_bytes, receipt from items order by item_id").all()
    return { n: rows.length, hash: sha(JSON.stringify(rows)) }
  } finally { db.close() }
}
const lakeEvents = () => { const db = new DatabaseSync(join(dataDir, "sync.sqlite"), { readOnly: true }); try { return db.prepare("select count(*) n from events").get().n } finally { db.close() } }
const blobList = (dir = blobDir, out = []) => {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name)
    if (e.isDirectory()) blobList(p, out)
    else out.push(`${p.slice(blobDir.length)}:${statSync(p).size}`)
  }
  return out.sort()
}
const logEvents = () => {
  const out = []
  readFileSync(logFile, "utf8").split("\n").forEach((l, i) => {
    if (!l.startsWith("{")) return
    try { const d = JSON.parse(l); d._i = i; d._raw = l; out.push(d) } catch {}
  })
  return out
}
// the number of complete lines in the log: the index the next event will have
const lineCount = () => readFileSync(logFile, "utf8").split("\n").length - 1
const mcpEv = (evs = logEvents()) => evs.filter((e) => e.function === "McpPipeline")
const sameJson = (a, b) => JSON.stringify(a) === JSON.stringify(b)
const mdBytes = (row) => Buffer.from(row.md, "utf8")

const finalState = (v) => v.final === true
async function waitFinal(ac, fileIds, secs = 90) {
  let last
  await until(async () => { last = await tool(ac, "processing", { fileIds }, { save: false }); return last.sc?.versions.every(finalState) }, secs, `final ${fileIds.length}`)
  return last
}

// ================================================================= phases

// ---------------------------------------------------------------- main
async function main() {
  // ---- AC-1
  {
    const tl = (await rpc("tools/list", {})).result.tools
    const names = tl.map((t) => t.name)
    const earlier = ["get_object", "list_objects", "list_types", "get_properties", "create_object", "create_type", "create_property", "add_property", "rename", "set_type", "add_value", "replace_value", "remove_value", "set_text", "trash", "restore", "read_file"]
    ck("AC-1", "both tools listed besides the 17 earlier ones", ["processing", "read_note", ...earlier].every((n) => names.includes(n)) && names.length === 19, names)
    const pat = "^sha256:[0-9a-f]{64}$"
    const rn = tl.find((x) => x.name === "read_note").inputSchema.properties
    const pr = tl.find((x) => x.name === "processing").inputSchema.properties
    ck("AC-1", "the content ID inputs carry the pattern in tools/list", rn.contentId.pattern === pat && rn.noteContentId.pattern === pat && pr.contentIds.items.pattern === pat, { rn, pr })
    for (const n of ["processing", "read_note"]) {
      const t = tl.find((x) => x.name === n)
      ck("AC-1", `${n} strict object schema`, t.inputSchema.type === "object" && t.inputSchema.additionalProperties === false, t.inputSchema)
      ck("AC-1", `${n} hints`, sameJson(t.annotations, { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false }), t.annotations)
    }
    ck("AC-1", "processing has an outputSchema", !!tl.find((x) => x.name === "processing").outputSchema)
    ck("AC-1", "read_note has none", tl.find((x) => x.name === "read_note").outputSchema === undefined)
    const ins = init.instructions
    ck("AC-1", "instructions name both tools", ins.includes("processing") && ins.includes("read_note"))
    ck("AC-1", "point 1: a Markdown note of the current version, outside the Lake", /Markdown note from a file's current version/.test(ins) && /not a text of the Lake/.test(ins) && /outside it/.test(ins))
    ck("AC-1", "point 2: processing says where the pipeline stands", /processing says where the pipeline stands/.test(ins))
    ck("AC-1", "point 3: read_note pages, next, first page's note content ID, again from offset 0", /read_note gives the note in pages/.test(ins) && /next/.test(ins) && /noteContentId/.test(ins) && /start again from offset 0/.test(ins))
    ck("AC-1", "point 4: a note that is not final may still change", /not final may still change/.test(ins))
    ck("AC-1", "overview no longer says every tool changes the Lake", /Most of these tools read and change/.test(ins) && /Two tools, processing and read_note, only read/.test(ins))
    writeFileSync(join(work, "raw", "AC-1-instructions.txt"), ins)
  }

  // ---- AC-7 first (contiguous, nothing else calls the tools meanwhile): malformed input never reaches the tools
  {
    const hexes = Array.from({ length: 201 }, () => "sha256:" + randomBytes(32).toString("hex"))
    const before = lineCount()
    const bads = [
      ["processing", {}], ["processing", { contentIds: ["abc"] }], ["processing", { fileIds: [] }], ["processing", { fileIds: ["x"], bogus: 1 }],
      ["processing", { contentIds: hexes }], ["processing", { fileIds: hexes.slice(0, 100), contentIds: hexes.slice(100, 201) }],
      ["read_note", { fileId: "x", contentId: ZERO }], ["read_note", {}], ["read_note", { contentId: ZERO, offset: -1 }], ["read_note", { contentId: ZERO, maxBytes: 1023 }],
      ["read_note", { contentId: ZERO, maxBytes: 1000001 }], ["read_note", { contentId: ZERO, noteContentId: "abc" }], ["read_note", { contentId: ZERO, bogus: 1 }]
    ]
    const seen = []
    for (const [name, args] of bads) {
      const t = await tool("AC-7", name, args)
      seen.push({ name, keys: Object.keys(args), code: t.err?.code, hasResult: t.r !== undefined })
      ck("AC-7", `${name} ${JSON.stringify(Object.keys(args))}${args.contentIds?.length ? "(" + args.contentIds.length + ")" : ""} is -32602 with no result`, t.err?.code === -32602 && t.r === undefined, t.resp)
    }
    const after = lineCount()
    const between = mcpEv().filter((e) => e._i >= before && e._i < after)
    ck("AC-7", "no McpPipeline event between the first and the last malformed call", between.length === 0, between.map((e) => e.block))
    note("AC-7", `${bads.length} calls; log lines ${before}..${after}`)
  }

  // ---- stand: folder and files
  {
    const none = (await files()).length === 0 && readdirSync(watched).length === 0 && blobList().length === 0
    const dbEmpty = !existsSync(join(dataDir, "mdfy-pipeline", "door.sqlite3")) || (() => { const db = door(); try { return db.prepare("select count(*) n from items").get().n === 0 } finally { db.close() } })()
    ck("setup", "the stand starts empty: no file in the Lake, none in WATCHED or the blob directory, no pipeline item", none && dbEmpty, { none, dbEmpty })
    if (!(none && dbEmpty)) throw new Error("the stand is not empty: main needs a new data directory, blob directory and watched folder")
  }
  // A new, empty library asks for the graph's setup before its first folder (apps/server/src/FirstFolder.ts).
  await tool("setup", "create_object", { name: "An invented book" }, { save: false })
  const addedResp = await fetch(base + "/folders", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ path: watched }) })
  note("setup", `POST /folders answered ${addedResp.status} ${(await addedResp.text()).slice(0, 200)}`)
  for (const n of ["a.txt", "b.md", "data.bin", "big.txt"]) put(n)
  const idx = await until(async () => { const m = await byPath(); return ["a.txt", "b.md", "data.bin", "big.txt"].every((p) => m[p]?.contentId) && m }, 30, "files listed")
  const A = idx["a.txt"], B = idx["b.md"], BIG = idx["big.txt"], BIN = idx["data.bin"]
  state.ids = { a: A.id, b: B.id, big: BIG.id, bin: BIN.id, aContent: A.contentId, bContent: B.contentId, bigContent: BIG.contentId, binContent: BIN.contentId }
  ck("setup", "content IDs are the SHA-256 of the fixtures' bytes", A.contentId === cid(readFileSync(fx("a.txt"))) && B.contentId === cid(readFileSync(fx("b.md"))) && BIG.contentId === cid(readFileSync(fx("big.txt"))) && BIN.contentId === cid(readFileSync(fx("data.bin"))))

  // ---- AC-2
  let lastAc2
  const seenAc2 = []
  {
    const ids = [A.id, B.id, BIG.id]
    await until(async () => {
      lastAc2 = await tool("AC-2", "processing", { fileIds: ids })
      seenAc2.push(lastAc2.sc.versions.map((v) => v.state).join(","))
      return lastAc2.sc.versions.every(finalState)
    }, 90, "AC-2 final")
    const sc = lastAc2.sc
    note("AC-2", `states seen per poll: ${[...new Set(seenAc2)].join(" | ")} (${seenAc2.length} polls)`)
    ck("AC-2", "pipeline ready, notHeld empty, operationId a UUID", sameJson(sc.pipeline, { state: "ready" }) && sc.notHeld.length === 0 && /^[0-9a-f-]{36}$/.test(sc.operationId), sc)
    for (const [f, v] of [[A, sc.versions[0]], [B, sc.versions[1]], [BIG, sc.versions[2]]]) {
      const row = rowOf(f.contentId)
      ck("AC-2", `${f.path}: ids`, v.fileId === f.id && v.contentId === f.contentId, v)
      ck("AC-2", `${f.path}: ready_base/model_not_configured/final/not running`, v.state === "ready_base" && v.why === "model_not_configured" && v.final === true && v.running === false, v)
      ck("AC-2", `${f.path}: note = store row`, v.note?.contentId === "sha256:" + row.note_sha256 && v.note.bytes === row.note_bytes && v.note.epoch === row.epoch, { v: v.note, row: { s: row.note_sha256, b: row.note_bytes, e: row.epoch } })
      ck("AC-2", `${f.path}: stages = store row`, v.stages?.epoch === row.epoch && v.stages.convert.state === row.convert && v.stages.describe.state === row.describe && v.stages.describe.reason === row.describe_reason && row.convert === "done" && row.describe === "skipped" && row.describe_reason === "model_not_configured", { st: v.stages, row: { c: row.convert, d: row.describe, r: row.describe_reason } })
    }
  }

  // ---- AC-5
  {
    const t = await until(async () => { const x = await tool("AC-5", "processing", { fileIds: [BIN.id] }); return x.sc.versions[0].final && x }, 60, "AC-5 final")
    const v = t.sc.versions[0]
    const row = rowOf(BIN.contentId)
    ck("AC-5", "processing: not_supported / unsupported_source / final / no note / convert skipped", v.state === "not_supported" && v.why === "unsupported_source" && v.final === true && v.note === null && v.stages?.convert?.state === "skipped" && v.stages.convert.reason === "unsupported_source", v)
    ck("AC-5", "row: convert skipped, unsupported_source, note_sha256 null", row.convert === "skipped" && row.reason === "unsupported_source" && row.note_sha256 === null, row)
    const n = await tool("AC-5", "read_note", { fileId: BIN.id })
    ck("AC-5", "read_note: isError false, one content item, found false, no_note", n.r.isError === false && n.texts.length === 1 && n.json.found === false && n.json.reason === "no_note" && n.sc === undefined, n.resp)
  }

  // ---- AC-9
  {
    const t = await tool("AC-9", "read_note", { fileId: A.id })
    const row = rowOf(A.contentId)
    const j = t.json
    ck("AC-9", "isError false, no structuredContent, two text items", t.r.isError === false && t.sc === undefined && t.r.content.length === 2 && t.r.content.every((c) => c.type === "text"), t.resp)
    ck("AC-9", "JSON fields", j.found === true && j.fileId === A.id && j.contentId === A.contentId && j.note.contentId === "sha256:" + row.note_sha256 && j.note.bytes === row.note_bytes && j.note.epoch === row.epoch && j.state === "ready_base" && j.why === "model_not_configured" && j.final === true && j.describe.state === row.describe && j.describe.reason === row.describe_reason && sameJson(j.page, { offset: 0, bytes: j.note.bytes, next: null }), j)
    const text = t.texts[1]
    ck("AC-9", "page text = the store's note, size, digest, header names the source digest", text === row.md && Buffer.byteLength(text) === j.note.bytes && sha(text) === row.note_sha256 && new RegExp(`^sha256: ${A.contentId.slice(7)}$`, "m").test(text.split("\n---")[0]), { len: text.length })
  }

  // ---- AC-10 (a)
  {
    const t = await tool("AC-10", "read_note", { contentId: A.contentId })
    const g = await (await fetch(base + "/notes/" + A.contentId)).json()
    const j = t.json
    ck("AC-10", "by content ID: fileId null, equals GET /notes", j.fileId === null && j.note.contentId === "sha256:" + g.sha256 && j.note.epoch === g.epoch && j.state === g.processing.state && j.why === g.processing.why && j.final === g.processing.final && t.texts[1] === g.markdown, { j, g: { sha: g.sha256, p: g.processing } })
  }

  // ---- AC-16 stand part
  {
    const t = await tool("AC-16", "read_file", { id: A.id })
    ck("AC-16", "read_file: JSON text item, then the file's text, no structuredContent", t.r.isError !== true && t.sc === undefined && t.r.content.length >= 2 && JSON.parse(t.texts[0]) !== undefined, t.resp?.result?.content?.map((c) => c.type))
    const body = t.r.content.slice(1).map((c) => c.text ?? c.blob ?? "").join("")
    ck("AC-16", "read_file: the bytes are the fixture's", body === readFileSync(fx("a.txt"), "utf8") || t.r.content[1]?.text === readFileSync(fx("a.txt"), "utf8"), { items: t.r.content.map((c) => c.type), first: t.texts[0]?.slice(0, 200) })
    const curl = (...h) => execFileSync("curl", ["-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST", base + "/mcp", "-H", "content-type: application/json", "-H", "accept: application/json, text/event-stream", "-H", "mcp-protocol-version: 2025-06-18", "-H", `mcp-session-id: ${sid}`, ...h, "-d", JSON.stringify({ jsonrpc: "2.0", id: 99, method: "tools/call", params: { name: "read_note", arguments: { fileId: A.id } } })]).toString()
    const mcpBefore = mcpEv().length
    const o = curl("-H", "Origin: http://evil.example")
    const h = curl("-H", "Host: evil.example")
    const ok = curl()
    ck("AC-16", "foreign Origin gets 403", o === "403", o)
    ck("AC-16", "foreign Host gets 403", h === "403", h)
    ck("AC-16", "the same call without the foreign header is 200 (control)", ok === "200", ok)
    note("AC-16", `foreign Origin ${o}, foreign Host ${h}, control ${ok}; McpPipeline events from the three curl calls: ${mcpEv().length - mcpBefore} (control call counts one)`)
  }

  // ---- AC-3 (a)
  {
    const names = Array.from({ length: 30 }, (_, i) => `small${String(i).padStart(2, "0")}.txt`)
    for (const n of names) put(n)
    const idx2 = await until(async () => { const m = await byPath(); return names.every((n) => m[n]?.contentId) && m }, 30, "30 listed")
    const ids = names.map((n) => idx2[n].id)
    const hist = ids.map(() => [])
    let polls = 0, firstAllFinal = false
    await until(async () => {
      const t = await tool("AC-3", "processing", { fileIds: ids }, { save: false })
      polls++
      t.sc.versions.forEach((v, i) => hist[i].push({ s: v.state, f: v.final, n: !!v.note }))
      if (polls === 1) firstAllFinal = t.sc.versions.every(finalState)
      return t.sc.versions.every(finalState)
    }, 60, "30 final")
    const flat = hist.flat()
    const seenStates = [...new Set(flat.map((x) => x.s))]
    ck("AC-3", "(a) never not_supported / not_read / unavailable", !seenStates.some((s) => ["not_supported", "not_read", "unavailable"].includes(s)), seenStates)
    ck("AC-3", "(a) not final => final false and (no note, or enriching with the base note)", flat.every((x) => x.f === true || (x.f === false && (!x.n || x.s === "enriching"))), flat.filter((x) => !x.f))
    ck("AC-3", "(a) once final, never otherwise again", hist.every((h) => { const i = h.findIndex((x) => x.f); return i < 0 || h.slice(i).every((x) => x.f && x.s === h[i].s) }), hist.filter((h) => h.some((x, i) => x.f && h[i + 1] && !h[i + 1].f)))
    ck("AC-3", "(a) all 30 end ready_base", hist.every((h) => h.at(-1).s === "ready_base" && h.at(-1).f), hist.map((h) => h.at(-1).s))
    note("AC-3", `(a) ${polls} polls (200 ms apart); states seen: ${seenStates.join(", ")}; first answer already all final: ${firstAllFinal}; the not-final window was ${firstAllFinal ? "NOT observed (took-in faster than the first call)" : "observed"}`)
    state.ids.small = ids
  }

  // ---- AC-4
  const bFormer = B.contentId
  {
    put("a.txt", "copy/a-copy.txt")
    copyFileSync(fx("b2.md"), join(watched, "b.md"))
    const b2c = cid(readFileSync(fx("b2.md")))
    const m = await until(async () => { const x = await byPath(); return x["copy/a-copy.txt"]?.contentId && x["b.md"]?.contentId === b2c && x }, 60, "copy listed and b.md replaced")
    await waitFinal("AC-4", [m["copy/a-copy.txt"].id, B.id])
    const t = await tool("AC-4", "processing", { contentIds: [A.contentId, bFormer, ZERO] })
    const vs = t.sc.versions
    const holders = (await files()).filter((f) => f.contentId === A.contentId).map((f) => f.id).sort()
    ck("AC-4", "two versions, in file-ID order, with a.txt's content", vs.length === 2 && vs.every((v) => v.contentId === A.contentId) && sameJson(vs.map((v) => v.fileId), holders) && holders.includes(A.id) && holders.includes(m["copy/a-copy.txt"].id), { vs: vs.map((v) => [v.fileId, v.contentId]), holders })
    ck("AC-4", "notHeld is exactly b.md's former content ID and the zero ID; no refusal", sameJson(t.sc.notHeld, [bFormer, ZERO]) && t.r.isError === false, t.sc.notHeld)
    state.ids.copy = m["copy/a-copy.txt"].id
    state.ids.bNewContent = b2c
    state.ids.bFormer = bFormer
    state.ids.ac4op = t.opId
    // AC-10 (b)
    const rowFormer = rowOf(bFormer)
    const rowNew = rowOf(b2c)
    const f1 = await tool("AC-10", "read_note", { contentId: bFormer })
    const f2 = await tool("AC-10", "read_note", { fileId: B.id })
    ck("AC-10", "by b.md's former content ID: the former row's note", f1.json.fileId === null && f1.json.contentId === bFormer && f1.json.note.contentId === "sha256:" + rowFormer.note_sha256 && f1.texts[1] === rowFormer.md && f1.json.note.epoch === rowFormer.epoch, f1.json)
    ck("AC-10", "by b.md's file ID: the note of the new content, its row", f2.json.fileId === B.id && f2.json.contentId === b2c && f2.json.note.contentId === "sha256:" + rowNew.note_sha256 && f2.texts[1] === rowNew.md && rowNew.note_sha256 !== rowFormer.note_sha256, f2.json)
    ck("AC-10", "(control) the former note differs from the new one and the file's ID did not change", rowFormer.md !== rowNew.md && f2.json.fileId === B.id)
  }

  // ---- AC-11
  {
    const row = rowOf(BIG.contentId)
    const noteBuf = mdBytes(row)
    const run = Buffer.from("灯灯灯灯")
    const runStart = noteBuf.indexOf(run)
    const insideChar = runStart + 3 + 1 // one byte after the start of a character inside the run
    for (const maxBytes of [undefined, 1_000_000]) {
      const label = maxBytes ?? "default(32000)"
      const mb = maxBytes ?? 32000
      const pg = await pagesOf("AC-11", { fileId: BIG.id }, maxBytes)
      state.ids.ac11reads = (state.ids.ac11reads ?? 0) + pg.length
      const okPages = pg.every((p) => !p.err)
      ck("AC-11", `${label}: no page refused`, okPages, pg.find((p) => p.err))
      let prevNext = 0, good = true, short = 0
      const bufs = []
      const detail = []
      for (const p of pg) {
        if (p.err) break
        const sz = Buffer.byteLength(p.text)
        const last = p.j.page.next === null
        const o = p.j.page.offset === prevNext && sz > 0 && sz === p.j.page.bytes && sz <= mb && (last || sz >= mb - 3) && p.j.note.contentId === "sha256:" + row.note_sha256
        if (!o) { good = false; detail.push({ off: p.j.page.offset, prevNext, sz, bytes: p.j.page.bytes }) }
        if (!last && sz < mb) short++
        prevNext = p.j.page.next
        bufs.push(Buffer.from(p.text))
      }
      const joined = Buffer.concat(bufs)
      ck("AC-11", `${label}: every page chains by next, non-empty, size = page.bytes <= maxBytes and >= maxBytes-3 unless last, same note.contentId`, good, detail.slice(0, 3))
      ck("AC-11", `${label}: pages joined = note.bytes = store's note, SHA-256 = items.note_sha256`, joined.length === row.note_bytes && Buffer.compare(joined, noteBuf) === 0 && sha(joined) === row.note_sha256, { len: joined.length, bytes: row.note_bytes })
      if (!maxBytes) {
        ck("AC-11", "default: at least 90 pages", pg.length >= 90, pg.length)
        ck("AC-11", "default: at least one non-last page shorter than maxBytes (a cut inside the 3-byte run)", short >= 1, short)
        note("AC-11", `default: ${pg.length} pages, ${short} non-last pages shorter than 32000`)
      } else note("AC-11", `maxBytes 1000000: ${pg.length} pages`)
    }
    const o1 = await tool("AC-11", "read_note", { fileId: BIG.id, offset: row.note_bytes })
    const o2 = await tool("AC-11", "read_note", { fileId: BIG.id, offset: insideChar })
    ck("AC-11", "offset = note.bytes: isError, names the offset and the size", o1.r.isError === true && o1.texts[0].includes(String(row.note_bytes)) && o1.opId !== undefined, o1.texts)
    ck("AC-11", "offset inside a character: isError, names the offset and the size", o2.r.isError === true && o2.texts[0].includes(String(insideChar)) && o2.texts[0].includes(String(row.note_bytes)), o2.texts)
    note("AC-11", `inside-character offset ${insideChar} (run starts at ${runStart}); message: ${o2.texts[0]}`)
    const o0 = await tool("AC-11", "read_note", { fileId: BIG.id, offset: 0, maxBytes: 1024 })
    ck("AC-11", "(control) offset 0, maxBytes 1024 reads", o0.r.isError === false && o0.json.page.bytes >= 1021)
    state.ids.ac11reads += 1
  }

  // ---- AC-6
  {
    const Z = "00000000-0000-0000-0000-000000000000"
    const t1 = await tool("AC-6", "processing", { fileIds: [A.id, Z] })
    const t2 = await tool("AC-6", "processing", { fileIds: ["system:thing"] })
    const t3 = await tool("AC-6", "read_note", { fileId: Z })
    const GENERIC = /internal error|internalerror|InternalError/i
    for (const [lbl, t, id, kind] of [["unknown id in processing", t1, Z, /unknown|no object|no such|not found|doesn't|does not/i], ["system:thing in processing", t2, "system:thing", /not a file/i], ["unknown id in read_note", t3, Z, /unknown|no object|no such|not found|doesn't|does not/i]]) {
      const m = t.texts?.[0] ?? ""
      ck("AC-6", `${lbl}: isError, no structuredContent, no versions`, t.r?.isError === true && t.sc === undefined && !m.includes('"versions"'), t.resp)
      ck("AC-6", `${lbl}: names the ID, says what is wrong, holds an operation ID, not generic`, m.includes(id) && kind.test(m) && UUID.test(m) && !GENERIC.test(m), m)
      UUID.lastIndex = 0
      note("AC-6", `${lbl}: ${m}`)
    }
    note("AC-6", "the 'in the tool's tests' half (more than 200 versions, no version yet, view mismatch, view refusing the list, thrown errors) is run in McpPipeline.test.ts (see the scenario)")
  }

  // ---- AC-17
  {
    const bytes = readFileSync(fx("u.md"))
    const up = await (await fetch(base + "/files?name=u.md", { method: "POST", body: bytes })).json()
    state.ids.upload = up.id
    const uc = cid(bytes)
    const all = await files()
    const f = all.find((x) => x.id === up.id)
    ck("AC-17", "list_objects shows the file with folderId null and path null", f && f.folderId === null && f.path === null && f.contentId === uc, f)
    const t = await until(async () => { const x = await tool("AC-17", "processing", { fileIds: [up.id] }); return x.sc.versions[0].final && x }, 60, "upload final")
    const v = t.sc.versions[0]
    const row = rowOf(uc)
    ck("AC-17", "by file ID: ready_base / model_not_configured / final, note = row", v.state === "ready_base" && v.why === "model_not_configured" && v.final && v.note.contentId === "sha256:" + row.note_sha256, v)
    const t2 = await tool("AC-17", "processing", { contentIds: [uc] })
    ck("AC-17", "by content ID: listed with the upload's file ID, notHeld empty", t2.sc.versions.length === 1 && t2.sc.versions[0].fileId === up.id && t2.sc.notHeld.length === 0, t2.sc)
    const n = await tool("AC-17", "read_note", { fileId: up.id })
    ck("AC-17", "read_note: found, fileId = upload, one page equal to the store's note, SHA-256 = the note's digest", n.json.found === true && n.json.fileId === up.id && n.texts[1] === row.md && sha(n.texts[1]) === row.note_sha256 && n.json.page.next === null, n.json)
    state.ids.uploadContent = uc
    state.ids.uploadOp = n.opId
  }

  // ---- AC-13 (enabled)
  await ac13("AC-13", "enabled")

  // ---- AC-14
  {
    const all = await files()
    const ids = all.map((f) => f.id)
    await waitFinal("AC-14", ids)
    const snap = () => ({ lake: lakeEvents(), seq: maxSeq(), items: itemsHash(), blobs: blobList() })
    const s0 = snap()
    const lines0 = lineCount()
    let calls = 0
    for (let i = 0; i < 50; i++) { await tool("AC-14", "processing", { fileIds: ids }, { save: false }); calls++ }
    for (let i = 0; i < 25; i++) { await tool("AC-14", "read_note", { fileId: A.id }, { save: false }); calls++ }
    let offset = 0, nc
    for (let i = 0; i < 25; i++) {
      const t = await tool("AC-14", "read_note", { fileId: BIG.id, offset, ...(nc ? { noteContentId: nc } : {}) }, { save: false })
      nc ??= t.json.note.contentId
      offset = t.json.page.next
      calls++
    }
    const s1 = snap()
    ck("AC-14", "Lake history: same number of events", s0.lake === s1.lake, [s0.lake, s1.lake])
    ck("AC-14", "pipeline events: same max(seq)", s0.seq === s1.seq, [s0.seq, s1.seq])
    ck("AC-14", "pipeline items: same rows", sameJson(s0.items, s1.items), [s0.items, s1.items])
    ck("AC-14", "blob directory: same files", sameJson(s0.blobs, s1.blobs), [s0.blobs.length, s1.blobs.length])
    const evs = mcpEv().filter((e) => e._i >= lines0)
    const ops = new Set(evs.map((e) => e.operation_id))
    ck("AC-14", "100 operations of McpPipeline, none with an importance-10 event", calls === 100 && ops.size === 100 && !evs.some((e) => e.importance === 10), { calls, ops: ops.size, imp10: evs.filter((e) => e.importance === 10).map((e) => e.block) })
    note("AC-14", `before/after: lake events ${s0.lake}/${s1.lake}, max(seq) ${s0.seq}/${s1.seq}, items ${s0.items.n} rows hash ${s0.items.hash.slice(0, 12)}/${s1.items.hash.slice(0, 12)}, blob files ${s0.blobs.length}/${s1.blobs.length}`)
  }

  // ---- AC-12 (changes big.txt)
  {
    const row1 = rowOf(BIG.contentId)
    const p1 = await tool("AC-12", "read_note", { fileId: BIG.id, offset: 0, maxBytes: 1_000_000 })
    const next = p1.json.page.next
    const nc1 = p1.json.note.contentId
    copyFileSync(fx("big2.txt"), join(watched, "big.txt"))
    const newC = cid(readFileSync(fx("big2.txt")))
    await until(async () => (await byPath())["big.txt"]?.contentId === newC, 60, "big.txt replaced")
    await until(async () => { const x = await tool("AC-12", "processing", { fileIds: [BIG.id] }, { save: false }); return x.sc.versions[0].final && x.sc.versions[0].contentId === newC }, 90, "big2 final")
    const row2 = rowOf(newC)
    const ch = await tool("AC-12", "read_note", { fileId: BIG.id, offset: next, maxBytes: 1_000_000, noteContentId: nc1 })
    const m = ch.texts?.[0] ?? ""
    ck("AC-12", "with noteContentId: isError; names new note content ID, its epoch, the new content ID; says to start again from offset 0", ch.r.isError === true && m.includes("sha256:" + row2.note_sha256) && m.includes(newC) && m.includes(`epoch ${row2.epoch}`) && /offset 0/.test(m), m)
    note("AC-12", `refusal message: ${m}`)
    ck("AC-12", "the new note differs (control)", row2.note_sha256 !== row1.note_sha256, [row1.note_sha256, row2.note_sha256])
    const nw = await tool("AC-12", "read_note", { fileId: BIG.id, offset: next, maxBytes: 1_000_000 })
    ck("AC-12", "without noteContentId: page given, carries the new contentId and note.contentId, both different from page 1's", nw.r.isError === false && nw.json.contentId === newC && nw.json.contentId !== p1.json.contentId && nw.json.note.contentId === "sha256:" + row2.note_sha256 && nw.json.note.contentId !== nc1, nw.json ?? nw.texts)
    const fm = await tool("AC-12", "read_note", { contentId: BIG.contentId, offset: next, maxBytes: 1_000_000, noteContentId: nc1 })
    const oldBuf = mdBytes(row1)
    ck("AC-12", "by the former content ID with noteContentId: given, and the former note's", fm.r.isError === false && fm.json.note.contentId === nc1 && fm.texts[1] === oldBuf.subarray(next, next + fm.json.page.bytes).toString("utf8"), fm.json ?? fm.texts)
    state.ids.ac12 = { newC, nc1, newNote: "sha256:" + row2.note_sha256, ops: { ch: ch.opId, nw: nw.opId, fm: fm.opId }, row1sha: row1.note_sha256, row2sha: row2.note_sha256 }
    state.ids.bigNow = newC
  }

  // ---- AC-16 tests and AC-3(b) are run separately; trace checks
  traceMain()
  state.ids.mainEndLine = lineCount()
}

async function pagesOf(ac, args, maxBytes, limit = Infinity) {
  const out = []
  let offset = 0, nc
  while (out.length < limit) {
    const t = await tool(ac, "read_note", { ...args, offset, ...(maxBytes ? { maxBytes } : {}), ...(nc ? { noteContentId: nc } : {}) }, { save: false })
    if (t.r.isError || !t.json) { out.push({ err: t.texts?.[0] ?? JSON.stringify(t.resp) }); break }
    nc ??= t.json.note.contentId
    out.push({ j: t.json, text: t.texts[1] })
    if (t.json.page.next === null) break
    offset = t.json.page.next
  }
  return out
}

async function routeProcessing(versions) {
  const r = await fetch(base + "/processing", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ versions }) })
  return { json: await r.json(), opId: r.headers.get("x-operation-id") }
}
const STATES = ["queued", "converting", "enriching", "ready", "ready_base", "not_read", "not_supported", "not_handed_over", "not_watched", "unavailable"]
async function ac13(ac, tag) {
  const all = await files()
  const versions = all.map((f) => ({ fileId: f.id, contentId: f.contentId }))
  state.ids[`ac13_${tag}`] = []
  for (let round = 0; round < 3; round++) {
    const route = await routeProcessing(versions)
    const t = await tool(ac, "processing", { fileIds: all.map((f) => f.id) })
    cmpRoute(ac, `${tag} round ${round + 1}`, route.json, t.sc, versions.length)
    state.ids[`ac13_${tag}`].push({ tool: t.opId, route: route.opId })
  }
}
// The route's own PROCESSING_READ event of a paired call and the tool's MCP_PROCESSING_READ: same versions, pipeline and count per state.
function sameReadEvents(ac, label, pair) {
  const ev = logEvents()
  const r = ev.find((e) => e.block === "PROCESSING_READ" && e.operation_id === pair.route)
  const t = ev.find((e) => e.block === "MCP_PROCESSING_READ" && e.operation_id === pair.tool)
  ck(ac, `trace ${label}: the route's PROCESSING_READ (by its x-operation-id) and the tool's MCP_PROCESSING_READ have the same versions, pipeline and count per state`, !!r && !!t && r.versions === t.versions && r.pipeline === t.pipeline && STATES.every((k) => r[k] === t[k]), { r, t })
}
function cmpRoute(ac, label, route, sc, n) {
  ck(ac, `${label}: pipeline equals the route's`, sameJson(route.pipeline, sc.pipeline), [route.pipeline, sc.pipeline])
  ck(ac, `${label}: ${n} versions both sides`, route.versions.length === n && sc.versions.length === n, [route.versions.length, sc.versions.length])
  const diffs = []
  sc.versions.forEach((v, i) => {
    const r = route.versions[i]
    const same = v.state === r.state && v.why === r.why && v.final === r.final && (r.running === undefined ? v.running === false : v.running === r.running) && (r.note === true ? v.note?.contentId === "sha256:" + r.noteSha256 : v.note === null) && v.contentId === r.contentId
    if (!same) diffs.push({ v: { s: v.state, w: v.why, f: v.final, r: v.running, n: v.note?.contentId }, r })
  })
  ck(ac, `${label}: per version state, why, final, running, note equal`, diffs.length === 0, diffs.slice(0, 3))
}

// ---------------------------------------------------------------- AC-8 phases
async function disabled() {
  put("c.txt")
  const m = await until(async () => { const x = await byPath(); return x["c.txt"]?.contentId && x }, 30, "c.txt listed")
  state.ids.c = m["c.txt"].id
  state.ids.cContent = m["c.txt"].contentId
  const ids = [state.ids.a, state.ids.bin, m["c.txt"].id]
  const versions = [state.ids.a, state.ids.bin, m["c.txt"].id].map((id) => { const f = Object.values(m).find((x) => x.id === id); return { fileId: id, contentId: f.contentId } })
  const t = await tool("AC-8", "processing", { fileIds: ids })
  const n = await tool("AC-8", "read_note", { fileId: state.ids.a })
  const routeAnswer = await routeProcessing(versions)
  const route = routeAnswer.json
  await sleep(300)
  const sc = t.sc
  ck("AC-8", "processing: isError false, pipeline down/disabled", t.r.isError === false && sameJson(sc.pipeline, { state: "down", reason: "disabled" }), sc?.pipeline)
  ck("AC-8", "every version unavailable / pipeline_down / not final / note null / stages null", sc.versions.length === 3 && sc.versions.every((v) => v.state === "unavailable" && v.why === "pipeline_down" && v.final === false && v.note === null && v.stages === null), sc.versions)
  ck("AC-8", "read_note: isError false, found false, pipeline_unavailable, one content item", n.r.isError === false && n.texts.length === 1 && n.json.found === false && n.json.reason === "pipeline_unavailable" && sameJson(n.json.pipeline, { state: "down", reason: "disabled" }), n.json)
  cmpRoute("AC-8", "disabled pair vs POST /processing", route, sc, 3)
  cmpRoute("AC-13", "disabled pair (AC-8's)", route, sc, 3)
  sameReadEvents("AC-13", "disabled pair", { tool: t.opId, route: routeAnswer.opId })
  state.ids.disabledEndLine = lineCount()
  state.ids.ac8 = { proc: t.opId, note: n.opId }
  note("AC-8", `POST /processing answered ${JSON.stringify(route)}`)
  writeFileSync(join(work, "raw", "AC-8-route-disabled.json"), JSON.stringify(route, null, 1))
  const ev = logEvents()
  ck("AC-8", "log: the host reports PIPELINE_DISABLED at the restart (after the main phase)", ev.some((e) => e.function === "PipelineProcess" && e.block === "PIPELINE_DISABLED" && e._i >= state.ids.mainEndLine), "no PipelineProcess PIPELINE_DISABLED event after the main phase")
  const rd = ev.find((e) => e.block === "MCP_PROCESSING_READ" && e.operation_id === t.opId)
  ck("AC-8", "log: MCP_PROCESSING_READ pipeline=down unavailable=3", rd && String(rd.pipeline).includes("down") && rd.unavailable === 3, rd)
  const ab = ev.find((e) => e.block === "MCP_NOTE_ABSENT" && e.operation_id === n.opId)
  ck("AC-8", "log: MCP_NOTE_ABSENT reason=pipeline_unavailable pipeline=down", ab && ab.reason === "pipeline_unavailable" && String(ab.pipeline).includes("down"), ab)
}

async function restarted() {
  const c = state.ids.c
  const t = await until(async () => { const x = await tool("AC-8", "processing", { fileIds: [c] }); return x.sc.versions[0].final && x }, 90, "c.txt final")
  const v = t.sc.versions[0]
  const row = rowOf(state.ids.cContent)
  ck("AC-8", "after restart: c.txt ready_base, final, note digest = row's note_sha256", sameJson(t.sc.pipeline, { state: "ready" }) && v.state === "ready_base" && v.final && v.note.contentId === "sha256:" + row.note_sha256, v)
  const n = await tool("AC-8", "read_note", { fileId: c })
  ck("AC-8", "after restart: read_note gives the note (digest = row's)", n.json.found === true && sha(n.texts[1]) === row.note_sha256 && n.texts[1] === row.md, n.json)
  // trace for the restarted run: log after the last STARTED
  const ev = logEvents()
  const run = ev.filter((e) => e._i >= state.ids.disabledEndLine)
  const dg = state.ids.cContent.slice(7)
  const ch = run.filter((e) => e.block === "MCP_PROCESSING_CHANGED" && e.digest === dg)
  const hi = run.find((e) => e.block === "HANDOFF_ENQUEUED" && e.digest === dg)
  const su = run.find((e) => e.block === "SUBMITTED" && e.digest === dg)
  const oc = run.find((e) => e.block === "OUTCOME" && e.digest === dg)
  ck("AC-8", "trace: c.txt's first CHANGED has from=none and the last to=ready_base", ch.length >= 1 && ch[0].from === "none" && ch.at(-1).to === "ready_base" && ch.at(-1).note_sha256 === row.note_sha256, ch.map((e) => [e.from, e.to]))
  ck("AC-8", "trace: HANDOFF_ENQUEUED and SUBMITTED precede the last CHANGED; an OUTCOME for the digest is in the run", hi && su && hi._i < ch.at(-1)._i && su._i < ch.at(-1)._i && oc, { hi: hi?._i, su: su?._i, oc: oc?._i, last: ch.at(-1)?._i })
  note("AC-8", `restarted run: ${ch.map((e) => `${e.from}->${e.to}`).join(", ")}; HANDOFF_ENQUEUED line ${hi?._i} (origin ${hi?.origin}), SUBMITTED ${su?._i}, OUTCOME ${oc?._i}, last CHANGED ${ch.at(-1)?._i}`)
  ac15()
}

// ---------------------------------------------------------------- traces (main phase)
function traceMain() {
  const ev = logEvents()
  const M = (b) => ev.filter((e) => e.block === b)
  const ids = state.ids
  const dg = (c) => c.slice(7)
  // AC-2
  for (const [lbl, c, fid] of [["a.txt", ids.aContent, ids.a], ["b.md", ids.bContent, ids.b], ["big.txt", ids.bigContent, ids.big]]) {
    const row = rowOf(c)
    const ch = M("MCP_PROCESSING_CHANGED").filter((e) => e.digest === dg(c) && e.file_id === fid)
    const hi = M("HANDOFF_ENQUEUED").find((e) => e.digest === dg(c) && e.file_id === fid)
    const su = M("SUBMITTED").find((e) => e.digest === dg(c) && e.file_id === fid)
    const oc = M("OUTCOME").find((e) => e.digest === dg(c))
    const last = ch.at(-1)
    ck("AC-2", `trace ${lbl}: CHANGED from=none first; last to=ready_base why=model_not_configured final=true note_sha256 = row`, ch[0]?.from === "none" && last?.to === "ready_base" && last?.why === "model_not_configured" && last?.final === true && last?.note_sha256 === row.note_sha256, ch.map((e) => [e.from, e.to, e.why]))
    ck("AC-2", `trace ${lbl}: HANDOFF_ENQUEUED and SUBMITTED precede the last CHANGED; OUTCOME exists`, hi && su && hi._i < last._i && su._i < last._i && !!oc, { hi: hi?._i, su: su?._i, oc: oc?._i, last: last?._i })
    note("AC-2", `${lbl}: CHANGED ${ch.map((e) => `${e.from}->${e.to}`).join(", ")}; HANDOFF line ${hi?._i}, SUBMITTED ${su?._i}, OUTCOME ${oc?._i}, last CHANGED ${last?._i}`)
  }
  const ac2reads = state.calls.filter((c) => c.ac === "AC-2" && c.tool === "processing")
  const rd = M("MCP_PROCESSING_READ").find((e) => e.operation_id === ac2reads.at(-1).opId)
  ck("AC-2", "trace: one MCP_PROCESSING_READ per call, the last with ready_base=3", ac2reads.every((c) => M("MCP_PROCESSING_READ").filter((e) => e.operation_id === c.opId).length === 1) && rd?.ready_base === 3, rd)
  // AC-3 (a)
  {
    const small = new Set(ids.small)
    const ch = M("MCP_PROCESSING_CHANGED").filter((e) => small.has(e.file_id))
    const byFile = {}
    ch.forEach((e) => (byFile[e.file_id] ??= []).push(e))
    ck("AC-3", "trace (a): each digest's first CHANGED has from=none, no final state to another", Object.keys(byFile).length === 30 && Object.values(byFile).every((l) => l[0].from === "none" && l.every((e, i) => i === 0 || !["ready_base", "ready"].includes(e.from))), Object.values(byFile).slice(0, 2).map((l) => l.map((e) => [e.from, e.to])))
  }
  // AC-4
  {
    const rd4 = M("MCP_PROCESSING_READ").find((e) => e.operation_id === ids.ac4op)
    ck("AC-4", "trace: MCP_PROCESSING_READ content_ids=3 versions=2 not_held=2", rd4 && rd4.content_ids === 3 && rd4.versions === 2 && rd4.not_held === 2, rd4)
  }
  // AC-5
  {
    const ch = M("MCP_PROCESSING_CHANGED").find((e) => e.digest === dg(ids.binContent) && e.to === "not_supported")
    const ab = M("MCP_NOTE_ABSENT").find((e) => e.digest === dg(ids.binContent) && e.reason === "no_note")
    ck("AC-5", "trace: CHANGED to=not_supported why=unsupported_source; NOTE_ABSENT reason=no_note with the digest", ch?.why === "unsupported_source" && !!ab, { ch, ab })
  }
  // AC-6
  {
    const c6 = state.calls.filter((c) => c.ac === "AC-6")
    const [p1, p2, p3] = c6
    const r1 = M("MCP_PROCESSING_REFUSED").find((e) => e.operation_id === p1.opId)
    const r2 = M("MCP_PROCESSING_REFUSED").find((e) => e.operation_id === p2.opId)
    const r3 = M("MCP_NOTE_REFUSED").find((e) => e.operation_id === p3.opId)
    ck("AC-6", "trace: PROCESSING_REFUSED unknown_file fileIds index=1; not_a_file index=0; NOTE_REFUSED unknown_file, each with its message's operation ID", r1?.reason === "unknown_file" && r1.list === "fileIds" && r1.index === 1 && r2?.reason === "not_a_file" && r2.list === "fileIds" && r2.index === 0 && r3?.reason === "unknown_file", { r1, r2, r3 })
    ck("AC-6", "trace: no MCP_PROCESSING_READ with those operation IDs", !M("MCP_PROCESSING_READ").some((e) => [p1.opId, p2.opId].includes(e.operation_id)))
  }
  // AC-9
  {
    const c9 = state.calls.find((c) => c.ac === "AC-9")
    const e = M("MCP_NOTE_READ").find((x) => x.operation_id === c9.opId)
    const row = rowOf(ids.aContent)
    ck("AC-9", "trace: MCP_NOTE_READ with digest, file_id, note_sha256, offset 0, page_bytes = note_bytes, next null, state ready_base", e && e.digest === dg(ids.aContent) && e.file_id === ids.a && e.note_sha256 === row.note_sha256 && e.offset === 0 && e.page_bytes === row.note_bytes && e.next === null && e.state === "ready_base", e)
  }
  // AC-10
  {
    const c10 = state.calls.filter((c) => c.ac === "AC-10" && c.tool === "read_note")
    const evs = c10.map((c) => M("MCP_NOTE_READ").find((x) => x.operation_id === c.opId))
    ck("AC-10", "trace: one MCP_NOTE_READ per call with the digest and note_sha256 of the note given", evs.every((e) => e && e.digest && e.note_sha256), evs)
    const served = M("NOTE_SERVED").filter((e) => e.note_sha256 === rowOf(ids.aContent).note_sha256)
    ck("AC-10", "trace: the route's NOTE_SERVED with the same note_sha256", served.length >= 1, served.length)
  }
  // AC-11
  {
    const c11 = state.calls.filter((c) => c.ac === "AC-11" && c.tool === "read_note")
    const reads = c11.map((c) => M("MCP_NOTE_READ").find((x) => x.operation_id === c.opId)).filter(Boolean)
    const row = rowOf(ids.bigContent)
    ck("AC-11", "trace: one MCP_NOTE_READ per page (default and 1,000,000), same note_sha256", reads.length === state.ids.ac11reads && reads.every((e) => e.note_sha256 === row.note_sha256), { reads: reads.length, expected: state.ids.ac11reads })
    ck("AC-11", "trace: NOTE_REFUSED offset_out_of_range and offset_inside_character", M("MCP_NOTE_REFUSED").some((e) => e.reason === "offset_out_of_range" && e.note_bytes === row.note_bytes && e.offset === row.note_bytes) && M("MCP_NOTE_REFUSED").some((e) => e.reason === "offset_inside_character"), M("MCP_NOTE_REFUSED").map((e) => [e.reason, e.offset]))
  }
  // AC-12
  {
    const a = ids.ac12
    const e = M("MCP_NOTE_CHANGED").find((x) => x.operation_id === a.ops.ch)
    ck("AC-12", "trace: MCP_NOTE_CHANGED expected_note_sha256 = page 1's digest, note_sha256 = the new one", e && e.expected_note_sha256 === a.row1sha && e.note_sha256 === a.row2sha, e)
    ck("AC-12", "trace: MCP_NOTE_READ for the other two calls with their digests", [a.ops.nw, a.ops.fm].every((o) => M("MCP_NOTE_READ").some((x) => x.operation_id === o)), a.ops)
  }
  // AC-13 trace
  for (const [i, pair] of ids.ac13_enabled.entries()) sameReadEvents("AC-13", `enabled round ${i + 1}`, pair)
  // AC-17
  {
    const dgU = dg(ids.uploadContent)
    const hi = M("HANDOFF_ENQUEUED").find((e) => e.digest === dgU)
    const su = M("SUBMITTED").find((e) => e.digest === dgU)
    const oc = M("OUTCOME").find((e) => e.digest === dgU)
    const ch = M("MCP_PROCESSING_CHANGED").filter((e) => e.digest === dgU && e.file_id === ids.upload)
    ck("AC-17", "trace: HANDOFF_ENQUEUED (origin upload) and SUBMITTED before the last CHANGED to=ready_base with file_id = upload; OUTCOME exists; MCP_NOTE_READ with the file ID", hi?.origin === "upload" && su && hi._i < ch.at(-1)._i && su._i < ch.at(-1)._i && ch.at(-1).to === "ready_base" && !!oc && M("MCP_NOTE_READ").some((e) => e.operation_id === ids.uploadOp && e.file_id === ids.upload), { hi: hi && [hi._i, hi.origin], su: su?._i, oc: oc?._i, ch: ch.map((e) => [e._i, e.from, e.to]) })
  }
}
function ac15() {
  const ev = mcpEv()
  const ops = new Map()
  for (const c of state.calls) {
    if (!c.opId) continue
    if (ops.has(c.opId)) ck("AC-15", "an operation ID belongs to one call", false, c)
    ops.set(c.opId, c)
  }
  const answered = [...ops.keys()]
  const missing = answered.filter((o) => !ev.some((e) => e.operation_id === o))
  ck("AC-15", `every answered operationId and every refusal's operation ID has an McpPipeline event (${answered.length} ids)`, missing.length === 0, missing.slice(0, 5).map((o) => ops.get(o)))
  const evOps = [...new Set(ev.map((e) => e.operation_id))]
  const foreign = evOps.filter((o) => !ops.has(o))
  // the one call the driver does not record: the control call of AC-16 made with curl (a read_note by a.txt's file ID)
  ck("AC-15", "every operation in the log is one of the driver's calls, but AC-16's curl control call", foreign.length === 1 && ev.filter((e) => e.operation_id === foreign[0]).every((e) => e.block === "MCP_NOTE_READ" && e.file_id === state.ids.a), foreign.map((o) => ev.filter((e) => e.operation_id === o).map((e) => e.block)))
  const NOTE_END = ["MCP_NOTE_READ", "MCP_NOTE_ABSENT", "MCP_NOTE_CHANGED", "MCP_NOTE_REFUSED", "MCP_NOTE_FAILED"]
  const PROC_END = ["MCP_PROCESSING_READ", "MCP_PROCESSING_REFUSED", "MCP_PROCESSING_FAILED"]
  const wrong = evOps.filter((o) => {
    const b = ev.filter((e) => e.operation_id === o).map((e) => e.block)
    const n = b.filter((x) => NOTE_END.includes(x)).length
    const p = b.filter((x) => PROC_END.includes(x)).length
    const onlyOwn = b.every((x) => NOTE_END.includes(x) || PROC_END.includes(x) || x === "MCP_PROCESSING_CHANGED" || x === "MCP_STATE_UNEXPECTED")
    return !(onlyOwn && ((n === 1 && p === 0 && !b.includes("MCP_PROCESSING_CHANGED")) || (p === 1 && n === 0)))
  })
  ck("AC-15", "each operation is one call: exactly one terminal event of one tool (note: read, absent, changed, refused or failed; processing: read, refused or failed), changes only with a processing read", wrong.length === 0, wrong.slice(0, 3).map((o) => ev.filter((e) => e.operation_id === o).map((e) => e.block)))
  const forbidden = [MARK, "Invented line", "Invented small", "a.txt", "b.md", "c.txt", "big.txt", "big2.txt", "data.bin", "u.md", "a-copy", "small0", "00000000-0000-0000-0000-000000000000", "system:thing", watched, "copy/", ".txt", ".md"]
  const hits = []
  for (const e of ev) for (const f of forbidden) if (e._raw.includes(f)) hits.push({ block: e.block, forbidden: f })
  ck("AC-15", "no McpPipeline event holds the marker, note text, the folder's path, a file name or the refused IDs", hits.length === 0, hits.slice(0, 5))
  ck("AC-15", "no McpPipeline event of importance 10 in the whole run", ev.every((e) => e.importance !== 10), ev.filter((e) => e.importance === 10).map((e) => [e.block, e.reason]))
  note("AC-15", `McpPipeline events: ${ev.length} in ${evOps.length} operations; blocks seen: ${JSON.stringify(ev.reduce((m, e) => ((m[e.block] = (m[e.block] ?? 0) + 1), m), {}))}`)
}

// ================================================================= run (last, so that every const above is initialized)
let crashed = false
try {
  if (phase === "main") await main()
  else if (phase === "disabled") await disabled()
  else if (phase === "restarted") await restarted()
  else throw new Error("phase must be main, disabled or restarted")
} catch (error) {
  crashed = true
  console.log("PHASE STOPPED ON AN ERROR:", error?.stack ?? error)
  ck("driver", `phase ${phase} ran to its end`, false, String(error?.message ?? error))
} finally {
  writeFileSync(stateFile, JSON.stringify(state, null, 1))
  writeFileSync(join(work, `evidence-${phase}.json`), JSON.stringify(R, null, 1))
}
const bad = Object.entries(R).flatMap(([ac, e]) => e.checks.filter((c) => !c.ok).map((c) => `${ac}: ${c.name}`))
console.log(bad.length ? `FAILED CHECKS: ${bad.length}\n${bad.join("\n")}` : "ALL CHECKS PASSED in phase " + phase)
process.exitCode = bad.length || crashed ? 1 : 0
