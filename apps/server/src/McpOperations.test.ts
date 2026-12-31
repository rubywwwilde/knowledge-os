// The operations tools of the MCP endpoint (SPEC-324, McpOperations.ts) spoken to the way a client does. The services behind are
// stand-ins; what is checked is the tools' contract: discovery, that nothing acts without the person's yes, the closed errors,
// and that no update or rollback tool exists.
import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Effect, Layer } from "effect"
import { McpProtocol, McpServer } from "effect/ai"
import { HttpRouter, HttpServer } from "effect/http"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { GraphRun } from "./GraphRun.ts"
import { ModelsPageCheck } from "./Pipeline.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { recordDiagnostic } from "./OperationsDiagnostics.ts"
import { OperationsToolHandlers, OperationsTools } from "./McpOperations.ts"
import { PipelineView } from "./PipelineView.ts"
import { Renewal, type RenewalState } from "./Renewal.ts"
import { registerService } from "./ServiceControl.ts"
import { CurrentWorkspace } from "./Workspace.ts"

vi.setConfig({ testTimeout: 30_000 })

let directory: string
let dispose: () => Promise<void>
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "mcp-operations-"))
  vi.stubEnv("DATA_DIR", directory)
})
afterEach(async () => {
  vi.unstubAllEnvs()
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

const rows = (reason: string, count: number) => Array.from({ length: count }, (_, index) => ({
  state: "failed", stage: "describe", reason, convert: { state: "done" }, describe: { state: "failed", reason }, contentId: "sha256:" + String(index).padStart(64, "0")
}))

const setup = async (capabilities: Record<string, unknown>, updater?: string, groups: ReadonlyArray<object> = [], older?: RenewalState) => {
  const renewals: Array<string> = []
  const reprocessed: Array<[string, string]> = []
  const graphStarts: Array<string> = []
  const failed = [...rows("model_timeout", 3), ...rows("attempts_exhausted", 2)]
  const view = Layer.mock(PipelineView)({
    availability: Effect.succeed({ state: "ready" }),
    health: Effect.succeed({
      availability: { state: "ready" }, serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: null, starts: 1, events: []
    }),
    items: () => Effect.succeed({ rows: failed, queued: [], next: 5, more: false } as any),
    reprocess: (contentId, step) => Effect.sync(() => {
      reprocessed.push([contentId, step])
      return { contentId, step, baseline: 1, epoch: null }
    })
  })
  const graph = Layer.mock(GraphRun)({
    status: Effect.succeed({ available: true, last: { outcome: "failed", reason: "time_limit", finishedAt: "2026-12-21T00:00:00.000Z" } } as any),
    readStatus: () => Effect.succeed({ available: true } as any),
    start: (operationId) => Effect.sync(() => { graphStarts.push(operationId) })
  })
  const web = HttpRouter.toWebHandler(
    Layer.mergeAll(
      McpServer.toolkit(OperationsTools),
      McpServer.layerHttp({ name: "test", version: "0", path: "/mcp", protocols: [McpProtocol.v2025_06_18], allowedOrigins: [], allowSessionTermination: true })
    ).pipe(Layer.provide([
      OperationsToolHandlers.pipe(Layer.provide([view, graph, ...(groups.length === 0 ? [] : [Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({
        latest: Effect.succeed({ kind: "not_checked" }),
        workerHealth: async () => ({ operation: "019063d0-b3a3-74de-a863-52dd960ea9fe", activity: "idle", attemptLimit: 3, latestError: null, groups }) as any
      }))]), ...(older === undefined ? [] : [Layer.succeed(Renewal, Renewal.of({
        state: Effect.succeed(older), stop: () => Effect.succeed(false), start: (operationId) => Effect.sync(() => { renewals.push(operationId); return older.files })
      }))]), Layer.succeed(CurrentWorkspace, { id: "ws-test", env: {}, dataDir: directory } as any),
        ...(updater === undefined ? [] : [ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: directory, KWIZ_UPDATER_STATE: updater }))])])),
      LocalOnly.layer, HttpServer.layerServices, NodeServices.layer
    ])),
    { disableLogger: true }
  )
  dispose = async () => { await web.dispose() }
  let next = 1
  const post = (message: object, session?: string) => web.handler(new Request("http://127.0.0.1/mcp", {
    method: "POST",
    headers: {
      "host": "127.0.0.1:8100", "content-type": "application/json", "accept": "application/json, text/event-stream",
      "mcp-protocol-version": "2025-06-18", ...(session === undefined ? {} : { "mcp-session-id": session })
    },
    body: JSON.stringify({ jsonrpc: "2.0", ...message })
  }))
  const initialized = await post({ id: next++, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities, clientInfo: { name: "test-agent", version: "1" } } })
  const session = initialized.headers.get("mcp-session-id") ?? undefined
  await post({ method: "notifications/initialized" }, session)
  const rpc = async (method: string, params: object) => (await post({ id: next++, method, params }, session)).json() as Promise<any>
  const asking = async (name: string, args: object, reply: (question: any) => object | undefined) => {
    const id = next++
    const response = await post({ id, method: "tools/call", params: { name, arguments: args } }, session)
    const questions: Array<any> = []
    const text = await (async () => {
      if (!(response.headers.get("content-type") ?? "").includes("text/event-stream")) return response.text()
      const reader = response.body!.getReader()
      const decoder = new TextDecoder()
      let buffered = ""
      let final = ""
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buffered += decoder.decode(value, { stream: true })
        const events = buffered.split("\n\n")
        buffered = events.pop() ?? ""
        for (const event of events) {
          const data = event.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("")
          if (data === "") continue
          const message = JSON.parse(data)
          if (message.method === "elicitation/create") {
            questions.push(message.params)
            const answer = reply(message.params)
            if (answer !== undefined) await post({ id: message.id, result: answer } as any, session)
          } else if (message.id === id) final = data
        }
      }
      return final
    })()
    return { reply: JSON.parse(text) as any, questions }
  }
  return { rpc, asking, reprocessed, graphStarts, renewals }
}

const yes = () => ({ action: "accept", content: { confirm: true } })
const no = () => ({ action: "decline" })
const text = (reply: any) => JSON.stringify(reply.result ?? reply.error)

describe("the operations tools", () => {
  it("are discovered strict, with no tool that updates or rolls back", async () => {
    const world = await setup({})
    const tools = (await world.rpc("tools/list", {})).result.tools as Array<any>
    expect(tools.map((tool) => tool.name).sort()).toEqual(["diagnostics_export", "operations_status", "retry_group", "service_resume", "update_status"])
    for (const tool of tools) expect(tool.inputSchema.additionalProperties, tool.name).toBe(false)
    expect(tools.some((tool) => /update$|rollback|install/.test(tool.name.replace("update_status", "")))).toBe(false)
    const hints = (name: string) => tools.find((tool) => tool.name === name).annotations
    expect(hints("operations_status")).toMatchObject({ readOnlyHint: true })
    expect(hints("retry_group")).toMatchObject({ readOnlyHint: false, destructiveHint: false })
  })

  it("describes `journalUnreadable` and where `startsUsed` is null (round 7c)", async () => {
    const world = await setup({})
    const tools = (await world.rpc("tools/list", {})).result.tools as Array<any>
    const words = (name: string): string => tools.find((tool) => tool.name === name).description
    expect(words("update_status")).toContain("journalUnreadable")
    expect(words("operations_status")).toMatch(/startsUsed` is `null` for the vectors' group and the graph's, a real count for an index delivery group/)
    expect(words("operations_status")).not.toContain("null` for the index and graph groups")
  })

  it("refuses a retry with person_not_asked when the client cannot be asked, and changes nothing", async () => {
    const world = await setup({})
    const { reply } = await world.asking("retry_group", { stage: "describe", reason: "model_timeout" }, () => undefined)
    expect(text(reply)).toContain("person_not_asked")
    expect(world.reprocessed).toEqual([])
    const graph = await world.asking("retry_group", { stage: "graph", reason: "time_limit" }, () => undefined)
    expect(text(graph.reply)).toContain("person_not_asked")
    expect(world.graphStarts).toEqual([])
  })

  it("retries only the chosen group's units, in the chosen stage, after a yes; a no changes nothing", async () => {
    const world = await setup({ elicitation: { form: {} } })
    const declined = await world.asking("retry_group", { stage: "describe", reason: "model_timeout" }, no)
    expect(declined.questions).toHaveLength(1)
    expect(text(declined.reply)).toContain("person_declined")
    expect(world.reprocessed).toEqual([])
    const accepted = await world.asking("retry_group", { stage: "describe", reason: "model_timeout" }, yes)
    const body = accepted.reply.result.structuredContent
    expect(body).toMatchObject({ outcome: "queued", units: 3, refused: 0 })
    expect(body.operationId).toMatch(/^[0-9a-f-]{36}$/)
    expect(world.reprocessed.map(([, step]) => step)).toEqual(["describe", "describe", "describe"])
    // A group of another reason is untouched.
    const none = await world.asking("retry_group", { stage: "describe", reason: "model_unreachable" }, yes)
    expect(none.reply.result.structuredContent).toMatchObject({ outcome: "nothing_to_retry", units: 0 })
    expect(world.reprocessed).toHaveLength(3)
  })

  // SPEC-339, AC-3
  it("says how many files a retry of the unread pictures reads and what it costs, before the yes, and says it of no other group", async () => {
    const group = { stage: "convert", state: "failed", reason: "pages_unread", check: null, count: 3, oldestWaitMs: 0, retryInMs: null, attempts: 0 }
    const world = await setup({ elicitation: { form: {} } }, undefined, [group])
    const question = async (reason: string) => {
      const { reply, questions } = await world.asking("retry_group", { stage: "convert", reason }, no)
      expect(text(reply)).toContain("person_declined")
      return questions[0].message as string
    }
    const asked = await question("pages_unread")
    for (const part of ["in 3 file(s)", "at most 500 files", "up to 16 pictures of each", "describes the file again", "A cloud model bills for both; no figure is known before", "A PDF, web page or e-book with more pictures, or any file with one the model could not read, stays here", "its first 16 again",
      "What a cloud model reads or describes counts toward the spending limit, when one is set", "counts as USD 0.02", "A model on this computer costs nothing"]) {
      expect(asked).toContain(part)
    }
    expect(await question("model_timeout")).toBe("An agent asks to retry the convert work of this workspace that failed with model_timeout. Retry it?")
    expect(world.reprocessed).toEqual([])
  })

  const older: RenewalState = { running: false, files: 40, read: 38, described: 2, describedOnly: 1, recordings: 3, pages: 5, notNow: [], notRenewed: {}, waiting: null, ended: null }

  it("shows the files an older method made, and renews them only after a yes to their number and cost", async () => {
    const group = { stage: "convert", reason: "older_method" }
    const world = await setup({ elicitation: { form: {} } }, undefined, [], older)
    const status = (await world.rpc("tools/call", { name: "operations_status", arguments: {} })).result.structuredContent
    expect(status.groups).toContainEqual(expect.objectContaining({ ...group, state: "older", count: 40, renewal: older }))
    const declined = await world.asking("retry_group", group, no)
    for (const part of ["renew 40 file(s)", "39 are read and described again", "1 only described again", "3 recording(s) are transcribed again", "up to 16 pictures or pages",
      "A cloud model bills for pictures and descriptions; no figure is known before", "one at a time", "stays until the new one is ready"]) {
      expect(declined.questions[0].message).toContain(part)
    }
    expect([text(declined.reply).includes("person_declined"), world.renewals]).toEqual([true, []])
    const accepted = await world.asking("retry_group", group, yes)
    expect(accepted.reply.result.structuredContent).toMatchObject({ outcome: "started", units: 40, refused: 0 })
    expect([world.renewals.length, world.reprocessed]).toEqual([1, []])
  })

  it("asks nobody about a renewal that runs already, or when no file is older", async () => {
    const running = await setup({ elicitation: { form: {} } }, undefined, [], { ...older, running: true })
    const again = await running.asking("retry_group", { stage: "convert", reason: "older_method" }, yes)
    expect([text(again.reply).includes("busy"), again.questions, running.renewals]).toEqual([true, [], []])
    await dispose()
    const current = await setup({ elicitation: { form: {} } }, undefined, [], { ...older, files: 0 })
    const none = await current.asking("retry_group", { stage: "convert", reason: "older_method" }, yes)
    expect([none.reply.result.structuredContent.outcome, none.questions, current.renewals]).toEqual(["nothing_to_retry", [], []])
  })

  it("starts one graph run through the graph's own admission, and refuses a group that is not a failure", async () => {
    const world = await setup({ elicitation: { form: {} } })
    const started = await world.asking("retry_group", { stage: "graph", reason: "time_limit" }, yes)
    expect(started.reply.result.structuredContent).toMatchObject({ outcome: "started", units: 1 })
    expect(world.graphStarts).toHaveLength(1)
    expect(world.graphStarts[0]).toBe(started.reply.result.structuredContent.operationId)
    const refused = await world.asking("retry_group", { stage: "describe", reason: "host_shutdown" }, yes)
    expect(text(refused.reply)).toContain("invalid_input")
    expect(world.reprocessed).toEqual([])
  })

  it("resumes a stopped service once after a yes, and says not_stopped for one that is running", async () => {
    const world = await setup({ elicitation: { form: {} } })
    let stopped = true
    let resumes = 0
    const unregister = registerService("ws-test", "pipeline", {
      stopped: () => stopped ? { code: "child_exited", at: "2026-12-21T00:00:00.000Z", count: 5 } : null,
      resume: () => { stopped = false; resumes += 1; return true }
    })
    try {
      const declined = await world.asking("service_resume", { service: "pipeline" }, no)
      expect(text(declined.reply)).toContain("person_declined")
      expect(resumes).toBe(0)
      const accepted = await world.asking("service_resume", { service: "pipeline" }, yes)
      expect(accepted.reply.result.structuredContent).toMatchObject({ outcome: "started", units: 1 })
      expect(resumes).toBe(1)
      const again = await world.asking("service_resume", { service: "pipeline" }, yes)
      expect(text(again.reply)).toContain("not_stopped")
      expect(resumes).toBe(1)
      const missing = await world.asking("service_resume", { service: "search" }, yes)
      expect(text(missing.reply)).toContain("not_available")
    } finally {
      unregister()
    }
  })

  it("reads the status and the diagnostics export with no probe, and the export holds no planted marker", async () => {
    const world = await setup({})
    const status = (await world.rpc("tools/call", { name: "operations_status", arguments: {} })).result.structuredContent
    expect(status).toMatchObject({ workspace: "ws-test", release: { commit: null }, update: { known: false, incomplete: false } })
    expect(status.services.pipeline).toMatchObject({ stopped: false })
    // What nobody could read is named, and a run that ended at its time limit has no number (SPEC-324 C3, tests 18 and 21).
    expect(status.unread).toContainEqual({ part: "pipeline_groups", reason: "worker_unavailable" })
    expect(status.groups.find((group: { stage: string }) => group.stage === "graph")).toMatchObject({ reason: "time_limit", count: null })
    recordDiagnostic(directory, {
      stage: "pipeline", code: "child_exited", errorClass: "Error: /Users/someone/secret", release: "abcdef1234567",
      dependencies: { runtime: "https://example.com/key?token=abc" }
    }, { maxRecords: 200, maxBytes: 1024 * 1024 })
    const exported = (await world.rpc("tools/call", { name: "diagnostics_export", arguments: {} })).result.structuredContent
    const body = JSON.stringify(exported)
    expect(exported.export.records).toHaveLength(1)
    expect(exported.export.health.unread).toContainEqual({ part: "pipeline_groups", reason: "worker_unavailable" })
    expect(exported.export.records[0]).toMatchObject({ stage: "pipeline", code: "child_exited", class: "reversible", release: "abcdef1234567" })
    for (const marker of ["someone", "secret", "https", "token", "example.com", "/Users"]) expect(body).not.toContain(marker)
    const update = (await world.rpc("tools/call", { name: "update_status", arguments: {} })).result.structuredContent
    expect(update).toMatchObject({ known: false, unread: [] })
  })

  it("says over MCP that the updater's journal could not be read, in update_status and in the status (test 22)", async () => {
    mkdirSync(join(directory, "updates", "a"), { recursive: true })
    writeFileSync(join(directory, "updates", "a", "journal.json"), '{"state": "appl')
    const world = await setup({}, directory)
    const update = (await world.rpc("tools/call", { name: "update_status", arguments: {} })).result.structuredContent
    expect(update).toMatchObject({ known: true, state: null, journalUnreadable: true, unread: [{ part: "update", reason: "unreadable" }] })
    const status = (await world.rpc("tools/call", { name: "operations_status", arguments: {} })).result.structuredContent
    expect(status.unread).toContainEqual({ part: "update", reason: "unreadable" })
  })

  it("rejects an input flag that pretends to be the confirmation", async () => {
    const world = await setup({ elicitation: { form: {} } })
    const { reply } = await world.asking("retry_group", { stage: "describe", reason: "model_timeout", confirm: true }, yes)
    expect(reply.error?.code).toBe(-32602)
    expect(world.reprocessed).toEqual([])
  })
})
