// Only closed codes may cross the child boundary. Bucket together work in the
// same state and attempt, never identities. No sampling a prefix as a total.
import { Schema } from "effect"
import { failureClasses } from "./FailureClasses.ts"
import { Operation } from "./PipelineResult.ts"

const Count = Schema.Int.check(Schema.isGreaterThanOrEqualTo(0))
// Every code of the one class table (SPEC-324) and every check code of the container runtime crosses as it is; `step_failed` stands
// only for a code that is in neither, so a known reason is never lost on its way to the status (Amendment 1, C3). The last two
// checks say why a local reread of a file was refused. The worker keeps the same list (`CHECK_CODES`); `WorkspaceHealth.test.ts` compares the two.
export const checkCodes = ["docker_unavailable", "docker_timeout", "docker_missing", "context_not_local", "image_missing", "image_mismatch",
  "page_model_text_would_be_lost", "text_would_be_lost"] as const
const ErrorCode = Schema.Literals([
  ...new Set([...Object.values(failureClasses).flat(), ...checkCodes,
    "unsupported", "conversion_failed", "description_failed", "model_not_configured", "step_failed"])
] as [string, ...Array<string>])
const WorkerGroup = Schema.Struct({
  stage: Schema.Literals(["submission", "restart", "convert", "describe"]),
  state: Schema.Literals(["running", "eligible", "exhausted", "failed", "held", "skipped"]),
  reason: Schema.Union([ErrorCode, Schema.Literals(["restart", "queued", "taking_in", "working", "retry"])]),
  attempts: Count, count: Schema.Int.check(Schema.isGreaterThan(0)), oldestWaitMs: Schema.NullOr(Count), retryInMs: Schema.NullOr(Count),
  check: Schema.optional(Schema.NullOr(ErrorCode))
})
export const WorkerHealth = Schema.Struct({
  operation: Operation,
  activity: Schema.Literals(["busy", "idle"]),
  attemptLimit: Count,
  groups: Schema.Array(WorkerGroup).check(Schema.isMaxLength(128)),
  latestError: Schema.NullOr(Schema.Struct({
    at: Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00$/)), reason: ErrorCode
  }))
})
export type WorkerHealth = typeof WorkerHealth.Type

export interface QueueGroup {
  readonly stage: string
  readonly state: string
  readonly reason: string
  readonly attempts: number
  readonly count: number
  readonly oldestWaitMs: number | null
  readonly retryInMs: number | null
  readonly check?: string | null | undefined
}

export function buckets() {
  const groups = new Map<string, QueueGroup>()
  let gap = false
  const add = (stage: string, state: string, reason: string, attempts: number, age: number, retry?: number) => {
    const key = [stage, state, reason, attempts].join(":")
    const old = groups.get(key)
    if ((!old && groups.size >= 128) || age < 0) {
      gap = true
      return
    }
    groups.set(key, {
      stage, state, reason, attempts, count: (old?.count ?? 0) + 1,
      oldestWaitMs: state === "running" ? null : Math.max(Math.floor(age), old?.oldestWaitMs ?? 0),
      retryInMs: retry === undefined ? null : Math.min(Math.max(0, Math.ceil(retry)), old?.retryInMs ?? Infinity)
    })
  }
  return { add, read: () => gap ? null : [...groups.values()] }
}
