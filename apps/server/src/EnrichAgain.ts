// "Enrich again" (SPEC-114): the one request that asks the pipeline to describe a version again from its stored base, shared by the
// web app's button (`POST /processing/enrich-again`, EnrichAgainRoutes.ts) and the MCP tool `enrich_again` (McpEnrichAgain.ts).
//
// `ask(origin, fileId, contentId)` makes the checks of S2 in their order and then asks the pipeline view once, `reprocess(contentId,
// "describe")`. Nothing here converts, and nothing here reads or writes a note. It reads the Lake's copy (the file and its trash),
// the pipeline view (availability and the version's state, through `processingOf`, the same mapping the page shows), and the latest
// models check (the agents' setting). It writes one thing: the ledger of the agents' daily limit, `enrich-again-mcp.sqlite3` in the
// workspace's data directory, which `origin: "mcp"` alone touches.
//
// The ledger works like search's answer ledger: a reservation of USD 0.50 (the most one description may spend) is made in one
// `BEGIN IMMEDIATE` transaction that also reads the day's total, and a request the view refuses removes its row. It never reads the
// real cost. The day is the server's local date at the reservation. The ledger stores the day, the amount, the time and the
// operation ID, nothing else.
//
// The log (function `EnrichAgain`) holds identifiers, codes and amounts, never a file name, a path or note text.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Clock, Context, Effect, Layer, Schema } from "effect"
import { randomUUID } from "node:crypto"
import { DatabaseSync } from "node:sqlite"
import { join } from "node:path"
import * as DataDir from "./DataDir.ts"
import { fileInTrash } from "./FileTrash.ts"
import { ModelsPageCheck } from "./Pipeline.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { processingOf } from "./ProcessingState.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"

export type Origin = "web" | "mcp"

/** The most one description may spend, in USD: what an agent's accepted call is counted at (SPEC-114, S3). */
export const reservedUsd = 0.5

/** The ledger's file in the workspace's data directory. */
export const ledgerFile = "enrich-again-mcp.sqlite3"

/** The pipeline states in which a version is being processed or asked: a second request waits (S2, step 7). */
const busyStates: ReadonlySet<string> = new Set(["queued", "converting", "enriching"])

/** A refusal: the status and `reason` of S2's table, a message in plain words for the person, and the extra facts some carry. */
export class EnrichAgainRefused extends Schema.TaggedError<EnrichAgainRefused>()("EnrichAgainRefused", {
  operationId: Schema.String,
  reason: Schema.String,
  message: Schema.String,
  status: Schema.Number,
  /** `state` and `why` of `not_allowed`; `limitUsd` and `spentUsd` of `mcp_daily_limit`. */
  details: Schema.optionalKey(Schema.Record(Schema.String, Schema.Union([Schema.String, Schema.Number])))
}) {}

export interface EnrichAgainAccepted {
  readonly operationId: string
  readonly contentId: string
  /** The new epoch, or null while the service has the request queued or did not answer in time. */
  readonly epoch: number | null
  /** False when the pipeline view's 20 s passed before the service acknowledged: the request stays admitted and runs. */
  readonly acknowledged: boolean
}

/** The ledger could not be opened, read or written: the class name of what went wrong, never its message (it may hold a path). */
class LedgerError extends Schema.TaggedError<LedgerError>()("EnrichAgainLedgerError", { errorClass: Schema.String }) {}

// The shape of an ID the Lake makes (a UUID): a file ID of any other shape is the client's text and is not logged.
export const loggedFileId = (fileId: string | undefined): string => fileId !== undefined && lakeFileId.test(fileId) ? fileId : "-"
const lakeFileId = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

/**
 * The refusal's line, for the route's own refusals as well (a malformed body is refused before `ask`). Importance 9, and 10 for a
 * 502 or a 500 with the error class.
 */
export const traceRefused = (
  operationId: string, origin: Origin, fileId: string | undefined, contentId: string | undefined, reason: string, status: number,
  more: TraceFields = {}
) =>
  Effect.sync(() => pipelineTrace("EnrichAgain", "ENRICH_AGAIN_REFUSED", {
    operation_id: operationId, origin, file_id: loggedFileId(fileId),
    digest: contentId !== undefined && /^sha256:[0-9a-f]{64}$/.test(contentId) ? contentId.slice("sha256:".length) : "-",
    reason, status, ...more
  }, status >= 500 && status !== 503 ? 10 : 9))

const dayOf = (millis: number) => {
  const date = new Date(millis)
  const two = (n: number) => String(n).padStart(2, "0")
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`
}

/** The class name of what went wrong, for the log: never its message, which may hold a path. */
const errorClass = (error: unknown) => error instanceof Error ? error.constructor.name : typeof error

export class EnrichAgain extends Context.Service<EnrichAgain, {
  readonly ask: (origin: Origin, fileId: string, contentId: string) => Effect.Effect<EnrichAgainAccepted, EnrichAgainRefused>
}>()("knowledge-os/server/EnrichAgain") {
  static readonly layer = Layer.effect(
    EnrichAgain,
    Effect.gen(function*() {
      const store = yield* LakeStore
      const view = yield* PipelineView
      const models = yield* ModelsPageCheck
      const clock = yield* Clock.Clock
      const dataDir = yield* DataDir.ensured

      // ---- the ledger of the agents' day, opened at the first agent's call ----
      let db: DatabaseSync | undefined
      const ledger = (): DatabaseSync => {
        if (db !== undefined) return db
        const opened = new DatabaseSync(join(dataDir, ledgerFile))
        try {
          opened.exec("PRAGMA busy_timeout = 5000")
          opened.exec("CREATE TABLE IF NOT EXISTS reservations (id INTEGER PRIMARY KEY, day TEXT NOT NULL, usd REAL NOT NULL, at TEXT NOT NULL, operation_id TEXT NOT NULL)")
        } catch (error) {
          opened.close()
          throw error
        }
        db = opened
        return opened
      }
      yield* Effect.addFinalizer(() => Effect.sync(() => { db?.close(); db = undefined }))

      // Reserves `reservedUsd` for the day unless the total with it would pass the limit; `over` then carries the day's total.
      const reserve = (operationId: string, now: number, limitUsd: number) => {
        const database = ledger()
        database.exec("BEGIN IMMEDIATE")
        try {
          const day = dayOf(now)
          const row = database.prepare("SELECT COALESCE(SUM(usd), 0) AS total FROM reservations WHERE day = ?").get(day) as { total: number }
          if (row.total + reservedUsd > limitUsd + 1e-9) {
            database.exec("ROLLBACK")
            return { over: true as const, total: row.total }
          }
          const inserted = database.prepare("INSERT INTO reservations (day, usd, at, operation_id) VALUES (?, ?, ?, ?)")
            .run(day, reservedUsd, new Date(now).toISOString(), operationId)
          database.exec("COMMIT")
          return { over: false as const, id: Number(inserted.lastInsertRowid), total: row.total + reservedUsd }
        } catch (error) {
          try { database.exec("ROLLBACK") } catch { /* the transaction is already over */ }
          throw error
        }
      }
      // A reservation that can't be given back stays counted: said in the log (importance 10) and never fatal to the refusal.
      const release = (id: number, operationId: string) => Effect.try({
        try: () => { ledger().prepare("DELETE FROM reservations WHERE id = ?").run(id) },
        catch: (error) => new LedgerError({ errorClass: errorClass(error) })
      }).pipe(Effect.catchTag("EnrichAgainLedgerError", (failure) =>
        Effect.sync(() => pipelineTrace("EnrichAgain", "ENRICH_AGAIN_RELEASE_FAILED", {
          operation_id: operationId, released_usd: 0, error_class: failure.errorClass
        }, 10))))

      const ask = Effect.fnUntraced(function*(
        origin: Origin, fileId: string, contentId: string
      ): Effect.fn.Return<EnrichAgainAccepted, EnrichAgainRefused> {
        const operationId = randomUUID()
        const refuse = (reason: string, status: number, message: string, details?: Record<string, string | number>, more: TraceFields = {}) =>
          traceRefused(operationId, origin, fileId, contentId, reason, status, {
            ...(details?.["state"] === undefined ? {} : { state: String(details["state"]) }),
            ...(details?.["why"] === undefined ? {} : { why: String(details["why"]) }),
            ...more
          }).pipe(Effect.andThen(Effect.fail(new EnrichAgainRefused({
            operationId, reason, message, status, ...(details === undefined ? {} : { details })
          }))))

        // Before S2's checks: while an update can still be undone nothing is asked and nothing is counted.
        if (updatePaused()) return yield* refuse("update_in_progress", 503, updatingMessage)

        // 2 (MCP only): the workspace's own models file turns the agents' tool on; with no check read it counts as off.
        let limitUsd = 0
        if (origin === "mcp") {
          const page = yield* models.latest
          if (page.kind !== "read") {
            return yield* refuse(
              "mcp_enrich_again_off", 409,
              "Agents can't start a description in this workspace now: the setting can't be known until the pipeline has started and its models check has been read. Try again once the pipeline is ready."
            )
          }
          if (!page.check.mcpEnrichAgain.enabled) {
            return yield* refuse(
              "mcp_enrich_again_off", 409,
              "Agents may not start a description in this workspace. The owner of the instance can turn it on in the models file."
            )
          }
          limitUsd = page.check.mcpEnrichAgain.limitUsd ?? 0
        }

        // 3-5: the file, its place and its current version.
        const currentFile = () => {
          if (store.run(Queries.object, fileId) === undefined || store.run(Queries.file, fileId) === undefined) {
            return refuse("unknown_file", 404, "There is no file with this ID in this workspace.")
          }
          if (fileInTrash(store, fileId)) {
            return refuse("file_trashed", 409, "The file is in the trash. Restore it to enrich it again.")
          }
          if (store.run(Queries.file, fileId)?.version?.contentId !== contentId) {
            return refuse("not_current", 409, "This is not the file's current version. Reload the page to see the current one.")
          }
          return Effect.void
        }
        yield* currentFile()

        // 6: the pipeline is ready.
        const availability = yield* view.availability
        if (availability.state !== "ready") {
          return yield* refuse("pipeline_unavailable", 503, "The pipeline is not ready. Try again shortly.")
        }

        // 7-8: where the version stands.
        const asked = yield* view.states([{ fileId, contentId }]).pipe(
          Effect.catchTag("PipelineView/InvalidRequest", () =>
            refuse("invalid_content_id", 400, "A content ID is sha256: and 64 lowercase hexadecimal digits."))
        )
        const version = asked.versions[0]
        if (asked.versions.length !== 1 || version === undefined || version.contentId !== contentId) {
          return yield* refuse("internal_error", 500, "The server couldn't tell where this version stands.", undefined, { error_class: "view_mismatch" })
        }
        const now = yield* clock.currentTimeMillis
        const processing = // A version the service does not know yet is `queued` for the first minute and then `not_handed_over`: the route's mark is not kept
        // here, so the later is taken, and only a version the service itself is at work on is busy (SPEC-114, R2-B1).
        processingOf(
          version, asked.availability,
          // Handed over right now (held by the host, or awaiting the hand-off): still `queued`, so busy. Otherwise past the minute.
          version.handOff.kind === "held" || version.awaitingHandoff === true ? undefined : 0,
          now
        )
        if (busyStates.has(processing.state) || processing.running === true) {
          return yield* refuse("digest_busy", 409, "This version is already being processed or asked. Wait for that to end.")
        }
        if (processing.enrichAgain !== true) {
          return yield* refuse(
            "not_allowed", 409,
            processing.final
              ? "This version is not eligible for enrichment from its stored base."
              : "Nothing is processing this version, and it can't be enriched again from here. Its state says why.",
            { state: processing.state, ...(processing.why === undefined ? {} : { why: processing.why }) }
          )
        }

        // The status read waited on a worker. The file may have changed or been trashed meanwhile.
        yield* currentFile()

        // 9 (MCP only): today's limit for agents, reserved in the ledger.
        let reservation: { readonly id: number; readonly total: number } | undefined
        if (origin === "mcp") {
          const reserved = yield* Effect.try({
            try: () => reserve(operationId, now, limitUsd), catch: (error) => new LedgerError({ errorClass: errorClass(error) })
          }).pipe(
            Effect.catchTag("EnrichAgainLedgerError", (error) =>
              refuse("ledger_unavailable", 500, "The server couldn't count today's limit for agents, so nothing was started.", undefined, { error_class: error.errorClass }))
          )
          if (reserved.over) {
            return yield* refuse(
              "mcp_daily_limit", 409,
              "Today's limit for agents in this workspace is used up. It starts again tomorrow. Nothing was started.",
              { limitUsd, spentUsd: reserved.total }, { limit_usd: limitUsd, day_total_usd: reserved.total }
            )
          }
          reservation = reserved
        }

        // 10: the one request to the view.
        const outcome = yield* view.reprocess(contentId, "describe").pipe(Effect.result)
        if (outcome._tag === "Success") {
          yield* Effect.sync(() => pipelineTrace("EnrichAgain", "ENRICH_AGAIN_ACCEPTED", {
            operation_id: operationId, origin, file_id: fileId, digest: contentId.slice("sha256:".length),
            baseline: outcome.success.baseline, epoch: outcome.success.epoch ?? "-", acknowledged: true,
            ...(reservation === undefined ? {} : { counted_usd: reservedUsd, day_total_usd: reservation.total })
          }, 9))
          return { operationId, contentId, epoch: outcome.success.epoch, acknowledged: true }
        }
        const failure = outcome.failure
        if (failure._tag === "PipelineView/ReprocessRefused" && failure.reason === "not_acknowledged") {
          // Asked, and the request stays admitted and runs: the state will show it. The reservation stays.
          yield* Effect.sync(() => pipelineTrace("EnrichAgain", "ENRICH_AGAIN_ACCEPTED", {
            operation_id: operationId, origin, file_id: fileId, digest: contentId.slice("sha256:".length),
            baseline: "-", epoch: "-", acknowledged: false,
            ...(reservation === undefined ? {} : { counted_usd: reservedUsd, day_total_usd: reservation.total })
          }, 9))
          return { operationId, contentId, epoch: null, acknowledged: false }
        }
        // Any other answer is a refusal, and a refusal starts nothing: the day's reservation is given back.
        if (reservation !== undefined) yield* release(reservation.id, operationId)
        const released = reservation === undefined ? {} : { released_usd: reservedUsd }
        if (failure._tag === "PipelineView/InvalidRequest") {
          return yield* refuse("invalid_content_id", 400, "A content ID is sha256: and 64 lowercase hexadecimal digits.", undefined, released)
        }
        switch (failure.reason) {
          case "digest_busy":
          case "epoch_not_final":
            return yield* refuse(failure.reason, 409, "This version is already being processed or asked. Wait for that to end.", undefined, released)
          case "base_unavailable":
            return yield* refuse(
              "base_unavailable", 409,
              "The converted note to describe again is not kept: it was capped before this feature. Only a full processing could describe it, and that is not offered here.",
              undefined, released
            )
          case "model_not_configured":
          case "egress_not_allowed":
          case "speech_text_not_authorized":
            return yield* refuse(failure.reason, 409, "Enrichment is not set up on this server, or not allowed for this file.", undefined, released)
          case "key_missing":
            return yield* refuse(
              failure.reason, 409, "The model that enriches waits for its key. The Models page says where it is expected and what to do. Then ask again.",
              undefined, released
            )
          case "key_file_unsafe":
            return yield* refuse(
              failure.reason, 409, "The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600). The Models page names it. Then ask again.",
              undefined, released
            )
          case "model_key_refused":
            return yield* refuse(
              failure.reason, 409,
              "The provider did not accept the key of the model that enriches. The Models page says where it is kept and what to do after you replace it. Then ask again.",
              undefined, released
            )
          case "pipeline_unavailable":
            return yield* refuse("pipeline_unavailable", 503, "The pipeline is not ready. Try again shortly.", undefined, released)
          default:
            return yield* refuse(
              /^[a-z][a-z0-9_]{0,39}$/.test(failure.reason) ? failure.reason : "unexpected_answer", 502,
              "The pipeline refused the request for a reason this server doesn't know.", undefined, { ...released, error_class: "ReprocessRefused" }
            )
        }
      })

      return EnrichAgain.of({ ask })
    })
  )
}
