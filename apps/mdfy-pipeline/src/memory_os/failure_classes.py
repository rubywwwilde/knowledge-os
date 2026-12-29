"""The one closed table of failure classes (SPEC-324). A code absent from it is permanent. The server keeps the same
table in `apps/server/src/FailureClasses.ts`; its test compares the two. Display buckets such as `step_failed` are
projections of a code, never codes."""

import os

REVERSIBLE = frozenset({
    "model_timeout", "model_unreachable", "model_answer_invalid", "section_map_invalid", "coverage_invalid", "unexpected",
    "docling_timeout", "pandoc_timeout",
    "harness_timeout", "harness_upstream", "harness_provider", "harness_upstream_silent", "upstream_silent", "harness_worker_silent", "harness_reply_cut", "harness_worker_exit",
    "harness_worker_failed", "harness_terminal_missing", "harness_proposal_invalid", "time_limit",
    "child_exited", "spawn_failed", "startup_timeout", "status_failed", "invalid_readiness",
    "model_unavailable", "schema_failed", "answer_cut", "part_invalid", "none_kept", "check_failed", "harness_failed", "identity_unavailable", "vectors_unavailable", "vectors_failed", "model_load_failed",
})
DEPENDENCY = frozenset({
    "harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable", "docling_unavailable",
    "weights_missing", "storage_unavailable", "docker_unavailable", "docker_timeout",
    "model_endpoint_unavailable", "endpoint_unreachable", "endpoint_timeout", "endpoint_error", "model_unreadable", "pages_waiting",
})
OWNER = frozenset({
    "pandoc_not_configured", "pandoc_unavailable", "media_dependency_unavailable", "media_not_configured",
    "media_not_allowed", "egress_not_allowed", "profile_refused", "route_refused", "source_refused",
    "source_not_authorized", "speech_text_not_authorized", "speech_disabled", "model_budget", "deadline", "harness_budget",
    "description_cap", "harness_key_refused", "harness_attestation", "harness_attempt_requests", "harness_request_limit",
    "harness_progress_limit", "harness_no_progress", "harness_repeat", "quota_exhausted",
    "environment_sync_failed", "invalid_model_config", "model_config_check_failed", "migration_failed",
    "unsupported_schema", "instance_in_use", "overlapping_storage", "profile_missing", "pilot_cap_unset",
    "docker_missing", "context_not_local", "image_missing", "image_mismatch",
    "model_refused", "model_key_refused", "cloud_forbidden", "key_not_referenced", "model_allowance", "harness_provider_refused", "harness_provider_allowance", "provider_refused", "allowance_exhausted", "key_missing", "key_file_unsafe", "key_by_variable", "job_without_egress", "off", "scheduled_local_required", "harness_material_refused", "harness_route_refused", "harness_image_missing", "worker_binding",
})
PERMANENT = frozenset({
    "attempts_exhausted", "unsupported_format", "unsupported", "unsupported_source", "empty_source", "no_eligible_text",
    "section_map_unavailable", "source_missing", "source_unreadable", "source_changed", "source_bytes", "source_limit",
    "source_range", "source_start_byte", "source_end_byte", "source_format", "source_frontmatter_unclosed",
    "media_timeout", "media_kind", "media_type", "media_limit", "conversion_failed", "description_failed",
    "docling_failed", "docling_held", "pages_unread", "page_limit", "character_limit",
    "note_too_long", "harness_input_limit",
})
NOT_A_FAILURE = frozenset({"stopping", "cancelled", "harness_cancelled", "host_shutdown", "already_running", "admission_failed",
    "version_changed", "stopped",
})

TABLE = {"reversible": REVERSIBLE, "dependency": DEPENDENCY, "owner": OWNER, "permanent": PERMANENT,
         "not_a_failure": NOT_A_FAILURE}
_BY_CODE = {code: name for name, codes in TABLE.items() for code in codes}
SANDBOX_DEPENDENCY_CHECKS = frozenset({"docker_unavailable", "docker_timeout"})


def class_of(code: str | None, detail: str | None = None, check: str | None = None) -> str:
    """The class of a failure. `model_not_configured` takes its class from the failing sandbox check; a harness detail,
    when it is in the table, decides before the coarse reason."""
    if code == "model_not_configured":
        return "dependency" if check in SANDBOX_DEPENDENCY_CHECKS else "owner"
    if detail in _BY_CODE:
        return _BY_CODE[detail]
    return _BY_CODE.get(code or "", "permanent")


def _milliseconds(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def retry_delays() -> tuple[float, float]:
    """Seconds before the second and the third start of a unit: 1 and 5 minutes by default."""
    return (_milliseconds("KWIZ_RETRY_FIRST_MS", 60_000) / 1000, _milliseconds("KWIZ_RETRY_SECOND_MS", 300_000) / 1000)


def pictures_wait() -> float:
    """Seconds a description waits at the most for pictures that an outage of the page model left (SPEC-327, B2.3): a day by default."""
    return _milliseconds("KWIZ_PICTURES_WAIT_MS", 86_400_000) / 1000


def dependency_recheck() -> float:
    """Seconds between two rechecks of a held dependency: one minute by default."""
    return _milliseconds("KWIZ_DEPENDENCY_RECHECK_MS", 60_000) / 1000
