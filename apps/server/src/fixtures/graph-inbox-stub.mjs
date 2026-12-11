// A stand-in for `uv run … kos_graph mcp …` in the server's tests (GraphInbox.test.ts, GraphInboxRoutes.test.ts, McpInbox.test.ts): it speaks the
// module's MCP server on standard input and output (one JSON-RPC message per line), answering each `tools/call` with an answer recorded from the
// module itself (graph-inbox.jsonl, test_inbox_relay_sample.py) and printing its log lines on stderr. No Python, no store. Its one argument is a JSON
// object; every key is optional:
//   dump        a file where it appends one JSON line per message it receives, and first `{ argv, env, cwd, pid }`
//   operationId the operation ID its log lines carry
//   entries     how many pending entries `inbox_list` gives (default 3); `accepted` how many accepted ones (default 2)
//   shapes      `{ "P-0002": { notes, instances, notes_ever, instances_ever, builtin } }`: fields (the module's own names) that replace the ones the
//               pending entry of that ID has; an entry with `instances: 0` and a `notes_ever` above 0 is shown with the recorded examples of an
//               earlier reading (`earlier: true`)
//   refuse      the decision tools answer with the recorded refusal (entry_not_open)
//   inUse       the writing tools answer `{reason: "in_use"}`
//   backfillCalls  the notes and calls the preview's backfill holds (default 0)
//   changeFile  a file the test writes while the person decides: `{ costUsd?, digest? }` replaces the preview's backfill price and digest from then on
//   minLeftUsd  the preview's `spend.min_left_usd` (default: 0.10 when the call asks for the Harness route, else null)
//   emptyRelease   the preview has no release, so nothing is to be applied
//   badList     `inbox_list` answers a shape the server cannot read (a module of another version)
//   hang        never answer a `tools/call` (the session's limit stops it)
//   exitAfter   exit without a word after answering this many calls
//   garbage     answer the first call with a line that is not JSON
//   big         answer the first call with a line of this many bytes
import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs"
import { createInterface } from "node:readline"

const scenario = JSON.parse(process.argv[2] ?? "{}")
const recorded = readFileSync(new URL("./graph-inbox.jsonl", import.meta.url), "utf8").trim().split("\n").map((line) => JSON.parse(line))
const first = (name, pick = () => true) => recorded.find((each) => each.call.name === name && pick(each))
const operationId = scenario.operationId ?? "00000000-0000-4000-8000-000000000101"
const relog = (line) => line.replaceAll("00000000-0000-4000-8000-000000000101", operationId)
if (scenario.dump !== undefined) writeFileSync(scenario.dump, JSON.stringify({ argv: process.argv, env: process.env, cwd: process.cwd(), pid: process.pid }) + "\n")

const result = (structured, isError = false) => ({
  content: [{ type: "text", text: JSON.stringify(structured) }], structuredContent: structured, ...(isError ? { isError: true } : {})
})
const shaped = (entry) => ({ ...entry, ...(scenario.shapes?.[entry.entry] ?? {}) })
const entryOf = (index, status) => shaped({ ...first("inbox_list").answer.structuredContent.entries[0], entry: `P-${String(index).padStart(4, "0")}`, name: `Type ${index}`, status })
const listAnswer = (statuses) => {
  const base = first("inbox_list").answer.structuredContent
  const pending = Array.from({ length: scenario.entries ?? 3 }, (_, index) => entryOf(index + 1, "pending"))
  const accepted = Array.from({ length: scenario.accepted ?? 2 }, (_, index) => entryOf(1000 + index, "accepted"))
  return { ...base, entries: [...(statuses.includes("pending") ? pending : []), ...(statuses.includes("accepted") ? accepted : [])] }
}

const answerOf = (name, args) => {
  if (name === "inbox_list" && scenario.badList === true) return result({ entries: "none" })
  if (name === "inbox_list") return result(listAnswer(args.status ?? ["pending", "accepted"]))
  if (name === "inbox_show") {
    const shape = scenario.shapes?.[args.entry]
    const earlier = shape !== undefined && shape.instances === 0 && (shape.notes_ever ?? 0) > 0
    const shown = (earlier ? first("inbox_show", (each) => each.answer.structuredContent.examples?.[0]?.earlier === true) : first("inbox_show")).answer.structuredContent
    if (args.entry === "P-9999") return result({ reason: "entry_unknown", entry: args.entry }, true)
    return result({ ...shown, entry: { ...shown.entry, ...(shape ?? {}), entry: args.entry } })
  }
  if (name === "registry_show") return result(first("registry_show").answer.structuredContent)
  if (name === "types_preview") {
    const preview = first("types_preview").answer.structuredContent
    const changed = scenario.changeFile !== undefined && existsSync(scenario.changeFile) ? JSON.parse(readFileSync(scenario.changeFile, "utf8")) : {}
    return result({
      ...preview,
      ...(changed.digest === undefined ? {} : { digest: changed.digest }),
      // The recorded answers predate `spend.min_left_usd`: the stub gives what the module does (the pins' 0.10 on the Harness route, none on the direct one).
      spend: {
        ...preview.spend, min_left_usd: scenario.minLeftUsd ?? (args.route === "harness" ? 0.1 : null),
        ...(changed.costUsd === undefined ? {} : { backfill: { ...preview.spend.backfill, cost_usd: changed.costUsd } })
      },
      ...(scenario.backfillCalls === undefined ? {} : { backfill: { ...preview.backfill, notes: scenario.backfillCalls, calls: scenario.backfillCalls } }),
      ...(scenario.emptyRelease === true ? { release: null } : {})
    })
  }
  if (scenario.inUse === true) return result({ reason: "in_use" }, true)
  if (scenario.refuse === true) return result({ reason: "entry_not_open", entry: args.entry }, true)
  const done = first(name, (each) => each.answer.isError !== true)?.answer
  return done === undefined ? result({ reason: "unknown_tool" }, true) : { ...done, structuredContent: { ...done.structuredContent, entry: args.entry }, content: done.content }
}

let answered = 0
const reply = (id, payload) => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id, result: payload }) + "\n")
const input = createInterface({ input: process.stdin })
process.stderr.write(relog(first("tools/list") === undefined ? "" : recorded[0].stderr[0]) + "\n")
input.on("line", (line) => {
  const message = JSON.parse(line)
  if (scenario.dump !== undefined) appendFileSync(scenario.dump, JSON.stringify(message) + "\n")
  if (message.method === "initialize") return reply(message.id, { protocolVersion: "2025-06-18", capabilities: { tools: {} }, serverInfo: { name: "kos-graph", version: "0" } })
  if (message.method !== "tools/call") return
  if (scenario.hang === true) return
  if (scenario.garbage === true && answered === 0) return process.stdout.write("this is not json\n")
  if (scenario.big !== undefined && answered === 0) return process.stdout.write("x".repeat(scenario.big) + "\n")
  const name = message.params.name
  const answer = answerOf(name, message.params.arguments ?? {})
  const sample = recorded.find((each) => each.call.name === name && Array.isArray(each.stderr))
  for (const log of (sample?.stderr ?? []).slice(1)) process.stderr.write(relog(log) + "\n")
  reply(message.id, answer)
  answered += 1
  if (scenario.exitAfter !== undefined && answered >= scenario.exitAfter) process.exit(0)
})
input.on("close", () => process.stdout.write("", () => process.exit(0)))
