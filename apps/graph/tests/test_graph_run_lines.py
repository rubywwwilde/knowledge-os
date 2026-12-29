"""Sample log and output lines written by the module's own code, for the server's tests of the graph button (SPEC-069 amendment 32,
AC-24 (i), "The relay" and "The end"): `process` runs on the fake Lake with a scripted model, and every stderr line and stdout line
it writes is kept. With `KOS_GRAPH_SAMPLE_OUT` set to a folder the test writes there `runs.jsonl`, one `{exit, line, stderr}` per run
(the exit status, the one JSON line on stdout and the log lines at importance 6 and above, as the server asks for them); without it
the test only checks that the runs wrote the events the server's relay has to pass. Invented notes only; no network, no model."""

import ast
import datetime as dt
import json
import os
import re
from pathlib import Path

import pytest

from kos_graph import log
from kos_graph.extraction.model import ALLOWANCE_MESSAGE, QUOTA_MESSAGE
from kos_graph.mcp_server import PROTOCOLS
from kos_graph.session import number_canonical
from kos_graph.store import Store

from test_amendment4 import CIDS, stand3  # noqa: F401
from test_egress import rule, scripted, use_file  # noqa: F401
from test_extraction_cli import ANSWER, CID, URL, NoteLake, last, process, run, stand  # noqa: F401
from test_extraction_model import HEAD, JOB, OPENAI
from test_openrouter import priced, refusal

# What the server passes: the level it asks for and the operation ID every line then carries.
LEVEL = ["--log-level", "6", "--operation-id", "00000000-0000-4000-8000-000000000032"]
SEEN = ["MODEL_CONFIGURED", "RUN_STARTED", "TEST_LAKE_CONFIRMED", "EGRESS_DECIDED", "EGRESS_REFUSED", "NOTE_RUN_STARTED", "NOTE_READ",
        "MODEL_CALL_SENT", "MODEL_CALL_ANSWERED", "MODEL_CALL_FAILED", "NOTE_RUN_FINISHED", "NOTE_RUN_SKIPPED", "RUN_FINISHED",
        # the events of a run's other stages, which the server's relay must pass whole as well (no `RELAY_DROPPED`)
        "STORE_OPENED", "REGISTRY_LOADED", "REGISTRY_COMPOSED", "REGISTRY_REFUSED", "SCHEMA_ENSURED", "LAKE_WRITE", "OBJECT_CREATED",
        "ALIAS_ADDED", "ASSERTION_WRITTEN", "PROJECTION_WRITTEN", "MODEL_QUOTA_EXHAUSTED",
        "MATERIAL_RELABEL_STARTED", "MATERIAL_RELABEL_FINISHED"]      # SPEC-104 A4: the first `process` of a new store relabels nothing and says so


def BASE(data):
    return ["process", "--data", data, "--mcp", "http://127.0.0.1:1/mcp", "--test-lake"]


FAKE_ID = re.compile(r"\b(lake_id|subject|object)=([a-z]\d{1,6})(?=[ ,]|$)")


def as_real_ids(line):
    """The fake Lake numbers its objects `p82`, `o106`, `t3`; the real Lake's IDs are UUIDs (or `system:…`), so the sample carries
    UUIDs of the same count and order, as the server's relay will see them."""
    return FAKE_ID.sub(lambda m: f"{m[1]}=00000000-0000-4000-9000-{int(m[2][1:]):012d}", line)


class Kept:
    def __init__(self):
        self.runs = []

    def take(self, code, out, err):
        lines = [x for x in out.strip().splitlines() if x]
        self.runs.append({"exit": code, "line": json.loads(lines[-1]) if lines else None,
                          "stderr": [as_real_ids(line) for line in err.splitlines() if "[IMP:" in line]})
        return code, out, err


DIRECT_RUNS = []      # the direct route's runs, which the Harness route's test (below) adds its runs to


def test_the_module_writes_the_lines_the_servers_relay_has_to_pass(stand3, scripted, capsys, monkeypatch, tmp_path):  # noqa: F811
    lake, data, tmp = stand3
    kept = Kept()
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"))                       # lists the first note only
    scripted.replies = [priced(ANSWER, cost=0.001)]
    code, out, err = kept.take(*run([*BASE(data), "--content-id", CIDS[0], "--today", "2027-02-01", "--passes", "single", *LEVEL], lake, capsys))
    assert code == 0 and last(out)["done"] == 1 and last(out)["outcome"] == "done"
    scripted.replies = [priced(ANSWER, cost=0.001)]
    two = ["--content-id", CIDS[0], "--content-id", CIDS[1], "--today", "2027-02-01", "--passes", "single", *LEVEL]
    base = BASE(data)
    code, out, err = kept.take(*run([*base, *two], lake, capsys))
    assert code == 7 and last(out)["unchanged"] == 1 and last(out)["not_done"] == 1       # one note already done, the other refused by the rule
    code, out, err = kept.take(*run([*base, *two], lake, capsys))                          # again: the first is unchanged, the second refused
    assert last(out)["unchanged"] == 1 and "NOTE_RUN_SKIPPED" in err
    scripted.replies = [refusal(403)]
    code, out, err = kept.take(*run([*base, "--content-id", CIDS[0], "--again", "--passes", "single", *LEVEL], lake, capsys))
    assert "MODEL_CALL_FAILED" in err
    scripted.replies = [refusal(429, {"error": {"code": "insufficient_quota", "message": "x"}})]
    code, out, err = kept.take(*run([*base, "--content-id", CIDS[0], "--again", "--passes", "single", *LEVEL], lake, capsys))
    assert code == 8 and last(out)["reason"] == "quota_exhausted"
    # a refusal by the guard, by the store's lock, by an owner not recorded, by a registry file that is not there and by a newer store
    code, out, err = kept.take(*run([*base[:-1], "--content-id", CIDS[0], "--passes", "single", *LEVEL], lake, capsys))
    assert code == 4
    empty = str(tmp_path / "empty")
    code, out, err = kept.take(*run(["process", "--data", empty, "--mcp", "http://127.0.0.1:1/mcp", "--test-lake", "--content-id", CIDS[0], *LEVEL], lake, capsys))
    assert code == 2 and last(out)["reason"] == "owner_missing"
    code, out, err = kept.take(*run([*base, "--content-id", CIDS[0], "--registry", str(tmp_path / "gone.toml"), *LEVEL], lake, capsys))
    assert code == 6
    held = Store.open(data)
    try:
        code, out, err = kept.take(*run([*base, *two], lake, capsys))
    finally:
        held.close()
    assert code == 3 and last(out)["reason"] == "in_use"
    newer = Store.open(data)
    newer.set_meta("schema_version", "999")
    newer.close()
    code, out, err = kept.take(*run([*base, *two], lake, capsys))
    assert code == 5

    DIRECT_RUNS[:] = kept.runs
    text = "\n".join(line for each in kept.runs for line in each["stderr"])
    for block in SEEN:
        assert f"[{block}]" in text, block
    where = os.environ.get("KOS_GRAPH_SAMPLE_OUT")
    if where:
        folder = Path(where)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "runs.jsonl").write_text("".join(json.dumps(each) + "\n" for each in kept.runs))


HARNESS_MODELS = (
    'version = 1\n[instance]\nlayer = "synthetic"\n'
    '[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://openrouter.ai/api/v1"\n'
    'key = { env = "INVENTED_KEY_VAR" }\n'
    '[jobs.extract_graph]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n'
    '[jobs.extract_graph_harness]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\napp_spend_cap = 0.08\n'
    '[jobs.extract_graph_harness.request]\nprovider = { order = ["wafer", "deepinfra"], allow_fallbacks = false }\n'
    '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')


def test_the_harness_route_writes_the_lines_the_servers_relay_has_to_pass(tmp_path, capsys, monkeypatch):
    """SPEC-096 AC-8: Harness checking runs with a draft and an unchanged review, a changed review and a third pass, and a pass with a
    remark, then two free real runs that send no model request (no Docker socket; a cap below one pass's reserve). The runs are added to
    `runs.jsonl` after the direct route's."""
    from conftest import write_stand_models
    from extraction_support import obj
    from harness_support import good, items
    from kos_graph.extraction import commands
    from test_extraction_cli import QUOTE
    kept = Kept()
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = NoteLake(), str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    files = {}
    for name, text in (("draft", good()), ("same", items(changed=False)),
                       ("changed", items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), changed=True)),
                       ("badquote", items(obj("o1", "organization", "Kestrel Shelving Ltd", "not in the note"), changed=None))):
        files[name] = tmp_path / f"{name}.json"
        files[name].write_text(text)
    base = ["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5", *LEVEL]
    answers = lambda *pairs: [x for pair in pairs for x in ("--answer-file", pair)]
    # (a) a draft and an unchanged review, (b) a draft with a quote missing, a changed review and a third pass that changes nothing
    code, out, err = kept.take(*run([*base, "--content-id", CID, "--today", "2027-02-01",
                                     *answers(f"1:{files['draft']}", f"2:{files['same']}")], lake, capsys))
    assert code == 0 and last(out)["done"] == 1 and "HARNESS_PASSES_DECIDED" in err and "reason=unchanged" in err
    code, out, err = kept.take(*run([*base, "--content-id", CID, "--today", "2027-02-02", "--again",
                                     *answers(f"1:{files['badquote']}", f"2:{files['changed']}", f"3:{files['same']}")], lake, capsys))
    assert "HARNESS_ITEM_REMARK" not in err                      # importance 5, below the button's level 6
    assert "HARNESS_PASS_ENDED" in err and "route=harness" in err and last(out)["harness_cost_usd"] == 0
    # the free real runs: no Docker socket, and a cap below one pass's reserve (the runtime check is stood in for: no container starts)
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    monkeypatch.setenv("DOCKER_HOST", "unix:///nonexistent/docker.sock")
    real = [*base, "--content-id", CID, "--today", "2027-02-03", "--again"]
    code, out, err = kept.take(*run(real, lake, capsys))
    assert code == 7 and "harness_runtime_unavailable" in err and "HARNESS_MODEL_REQUEST" not in err
    original = commands._harness_route

    def without_docker(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        return harness, refusal
    monkeypatch.setattr(commands, "_harness_route", without_docker)
    code, out, err = kept.take(*run([*real[:real.index("--spend-cap") + 1], "0.05", *real[real.index("--spend-cap") + 2:]], lake, capsys))
    assert code == 7 and "harness_budget" in err and "HARNESS_MODEL_REQUEST" not in err
    where = os.environ.get("KOS_GRAPH_SAMPLE_OUT")
    if where:
        folder = Path(where)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "runs.jsonl").write_text("".join(json.dumps(each) + "\n" for each in [*DIRECT_RUNS, *kept.runs]))


# ---- every field a `log.event` call can write, and the form of its value (the server's relay, `graphFields`) ----------------------

SRC = Path(__file__).resolve().parents[1] / "src" / "kos_graph"
RUN = "00000000-0000-4000-8000-000000000032"
SHORT = log.short("sha256:" + "ab12" * 16)
DAY = dt.date(2027, 2, 1).isoformat()
# The keys whose values are not plain counts, flags, `-`, digests or UUIDs, with values in each form the module writes (rendered by
# the module's own `log._value`, so a list is comma-joined and a space is `_`). The server's test feeds each to its classifier.
FORMS = {
    "provider_stage": ["graph_direct", "graph_harness"],
    "attempt_kind": ["initial", "retry"],
    "provider_outcome": ["ok", "refused", "failed", "timeout", "cancelled", "cut", "unknown"],
    "provider_reason": ["invalid_reply", "preflight", "stream_cut", "worker_closed", "scheduled_local_required"],
    "request_id": [RUN], "attempt_id": [RUN], "parent_attempt_id": [RUN], "winner_id": [RUN],
    "file_id": [RUN, "a" * 64, "-"], "assertion_sha256": ["b" * 64],
    "marks": ["-", "doer_not_named", "end_not_named,number_unmatched"], "modality": ["-", "decided"], "relation": ["assigned_to"],
    "context_dropped": ["true", "false"],
    "original_claim": ["0", "1"], "quotes_repeated": ["0", "2"], "stage_attempt": ["1", "2"], "reserved_usd": ["0.00000000", "0.00231000"], "http_status": ["200", "429"],
    "dispatch_count": ["0", "2"],
    "action": ["opened", "created", "added", "replaced", "offered", "withheld", "kept_marked"],
    "how": ["new", "resumed", "adopted", "already"],      # `TEST_LAKE_MARKED how=`
    "try": ["1", "3"], "next": ["retry", "stop"], "why": ["-", "tries_spent", "daemon_down", "deadline", "cancelled"],     # T-389: HARNESS_DOCKER_REFUSED
    "as_of": [DAY],
    "class": ["works_at", "has_part"],
    "client": ["kos-graph", f"kos-graph/{RUN}"],
    "allowance": ["0.000400", "-"],
    "cause": ["insufficient_quota", "forbidden", "-"],
    "code": ["-32600", "-32601", "429", "insufficient_quota", "invalid_params"],
    "digest": [SHORT],
    "entry": ["P-0001", "P-0142"],
    "error_class": ["-", "QuotaExhausted", "LakeRefused", "LakeUnreachable", "LakeProtocolError", "LakeServerFault", "KeyError", "TypeError", "ValueError", "AttributeError"],   # SPEC-104 A4: what `MATERIAL_RELABEL_FAILED` names
    "fault": ["exit:after_object:3", "malformed_first", "quota_at:2"],
    "file": ["F-1", "F-12"],
    "files": [log._value(["F-1", "F-2"]), "2", "-",
              log._value({"CANDIDATES.md": 120, "KNOWN.tsv": 900, "PREVIOUS.json": 3609, "REGISTRY.md": 1519, "REMARKS.json": 2,
                          "note/FACTS.json": 291, "note/HEADER_DRAFT.json": 995, "note/SOURCE.md": 800}),
              log._value({"CANDIDATES.md": 120, "KNOWN.tsv": 900, "PREVIOUS.json": 3609, "REGISTRY.md": 1519,
                          "REMARKS.json": 2, "note/FACTS.json": 291, "note/HEADER_DRAFT.json": 995, "note/SOURCE.md": 800})],
    "key": [SHORT, "found", "-", "registry_key", "has_part.member"],
    "keys": [log._value([SHORT, log.short("b" * 64)])],
    "kind": ["status", "projection", "registry", "retype", "new", "write", "cycle"],      # SPEC-104 B9: `PUBLICATION_HELD kind=`; C9.5: `HARNESS_REPEAT_STOPPED kind=`
    "lake_id": [RUN, "system:thing", "system:number"],
    "material": ["text", "transcripts"],      # SPEC-069 amendment 34
    # The Harness route (SPEC-089, "Log").
    "charged": ["0.00037347", "0"],
    "child_tool_calls": ["-", log._value({"read": 2, "write": 1})],
    "child_tools": ["lead_only", "named"],
    "harness_cost": ["0.00674959", "0"],
    "image": [log.short("c" * 64)],
    "package": ["0.2.2-rc.5", "0.2.2"],
    "item": ["answer", "items[0]", "items[12]"],        # SPEC-096: the remark's place in the answer; never an id the agent wrote
    "provider_order": [log._value(["wafer", "deepinfra"])],
    "route": ["direct", "harness"],
    "budget_usd": ["0.29000000", "0.08000000"], "command_left_usd": ["0.50000000"], "note_left_usd": ["0.30000000", "0.00500000"],
    "note_cap": ["0.30"], "pass_seconds": ["600"],
    "changed": ["yes", "no", "absent", "-"], "design": ["passes"], "header_from": ["compact", "format_1", "none"],
    "prompt_sha256": [log.short("e" * 64)],
    "seconds": [log._value(20.361)],
    "spend_cap": ["0.100", "-"],
    "thinking": ["disabled", "enabled"],      # SPEC-104 C7: `enabled` when the command sets a thinking budget
    "tool_calls": ["-", log._value({"read": 4, "bash": 5, "write": 1, "subagent": 2, "workflow": 1})],
    "message": [log._value(QUOTA_MESSAGE), log._value(ALLOWANCE_MESSAGE)],
    "minutes": [log._value(0.5), "12", log._value(1234.567)],
    "new": ["done", "withdrawn", "12", number_canonical("-3.50"), number_canonical("1e20"), "3", DAY],
    "object": [RUN, "system:thing", "3"],
    "old": ["done", "written", "12", number_canonical("0.000001"), DAY],
    "precision": ["day", "month", "year"],
    "protocol": [DAY, log._value(PROTOCOLS)],
    "reference_rule": ["note_date", "none"],
    "role": ["subject", "object"],
    "sha256": [SHORT, log._value([SHORT, SHORT])],
    "subject": [RUN, "system:thing"],
    "time_kind": ["point", "interval", "since"],
    "today": [DAY],
    "tool": ["create_type", "add_value", "bash", "write", "other", "-"],      # SPEC-104 C6: also the reply's first tool on `HARNESS_MODEL_OUTCOME`
    "type": ["person", "organization", "product", "work"],      # SPEC-104 B9: the type a held Publication keeps or is made with
    "finish": ["end_turn", "tool_use", "max_tokens", "stop_sequence", "other", "-"],      # SPEC-104 C6: how a reply ended
    "version": ["0.1.0", "12", "2.8"],
    "extractor_version": ["0.1.0"],
    "registry_version": ["3", "1.2"],
    "files_version": ["4"],
    "winner": [SHORT, "-"],
    "write_key": [SHORT],
    "model": ["none", "-"],      # or a name in the models check's list, which only the server knows
    "host": ["api.openai.com", "openrouter.ai", "127.0.0.1"],
    # SPEC-096 Amendment (f): why a broker refused (`HARNESS_BROKER_REFUSED reason=`), whether the refusal is permanent (`-` when it is no cap's),
    # and the pass's count of refusals for now
    "reason": ["allowance_signal", "allowance_exhausted", "provider_allowance", "provider_refused", "response_size", "context_length", "upstream_stream", "budget", "harness_budget", "command_cap", "material_check_failed", "harness_no_progress", "publication_unsupported",
               "reply_cut", "harness_reply_cut"],      # SPEC-104 C12: the stop of a second cut, and the note's and the passes' reason
    "permanent": ["true", "false", "-"],
    "budget_waits": ["0", "1", "1000"],
    # SPEC-096 Amendment (g): what bound a pass, the collection after the host stopped a draft's agent, and the spend booked at reservations.
    # The server's `graphFields` has no key for these three yet (`bound` and `collect` are codes, `ceiling_usd` a decimal): until it names
    # them its relay drops a `HARNESS_PASS_ENDED` line whole.
    "bound": ["-", "time", "pass_usd", "note_cap", "command_cap", "budget_waits", "repeat", "no_progress", "reply_cut"],
    "collect": ["-", "ok", "empty", "failed", "cancelled"],      # SPEC-104 C8: a signal during a draft's collect
    "ceiling_usd": ["0.00000000", "0.02016000"],
    # SPEC-096 Amendment (h): a pass's own share, on `HARNESS_PASS_STARTED` (a decimal key of the server's `graphFields`)
    "share_usd": ["0.17000000"],
    # SPEC-104 C12: what became of a cut reply (`withheld`), whether the worker's socket took the reply or the error event (`delivered`), and the
    # seconds a reply was held (a decimal key of the server's `graphFields`, so only here does the server's fixture test it)
    "withheld": ["-", "retry", "stop", "denied_provider"],
    "delivered": ["ok", "closed", "-"],
    "held_seconds": ["125.3", "0.0", "-"],
}
# The names whose values are counts, flags, `-`, digests, UUIDs, durations or codes of the relay's general forms.
GENERAL = {
    "own_types",        # `TEST_LAKE_REFUSED own_types=N`, written through `**fields`, which `event_names` cannot see: a count, any integer
    "pending", "settled", "unresolved", "elapsed_ms",  # SPEC-096 (o), idle settlement
    # SPEC-069 amendments 37 and 38 and SPEC-074 Amendment 6: counts (the server's classifier keeps any integer)
    "by_marks", "marks_ambiguous",          # SPEC-069 amendment 39
    "endpoint_via_label", "endpoint_of_conflict",       # SPEC-104 B5
    "sig", "idle", "idle_max", "idle_bound", "answer_states", "checks", "checks_failed",   # SPEC-104 C1 and C3
    "year_stated", "unseen",       # SPEC-326: whether a resolved date's year is written in its text (1 or 0) and the aliases the note does not hold (counts)
    "tasks", "turns", "assistant_turns", "task_without_doer", "owner_task_from_assistant", "dependents_dropped", "tasks_dropped",   # SPEC-103 part A3
    "doer_not_named",       # `TASKS_CHECKED`: the new Tasks kept with the mark, a count
    "variant_pairs", "spelling_variants", "mentioned", "lake",     # SPEC-103 parts B and E (`object` of MEETING_RENAMED, `files` and `cut` are named already; `lake` is true or false)
    "trashed", "task_names_with_doer", "retyped", "by_given_name", "given_name_refused", "would", "supported", "links_withdrawn",
    "objects_retyped", "retypes_skipped", "objects_trashed", "objects_restored", "empty_kept", "narrows", "retype_pool", "withdrawn",
    "aliases", "aliases_added", "aliases_checked", "aliases_failing", "aliases_kept", "aliases_not_added",
    "aliases_script_refused", "also_allowed", "also_refused", "blocked_recordings", "answer_invalid", "answer_sha256", "assertions", "attempt",
    "backfill_notes", "press_notes", "press_covers", "batch", "blocks", "by_code", "by_hint", "by_match", "by_meeting", "by_model", "by_name", "by_rule",
    "bytes", "call_failed", "calls", "candidates", "checking", "claim", "claims", "classes", "command", "complete", "conflict",
    "content_id", "cost", "count", "created", "date", "dated", "dates", "dates_kept", "doc_type", "document", "draft_id",
    "dropped", "eligible_chars", "eligible_sha256", "enriched", "entries", "entries_withheld", "epoch", "failures", "final",
    "finish", "form_weak", "positive", "identity_uncertain", "forms", "forms_withheld", "found", "from", "hint_pairs", "injected", "instances", "items", "job",
    "kept", "key_ungrounded", "known_cut", "line", "link", "link_classes", "links", "links_self", "live_pass", "locality",
    "marker", "meeting", "members", "mentions", "merged", "merges_hint_only", "merges_unquoted", "mode", "modified", "ms",
    "near", "no_answer", "no_quote", "not_answered", "not_asked", "not_found", "not_same", "not_started", "note_epoch",
    "note_sha256", "notes", "object_types", "objects", "objects_matched", "objects_new", "objects_unsure", "objects_withheld",
    "objects_without_passage", "open_release", "outcome", "outcomes", "owner_aliases_dropped", "pages", "pairs", "parties",
    "parties_unresolved", "passages_shown", "passages_withheld", "possibly_same", "prompt_digest", "proposals", "proposed",
    "provider", "quote_not_found", "quote_too_long", "reason", "recorded", "records_meeting", "refs", "refused", "release",
    "no_instance",      # SPEC-104 C10.4: the proposals no item uses
    "answered", "no", "unclear",      # SPEC-326: the counts of `LINK_LOOK`
    "unlisted",         # SPEC-122: `LAKE_TYPES_READ`, the index objects the Lake's `list_objects` did not list
    "containers", "volumes", "failed",      # SPEC-096 amendment (m), m2.5: the counts of `HARNESS_LEFTOVERS_SWEPT` (the relay keeps any integer)
    "removed", "repeats", "replaced", "request_sha256", "requests", "result", "retry", "root", "rule_hits", "run", "same",
    "schema_version", "scope", "second_look_asked", "second_look_refused", "second_look_same", "skipped", "stage", "state",
    "status", "step", "steps", "suppressed", "to", "tokens_in", "tokens_out", "tokens_reasoning", "tools", "trigger",
    "type_proposal", "unchanged", "unsure", "unused", "value", "value_classes", "values", "values_added", "variant",
    "weak_pairs", "widens",
    # The Harness route's counts and flags (SPEC-089, "Log"); its fields of other forms are in FORMS.
    "accepted_attempt", "attempts", "body_chars", "child_ends", "child_starts", "delegations", "findings",
    "findings_given", "largest_request", "quotes", "quotes_not_found", "request", "temperature", "window_files", "windows",
    # SPEC-096 (the passes), counts and flags
    "header_cut", "header_rows", "known_rows", "largest_request_bytes", "pass", "passes", "published", "read_bytes", "runs",
    "seconds_left", "source_bytes", "source_chars", "uncertain", "quotes_found", "match_unknown", "known_named", "kept",
    "objects", "links", "values", "dates", "proposals", "known_cut", "refused",
    # SPEC-096 Amendment (b): a pass's reply cap and parts
    "cut", "parts", "parts_dropped", "tokens_out_max",
    # SPEC-096 Amendment (c): a worker's exit
    "exit_status", "exit_stage", "final_kind", "stderr_cause",
    # SPEC-096 Amendment (d), as (f) kept it: the whole answer's item count; (f): the pass's refusals for now, and whether a refusal is permanent
    "answer_items",
    # SPEC-096 amendment (j): the wait before the one resend of a first exhaustion signal
    "wait_seconds",
    # SPEC-096 Amendment (g): the parts a pass with a bound kept
    "kept_parts",
    # SPEC-096 amendment (k): the largest run of equal tool turns of a pass
    "repeat_max", "repeat_period", "period",
    "write_repeat_max", "write_repeats_seen",      # SPEC-104 C9.5: the most times one write turn was seen (`-` when none)
    # SPEC-104 A4: the relabel of the stored runs' material (`MATERIAL_RELABEL_STARTED`, `_FINISHED`, `_FAILED`), counts only
    "publications_held", "links_held",      # SPEC-104 B9
    "took_over", "unknown_types",          # SPEC-104 B10
    "by_entities",                         # SPEC-104 A6
    "text_blocks", "thinking_blocks", "tool_blocks",      # SPEC-104 C6
    "top_p", "thinking_budget", "max_output", "asked", "reasoning_tokens",      # SPEC-104 C7 (hundredths, tokens; `-` when none)
    "retry_of", "replies_cut", "retried", "undelivered",      # SPEC-104 C12.5: the request a retry asks again (`-` otherwise), and the pass's counts
    "sources", "again", "sources_read", "sources_transcripts", "sources_text", "sources_unknown", "sources_unsettled", "runs_relabelled",
}


def event_names():
    """The keyword names of every `log.event(` call of `apps/graph/src`, and the keys of the dictionaries spread into it."""
    names = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "event"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "log"):
                continue
            for keyword in node.keywords:
                if keyword.arg:
                    names.add(keyword.arg)
                elif isinstance(keyword.value, ast.Dict):
                    names.update(key.value for key in keyword.value.keys if isinstance(key, ast.Constant))
    return names


def test_every_field_a_log_event_writes_is_named_in_the_relays_forms():
    """A field a later change of the module adds fails here until the server's `graphFields` and this list name it."""
    unnamed = event_names() - set(FORMS) - GENERAL - {"run_id"}
    assert not unnamed, f"fields that no form of the relay names: {sorted(unnamed)}"


def test_the_forms_are_what_the_modules_log_writes(tmp_path):
    for key, values in FORMS.items():
        for value in values:
            assert value == log._value(value) and " " not in value and "=" not in value, (key, value)
    where = os.environ.get("KOS_GRAPH_SAMPLE_OUT")
    if where:
        folder = Path(where)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "fields.jsonl").write_text("".join(json.dumps({"key": k, "value": v}) + "\n" for k, vs in FORMS.items() for v in vs))


def test_the_remark_item_names_a_place_in_the_answer_and_never_what_the_agent_wrote():
    """SPEC-096 part 11: `HARNESS_ITEM_REMARK item=` is `items[N]` or `answer`; the relay's `itemPlace` accepts exactly that."""
    import re
    server = (Path(__file__).resolve().parents[2] / "server" / "src" / "GraphRun.ts").read_text()
    assert 'const itemPlace = /^(?:answer|items\\[\\d{1,5}\\])$/' in server
    assert all(re.fullmatch(r"(?:answer|items\[\d{1,5}\])", value) for value in FORMS["item"])
