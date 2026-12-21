// Only closed codes may cross the child boundary. Bucket together work in the
// same state and attempt, never identities. No sampling a prefix as a total.
import { Schema } from "effect"
import { Operation } from "./PipelineResult.ts"

const Count = Schema.Int.check(Schema.isGreaterThanOrEqualTo(0))
const ErrorCode = Schema.Literals(["attempts_exhausted", "unsupported_format", "source_changed", "source_missing",
  "model_timeout", "model_unreachable", "model_answer_invalid", "empty_source", "unsupported",
  "conversion_failed", "description_failed", "unexpected", "step_failed"])
const WorkerGroup = Schema.Struct({
  stage: Schema.Literals(["submission", "restart", "convert", "describe"]),
  state: Schema.Literals(["running", "eligible", "exhausted", "failed", "held"]),
  reason: Schema.Union([ErrorCode, Schema.Literals(["restart", "queued", "taking_in", "working", "speech_disabled", "weights_missing", "retry", "harness_runtime_unavailable"])]),
  attempts: Count, count: Schema.Int.check(Schema.isGreaterThan(0)), oldestWaitMs: Schema.NullOr(Count), retryInMs: Schema.NullOr(Count)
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
