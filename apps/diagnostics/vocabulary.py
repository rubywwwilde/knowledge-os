"""Closed capture vocabulary. The event key always starts with operation and block."""

import re

ID = re.compile(r"(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})")
UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
SHA = re.compile(r"[a-f0-9]{64}")
GAPS = {"RELAY_DROPPED", "RELAY_LINE_TOO_LONG", "GRAPH_PROVIDER_GAP", "SEARCH_TRACE_GAP", "CITATION_GAP"}
OUTCOMES = set("ok failed refused timeout cancelled cut unknown".split())
ENVELOPE = set("timestamp importance function source child_timestamp".split())
SCHEMAS = {}


def add(blocks, key="", required="", optional=""):
    for block in blocks.split():
        SCHEMAS[block] = (key.split(), set(required.split()), set(optional.split()))


add("WORKSPACE_HEALTH_READ", "", "channel completeness reason")
add("CLIENT", "", "outcome", "target")
add("RELAY_DROPPED", "", "", "dropped_lines dropped_block")
add("RELAY_LINE_TOO_LONG", "", "", "long_lines length limit long_function long_block long_operation")
add("GRAPH_PROVIDER_GAP", "", "", "run_id run stage pass reason")
add("SEARCH_TRACE_GAP", "", "", "trace_boundary")

unit = "item_id sha256 epoch unit"
add("RECEIPT_COMMITTED", "item_id epoch event", "sha256 outcome", "kind promoted previous_epoch submission_id names")
add("RESTART_COMMITTED", "item_id epoch", "baseline", "names")
add("BASE_REUSED SPEECH_BASE_REUSED", unit, "from_epoch note_sha256 base_note_sha256", "base_epoch")
add("START_COMMITTED", unit + " step", "event", "recovering")
add("RESULT_COMMITTED", unit + " step", "event outcome reason note_sha256", "base_kept ms")
add("HARNESS_PASSES_DECIDED", unit, "passes harness_attempt reason",
    "kept settled_usd parse_skipped parse_skip peak_rss_mib language_remark")

add("GRAPH_SCHEDULE_DUE GRAPH_RUN_REQUESTED", "", "trigger")
add("GRAPH_SCHEDULE_FAILED", "", "trigger reason")
add("GRAPH_RUN_REQUEST_REFUSED", "", "trigger status")
add("GRAPH_RUN_REFUSED", "", "trigger reason running")
add("GRAPH_RUN_STARTED", "", "trigger job route", "way max_calls launcher_pid names data spend_cap")
add("GRAPH_RUN_FINISHED", "", "trigger outcome reason", """
    job exit_code signal route harness_passes harness_cost way max_calls release fills backfill_requests cost_usd
    stopped evidence_issue counts_from ms notes done unchanged skipped notDone claimsRefused notStarted objectsCreated
    aliasesAdded claims refused assertionsWritten assertionsKnown withdrawn proposalsSuppressed proposalsExistingType
    costUsd costUnknown contradictions proposals proposalsNew skipped_version_changed skipped_not_final skipped_no_note
    skipped_not_watched skipped_not_enriched skipped_reader_not_supported skipped_source_content_mismatch
    skipped_transcripts_not_allowed""")
add("GRAPH_RUN_STATUS", "", "client available", "running last running_trigger last_trigger")
add("GRAPH_HOLDER_OBSERVED", "run_id file_id content_id")
note = "run_id run"
add("NOTE_RUN_STARTED", note, "content_id epoch note_sha256", "trigger file_id model mode route")
add("NOTE_RUN_FINISHED", note, "result reason claims", """
    route harness_passes harness_cost created enriched aliases aliases_kept aliases_script_refused merges_unquoted
    second_look_asked second_look_same second_look_refused merges_hint_only form_weak repeats key_ungrounded
    refused possibly_same calls tokens_in tokens_out cost proposals instances suppressed owner_aliases_dropped
    trashed task_names_with_doer tasks_dropped retyped publications_held by_given_name given_name_refused ms""")
add("GRAPH_CLAIM_DECISION", note + " original_claim", "action", "claim reason from bytes")
add("GRAPH_ASSERTION_RESULT", note + " batch claim", "action outcome", "key assertion_sha256 lake_id")
add("CLAIM_BOUND", note + " claim", "assertion_sha256 file_id content_id epoch note_sha256 outcome", "key from bytes kind mode")
add("CLAIM_WITHHELD", note + " claim reason", "", "key from bytes")
add("CLAIMS_HANDED", note, "claims recorded unchanged refused", "refs")
add("HARNESS_PASS_STARTED", "", "mode", """
    ceiling_left_usd cap_left_usd class_contract_sha256 seconds_left note_left_usd command_left_usd budget_usd
    share_usd source_chars source_bytes read_bytes runs header_rows header_cut header_from candidates known_rows
    known_cut files answer_items prompt_sha256 temperature top_p thinking_budget max_output""")
add("HARNESS_PASS_ENDED", "", "outcome reason", """
    changed requests delegations largest_request_bytes budget_waits seconds cost uncertain cut parts parts_dropped
    tokens_out_max exit_status exit_stage final_kind stderr_cause budget_permanent settled_usd progress_sha256
    bound kept_parts collect ceiling_usd repeat_max repeat_period write_repeat_max idle_max idle_bound answer_states
    checks checks_failed replies_cut retried undelivered""")
add("HARNESS_MODEL_REQUEST", "request_id request", "", """
    role charged_upper_usd request_bytes max_tokens basis reserved_usd repeats period write_repeats_seen bytes tool
    calls sig idle temperature thinking top_p thinking_budget max_output asked retry_of""")
add("HARNESS_MODEL_OUTCOME", "request_id request", "status", """
    role charged_upper_usd reserved_usd cost_usd allowance_usd provider input_tokens cached_tokens total_input_tokens
    output_tokens output_capped complete tokens_in tokens_out cost allowance charged finish text_blocks thinking_blocks
    tool_blocks max_tokens tool reasoning_tokens withheld delivered held_seconds""")
add("HARNESS_MODEL_REFUSED", "request_id reason", "", "role permanent status cause settled_usd inflight_usd")
add("HARNESS_RESERVATION_SHORT", "request_id request", "", "role cost_usd reserved_usd")

# Required caller data for observed provider rows. An independent expectation
# need only name the key and stage, plus any fields the witness can check.
CALLER = {
    "enrich": (unit + " harness_attempt pass_role role", ""),
    "vision": (unit + " job vision_unit vision_call vision_mode ordinal diagram_retry", "page picture sheet slide occurrence"),
    "graph_direct": (note + " attempt stage stage_attempt", "root"),
    "graph_harness": (note + " stage pass", ""),
    **{stage: ("job purpose", "writer_round ledger_row repair_of retry_of fill_batch")
       for stage in ("embed", "rerank", "route", "select", "answer", "check")},
}
add("PROVIDER_REQUESTED", "request_id")
add("PROVIDER_DISPATCHED", "request_id attempt_id", "attempt_kind", "parent_attempt_id")
add("PROVIDER_FINISHED", "request_id attempt_id", "provider_outcome", "provider_reason http_status")
add("PROVIDER_CLOSED", "request_id", "dispatch_count provider_outcome", "provider_reason winner_id")
add("PROVIDER_CANCELLED", "request_id attempt_id", "dispatched")

add("INDEX_RESULT", "digest note_sha256 epoch publication_seq", "outcome")
add("INDEX_REFUSED", "", "reason", "http_status")
add("NOTE_INDEXED", "digest note_sha256 epoch", "units", "reader cards dropped_units moved_cards replaced elapsed_ms")
add("NOTE_EPOCH_UPDATED", "digest note_sha256 epoch", "from_epoch")
add("NOTE_PUBLICATION", "digest note_sha256 epoch publication_seq", "outcome", "reason")
add("QUERY_RANKED", "fused_rank", "rank rank_result rerank_ordinal digest unit_sha256 note_sha256 epoch")
add("QUERY_UNITS", "part", "parts result_units")
add("QUERY_ANSWERED", "", "notes units", """
    query_chars query_terms allowed_contents words exact vector elapsed_ms vectors vectors_upstream vector_ms embed_ms
    embed_requests reranker reranked rerank_ms rerank_requests rerank_documents rerank_digest rerank_score_digest
    rerank_notes rerank_reserved rerank_withheld beyond_cap cost semantic_units""")
add("QUERY_FAILED", "reason", "", "http_status error_class")
add("ANSWER_SEARCH", "", "search_operation_id search_reused units")
add("ANSWER_SPEND", "ledger_row spend_state", "booked_cost")
add("ANSWER_SELECTION", "rank", "passage selection_result")
add("ANSWER_GRAPH_SELECTION", "graph_ordinal", "assertion_sha256 selected fact")
add("ANSWER_PASSAGE", "passage", """
    passage_origin digest unit_sha256 note_sha256 epoch note_offset note_bytes sent_bytes context_chars sent_whole stale""",
    "source_offset source_bytes")
add("ANSWER_HOLDER", "passage holder_ordinal", "file_sha256")
add("ANSWER_FACT", "fact", "passage assertion_sha256 verified current")
add("ANSWER_ROUND", "writer_round", "parse_state request_id", "attempt_id statements reply_answerable reply_error")
candidate = "writer_round request_id attempt_id candidate"
add("ANSWER_CANDIDATE", candidate, "reply_cites reply_facts_listed")
add("ANSWER_REFERENCE", candidate + " ref_kind ref_ordinal", "ref_number ref_state")
add("ANSWER_QUOTE", candidate + " quote_ordinal", "quote_state passage")
add("ANSWER_CHECKPOINT", candidate + " check_step")
add("ANSWER_VERDICT", candidate, "check_ordinal check_state verdict", "check_request_id check_attempt_id")
add("ANSWER_RETAINED", candidate, "statement_id")
add("ANSWER_REMOVAL", candidate, "stage category writer_attempt")
add("ANSWER_CHECKED", "", "check_state", """
    check_version checkable kinds_by_code checkable_by_code supported overstated contradicted unsupported unchecked
    verdicts_ignored check_ms requests cost day_cost""")
add("ANSWER_PASSAGES", "", "sent_passages")
add("ANSWER_WRITTEN", "", "search_operation_id search_reused state kept statements", """
    query_chars passages_sent passages_withheld passage_chars passage_bytes passages_cut passages_stale passages_over_budget
    missing_outcome missing_parts parts_covered parts_foreign reason removed_uncited removed_passage removed_quote
    removed_fact removed_markup removed_long removed_meaning quotes quotes_found answer_chars retried retry_skipped
    retry_result retry_ms other_script held_by retry_after_ms answerable_overruled question_script answer_script
    graph_decided_by route_ms route_cost graph facts_sent facts_cited facts_uncited graph_passages graph_passages_cited
    statements_with_facts reply_answerable reply_facts_listed reply_cites reply_statement_chars reply_missing_chars
    reply_error check_state answer_ms requests cost day_cost prompt_version elapsed_ms""")
add("ANSWER_REFUSED ANSWER_FAILED", "", "reason", "http_status graph_decided_by error_class")
add("SEARCH_REQUEST_REFUSED ANSWER_REQUEST_REFUSED", "", "reason", "field bytes")
add("MCP_ANSWER_READ", "", "channel state", """
    query_chars in_trash reason complete passages kept removed graph facts removed_meaning search_reused
    search_operation_id elapsed_ms""")
add("MCP_SEARCH_READ MCP_SEARCH_UNAVAILABLE", "", "channel", """
    mode query_chars filters versions in_trash notes units vectors reranker complete reason build_id elapsed_ms state""")
add("MCP_SEARCH_FAILED MCP_SEARCH_REFUSED MCP_ANSWER_FAILED MCP_ANSWER_REFUSED", "", "channel reason", "error_class index")

binding = " channel purpose statement passage citation_id answer_operation_id choice mode offered_by sent_bytes attempt "
version = " file_id file_sha256 digest version_sha256 note_sha256 epoch "
location = " segment samples audio_stream start_ms end_ms picture paragraph page left top right bottom page_width page_height "
requested = " requested_page requested_start_ms requested_end_ms "
binding += version
add("CITATION_GAP", "", "reason", binding)
add("CITATION_RESOLVED", "statement passage", "channel kind", "note_sha256 epoch reason segment issued purpose file_sha256 digest")
add("SOURCE_UNAVAILABLE", "passage", "channel purpose reason", version)
add("CLAIM_PROOF_UNAVAILABLE", "proof_kind proof_ordinal", "channel passage epoch reason fallback")
add("CITATION_ISSUED", "citation_id", "channel purpose passage version_sha256 digest note_sha256 epoch",
    "attempt statement kind file_id file_sha256 sent_bytes choices")
add("CITATION_REQUESTED", "", "channel", "client_attempt_id attempt choice")
add("CITATION_DECODED", "", "channel", binding + requested + "kind choices")
add("CITATION_VALIDATED", "", "channel citation_id answer_operation_id", binding + "offset bytes")
add("CITATION_QUOTATION", "quotation", "matches context_only", binding)
add("CITATION_CHOICE", "citation_id choice_index", "kind", binding + location)
add("CITATION_CONTEXT_ISSUED", "context_id", "citation_id", binding + "segment")
add("CITATION_REJECTED CITATION_CANCELLED CITATION_FAILED", "", "channel reason", binding + "fallback field bytes client_attempt_id")
add("CITATION_RETURNED", "", "channel citation_id answer_operation_id kind fallback reason",
    binding + location + requested +
    "matches choices context_unavailable fragment_sha256 fragment_bytes original_offset clip_method")
add("BLOB_OPENED BLOB_VERIFIED BLOB_CLOSED BLOB_UNCHANGED BLOB_REFUSED BLOB_CLOSE_FAILED", "", "channel stage",
    "open_ordinal digest preview_operation_id answer_operation_id citation_id reason code error_class size")
add("ORIGINAL_STARTED ORIGINAL_FINISHED ORIGINAL_FAILED", "", "channel stage",
    "digest preview_operation_id answer_operation_id citation_id outcome reason code error_class status result bytes size start length")


def schema(block, row):
    """Return key, required fields and allowed payload fields at this boundary."""
    keys, required, optional = SCHEMAS[block]
    if block == "CLAIM_WITHHELD":
        if row.get("reason") == "product_not_named":
            # The product check precedes claim construction.
            keys = ["run_id", "run", "from", "reason"]
        elif "claim" not in row:
            keys = ["run_id", "run", "from", "bytes", "reason"]
        optional = set()
    if block == "ANSWER_ROUND" and row.get("parse_state") == "parsed":
        required = required | {"attempt_id", "statements"}
    if block == "ANSWER_QUOTE" and row.get("quote_state") == "ignored":
        required = required - {"passage"}
    if block == "ANSWER_VERDICT" and row.get("verdict") == "not_needed":
        required = required - {"check_state"}
        optional = set()
    if block == "ANSWER_VERDICT" and row.get("check_state") == "done":
        required = required | {"check_request_id", "check_attempt_id"}
    if block.startswith("PROVIDER_"):
        stage = row["provider_stage"]
        need, extra = CALLER[stage]
        required = required | {"provider_stage", *need.split()}
        optional = optional.union(extra.split())
        if stage == "graph_harness" and "attempt_id" in keys:
            required.add("request")
        if stage == "vision" and block == "PROVIDER_CLOSED":
            optional.add("pending_attempt_id")
        if stage not in ("enrich", "vision", "graph_harness", "graph_direct") and block == "PROVIDER_FINISHED":
            required.add("body_complete")
            optional.update(("local_cancel", "cost"))
    if block == "HARNESS_PASSES_DECIDED" and "run_id" in row:
        return ["run_id", "run", "stage"], {"passes", "reason"}, set("run_id run stage passes published items reason cost".split())
    if block.startswith("HARNESS_") and block != "HARNESS_PASSES_DECIDED":
        scope = note + " stage pass" if "run_id" in row else unit + " harness_attempt"
        keys = scope.split() + keys
    return keys, required, required.union(keys, optional)


# Only closed codes and typed IDs may enter the report. Historic ancillary
# fields (models, reasons, etc.) are compared in process and never returned.
CODES = {
    "completeness": {"complete", "partial"},
    "clip_method": {"seek", "start"},
    "provider_stage": set(CALLER),
    "provider_reason": set("""
        preflight budget requests timeout transport http_status stream_invalid stream_cut provider_refused
        rate_limited provider_allowance key_refused context_length_exceeded unknown model_refused
        model_not_configured model_budget source_not_authorized page_not_authorized visual_unit_not_authorized
        model_request_invalid model_timeout model_answer_truncated egress_not_allowed model_abstained
        native_text_repeated model_output_limit invalid_page_answer model_answer_invalid model_unreachable
        model_response_limit receipt_missing receipt_invalid key_missing key_file_unsafe key_unreadable models_file_changed model_key_refused share size repeat worker_closed late_reply invalid_reply
        scheduled_local_required key interrupted length incomplete local_cancel unauthorized server_error bad_answer
        unreachable other held cap
    """.split()),
    "attempt_kind": {"retry", "hedge", "initial"},
    "provider_outcome": OUTCOMES,
    "channel": {"http", "mcp"},
    "spend_state": {"reserved", "settled"},
    "parse_state": {"parsed", "invalid", "unavailable"},
    "quote_state": {"text", "context", "miss", "ignored"},
    "check_state": set("not_needed done no_time daily_cap_reached failed unavailable bad_answer timed_out not_run".split()),
    "ref_kind": {"passage", "fact"},
    "ref_state": {"ignored", "supplied", "missing"},
    "check_step": set("reference quote fact evidence format length language".split()),
    "rank_result": {"returned", "limit", "note_cap"},
    "selection_result": {"chosen", "transcripts", "limit", "budget"},
    "category": set("uncited passage quote fact markup long wrong_language meaning not_found".split()),
    "verdict": set("supported unsupported overstated contradicted unchecked not_needed".split()),
    "pass_role": {"draft", "review"},
    "vision_unit": {"page", "picture"},
    "vision_mode": {"scan", "mixed", "describe", "invalid"},
    "action": set("offered withheld written resumed remade known -".split()),
    "passage_origin": {"search", "graph"},
}
UUID_FIELDS = set("""
    request_id attempt_id parent_attempt_id winner_id pending_attempt_id repair_of check_request_id
    check_attempt_id citation_id context_id client_attempt_id
""".split())
IDS = set("""
    operation_id search_operation_id answer_operation_id preview_operation_id offered_by run run_id item_id unit last
""".split())
FLAGS = set("""
    local_cancel body_complete dispatched sent_whole stale selected verified current diagram_retry search_reused
    available fallback context_only reply_answerable
""".split())
NUMBERS = set("""
    epoch event baseline from_epoch writer_round writer_attempt candidate ledger_row fill_batch fused_rank rank
    rerank_ordinal passage fact graph_ordinal holder_ordinal note_offset note_bytes source_offset source_bytes
    sent_bytes context_chars ref_ordinal ref_number quote_ordinal check_ordinal statements reply_cites reply_facts_listed
    dispatch_count harness_attempt ordinal vision_call picture page slide sheet occurrence choice choice_index quotation
    batch claim original_claim pass request stage_attempt root attempt publication_seq kept units claims part parts
    start_ms end_ms fragment_bytes original_offset checkable supported unsupported contradicted overstated unchecked
""".split())
RESULTS = OUTCOMES.union("""
    done done_with_refusals not_done stopped skipped completed indexed unchanged epoch_updated held stale applied
    complete seen_again timed_out accepted received created reused added queued existing duplicate known promoted attached linked new stored
    recorded withheld described no_output unsupported not_supported not_configured not_applicable unavailable
    answered rejected not_found no_passages no_answer search_not_ready unanswerable partial ready starting error
""".split())


for field in ("parse_state", "category", "verdict", "selection_result", "quote_state", "rank_result", "action", "spend_state"):
    RESULTS.update(CODES[field])


def require(ok):
    if not ok:
        raise ValueError()


def typed(name, value, block):
    if block == "CLAIM_WITHHELD" and name in ("from", "bytes"):
        return type(value) is int and 0 <= value < 10**15
    if block.startswith("PROVIDER_"):
        codes = {
            "stage": {"single", "roots", "subtypes", "links", "backfill", "second_look", "extract"},
            "role": {"generation"},
            "job": {"read_pages", "embed", "answer", "route", "rerank"},
            "purpose": {"probe", "fill", "query", "check", "select", "retry", "route"},
        }
        if name in codes:
            return value in codes[name]
    if name in ("trigger", "running_trigger", "last_trigger") and block.startswith("GRAPH_"):
        return value in {"manual", "scheduled"}
    if name == "client" and block == "GRAPH_RUN_STATUS":
        return value in {"http", "mcp"}
    if name == "step":
        return value in {"convert", "describe"}
    if name in UUID_FIELDS or name == "retry_of" and block.startswith("PROVIDER_"):
        return isinstance(value, str) and UUID4.fullmatch(value)
    if name in IDS or name in ("running", "submission_id") and value != "-":
        return isinstance(value, str) and ID.fullmatch(value)
    if name in ("file_id", "lake_id"):
        return isinstance(value, str) and (SHA.fullmatch(value) or ID.fullmatch(value) or value == "-")
    if name == "issued":
        return type(value) is bool
    if name in ("statement", "statement_id"):
        return isinstance(value, str) and re.fullmatch("s[1-9][0-9]{0,5}", value)
    if name in ("digest", "target", "sha256", "content_id") or name.endswith("_sha256"):
        if name == "note_sha256" and value == "-" and block in {"NOTE_RUN_STARTED", "RESULT_COMMITTED"}:
            return True
        if name == "prompt_sha256":
            return isinstance(value, str) and re.fullmatch("[0-9a-f]{16}", value)
        if name in ("content_id", "note_sha256") and isinstance(value, str):
            value = value.removeprefix("sha256:")
        return isinstance(value, str) and SHA.fullmatch(value)
    if name in CODES:
        return value in CODES[name]
    if name in FLAGS:
        return isinstance(value, bool)
    if name == "status" and block == "GRAPH_RUN_REQUEST_REFUSED":
        return type(value) is int and value in (400, 415)
    if name == "http_status":
        return type(value) is int and 100 <= value <= 599
    if name in {"open_ordinal", "writer_round"}:
        return type(value) is int and value in (1, 2)
    if name in {"choice_index", "choice"}:
        return type(value) is int and 1 <= value <= 32
    if name in {"proof_ordinal", "proof_kind"}:
        return value in {"fact", "review"} if name == "proof_kind" else type(value) is int and value > 0
    if name in NUMBERS or block == "ANSWER_WRITTEN" and name == "retried":
        return type(value) is int and 0 <= value < 10**15
    if isinstance(value, str):
        return 0 < len(value) <= (4096 if name in {"files", "result_units", "sent_passages", "semantic_units"} else 512)
    return value is None or isinstance(value, (int, float)) and abs(value) < 10**16


def decode(event, workspace, expect):
    require(isinstance(event, dict))
    require(event.pop("workspace", workspace if expect else None) == workspace)
    if "operation" in event:
        require("operation_id" not in event or event["operation_id"] == event["operation"])
        event["operation_id"] = event.pop("operation")
    block = event.pop("block")
    op = event.pop("operation_id", None)
    if op is not None:
        require(typed("operation_id", op, block))
    if block in GAPS:
        require(not expect)
    else:
        require(op is not None)
    keys, required, allowed = schema(block, event)
    require(event.keys() <= allowed | ENVELOPE)
    if block.startswith("PROVIDER_") and "provider_stage" in event:
        if event["provider_stage"] in {"enrich", "vision", "graph_direct", "graph_harness"}:
            require(block != "PROVIDER_CANCELLED")
        if event["provider_stage"] == "answer" and event.get("purpose") == "retry":
            required = required | {"repair_of"}
    if block in ("CITATION_RETURNED", "CITATION_VALIDATED"):
        required = required | {"version_sha256", "digest", "epoch", "note_sha256", "passage", "purpose"}
    require(all(typed(k, v, block) for k, v in event.items()))
    if block == "ANSWER_QUOTE" and "quote_state" in event and "passage" in event:
        require((event["quote_state"] == "miss") == (event["passage"] == 0))
    if block == "ANSWER_VERDICT":
        if "verdict" in event and "check_ordinal" in event:
            require((event["verdict"] == "not_needed") == (event["check_ordinal"] == 0))
        require(event.get("check_state") not in {"not_needed", "not_run"})
        if "check_attempt_id" in event:
            required = required | {"check_request_id"}
    for k in ENVELOPE:
        event.pop(k, None)
    if block.startswith("PROVIDER_"):
        require(event["provider_stage"] in CALLER)
    if block == "CLIENT":
        require(event["outcome"] in OUTCOMES)
    if block == "ORIGINAL_FINISHED":
        required = required | {"outcome"}
    if block == "PROVIDER_DISPATCHED" and event.get("attempt_kind") in ("retry", "hedge"):
        required = required | {"parent_attempt_id"}
    key = (op, block, *(event[name] for name in keys))
    return key, required <= event.keys()
