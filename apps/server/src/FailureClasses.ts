// The one closed table of failure classes (SPEC-324). The worker, the graph runner, the supervisor and the health read
// all choose behaviour by class; a code absent from the table is permanent. Display buckets such as `step_failed` are
// projections of a code, never codes. The Python side keeps the same table in
// `apps/mdfy-pipeline/src/memory_os/failure_classes.py`; `FailureClasses.test.ts` reads both and compares them.

export type FailureClass = "reversible" | "dependency" | "owner" | "permanent" | "not_a_failure"

const reversible = [
  "model_timeout", "model_unreachable", "model_answer_invalid", "section_map_invalid", "coverage_invalid", "unexpected",
  "docling_timeout", "pandoc_timeout",
  "harness_timeout", "harness_upstream", "harness_provider", "harness_upstream_silent", "upstream_silent", "harness_worker_silent", "harness_reply_cut", "harness_worker_exit",
  "harness_worker_failed", "harness_terminal_missing", "harness_proposal_invalid", "time_limit",
  "child_exited", "spawn_failed", "startup_timeout", "status_failed", "invalid_readiness",
  "model_unavailable", "schema_failed", "answer_cut", "part_invalid", "none_kept", "check_failed", "harness_failed", "identity_unavailable", "vectors_unavailable", "vectors_failed", "model_load_failed"
] as const

const dependency = [
  "harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable", "docling_unavailable",
  "weights_missing", "storage_unavailable", "docker_unavailable", "docker_timeout",
  "model_endpoint_unavailable", "endpoint_unreachable", "endpoint_timeout", "endpoint_error", "model_unreadable",
  // The description waits for pictures that an outage of the page model left unread (SPEC-327, B2.3).
  "pages_waiting"
] as const

const owner = [
  "pandoc_not_configured", "pandoc_unavailable", "media_dependency_unavailable", "media_not_configured",
  "media_not_allowed", "egress_not_allowed", "profile_refused", "route_refused", "source_refused",
  "source_not_authorized", "speech_text_not_authorized", "speech_disabled", "model_budget", "deadline", "harness_budget",
  "description_cap", "harness_key_refused", "harness_attestation", "harness_attempt_requests", "harness_request_limit",
  "harness_progress_limit", "harness_no_progress", "harness_repeat", "quota_exhausted",
  "environment_sync_failed", "invalid_model_config", "model_config_check_failed", "migration_failed",
  "unsupported_schema", "instance_in_use", "overlapping_storage", "profile_missing", "pilot_cap_unset",
  "docker_missing", "context_not_local", "image_missing", "image_mismatch",
  "model_refused", "model_key_refused", "cloud_forbidden", "key_not_referenced", "model_allowance", "harness_provider_refused", "harness_provider_allowance", "provider_refused", "allowance_exhausted", "key_missing", "key_file_unsafe", "key_by_variable", "job_without_egress", "off", "scheduled_local_required", "harness_material_refused", "harness_route_refused", "harness_image_missing", "worker_binding"
] as const

const permanent = [
  "attempts_exhausted", "unsupported_format", "unsupported", "unsupported_source", "empty_source", "no_eligible_text",
  "section_map_unavailable", "source_missing", "source_unreadable", "source_changed", "source_bytes", "source_limit",
  "source_range", "source_start_byte", "source_end_byte", "source_format", "source_frontmatter_unclosed",
  "media_timeout", "media_kind", "media_type", "media_limit", "conversion_failed", "description_failed",
  "docling_failed", "docling_held", "pages_unread", "page_limit", "character_limit",
  "note_too_long", "harness_input_limit"
] as const

const notAFailure = [
  "stopping", "cancelled", "harness_cancelled", "host_shutdown", "already_running", "admission_failed",
  "version_changed", "stopped"
] as const

export const failureClasses: Readonly<Record<FailureClass, ReadonlyArray<string>>> = {
  reversible, dependency, owner, permanent, not_a_failure: notAFailure
}

const byCode = new Map<string, FailureClass>()
for (const [cls, codes] of Object.entries(failureClasses) as Array<[FailureClass, ReadonlyArray<string>]>) {
  for (const code of codes) byCode.set(code, cls)
}

/** The class of a failure code. A code that is not in the table is permanent. */
export const classOf = (code: string, check?: string | null): FailureClass =>
  code === "model_not_configured" ? classOfSandboxCheck(check) : byCode.get(code) ?? "permanent"

/** Whether the table holds the code: a caller with a better word of its own uses that for one it does not. */
export const isClassified = (code: string): boolean => byCode.has(code)

/** What a queue group's reason says is happening, not a failure: no failure class applies. */
export const inProgressReasons: ReadonlySet<string> = new Set(["retry", "queued", "working", "restart", "taking_in"])
export const groupClass = (reason: string, check?: string | null): FailureClass | "in_progress" =>
  inProgressReasons.has(reason) ? "in_progress" : classOf(reason, check)

/** `model_not_configured` carries the failing check in its detail; the check decides the class (SPEC-324, B2). */
export const classOfSandboxCheck = (check: string | null | undefined): FailureClass =>
  check === "docker_unavailable" || check === "docker_timeout" ? "dependency" : "owner"

/** Automatic retries: the delays before the second and third start of a unit, and the rechecks of a held dependency. */
export interface RetrySettings {
  readonly retryDelaysMs: ReadonlyArray<number>
  readonly dependencyRecheckMs: number
  readonly supervisorFailedStarts: number
  readonly supervisorWindowMs: number
  readonly graphConsecutiveFailures: number
  readonly shutdownGraceMs: number
  readonly diagnosticsMaxRecords: number
  readonly diagnosticsMaxBytes: number
}

export const defaultRetrySettings: RetrySettings = {
  retryDelaysMs: [60_000, 300_000],
  dependencyRecheckMs: 60_000,
  supervisorFailedStarts: 5,
  supervisorWindowMs: 30 * 60_000,
  graphConsecutiveFailures: 3,
  shutdownGraceMs: 10_000,
  diagnosticsMaxRecords: 200,
  diagnosticsMaxBytes: 1024 * 1024
}

const positive = (value: string | undefined, fallback: number) => {
  const parsed = value === undefined ? NaN : Number(value)
  return Number.isFinite(parsed) && parsed > 0 ? Math.floor(parsed) : fallback
}

/** The settings with their defaults; each is one `KWIZ_*` variable of the server's environment. */
export const retrySettingsFrom = (env: NodeJS.ProcessEnv): RetrySettings => ({
  retryDelaysMs: [
    positive(env.KWIZ_RETRY_FIRST_MS, defaultRetrySettings.retryDelaysMs[0]!),
    positive(env.KWIZ_RETRY_SECOND_MS, defaultRetrySettings.retryDelaysMs[1]!)
  ],
  dependencyRecheckMs: positive(env.KWIZ_DEPENDENCY_RECHECK_MS, defaultRetrySettings.dependencyRecheckMs),
  supervisorFailedStarts: positive(env.KWIZ_SUPERVISOR_FAILED_STARTS, defaultRetrySettings.supervisorFailedStarts),
  supervisorWindowMs: positive(env.KWIZ_SUPERVISOR_WINDOW_MS, defaultRetrySettings.supervisorWindowMs),
  graphConsecutiveFailures: positive(env.KWIZ_GRAPH_FAILURE_BOUND, defaultRetrySettings.graphConsecutiveFailures),
  shutdownGraceMs: positive(env.KWIZ_SHUTDOWN_GRACE_MS, defaultRetrySettings.shutdownGraceMs),
  diagnosticsMaxRecords: positive(env.KWIZ_DIAGNOSTICS_MAX_RECORDS, defaultRetrySettings.diagnosticsMaxRecords),
  diagnosticsMaxBytes: positive(env.KWIZ_DIAGNOSTICS_MAX_BYTES, defaultRetrySettings.diagnosticsMaxBytes)
})
