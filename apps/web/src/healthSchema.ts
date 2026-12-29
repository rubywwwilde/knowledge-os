// The strict shape of the health answer the Models page reads (`GET /configuration/models`, `health`). It holds no reading of the
// address, so that the server's contract test can take it as it is (SPEC-324, Amendment 1, C3).
import { Schema } from "effect"

export const code = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,47}$/))
const time = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/))
const count = Schema.Int.check(Schema.isGreaterThanOrEqualTo(0))
const reason = Schema.NullOr(code)
const incident = Schema.NullOr(Schema.Struct({ reason: code, at: time }))
const service = { state: code, phase: reason, reason, latestError: incident }
const supervisor = { ...service, starts: Schema.NullOr(count) }
const group = Schema.Struct({
  stage: code, count, attempts: count, state: code, reason: code,
  oldestWaitMs: Schema.NullOr(count), retryInMs: Schema.NullOr(count),
  // The check that ended or holds the group (SPEC-324, Amendment 1, C3): absent from the index's groups, null or a code elsewhere.
  check: Schema.optionalKey(Schema.NullOr(code))
})
export const WorkspaceHealth = Schema.Struct({
  operationId: Schema.String.check(Schema.isPattern(/^[0-9a-f-]{36}$/)),
  workspace: Schema.String.check(Schema.isPattern(/^[a-z0-9-]{1,32}$/)),
  observedAt: time, completeness: code, reason, latestError: incident, errorReason: reason,
  services: Schema.Struct({
    pipeline: Schema.Struct(supervisor),
    search: Schema.Struct({ ...supervisor, activeRequests: Schema.NullOr(count), vectors: Schema.NullOr(Schema.Struct({
      state: code, pending: count, retryInMs: Schema.NullOr(count), reason
    })) }),
    graph: Schema.Struct(service)
  }),
  attemptLimit: Schema.NullOr(count),
  queues: Schema.Array(Schema.Struct({
    stage: code, count: Schema.NullOr(count), oldestWaitMs: Schema.NullOr(count), reason,
    groups: Schema.Array(group).check(Schema.isMaxLength(128))
  })).check(Schema.isMaxLength(16)),
  storage: Schema.Array(Schema.Struct({ role: code, freeBytes: Schema.NullOr(count), reason })).check(Schema.isMaxLength(16)),
  backup: Schema.Struct({
    source: code, capturedAt: Schema.NullOr(time), verifiedAt: Schema.NullOr(time), ageMs: Schema.NullOr(count),
    freshness: code, freshnessReason: reason, restorability: code, restoreReason: reason, reason,
    // SPEC-357: what keeps the next daily copy from being made, for a copy that failed why, whether the next try comes only
    // hours later because a failed one had closed the app, whether the page says it above every page, and the last copy's lost originals.
    cause: Schema.optionalKey(reason), causeSince: Schema.optionalKey(Schema.NullOr(time)), causeReason: Schema.optionalKey(code),
    nextWaits: Schema.optionalKey(Schema.Boolean), noticeDue: Schema.optionalKey(Schema.Boolean),
    originalsMissing: Schema.optionalKey(count), originalsDamaged: Schema.optionalKey(count)
  }),
  models: Schema.Struct({
    freshness: code, reason, checkedAt: Schema.NullOr(time),
    roles: Schema.Array(Schema.Struct({
      role: code, configured: Schema.Boolean, model: Schema.NullOr(Schema.String.check(Schema.isPattern(/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/))),
      reason, version: Schema.NullOr(Schema.String.check(Schema.isPattern(/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/))), versionReason: reason
    })).check(Schema.isMaxLength(64))
  })
})
export const decodeHealth = (value: unknown) => Schema.decodeUnknownOption(WorkspaceHealth, { onExcessProperty: "error" })(value)
