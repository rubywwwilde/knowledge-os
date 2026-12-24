"""Docling is the default route for the qualified formats, with the earlier readers as the fallback (SPEC-090).

The unit-level criteria: the routing decision and its reasons, the three fallback classes (a `KeyError` among them),
a superseded or stopped unit, the runtime-unavailable codes, the trial override, the settings, the receipts and the
guards that now belong to trial-listed digests only. No Docling process starts and no model is called here, except in the
three tests at the end (SPEC-337, a Word file), which start the pinned worker and skip without it.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest

import docx_fixtures
from memory_os import door_steps, not_run
from memory_os.converters import csv_table, docling_comparison, docling_input, docling_route, docling_web_trial
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import render_note, split_note
from memory_os.reader import SourceError

READER = docling_comparison.READER
UNIT = "00000000-0000-7000-8000-000000000001"


@pytest.fixture(autouse=True)
def isolated_route(monkeypatch):
    """The route's state is process-wide: every test starts and ends with nothing configured."""
    for name in ("MEMORY_OS_DOCLING_PYTHON", "MEMORY_OS_DOCLING_TOKENIZER", "MEMORY_OS_DOCLING_TIMEOUT_SECONDS",
                 "MEMORY_OS_DOCLING_ALLOWED_SHA256", "MEMORY_OS_T325_DIRECTORY", "MEMORY_OS_T325_PYTHON",
                 "MEMORY_OS_T325_TOKENIZER", "MEMORY_OS_DSH_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    docling_route.configure(None)
    yield
    docling_route.configure(None)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    """A folder for the receipts and the files that make the runtime check pass (nothing here is ever run)."""
    python, tokenizer, sandbox = tmp_path / "python", tmp_path / "tokenizer.json", tmp_path / "sandbox-exec"
    for path in (python, tokenizer, sandbox):
        path.write_bytes(b"x")
    python.write_text("#!/bin/sh\nexit 0\n")   # passes the start probe; the conversions themselves are stubbed
    python.chmod(0o755)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", str(python))
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", str(tokenizer))
    monkeypatch.setattr(docling_route, "SANDBOX", str(sandbox))
    folder = tmp_path / "docling"
    folder.mkdir(mode=0o700)
    docling_route.configure(folder)
    return SimpleNamespace(folder=folder, python=python, tokenizer=tokenizer, sandbox=sandbox)


def make_docx(tmp_path, name="source.docx"):
    path = tmp_path / name
    docx_fixtures.structure(path)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def item_of(path, digest, kind="docx", epoch=3):
    return {"kind": kind, "source": str(path), "sha256": digest, "epoch": epoch}


class Trace:
    def __init__(self):
        self.events = []

    def __call__(self, importance, block, /, **facts):
        self.events.append((block, importance, facts))

    def blocks(self):
        return [block for block, _, _ in self.events]

    def one(self, block):
        found = [facts for name, _, facts in self.events if name == block]
        assert len(found) == 1, (block, self.blocks())
        return found[0]


def docling_note(path, digest, kind="docx"):
    """What a successful Docling attempt stores: a note whose converter is the comparison route's."""
    _, identity = docling_input.read_verified_input(str(path), digest, 10**7)
    markdown = render_note("The Docling body.\n", digest, identity[2], READER, kind=kind)
    return markdown, identity


def stub_office(monkeypatch, behaviour):
    calls = []

    def prepare_office(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
        calls.append({"trial": trial, "kind": kind, "unit": unit, "deadline": deadline})
        return behaviour(trial, path, kind, digest, epoch)

    monkeypatch.setattr(docling_comparison, "prepare_office", prepare_office)
    return calls


def converts(path, digest, **kwargs):
    kwargs.setdefault("conversion_unit", UNIT)
    kwargs.setdefault("deadline", monotonic() + 600)
    kwargs.setdefault("confirm_attempt", lambda: None)
    kwargs.setdefault("cancelled", lambda: False)
    trace = Trace()
    roles = kwargs.pop("roles", ModelRoles())
    kind = kwargs.pop("kind", "docx")
    result = door_steps.convert(item_of(path, digest, kind), roles, trace, **kwargs)
    return result, trace


def earlier_must_not_run(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the earlier reader ran")

    monkeypatch.setattr(door_steps, "_earlier_convert", refuse)


# --- the routing decision ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["text", "media", "unknown"])
def test_a_kind_that_is_not_switched_keeps_the_earlier_reader(runtime, kind):
    assert docling_route.decide(kind, ModelRoles(), "a" * 64) == ("earlier", "kind_not_switched")


@pytest.mark.parametrize("kind", ["pdf", "docx", "pptx", "xlsx", "csv", "html", "epub", "image"])
def test_every_qualified_kind_but_text_switches(runtime, kind):
    assert docling_route.decide(kind, ModelRoles(), "a" * 64) == ("docling", "qualified")


def test_the_reasons_follow_one_order(runtime, monkeypatch):
    page_limited = ModelRoles(allowed_digest="a" * 64, allowed_pages=frozenset({1}))
    assert docling_route.decide("pdf", page_limited, "a" * 64) == ("earlier", "source_restricted")
    assert docling_route.decide("pdf", ModelRoles(), "a" * 64) == ("docling", "qualified")
    monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    assert docling_route.decide("pdf", page_limited, "a" * 64) == ("earlier", "docling_unavailable")


def test_a_models_file_rule_that_lists_pages_makes_an_item_source_restricted(runtime):
    def decide(allowed, pages):
        return SimpleNamespace(allowed=allowed, pages=pages)

    class Policy:
        layer = "synthetic"

        def __init__(self, answer):
            self.answer = answer

        def decide(self, provider, job, model, digest):
            return self.answer

    page = Role("p", "http://127.0.0.1", "", provider="local")
    for answer, expected in ((decide(True, frozenset({1})), "source_restricted"), (decide(False, None), "qualified"),
                             (decide(True, None), "qualified")):
        roles = ModelRoles(page_role=page, policy=Policy(answer))
        assert docling_route.decide("pdf", roles, "a" * 64)[1] == expected   # a refused source is not page-limited


def test_the_runtime_check_names_what_is_missing(runtime):
    assert docling_route.runtime() == ("available", "-")
    runtime.sandbox.unlink()
    assert docling_route.runtime() == ("unavailable", "sandbox_missing")
    runtime.tokenizer.unlink()
    assert docling_route.runtime() == ("unavailable", "tokenizer_missing")
    runtime.python.chmod(0o644)
    assert docling_route.runtime() == ("unavailable", "interpreter_missing")


def test_unset_variables_are_the_switch_that_forces_the_earlier_readers(runtime, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DOCLING_TOKENIZER")
    assert docling_route.runtime() == ("unavailable", "not_configured")
    docling_route.configure(None)
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", str(runtime.tokenizer))
    assert docling_route.runtime() == ("unavailable", "not_configured")   # no receipts folder either


def test_the_timeout_setting_is_a_whole_number_from_1_to_1200(monkeypatch):
    for raw, expected in ((None, (240, True)), ("1", (1, True)), ("1200", (1200, True)), ("0", (240, False)),
                          ("1201", (240, False)), ("abc", (240, False)), ("-5", (240, False)), ("2.5", (240, False)),
                          ("", (240, False))):
        if raw is None:
            monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
        else:
            monkeypatch.setenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raw)
        assert docling_route.timeout_setting() == expected, raw
        assert docling_route.timeout_seconds() == expected[0]


def test_the_start_lines_report_a_retired_or_invalid_setting(monkeypatch):
    assert docling_route.settings_at_start() == []
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", "a" * 64)
    monkeypatch.setenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", "abc")
    assert docling_route.settings_at_start() == [
        ("DOCLING_SETTING_RETIRED", {"variable": "MEMORY_OS_DOCLING_ALLOWED_SHA256"}),
        ("DOCLING_SETTING_INVALID", {"variable": "MEMORY_OS_DOCLING_TIMEOUT_SECONDS"})]


def test_the_timeout_replaces_the_fixed_240_seconds_of_the_worker_and_the_web_cap(runtime, monkeypatch):
    seen = []

    def run(command, **options):
        seen.append(options["timeout"])
        raise docling_comparison.subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(docling_comparison.subprocess, "run", run)
    monkeypatch.setattr(docling_comparison.Path, "is_file", lambda self: True)
    monkeypatch.setattr(docling_comparison.os, "access", lambda *_: True)
    trial = docling_route.trial_for("pdf")
    for setting, deadline, expected in (("7", None, 7), ("900", monotonic() + 50, 50), (None, None, 240)):
        if setting:
            monkeypatch.setenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", setting)
        else:
            monkeypatch.delenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", raising=False)
        with pytest.raises(docling_comparison.ComparisonError) as error:
            docling_comparison.read_worker(trial, "pdf", b"x", deadline=deadline)
        assert error.value.reason == "comparison_worker_timeout"
        assert seen[-1] == pytest.approx(expected, abs=1)


# --- the trial override and what `select` answers ------------------------------------------------------------------

def manifest(tmp_path, monkeypatch, entries):
    directory = tmp_path / "trial"
    directory.mkdir()
    (directory / "allow.json").write_text(json.dumps(entries))
    monkeypatch.setenv("MEMORY_OS_T325_DIRECTORY", str(directory))
    monkeypatch.setenv("MEMORY_OS_T325_PYTHON", str(tmp_path / "trial-python"))
    tokenizer = tmp_path / "trial-tokenizer.json"
    tokenizer.write_bytes(b"x")
    monkeypatch.setenv("MEMORY_OS_T325_TOKENIZER", str(tokenizer))
    return directory


def test_select_answers_a_stored_html_or_pdf_whatever_the_runtime(tmp_path):
    folder = tmp_path / "docling"
    folder.mkdir()
    assert docling_comparison.select("pdf", "a" * 64) is None   # nothing configured: as before this change
    docling_route.configure(folder)
    for kind, mode in (("pdf", "local-office"), ("html", "local-web")):
        trial = docling_comparison.select(kind, "a" * 64)
        assert (trial.directory, trial.mode, trial.default) == (folder, mode, True)
    for kind in ("docx", "epub", "csv", "image", "text", "media"):
        assert docling_comparison.select(kind, "a" * 64) is None


def test_a_listed_digest_is_a_trial_and_every_other_digest_is_the_default_route(tmp_path, monkeypatch):
    listed, other = "b" * 64, "c" * 64
    directory = manifest(tmp_path, monkeypatch, {listed: {"kind": "pdf", "mode": "local-office"}})
    folder = tmp_path / "docling"
    folder.mkdir()
    docling_route.configure(folder)
    assert docling_comparison.is_listed("pdf", listed) and not docling_comparison.is_listed("pdf", other)
    trial = docling_comparison.select("pdf", listed)
    assert (trial.directory, trial.default) == (directory, False)
    default = docling_comparison.select("pdf", other)
    assert (default.directory, default.default) == (folder, True)
    assert docling_comparison.listed("pdf", other) is None


def test_a_manifest_that_cannot_be_read_counts_as_listing_so_the_trial_reports_it(tmp_path, monkeypatch):
    directory = tmp_path / "trial"
    directory.mkdir()
    monkeypatch.setenv("MEMORY_OS_T325_DIRECTORY", str(directory))
    assert docling_comparison.is_listed("pdf", "a" * 64) is True
    with pytest.raises(docling_comparison.ComparisonError):
        docling_comparison.select("pdf", "a" * 64)


def test_a_listed_digest_follows_the_trial_and_an_unlisted_one_the_default_route(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    manifest(tmp_path, monkeypatch, {digest: {"kind": "docx", "mode": "local-office"}})
    default_calls = stub_office(monkeypatch, lambda *a: (_ for _ in ()).throw(AssertionError("default route")))
    taken = []

    def trial(item, roles, trace, deadline, unit=None, *, confirm_attempt=None):
        taken.append(item["sha256"])
        trace(8, "DOCLING_COMPARISON_SELECTED", route=READER, mode="local-office")
        return door_steps.StepResult("failed", "comparison_office_policy_invalid", route=READER)

    monkeypatch.setattr(door_steps, "_compare_docling", trial)
    result, trace = converts(path, digest)
    assert taken == [digest] and not default_calls
    assert (result.outcome, result.reason) == ("failed", "comparison_office_policy_invalid")
    selected = trace.one("CONVERT_ROUTE_SELECTED")
    assert (selected["route"], selected["reason"], selected["mode"]) == ("docling", "trial_listed", "office")
    assert trace.one("CONVERT_ROUTE_FINISHED")["route"] == "docling"
    # An unlisted digest takes the default route, and `_compare_docling` is not consulted.
    other, other_digest = make_docx(tmp_path, "other.docx")
    other.write_bytes(other.read_bytes() + b"\n")
    other_digest = hashlib.sha256(other.read_bytes()).hexdigest()
    calls = stub_office(monkeypatch, lambda trial, path, kind, digest, epoch: docling_note(path, digest))
    result, trace = converts(other, other_digest)
    assert taken == [digest] and len(calls) == 1 and calls[0]["trial"].default is True
    assert trace.one("CONVERT_ROUTE_SELECTED")["reason"] == "qualified"


def test_a_listed_digest_that_the_trial_declines_takes_the_earlier_reader_still_as_trial_listed(
        runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    manifest(tmp_path, monkeypatch, {digest: {"kind": "docx", "mode": "local-office"}})
    monkeypatch.setattr(door_steps, "_compare_docling", lambda *a, **k: None)
    result, trace = converts(path, digest)
    assert result.route == "docx" and result.outcome == "done"
    selected = trace.one("CONVERT_ROUTE_SELECTED")
    assert (selected["route"], selected["reason"]) == ("earlier", "trial_listed")
    assert trace.one("CONVERT_ROUTE_FINISHED")["fallback"] == "none"


# --- the Docling route and its log ----------------------------------------------------------------------------------

def test_a_switched_file_converts_through_docling_and_the_log_says_so(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    calls = stub_office(monkeypatch, lambda trial, path, kind, digest, epoch: (
        *docling_note(path, digest), {"reader": READER, "epoch": epoch, "readings": 2}))
    roles = ModelRoles(page_role=Role("picture", "https://pages.invalid/v1", ""))   # not on loopback: no refusal
    result, trace = converts(path, digest, roles=roles)
    assert (result.outcome, result.route, result.model) == ("done", READER, "picture")
    assert result.note["header"]["converter"] == READER
    assert calls[0]["trial"].directory == runtime.folder and calls[0]["unit"] == UNIT
    names = trace.blocks()
    assert names[0] == "CONVERT_ROUTE_SELECTED" and names[-1] == "CONVERT_ROUTE_FINISHED"
    selected, finished = trace.one("CONVERT_ROUTE_SELECTED"), trace.one("CONVERT_ROUTE_FINISHED")
    assert (selected["route"], selected["reason"], selected["mode"]) == ("docling", "qualified", "office")
    assert (finished["route"], finished["fallback"], finished["outcome"], finished["reason"]) == (
        "docling", "none", "done", "-")
    assert "DOCLING_FALLBACK" not in names


def test_the_decision_and_the_unit_reach_every_switched_kind(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    for kind, target, mode in (("csv", "prepare_csv", "delimited"), ("html", "prepare_web", "web"),
                               ("epub", "prepare_web", "web"), ("pdf", "prepare_office", "office")):
        seen = {}

        def prepare(*args, _kind=kind, _target=target, **kwargs):
            seen["called"] = _target
            seen["deadline"] = kwargs.get("deadline")
            raise SourceError("source_missing")

        monkeypatch.setattr(docling_comparison, target, prepare)
        result, trace = converts(path, digest, kind=kind)
        assert seen["called"] == target and seen["deadline"] is not None, kind
        assert trace.one("CONVERT_ROUTE_SELECTED")["mode"] == mode


# --- the three fallback classes -------------------------------------------------------------------------------------

def fails_with(error):
    def behaviour(*_args):
        raise error

    return behaviour


FALLBACKS = [
    (docling_comparison.ComparisonError("scope", "comparison_office_word_table_ownership"), "held"),
    (docling_comparison.ComparisonError("unsupported", "docx_legacy_binary"), "held"),
    (docling_comparison.ComparisonError("normalize", "comparison_markdown_limit"), "held"),
    (csv_table.CsvError("csv_limit"), "held"),
    (SourceError("source_limit"), "held"),
    (docling_comparison.ComparisonError("worker", "comparison_worker_timeout"), "timeout"),
    (docling_comparison.ComparisonError("scope", "comparison_image_timeout"), "timeout"),
    (docling_comparison.ComparisonError("worker", "comparison_reply_invalid"), "failed"),
    (docling_comparison.ComparisonError("worker", "comparison_web_version_mismatch"), "failed"),
    (docling_comparison.ComparisonError("render", "comparison_table_invalid"), "failed"),
    (docling_comparison.ComparisonError("handoff", "comparison_chunks_missing"), "failed"),
    (OSError("disk"), "failed"), (ValueError("x"), "failed"), (RecursionError(), "failed"),
    (KeyError("items"), "failed"), (TypeError("x"), "failed"), (AttributeError("x"), "failed"),
    (IndexError("x"), "failed"), (RuntimeError("anything else"), "failed"),
]


@pytest.mark.parametrize("error,fallback", FALLBACKS, ids=[type(error).__name__ + "-" + fb for error, fb in FALLBACKS])
def test_an_attempt_that_ends_without_a_base_falls_back_to_the_earlier_reader(
        runtime, tmp_path, monkeypatch, error, fallback):
    path, digest = make_docx(tmp_path)
    (runtime.folder / f"{digest}.3.json").write_text("{}")
    stub_office(monkeypatch, fails_with(error))
    result, trace = converts(path, digest)
    assert (result.outcome, result.route) == ("done", "docx")   # the earlier reader's note, in the same unit
    assert result.note["header"]["converter"] != READER
    record = trace.one("DOCLING_FALLBACK")
    assert record["reason"] == "docling_" + fallback and record["docling_reason"] and record["duration_ms"] >= 0
    finished = trace.one("CONVERT_ROUTE_FINISHED")
    assert (finished["route"], finished["fallback"], finished["outcome"]) == ("earlier", fallback, "done")
    assert trace.blocks().index("DOCLING_FALLBACK") < trace.blocks().index("READER_RETURNED") \
        < trace.blocks().index("CONVERT_ROUTE_FINISHED")
    assert not (runtime.folder / f"{digest}.3.json").exists()   # a fallback removes its attempt's receipt


def test_a_key_error_during_reconciliation_falls_back_and_does_not_end_the_unit_unexpected(
        runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)

    def reconcile(*_args, **_kwargs):
        return {}["missing"]

    monkeypatch.setattr(docling_comparison.docling_office_trial, "reconcile", reconcile, raising=False)

    def prepare(trial, path, kind, digest, epoch):
        return docling_comparison.docling_office_trial.reconcile()

    stub_office(monkeypatch, prepare)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason) == ("done", None) and result.route == "docx"
    record = trace.one("DOCLING_FALLBACK")
    assert (record["reason"], record["docling_reason"]) == ("docling_failed", "exception_keyerror")
    assert "UNIT_FAILED" not in trace.blocks()


def test_the_earlier_readers_outcome_is_final_including_its_ordinary_refusal(runtime, tmp_path, monkeypatch):
    path = tmp_path / "broken.docx"
    path.write_bytes(b"not a package")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    stub_office(monkeypatch, fails_with(docling_comparison.ComparisonError("worker", "comparison_reply_invalid")))
    result, trace = converts(path, digest)
    assert result.outcome in {"failed", "unsupported"} and result.note is None
    assert trace.one("CONVERT_ROUTE_FINISHED")["outcome"] == result.outcome


@pytest.mark.parametrize("code", sorted(docling_route.RUNTIME_UNAVAILABLE))
def test_a_runtime_that_is_not_there_disables_docling_until_the_service_restarts(
        runtime, tmp_path, monkeypatch, code):
    path, digest = make_docx(tmp_path)
    calls = stub_office(monkeypatch, fails_with(docling_comparison.ComparisonError("worker", code)))
    result, trace = converts(path, digest)
    assert result.outcome == "done" and result.route == "docx"
    record = trace.one("DOCLING_FALLBACK")
    assert (record["reason"], record["docling_reason"]) == ("docling_unavailable", code)
    checked = trace.one("DOCLING_RUNTIME_CHECKED")
    assert (checked["outcome"], checked["reason"]) == ("unavailable", "runtime_unavailable")
    assert trace.one("CONVERT_ROUTE_FINISHED")["fallback"] == "unavailable"
    assert trace.blocks().index("DOCLING_FALLBACK") < trace.blocks().index("DOCLING_RUNTIME_CHECKED")
    # The next unit pays no worker start.
    again, second = converts(path, digest)
    assert len(calls) == 1 and again.route == "docx"
    selected = second.one("CONVERT_ROUTE_SELECTED")
    assert (selected["route"], selected["reason"]) == ("earlier", "docling_unavailable")
    assert "DOCLING_FALLBACK" not in second.blocks()
    # A restart (the Door configures the route again) clears it.
    docling_route.configure(runtime.folder)
    assert docling_route.runtime() == ("available", "-")


def test_a_runtime_that_is_not_there_in_configure_stage_also_falls_back(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, fails_with(docling_comparison.ComparisonError("configure", "comparison_runtime_unavailable")))
    result, trace = converts(path, digest)
    assert result.route == "docx"
    assert trace.one("DOCLING_FALLBACK")["reason"] == "docling_unavailable"
    assert docling_route.runtime() == ("unavailable", "runtime_unavailable")


@pytest.mark.parametrize("code", ["comparison_unit_missing", "comparison_image_attempt_invalid",
                                  "comparison_directory_invalid"])
def test_a_configuration_defect_of_the_route_fails_the_unit_visibly(runtime, tmp_path, monkeypatch, code):
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, fails_with(docling_comparison.ComparisonError("configure", code)))
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason) == ("failed", "unexpected")
    failed = trace.one("UNIT_FAILED")
    assert (failed["stage"], failed["docling_reason"]) == ("configure", code)
    assert "DOCLING_FALLBACK" not in trace.blocks()
    assert trace.one("CONVERT_ROUTE_FINISHED")["outcome"] == "failed"


@pytest.mark.parametrize("reason", ["source_changed", "source_missing", "source_unreadable"])
def test_a_source_that_changed_ends_the_unit_with_no_fallback(runtime, tmp_path, monkeypatch, reason):
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, fails_with(SourceError(reason)))
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason, result.note) == ("failed", reason, None)
    failed = trace.one("UNIT_FAILED")
    assert (failed["stage"], failed["reason"]) == ("source", reason)
    assert "DOCLING_FALLBACK" not in trace.blocks()


def test_a_source_replaced_between_the_workers_reply_and_the_source_check_ends_changed(
        runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)

    def replaced(trial, path, kind, digest, epoch):
        markdown, identity = docling_note(path, digest)
        Path(path).write_bytes(b"A different source version.")
        return markdown, identity, {"reader": READER, "epoch": epoch}

    stub_office(monkeypatch, replaced)
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason) == ("failed", "source_changed")
    assert "DOCLING_FALLBACK" not in trace.blocks()


def test_a_superseded_unit_ends_as_it_does_today_and_the_earlier_reader_is_not_started(
        runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    calls = stub_office(monkeypatch, lambda trial, path, kind, digest, epoch: docling_note(path, digest) + ({},))
    earlier_must_not_run(monkeypatch)

    def superseded():
        raise RuntimeError("obsolete processing unit")

    result, trace = converts(path, digest, confirm_attempt=superseded)
    assert (result.outcome, result.note) == ("failed", None) and not calls   # not even the worker started
    failed = trace.one("UNIT_FAILED")
    assert failed["stage"] == "identity" and "DOCLING_FALLBACK" not in trace.blocks()


def test_a_unit_superseded_by_the_image_route_ends_the_same_way(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)

    def obsolete(*_args, **_kwargs):
        raise docling_comparison.ComparisonError("identity", "comparison_image_obsolete_unit")

    monkeypatch.setattr(docling_comparison.docling_image_trial, "prepare", obsolete)
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest, kind="image")
    assert (result.outcome, result.reason) == ("failed", "comparison_image_obsolete_unit")
    assert "DOCLING_FALLBACK" not in trace.blocks()


def test_a_unit_confirmed_after_the_attempt_is_superseded_too(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    confirmations = []
    stub_office(monkeypatch, lambda trial, path, kind, digest, epoch: docling_note(path, digest) + ({},))
    earlier_must_not_run(monkeypatch)

    def confirm():
        confirmations.append(1)
        if len(confirmations) > 1:
            raise RuntimeError("obsolete processing unit")

    result, _ = converts(path, digest, confirm_attempt=confirm)
    assert (result.outcome, result.note) == ("failed", None) and len(confirmations) == 2


@pytest.mark.parametrize("ends_with", ["a note", "a failure"])
def test_a_service_that_is_stopping_discards_the_result_and_starts_no_earlier_reader(
        runtime, tmp_path, monkeypatch, ends_with):
    path, digest = make_docx(tmp_path)
    stopping = []

    def attempt(trial, path, kind, digest, epoch):
        stopping.append(True)
        if ends_with == "a failure":
            raise docling_comparison.ComparisonError("worker", "comparison_reply_invalid")
        return docling_note(path, digest) + ({},)

    stub_office(monkeypatch, attempt)
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest, confirm_attempt=None, cancelled=lambda: bool(stopping))
    assert (result.outcome, result.reason, result.note) == ("failed", "unexpected", None)


def test_the_not_run_ledger_keeps_only_the_note_that_was_stored(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)

    def success(trial, path, kind, digest, epoch):
        not_run.note_not_run("egress_not_allowed", 2)
        return (*docling_note(path, digest), {"reader": READER, "epoch": epoch, "readings": 0})

    stub_office(monkeypatch, success)
    result, trace = converts(path, digest)
    assert result.jobs_not_run == ({"job": "read_pages", "reason": "egress_not_allowed", "units": 2},)
    assert trace.one("MODEL_JOB_NOT_RUN")["units"] == 2
    assert trace.blocks().index("MODEL_JOB_NOT_RUN") < trace.blocks().index("CONVERT_ROUTE_FINISHED")

    def failure(trial, path, kind, digest, epoch):
        not_run.note_not_run("egress_not_allowed", 5)
        raise docling_comparison.ComparisonError("scope", "comparison_office_word_table_ownership")

    stub_office(monkeypatch, failure)
    result, trace = converts(path, digest)
    assert result.jobs_not_run is None and "MODEL_JOB_NOT_RUN" not in trace.blocks()   # the attempt's entries drop


def test_a_picture_that_the_rules_do_not_let_out_is_counted_not_sent(runtime, tmp_path, monkeypatch):
    """The page job's egress refusal is noted by the shared reading path; the default route sends no picture."""
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, lambda trial, path, kind, digest, epoch: (
        *docling_note(path, digest), {"reader": READER, "epoch": epoch, "readings": 0}))
    result, _ = converts(path, digest, roles=ModelRoles(page_role=Role("p", "https://pages.invalid/v1", "")))
    assert result.model is None   # no reading happened: the unit records no model


def test_the_other_kinds_log_their_route_and_an_unknown_file_only_its_skip(runtime, tmp_path):
    path = tmp_path / "text.txt"
    path.write_text("Plain words.\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _, trace = converts(path, digest, kind="text")
    selected = trace.one("CONVERT_ROUTE_SELECTED")
    assert (selected["route"], selected["reason"]) == ("earlier", "kind_not_switched")
    assert trace.one("CONVERT_ROUTE_FINISHED")["route"] == "earlier"
    _, trace = converts(path, digest, kind="unknown")
    assert trace.blocks() == ["CONVERSION_SKIPPED"]


def test_the_media_kind_logs_kind_not_switched_before_the_speech_route(runtime, tmp_path, monkeypatch):
    path = tmp_path / "talk.wav"
    path.write_bytes(b"RIFF")
    digest = hashlib.sha256(b"RIFF").hexdigest()
    def speech(item, trace, checkpoints, deadline, cancelled, *, revalidate):
        assert revalidate is False
        return door_steps.StepResult("done", route="whisper")

    monkeypatch.setattr(door_steps, "_speech_convert", speech)
    _, trace = converts(path, digest, kind="media")
    assert trace.blocks() == ["CONVERT_ROUTE_SELECTED", "CONVERT_ROUTE_FINISHED"]
    assert trace.one("CONVERT_ROUTE_SELECTED")["reason"] == "kind_not_switched"


@pytest.mark.parametrize("setup,reason", [("unset", "docling_unavailable"),
                                          ("restricted", "source_restricted")])
def test_an_instance_that_keeps_the_earlier_readers_says_why_and_starts_no_worker(
        runtime, tmp_path, monkeypatch, setup, reason):
    path, digest = make_docx(tmp_path)
    calls = stub_office(monkeypatch, fails_with(AssertionError("a Docling worker started")))
    roles = ModelRoles()
    if setup == "unset":
        monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    else:
        roles = ModelRoles(allowed_digest=digest, allowed_pages=frozenset({1}))
    result, trace = converts(path, digest, roles=roles)
    assert result.route == "docx" and not calls
    selected = trace.one("CONVERT_ROUTE_SELECTED")
    assert (selected["route"], selected["reason"]) == ("earlier", reason)


# --- the receipts ----------------------------------------------------------------------------------------------

def test_a_stored_note_prunes_the_receipts_and_assets_of_earlier_epochs_only(tmp_path):
    folder = tmp_path / "docling"
    folder.mkdir()
    digest, other = "a" * 64, "b" * 64
    for epoch in (1, 2, 3):
        (folder / f"{digest}.{epoch}.json").write_text("{}")
        (folder / f"{digest}.{epoch}.assets").mkdir()
        (folder / f"{digest}.{epoch}.assets" / ("c" * 64 + ".png")).write_bytes(b"x")
    (folder / f"{digest}.assets").mkdir()   # the Office route's asset folder of the digest
    (folder / f"{other}.1.json").write_text("{}")
    docling_route.configure(folder)
    assert docling_route.prune(digest, 3) == 4
    assert sorted(entry.name for entry in folder.iterdir()) == sorted([
        f"{digest}.3.json", f"{digest}.3.assets", f"{digest}.assets", f"{other}.1.json"])
    assert docling_route.prune(digest, 3) == 0


def test_a_fallback_removes_its_attempts_receipt_and_assets(tmp_path):
    folder = tmp_path / "docling"
    folder.mkdir()
    digest = "a" * 64
    (folder / f"{digest}.2.json").write_text("{}")
    (folder / f"{digest}.2.assets").mkdir()
    (folder / f"{digest}.1.json").write_text("{}")
    docling_route.configure(folder)
    assert docling_route.remove_attempt(digest, 2) == 2
    assert [entry.name for entry in folder.iterdir()] == [f"{digest}.1.json"]


def test_pruning_does_nothing_without_a_folder():
    assert docling_route.prune("a" * 64, 3) == 0 and docling_route.remove_attempt("a" * 64, 3) == 0


# --- classification ----------------------------------------------------------------------------------------------

def test_a_timeout_wins_over_a_stage_that_would_also_be_a_hold():
    error = docling_comparison.ComparisonError("scope", "comparison_image_timeout")
    assert docling_route.classify(error)[:2] == ("fallback", "timeout")


def test_a_runtime_code_wins_over_a_stage_that_would_be_a_failure():
    error = docling_comparison.ComparisonError("worker", "docling_model_weights_unavailable")
    assert docling_route.classify(error)[:2] == ("fallback", "unavailable")


def test_the_classes_of_a_source_error():
    assert docling_route.classify(SourceError("source_limit"))[:2] == ("fallback", "held")
    for reason in ("source_changed", "source_missing", "source_unreadable"):
        assert docling_route.classify(SourceError(reason))[0] == "source"


# --- the guards that belong to the trial -------------------------------------------------------------------------

HIDDEN = b"<html><body><h1>Title</h1><p>Visible words.</p><p aria-hidden=\"true\">Hidden words.</p></body></html>"
DECORATION = (b"<html><body><h1>Title</h1><p>Visible words.</p>"
              b"<div aria-hidden=\"true\"><img src=\"x.png\" alt=\"\"></div></body></html>")


def admitted(source, kind="html"):
    return docling_web_trial.admit(source, kind, lambda *a, **k: None, 16 * 1024 * 1024)[0]


def test_the_web_route_counts_text_that_aria_hidden_removed_and_not_a_hidden_picture():
    assert [chapter.aria_prose for chapter in admitted(HIDDEN).chapters] == [1]
    assert [chapter.aria_prose for chapter in admitted(DECORATION).chapters] == [0]
    assert [chapter.aria_excluded for chapter in admitted(DECORATION).chapters] == [1]
    clean = b"<html><body><h1>Title</h1><p>Visible words.</p></body></html>"
    assert [chapter.aria_prose for chapter in admitted(clean).chapters] == [0]


CORPUS = Path(__file__).parent / "fixtures" / "aria_hidden"


def test_a_hidden_figure_with_its_caption_is_not_prose_but_a_hidden_paragraph_is():
    figure = (b"<html><body><h1>T</h1><figure aria-hidden=\"true\"><img src=\"x.png\" alt=\"\">"
              b"<figcaption>Caption words.</figcaption></figure><p>Tail.</p></body></html>")
    assert [chapter.aria_prose for chapter in admitted(figure).chapters] == [0]
    assert [chapter.aria_excluded for chapter in admitted(figure).chapters] == [1]
    hidden_text = b"<html><body><div aria-hidden=\"true\"><p>Hidden words.</p></div><p>Tail.</p></body></html>"
    assert [chapter.aria_prose for chapter in admitted(hidden_text).chapters] == [1]
    after = (b"<html><body><figure aria-hidden=\"true\"><figcaption>x</figcaption></figure>"
             b"<p aria-hidden=\"true\">Hidden words.</p></body></html>")
    assert [chapter.aria_prose for chapter in admitted(after).chapters] == [1]


@pytest.mark.parametrize("name,prose", [("aria-prose.html", 1), ("aria-hidden.html", 1),
                                        ("html-resources.html", 0), ("aria-figure.html", 0)])
def test_the_acceptance_pages_are_held_only_for_standalone_hidden_prose(name, prose):
    chapters = admitted((CORPUS / name).read_bytes()).chapters
    assert sum(chapter.aria_prose for chapter in chapters) == prose


def test_the_aria_hidden_prose_hold_applies_to_the_default_route_only(tmp_path, monkeypatch):
    path = tmp_path / "page.html"
    path.write_bytes(HIDDEN)
    digest = hashlib.sha256(HIDDEN).hexdigest()
    folder = tmp_path / "docling"
    folder.mkdir()
    python, tokenizer = tmp_path / "python", tmp_path / "tokenizer.json"
    python.write_bytes(b"x")
    tokenizer.write_bytes(b"x")
    reached = []

    def worker(trial, kind, source, **_):
        reached.append(trial.default)
        raise docling_comparison.ComparisonError("worker", "comparison_reply_invalid")

    monkeypatch.setattr(docling_comparison, "read_worker", worker)
    roles = ModelRoles()
    for default, expected in ((True, "comparison_web_aria_hidden_prose"), (False, "comparison_reply_invalid")):
        trial = docling_comparison.Trial(folder, python, tokenizer, "local-web", default)
        with pytest.raises(docling_comparison.ComparisonError) as error:
            docling_comparison.prepare_web(trial, str(path), "html", digest, 1, UNIT, roles, lambda *a, **k: None)
        assert error.value.reason == expected
    assert reached == [False]   # the default route held the page before any worker started
    assert docling_route.classify(error.value)[:2] == ("fallback", "failed")
    held = docling_comparison.ComparisonError("scope", "comparison_web_aria_hidden_prose")
    assert docling_route.classify(held)[:2] == ("fallback", "held")


def test_the_office_loopback_relay_hold_applies_to_a_trial_only(monkeypatch):
    from memory_os import pptx_reader
    from memory_os.converters import docling_office_trial

    events = []
    page = Role("picture", "https://pages.invalid/v1", "")
    roles = ModelRoles(page_role=page)
    admission = SimpleNamespace(pictures=[{"picture": 1, "slide": 1, "outcome": None}], native=None, book=SimpleNamespace(package=None))
    readings, unread, ledger = docling_office_trial.read_office_slots(
        admission, "docx", roles, "a" * 64, lambda: None, lambda *a, **k: events.append((a, k)))
    assert unread == {1: "comparison_office_visual_relay_required"} and readings == {}
    assert events[0][0][1] == "DOCLING_OFFICE_VISUAL_HELD"
    reached = []

    def refuse(*_args, **_kwargs):
        reached.append(True)
        return {}, {}

    monkeypatch.setattr(pptx_reader, "_read_pictures", refuse)
    docling_office_trial.read_office_slots(
        admission, "pptx", roles, "a" * 64, lambda: None, lambda *a, **k: None, default=True)
    assert reached == [True]   # the default route goes on to the page job's own egress rules


def test_the_image_route_trial_guards_do_not_apply_to_the_default_route(tmp_path, monkeypatch):
    from memory_os.converters import docling_image_trial

    roles = ModelRoles(page_role=Role("picture", "https://pages.invalid/v1", ""))
    path = tmp_path / "p.png"
    path.write_bytes(b"x")
    stop = RuntimeError("stop")
    monkeypatch.setattr("memory_os.converters.docling_input.read_verified_input",
                        lambda *a, **k: (_ for _ in ()).throw(stop))
    folder = tmp_path / "docling"
    folder.mkdir()
    for default in (False, True):
        trial = docling_comparison.Trial(folder, tmp_path / "py", tmp_path / "tok", docling_image_trial.MODE, default)
        try:
            docling_image_trial.prepare(trial, str(path), "a" * 64, 1, UNIT, roles, lambda *a, **k: None,
                                        confirm_attempt=lambda: None)
        except docling_comparison.ComparisonError as error:
            assert not default and error.reason == "comparison_image_policy_invalid"
        except RuntimeError as error:
            assert default and error is stop   # past the guards: the source read is the first thing it does


# --- the Door ----------------------------------------------------------------------------------------------------

def running(instance):
    from test_door import running as run

    return run(instance)


def test_the_door_makes_the_receipts_folder_checks_the_runtime_and_reports_the_settings(tmp_path, monkeypatch, caplog):
    instance = tmp_path / "instance"
    instance.mkdir()
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", "a" * 64)
    monkeypatch.setenv("MEMORY_OS_DOCLING_TIMEOUT_SECONDS", "abc")
    caplog.set_level("INFO")
    with running(instance):
        folder = instance / "docling"
        assert folder.is_dir() and folder.stat().st_mode & 0o777 == 0o700
        assert docling_route.directory() == folder
    assert docling_route.directory() is None   # a closed Door hands nothing on
    text = "\n".join(caplog.messages)
    assert "[DOCLING_RUNTIME_CHECKED]" in text and "outcome=unavailable reason=not_configured" in text
    assert "[DOCLING_SETTING_RETIRED]" in text and "variable=MEMORY_OS_DOCLING_ALLOWED_SHA256" in text
    assert "[DOCLING_SETTING_INVALID]" in text and "variable=MEMORY_OS_DOCLING_TIMEOUT_SECONDS" in text


def test_the_door_checks_granite_once_after_docling_and_a_closed_door_leaves_the_route_off(tmp_path, monkeypatch, caplog):
    from memory_os.converters import granite_route

    instance = tmp_path / "instance"
    instance.mkdir()
    monkeypatch.delenv("MEMORY_OS_GRANITE_PYTHON", raising=False)
    monkeypatch.delenv("MEMORY_OS_GRANITE_WEIGHTS", raising=False)
    caplog.set_level("INFO")
    with running(instance):
        assert granite_route.active() is None
    lines = [m for m in caplog.messages if "[GRANITE_RUNTIME_CHECKED]" in m]
    assert len(lines) == 1 and "outcome=unavailable reason=not_configured" in lines[0]
    docling = next(i for i, m in enumerate(caplog.messages) if "[DOCLING_RUNTIME_CHECKED]" in m)
    assert caplog.messages.index(lines[0]) > docling
    assert granite_route.active() is None


def test_granite_set_beside_a_docling_that_is_not_available_says_so_at_start(tmp_path, monkeypatch, caplog):
    instance = tmp_path / "instance"
    instance.mkdir()
    monkeypatch.setenv("MEMORY_OS_GRANITE_PYTHON", str(tmp_path / "python"))
    monkeypatch.setenv("MEMORY_OS_GRANITE_WEIGHTS", str(tmp_path / "weights"))
    caplog.set_level("INFO")
    with running(instance):
        pass
    assert any("[GRANITE_RUNTIME_CHECKED]" in m and "outcome=unavailable reason=docling_unavailable" in m
               for m in caplog.messages)


def test_the_granite_fault_is_read_for_raise_only_and_reaches_the_route_as_a_digest(tmp_path, monkeypatch):
    from memory_os.converters import granite_route
    from memory_os.door import Fault, parse_fault

    digest = "b" * 64
    assert parse_fault({"MEMORY_OS_FAULT": f"raise:{digest}:granite"}) == Fault(digest, "granite", "raise")
    for value in (f"exit:{digest}:granite", f"cap:{digest}:granite", f"raise:{digest}:other"):
        with pytest.raises(ValueError, match="invalid_fault_config"):
            parse_fault({"MEMORY_OS_FAULT": value})
    seen = {}
    real = granite_route.start_check
    monkeypatch.setattr(granite_route, "start_check",
                        lambda trace, **kw: seen.update(kw) or real(trace, **kw))
    instance = tmp_path / "instance"
    instance.mkdir()
    from memory_os.door import Door

    door = Door(instance, None, fault=parse_fault({"MEMORY_OS_FAULT": f"raise:{digest}:granite"}))
    door.start()
    door.close()
    assert tuple(seen["fault_digests"]) == (digest,)


def test_a_start_check_that_raises_leaves_granite_off_and_says_check_failed(tmp_path, monkeypatch, caplog):
    from memory_os.converters import granite_route

    def broken(trace, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(granite_route, "start_check", broken)
    instance = tmp_path / "instance"
    instance.mkdir()
    caplog.set_level("INFO")
    with running(instance):
        assert granite_route.active() is None
    assert any("[GRANITE_RUNTIME_CHECKED]" in m and "outcome=unavailable reason=check_failed" in m
               for m in caplog.messages)


def test_a_closing_door_leaves_the_state_of_another_door_alone(tmp_path):
    from memory_os.converters import granite_route

    instance = tmp_path / "instance"
    instance.mkdir()
    other = granite_route.State("/p", "/w", "available", "-")
    with running(instance):
        granite_route.install(other)   # another door's state replaced this door's
    assert granite_route.current() is other
    granite_route.reset()


def test_the_start_sweeps_the_granite_work_folders_a_killed_service_left_and_nothing_else(tmp_path, caplog):
    from memory_os.converters import granite_route

    instance = tmp_path / "instance"
    instance.mkdir()
    (instance / "docling").mkdir(mode=0o700)
    stale = instance / "docling" / "granite-abc123"
    stale.mkdir()
    (stale / "left").write_bytes(b"x")
    keep = instance / "docling" / "receipt-1"
    keep.mkdir()
    caplog.set_level("INFO")
    with running(instance):
        assert not stale.exists() and keep.is_dir()
    assert any("[GRANITE_RUNTIME_CHECKED]" in m and " swept=1" in m for m in caplog.messages)


def door_runtime(tmp_path, monkeypatch, script):
    instance = tmp_path / "instance"
    instance.mkdir()
    python, tokenizer, sandbox = tmp_path / "python", tmp_path / "tokenizer.json", tmp_path / "sandbox-exec"
    for path in (tokenizer, sandbox):
        path.write_bytes(b"x")
    python.write_text(script)
    python.chmod(0o755)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", str(python))
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", str(tokenizer))
    monkeypatch.setattr(docling_route, "SANDBOX", str(sandbox))
    return instance


def test_the_door_reports_an_available_runtime_after_a_passing_probe(tmp_path, monkeypatch, caplog):
    instance = door_runtime(tmp_path, monkeypatch, "#!/bin/sh\nexit 0\n")
    caplog.set_level("INFO")
    with running(instance):
        assert docling_route.runtime() == ("available", "-")
    assert any("[DOCLING_RUNTIME_CHECKED]" in line and "outcome=available reason=-" in line
               for line in caplog.messages)


def test_a_broken_interpreter_is_reported_at_start_and_the_route_is_unavailable(tmp_path, monkeypatch, caplog):
    instance = door_runtime(tmp_path, monkeypatch, "#!/bin/sh\necho secret-package-output >&2\nexit 1\n")
    caplog.set_level("INFO")
    with running(instance):
        assert docling_route.runtime() == ("unavailable", "interpreter_broken")
        assert docling_route.decide("docx", ModelRoles(), "a" * 64) == ("earlier", "docling_unavailable")
    text = "\n".join(caplog.messages)
    assert "outcome=unavailable reason=interpreter_broken" in text
    assert "secret-package-output" not in text and str(tmp_path) not in text


def test_a_probe_that_times_out_counts_as_broken(tmp_path, monkeypatch, caplog):
    instance = door_runtime(tmp_path, monkeypatch, "#!/bin/sh\nsleep 5\n")
    monkeypatch.setattr(docling_route, "PROBE_TIMEOUT", 0.2)
    caplog.set_level("INFO")
    with running(instance):
        assert docling_route.runtime() == ("unavailable", "interpreter_broken")
    assert "outcome=unavailable reason=interpreter_broken" in "\n".join(caplog.messages)


def test_an_interpreter_that_fails_to_start_counts_as_broken(tmp_path, monkeypatch):
    door_runtime(tmp_path, monkeypatch, "#!/bin/sh\nexit 0\n")
    docling_route.configure(tmp_path)

    def cannot_start(*_args, **_kwargs):
        raise OSError("exec format error")

    monkeypatch.setattr(docling_route.subprocess, "run", cannot_start)
    docling_route.probe_interpreter()
    assert docling_route.runtime() == ("unavailable", "interpreter_broken")


def test_runtime_and_decide_start_no_process_after_the_start_probe(tmp_path, monkeypatch):
    door_runtime(tmp_path, monkeypatch, "#!/bin/sh\nexit 0\n")
    docling_route.configure(tmp_path)
    docling_route.probe_interpreter()

    def refuse(*_args, **_kwargs):
        raise AssertionError("a process started per file")

    monkeypatch.setattr(docling_route.subprocess, "run", refuse)
    assert docling_route.runtime() == ("available", "-")
    assert docling_route.decide("docx", ModelRoles(), "a" * 64) == ("docling", "qualified")


def test_a_docx_converts_on_the_default_route_and_a_stored_note_prunes_the_earlier_epoch(
        runtime, tmp_path, monkeypatch, caplog):
    path, digest = make_docx(tmp_path)
    instance = tmp_path / "instance"
    instance.mkdir()
    seen = []

    def prepare(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
        seen.append((trial.directory, epoch, unit, deadline))
        (trial.directory / f"{digest}.{epoch}.json").write_text("{}")
        markdown, identity = docling_note(path, digest)
        return markdown, identity, {"reader": READER, "epoch": epoch, "unit": unit, "readings": 0}

    monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
    caplog.set_level("INFO")
    with running(instance) as door:
        door.submit(str(path), 0, "submit", format="docx", expected_sha256=digest)
        first = door.get(digest, 20, "complete")
        assert first["final"] and first["stages"]["convert"]["state"] == "done"
        assert first["note"]["header"]["converter"] == READER
        folder = instance / "docling"
        assert seen[0][0] == folder and seen[0][3] is not None   # the unit's deadline reaches the route
        assert [entry.name for entry in folder.iterdir()] == [f"{digest}.0.json"]
        door.again(digest, 20, "again")
        door.get(digest, 20, "complete")
        later = [entry.name for entry in folder.iterdir()]
        assert len(later) == 1 and later[0] != f"{digest}.0.json"   # epoch 0 went with the new note
        assert later[0] == f"{digest}.{seen[-1][1]}.json"
        steps = [event for event in door.changes(0, 200, digest, "feed")["items"] if event["change"] == "step_finished"]
        assert {event["route"] for event in steps if event.get("step") == "convert"} == {READER}
    names = [line.split("[")[3].split("]")[0] for line in caplog.messages if "[CONVERT_ROUTE_" in line]
    assert names.count("CONVERT_ROUTE_SELECTED") == names.count("CONVERT_ROUTE_FINISHED") == 2


def test_a_fallback_unit_stores_the_earlier_note_and_leaves_no_receipt(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    instance = tmp_path / "instance"
    instance.mkdir()

    def prepare(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
        (trial.directory / f"{digest}.{epoch}.json").write_text("{}")
        raise KeyError("items")

    monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
    with running(instance) as door:
        door.submit(str(path), 0, "submit", format="docx", expected_sha256=digest)
        final = door.get(digest, 20, "complete")
        assert final["stages"]["convert"]["state"] == "done"
        assert final["note"]["header"]["converter"] != READER
        assert list((instance / "docling").iterdir()) == []


# --- the scenario driver ------------------------------------------------------------------------------------------

def test_the_driver_freezes_a_manifest_of_unique_files_and_generates_the_invented_ones(tmp_path):
    import check_docling_default as driver

    assert len({entry["name"] for entry in driver.CORPUS}) == len(driver.CORPUS)
    assert {entry["kind"] for entry in driver.CORPUS} == {"pdf", "html", "docx", "pptx", "xlsx", "csv", "epub",
                                                          "image", "media", "text", "unknown"}
    for entry in driver.CORPUS:
        if entry.get("generated"):
            assert driver.generated(entry["name"])
    assert b"aria-hidden" in driver.generated("aria-hidden.html")


def test_the_driver_places_only_a_complete_corpus_and_freezes_the_digests_first(tmp_path):
    import check_docling_default as driver

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps([entry for entry in driver.CORPUS if entry.get("generated")]))
    corpus, watched = tmp_path / "corpus", tmp_path / "watched"
    corpus.mkdir()
    watched.mkdir()
    driver.main(["place", "--manifest", str(manifest), "--corpus", str(corpus), "--watched", str(watched)])
    frozen = json.loads(manifest.read_text())
    assert all(len(entry["sha256"]) == 64 for entry in frozen)
    assert sorted(path.name for path in watched.iterdir()) == sorted(entry["name"] for entry in frozen)
    manifest.write_text(json.dumps([{"name": "dune.docx", "prefix": "7cd08284", "kind": "docx", "expect": "earlier"}]))
    with pytest.raises(SystemExit, match="supply these invented files"):
        driver.main(["place", "--manifest", str(manifest), "--corpus", str(corpus), "--watched", str(watched)])
    (corpus / "dune.docx").write_bytes(b"not the frozen one")
    with pytest.raises(SystemExit, match="not the frozen"):
        driver.main(["place", "--manifest", str(manifest), "--corpus", str(corpus), "--watched", str(watched)])


def test_the_driver_reads_a_files_route_from_the_log_alone():
    import check_docling_default as driver

    digest = "d" * 64
    lines = [
        f"2026-12-07 10:00:00,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] operation=x sha256={digest} epoch=1 route=docling "
        "reason=qualified mode=office",
        f"2026-12-07 10:00:01,000 [IMP:8][convert][DOCLING_FALLBACK] sha256={digest} epoch=1 stage=scope "
        "reason=docling_held docling_reason=comparison_office_word_table_ownership duration_ms=5",
        f"2026-12-07 10:00:02,000 [IMP:9][convert][CONVERT_ROUTE_FINISHED] sha256={digest} epoch=1 route=earlier "
        "fallback=held outcome=done reason=- duration_ms=9",
        f"2026-12-07 10:00:03,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] sha256={digest} epoch=2 route=earlier "
        "reason=docling_unavailable",
    ]
    story = driver.route_of(driver.parse_log(lines), digest)
    assert story["epoch"] == 2 and story["selected"]["reason"] == "docling_unavailable" and story["fallback"] is None
    story = driver.route_of(driver.parse_log(lines[:3]), digest)
    assert (story["fallback"]["docling_reason"], story["finished"]["fallback"]) == (
        "comparison_office_word_table_ownership", "held")


def test_the_driver_judges_the_log_and_the_proxy(tmp_path):
    import check_docling_default as driver

    problems = []
    start = "2026-12-07 10:00:00,000 [IMP:9][start][DOCLING_RUNTIME_CHECKED] operation=x outcome=available reason=-"
    driver.check_log(driver.parse_log([start]), [start], problems)
    assert problems == []
    bad = "[IMP:10][convert][UNIT_FAILED] reason=comparison_office_policy_invalid"
    driver.check_log(driver.parse_log([bad]), [bad], problems)
    assert len(problems) == 2   # no runtime line, and a trial-only refusal
    proxy = tmp_path / "proxy.jsonl"
    proxy.write_text(json.dumps({"model": driver.MODEL, "provider": "wafer", "cost": 0.0002}) + "\n"
                     + json.dumps({"model": "other/model", "provider": "someone", "cost": 2.0}) + "\n")
    found = []
    assert driver.check_proxy(proxy, found)[0] == 2 and len(found) == 3   # model, provider and the spend cap


# --- the files a worker runs by path ------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["docling_image_trial.py", "docling_media_trial.py"])
def test_a_file_the_worker_loads_by_path_imports_without_a_package(name):
    """The worker runs these with `runpy.run_path` in a standalone interpreter: no relative import may be at the top."""
    import subprocess
    import sys

    path = Path(docling_comparison.__file__).with_name(name)
    code = "import runpy, sys; runpy.run_path(sys.argv[1]); print('loaded')"
    run = subprocess.run([sys.executable, "-I", "-c", code, str(path)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0 and run.stdout.strip() == "loaded", run.stderr[-400:]


def test_the_worker_names_only_files_that_load_by_path():
    import re

    child = Path(docling_comparison.__file__).with_name("docling_structured_child.py").read_text()
    named = set(re.findall(r'"(docling_[a-z_]+_trial\.py)"', child))
    assert named == {"docling_image_trial.py", "docling_media_trial.py"}


# --- the page job's ledger on the default route ---------------------------------------------------------------------

def _refused_pdf_crops(monkeypatch):
    from memory_os import visual_input
    from memory_os.converters import docling_office_trial

    monkeypatch.setattr(visual_input, "page_refusal_of", lambda *a, **k: "egress_not_allowed")
    roles = ModelRoles(page_role=Role("picture", "https://pages.invalid/v1", ""))
    admission = SimpleNamespace(pictures=[{"picture": 1, "route": "scan", "outcome": None},
                                          {"picture": 2, "route": "mixed", "outcome": None}], native=None, book=None)
    events = []
    readings, unread, _ = docling_office_trial.read_office_slots(
        admission, "pdf", roles, "a" * 64, lambda: None, lambda *a, **k: events.append(a), default=True)
    assert unread == {1: "egress_not_allowed", 2: "egress_not_allowed"} and readings == {}
    return unread, events


def test_pdf_crops_that_the_rules_refused_reach_the_ledger_of_the_default_route(monkeypatch, tmp_path):
    unread, events = _refused_pdf_crops(monkeypatch)
    assert any(event[1] == "PICTURE_READINGS_REFUSED" for event in events)   # the log line alone was the defect
    default = docling_comparison.Trial(tmp_path, tmp_path, tmp_path, "local-office", True)
    with not_run.collecting() as ledger:
        docling_comparison.note_unread_crops(default, "pdf", unread)
    assert dict(ledger) == {"egress_not_allowed": 2}
    assert not_run.entries(ledger) == [{"job": "read_pages", "reason": "egress_not_allowed", "units": 2}]


def test_the_ledger_of_a_trial_and_of_the_kinds_that_note_themselves_is_unchanged(monkeypatch, tmp_path):
    unread = {1: "egress_not_allowed"}
    trial = docling_comparison.Trial(tmp_path, tmp_path, tmp_path, "local-office", False)
    default = docling_comparison.Trial(tmp_path, tmp_path, tmp_path, "local-office", True)
    with not_run.collecting() as ledger:
        docling_comparison.note_unread_crops(trial, "pdf", unread)
        docling_comparison.note_unread_crops(default, "docx", unread)   # the docx reader noted it itself
    assert not ledger


def test_a_picture_that_nothing_read_reaches_the_ledger_of_the_image_route():
    from memory_os.converters import docling_image_trial

    frames = {1: object(), 2: object(), 3: object()}
    readings = {(2, "scan"): object(), (3, "describe"): object()}
    ledger = [{"picture": 1, "mode": "scan", "outcome": "egress_not_allowed"},
              {"picture": 1, "mode": "describe", "outcome": "egress_not_allowed"}]
    with not_run.collecting() as noted:
        docling_image_trial.note_unread_pictures(frames, readings, ledger)
    assert dict(noted) == {"egress_not_allowed": 1}
    # A frame with no text too keeps the reason of a setting (SPEC-339); of any other answer it is counted `no_ocr` (SPEC-118 part 4).
    with not_run.collecting() as noted:
        docling_image_trial.note_unread_pictures(frames, readings, ledger, no_text={1})
    assert dict(noted) == {"egress_not_allowed": 1}


# --- the scenario driver ------------------------------------------------------------------------------------------

def _driver():
    import importlib.util

    path = Path(__file__).parent.parent / "scenarios" / "check_docling_default.py"
    spec = importlib.util.spec_from_file_location("check_docling_default", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_driver_reads_the_host_log_as_json_and_the_service_log_as_text():
    driver = _driver()
    host = driver.parse_host_log([
        '{"block":"CONVERT_ROUTE_FINISHED","function":"convert","importance":9,"sha256":"ab","epoch":0,'
        '"unit":"u1","route":"docling","fallback":"none","outcome":"done","duration_ms":40000}',
        '{"block":"DOCLING_COMPARISON_EXTRACTED","function":"convert","importance":8,"sha256":"ab","epoch":0,'
        '"unit":"u1","duration_ms":11000}',
        "not a json line"])
    service = driver.parse_log([
        "2026-12-07 19:00:00,000 [IMP:8][convert][PAGE_MODEL_STARTED] sha256=ab unit=u1 picture=1 mode=mixed",
        "2026-12-07 19:00:25,500 [IMP:9][convert][PAGE_MODEL_ACCEPTED] sha256=ab unit=u1 picture=1 mode=mixed"])
    assert [row[2] for row in host] == ["CONVERT_ROUTE_FINISHED", "DOCLING_COMPARISON_EXTRACTED"]
    assert driver.route_of(host, "ab")["finished"]["route"] == "docling"
    row, = driver.conversions(host, service)
    assert (row["worker_s"], row["end_to_end_s"], row["picture_read_s"]) == (11.0, 40.0, 25.5)


def test_the_receipt_base_of_a_plain_note_is_its_body_and_of_a_described_note_its_source(monkeypatch):
    driver = _driver()
    plain = render_note("Body text\n", "a" * 64, 9, "docling-comparison")
    assert driver.conversion_base(plain) == split_note(plain)[1].encode()
    seen = []
    monkeypatch.setattr(driver.harness_note_reader, "has_version", lambda raw: True)
    monkeypatch.setattr(driver.harness_note_reader, "read_note", lambda raw: seen.append(raw) or {"source": b"SRC"})
    assert driver.conversion_base(plain) == b"SRC" and seen == [plain.encode()]


# --- the lines of the default route reach the host (SPEC-090, Amendment 1, H) ------------------------------------

RESERVED = {"timestamp", "importance", "function", "block", "source", "child_timestamp"}


def _door_lines(monkeypatch, tmp_path, kind, name, data, *, held=None, roles=None):
    """Convert one file as the Door does: the step's trace goes through `door._trace`; the worker is stubbed."""
    import logging

    import trace_support
    from memory_os import door

    path = tmp_path / name
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    capture = trace_support.Capture()
    door.logger.addHandler(capture)
    previous = door.logger.level
    door.logger.setLevel(logging.INFO)

    def worker(trial, worker_kind, source, **_):
        raise docling_comparison.ComparisonError("worker", "comparison_worker_timeout")

    monkeypatch.setattr(docling_comparison, "read_worker", worker)
    if held:
        monkeypatch.setattr(docling_comparison.docling_office_trial, "admit", held)

    def trace(importance, block, /, **facts):
        door._trace(importance, "convert", block, "operation-test", **facts)

    try:
        door_steps.convert(item_of(path, digest, kind), roles or ModelRoles(), trace, conversion_unit=UNIT,
                           deadline=monotonic() + 600, confirm_attempt=lambda: None, cancelled=lambda: False)
    finally:
        door.logger.removeHandler(capture)
        door.logger.setLevel(previous)
    return [line.split(" ", 2)[2] for line in capture.lines]


def _png():
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def _cases(tmp_path):
    import pptx_fixtures
    from test_door import make_source

    pdf_path, _ = make_source(tmp_path, "scratch.pdf")
    docx = tmp_path / "scratch.docx"
    docx_fixtures.structure(docx)

    def word_held(*_a, **_k):
        raise docling_comparison.docling_office_trial.Held("comparison_office_word_table_ownership")

    return [("pdf", "a.pdf", pdf_path.read_bytes(), None),
            ("pptx", "a.pptx", pptx_fixtures.picture_deck(), None),
            ("docx", "a.docx", docx.read_bytes(), word_held),
            ("image", "a.png", _png(), None),
            ("html", "a.html", b"<html><body><h1>T</h1><p>Words.</p></body></html>", None),
            ("csv", "a.csv", b"a,b\n1,2\n3,4\n", None)]


@pytest.mark.parametrize("index", range(6))
def test_every_line_of_a_default_route_conversion_passes_the_hosts_vocabulary(runtime, tmp_path, monkeypatch, index):
    import re

    import trace_support

    kind, name, data, held = _cases(tmp_path)[index]
    if kind == "image":
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")   # under it no earlier reader runs (SPEC-118 part 6.5)
    lines = _door_lines(monkeypatch, tmp_path, kind, name, data, held=held)
    assert any("[CONVERT_ROUTE_SELECTED]" in line for line in lines), lines
    if kind == "image":
        # SPEC-118 AC-7: the stubbed worker times out, the note is published and the unread frame is named
        assert any("[PICTURE_FRAMES_NOT_READ]" in line and "reason=frame_time_limit" in line for line in lines), lines
        assert any("[CONVERT_ROUTE_FINISHED]" in line and "outcome=done" in line for line in lines), lines
    for line in lines:
        block = re.search(r"\[IMP:\d+\]\[\w+\]\[([A-Za-z_0-9]+)\]", line).group(1)
        assert re.fullmatch(r"[A-Z_0-9]{1,32}", block), block
        keys = {pair.split("=", 1)[0] for pair in line.split("] ", 1)[1].split() if "=" in pair}
        assert not keys & RESERVED, (line, keys & RESERVED)
        trace_support.check_vocabulary(line)


def test_the_door_trace_drops_the_keys_the_host_reserves():
    import logging

    import trace_support
    from memory_os import door

    capture = trace_support.Capture()
    door.logger.addHandler(capture)
    door.logger.setLevel(logging.INFO)
    try:
        door._trace(9, "convert", "PAGE_READ", "op", function="extract_text", timestamp="x", page=1, source="s")
    finally:
        door.logger.removeHandler(capture)
    assert "function=" not in capture.lines[0].split("] ", 1)[1] and "page=1" in capture.lines[0]


def test_a_docling_code_that_does_not_fit_the_code_form_goes_under_docling_reason():
    assert docling_comparison.code_facts("comparison_office_word_table_ownership") == {
        "reason": "-", "docling_reason": "comparison_office_word_table_ownership"}
    assert docling_comparison.code_facts("comparison_csv_range") == {"reason": "comparison_csv_range"}
    assert docling_comparison.code_facts("a-b") == {"reason": "-", "docling_reason": "a-b"}
    assert docling_comparison.code_facts(None) == {"reason": "-"}


def test_no_block_name_of_the_docling_route_is_over_32_characters():
    import re

    names = set()
    folder = Path(docling_comparison.__file__).parent
    for path in [*folder.glob("docling_*.py"), Path(door_steps.__file__)]:
        names |= set(re.findall(r'trace\(\s*\d+(?: if \w+ else \d+)?,\s*"([A-Z][A-Z_0-9]+)"', path.read_text()))
    names.discard("DOCLING_COMPARISON_TEXT_NORMALIZED")   # the text trial only: text is not a default-route kind
    assert names and all(len(name) <= 32 for name in names), [n for n in names if len(n) > 32]


def test_the_driver_places_lines_by_unit_window_and_operation_id(tmp_path):
    driver = _driver()
    service = driver.parse_log([
        "2026-12-07 19:00:00,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] operation=op1 sha256=ab unit=u1",
        "2026-12-07 19:00:01,000 [IMP:8][read_picture][PAGE_MODEL_STARTED] operation_id=r1 picture=1",
        "2026-12-07 19:00:02,000 [IMP:9][convert][CONVERT_ROUTE_FINISHED] operation=op1 sha256=ab unit=u1",
        "2026-12-07 19:00:03,000 [IMP:8][read_picture][PAGE_MODEL_STARTED] operation_id=r1 picture=2",
        "2026-12-07 19:00:04,000 [IMP:8][start][STORE_OPENED] operation=s1"])
    units, outside = driver.place_lines(service)
    assert units["u1"] == {"CONVERT_ROUTE_SELECTED": 1, "PAGE_MODEL_STARTED": 2, "CONVERT_ROUTE_FINISHED": 1}
    assert outside == {"STORE_OPENED": 1}
    host = driver.parse_host_log([
        '{"block":"CONVERT_ROUTE_SELECTED","function":"convert","importance":9,"operation":"op1","unit":"u1"}',
        '{"block":"CONVERT_ROUTE_FINISHED","function":"convert","importance":9,"operation":"op1","unit":"u1"}'])
    problems = []
    driver.compare_logs(host, service, problems)
    assert len(problems) == 2 and "PAGE_MODEL_STARTED" in problems[0] and "STORE_OPENED" in problems[1]


def _reads(tmp_path, name, payloads, *, started=None):
    import json as _json

    lines = ["2026-12-07 19:00:00,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] operation=o sha256=ab unit=u1"]
    rows = []
    for number, (digest, size) in enumerate(payloads):
        second = 1 + number
        lines.append(f"2026-12-07 19:00:{second:02d},000 [IMP:8][convert][PAGE_MODEL_STARTED] sha256=ab unit=u1 picture={number}")
        lines.append(f"2026-12-07 19:00:{second:02d},500 [IMP:9][convert][PAGE_MODEL_ACCEPTED] sha256=ab unit=u1 picture={number}")
    driver = _driver()
    events = driver.parse_log(lines)
    start = events[1][3]["_at"]
    for number, (digest, size) in enumerate(payloads):
        rows.append({"at": start + number + 0.3, "payload_sha256": digest, "payload_bytes": size})
    path = tmp_path / name
    path.write_text("".join(_json.dumps(row) + "\n" for row in rows))
    return events, path


def test_the_picture_read_rule_counts_reads_not_retries_and_keeps_a_ten_percent_margin(tmp_path):
    driver = _driver()
    manifest = [{"name": "a.docx", "sha256": "ab", "kind": "docx", "expect": "docling"}]
    # a retry repeats a payload: two started reads cannot be told apart from one at the proxy, so it is flagged
    events, proxy = _reads(tmp_path, "now.jsonl", [("p1", 1000), ("p1", 1000)])
    problems = []
    driver.request_report(manifest, events, proxy, [], None, problems)
    assert problems and "distinct payloads" in problems[0]
    events, proxy = _reads(tmp_path, "now2.jsonl", [("p1", 1050)])
    before, earlier = _reads(tmp_path, "before.jsonl", [("q1", 1000)])
    problems = []
    driver.request_report(manifest, events, proxy, before, earlier, problems)
    assert not problems                     # 5 % over is inside the margin
    events, proxy = _reads(tmp_path, "now3.jsonl", [("p1", 1200)])
    driver.request_report(manifest, events, proxy, before, earlier, problems)
    assert any("margin" in problem for problem in problems)
    events, proxy = _reads(tmp_path, "now4.jsonl", [("p1", 900), ("p2", 90)])
    problems = []
    driver.request_report(manifest, events, proxy, before, earlier, problems)
    assert any("2 reads" in problem for problem in problems)       # more reads than the earlier reader, per file


def test_pdf_reads_are_judged_as_a_total_with_the_explained_extra_reads_listed(tmp_path):
    driver = _driver()
    manifest = [{"name": "a.pdf", "sha256": "ab", "kind": "pdf", "expect": "docling"}]
    events, proxy = _reads(tmp_path, "now.jsonl", [("p1", 1000), ("p2", 300)])
    before, earlier = _reads(tmp_path, "before.jsonl", [("q1", 1000)])
    problems = []
    driver.request_report(manifest, events, proxy, before, earlier, problems)
    assert any("1 Docling reads over" in problem for problem in problems)
    problems = []
    report = driver.request_report(manifest, events, proxy, before, earlier, problems,
                                   explained=[{"kind": "pdf", "name": "a.pdf", "bytes": 300}])
    assert not problems and report["total:pdf"]["explained_reads"] == 1 and report["a.pdf"]["extra_reads"] == 1


# --- the driver's defects found in the live pass of 2026-12-07 ----------------------------------------------------

def test_the_driver_without_memory_os_says_to_use_the_modules_python():
    import subprocess
    import sys

    path = Path(__file__).parent.parent / "scenarios" / "check_docling_default.py"
    # `-S` leaves out site-packages, as the system Python lacks `memory_os`; `-I` leaves out PYTHONPATH
    result = subprocess.run([sys.executable, "-S", "-I", str(path), "manifest"], capture_output=True, text=True)
    assert result.returncode != 0 and "Traceback" not in result.stderr
    assert "run it with the module's own Python" in result.stderr and "uv run" in result.stderr


def test_the_log_comparison_leaves_out_what_was_logged_after_the_cut():
    driver = _driver()
    service = driver.parse_log([
        "2026-12-07 19:00:00,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] operation=o sha256=ab unit=u1",
        "2026-12-07 19:00:01,000 [IMP:9][convert][CONVERT_ROUTE_FINISHED] operation=o sha256=ab unit=u1",
        "2026-12-07 19:00:10,000 [IMP:8][http][REQUEST_RECEIVED] operation=r1",
        "2026-12-07 19:00:20,000 [IMP:8][http][REQUEST_RECEIVED] operation=r2"])   # the driver's own request
    host = driver.parse_host_log([
        '{"block":"CONVERT_ROUTE_SELECTED","function":"convert","importance":9,"unit":"u1",'
        '"timestamp":"2026-12-07T19:00:00.000Z"}',
        '{"block":"CONVERT_ROUTE_FINISHED","function":"convert","importance":9,"unit":"u1",'
        '"timestamp":"2026-12-07T19:00:01.000Z"}',
        '{"block":"REQUEST_RECEIVED","function":"http","importance":8,"timestamp":"2026-12-07T19:00:10.000Z"}'])
    # the service log's times are local and the host log's UTC: build the cut from the service log's own clock
    cut = service[2][3]["_at"] + 5
    host = [(i, f, b, {**x, "timestamp": datetime.fromtimestamp(service[n][3]["_at"], timezone.utc)
                       .isoformat().replace("+00:00", "Z")}) for n, (i, f, b, x) in enumerate(host)]
    problems = []
    driver.compare_logs(host, service, problems, cut)
    assert problems == []
    driver.compare_logs(host, service, problems)         # without the cut the driver's own request is a gap
    assert len(problems) == 1 and "REQUEST_RECEIVED" in problems[0] and "service log 2, host log 1" in problems[0]
    problems = []
    short = [event for event in host if event[2] != "CONVERT_ROUTE_FINISHED"]
    driver.compare_logs(short, service, problems, cut)   # the per-unit comparison is not loosened
    assert any("unit u1 CONVERT_ROUTE_FINISHED" in problem for problem in problems)


def _log_of(function, sha, second, picture, *, unit=None):
    tail = f" sha256={sha} picture={picture}" + (f" unit={unit}" if unit else "")
    return [f"2026-12-07 19:00:{second:02d},000 [IMP:8][{function}][PAGE_MODEL_STARTED]{tail}",
            f"2026-12-07 19:00:{second:02d},500 [IMP:9][{function}][PAGE_MODEL_ACCEPTED]{tail}"]


def _proxy(tmp_path, name, driver, events, payloads):
    """One proxy row 0.3 s after each started line: `payloads` is `[(digest, bytes)]` in order of the lines."""
    starts = [facts["_at"] for _, _, block, facts in events if block == "PAGE_MODEL_STARTED"]
    path = tmp_path / name
    path.write_text("".join(json.dumps({"at": at + 0.3, "payload_sha256": d, "payload_bytes": n}) + "\n"
                            for at, (d, n) in zip(starts, payloads)))
    return path


@pytest.mark.parametrize("function, kind", [("read_picture", "docx"), ("read_picture", "pptx"),
                                            ("read_picture", "xlsx"), ("read_picture", "image"),
                                            ("extract_text", "pdf")])
def test_the_earlier_readers_picture_reads_are_compared_wherever_they_are_logged(tmp_path, function, kind):
    driver = _driver()
    manifest = [{"name": "a." + kind, "sha256": "ab", "kind": kind, "expect": "docling"}]
    now = driver.parse_log(_log_of("convert", "ab", 1, 1, unit="u1") + _log_of("convert", "ab", 3, 2, unit="u1"))
    earlier = driver.parse_log(_log_of(function, "ab", 1, 1))
    problems = []
    report = driver.request_report(manifest, now, _proxy(tmp_path, "now.jsonl", driver, now, [("p1", 500), ("p2", 500)]),
                                   earlier, _proxy(tmp_path, "before.jsonl", driver, earlier, [("q1", 500)]), problems,
                                   [{"kind": "pdf", "bytes": 500}, {"kind": "image", "bytes": 500}])
    assert report["a." + kind]["earlier_reads"] == 1 and report["a." + kind]["earlier_bytes"] == 500
    if kind in {"docx", "pptx", "xlsx"}:
        assert any("2 reads" in problem for problem in problems)          # one read more than the earlier reader
    else:
        assert problems == []                                             # a total per kind with the read explained


def test_a_file_the_earlier_build_never_logged_and_a_kind_without_a_rule_are_reported_not_skipped(tmp_path):
    driver = _driver()
    manifest = [{"name": "a.docx", "sha256": "ab", "kind": "docx", "expect": "docling"},
                {"name": "t.csv", "sha256": "cd", "kind": "csv", "expect": "docling"}]
    now = driver.parse_log(_log_of("convert", "ab", 1, 1, unit="u1") + _log_of("convert", "cd", 3, 1, unit="u2"))
    earlier = driver.parse_log(_log_of("read_picture", "zz", 1, 1))   # another file: nothing of ab or cd
    problems = []
    report = driver.request_report(manifest, now, _proxy(tmp_path, "now.jsonl", driver, now, [("p1", 5), ("p2", 5)]),
                                   earlier, _proxy(tmp_path, "before.jsonl", driver, earlier, [("q1", 5)]), problems)
    assert any("a.docx" in problem and "no line of this file" in problem for problem in problems)
    assert any("t.csv" in problem and "no picture-read rule" in problem for problem in problems)
    assert report["no_picture_rule"] == ["t.csv"]


def test_the_picture_read_rule_judges_the_epoch_it_is_given_and_not_both(tmp_path):
    driver = _driver()
    manifest = [{"name": "a.html", "sha256": "ab", "kind": "html", "expect": "docling"}]
    route = ("2026-12-07 19:00:05,000 [IMP:9][convert][CONVERT_ROUTE_SELECTED] sha256=cd unit=u9 epoch=169")
    now = driver.parse_log(_log_of("convert", "ab", 1, 1, unit="u1") + [route]
                           + _log_of("convert", "ab", 10, 1, unit="u2") + _log_of("convert", "ab", 12, 2, unit="u2"))
    # epoch 0: one read of 100 bytes; the second epoch reads twice (and would fail a per-file comparison)
    proxy = tmp_path / "now.jsonl"
    starts = [facts["_at"] for _, _, block, facts in now if block == "PAGE_MODEL_STARTED"]
    proxy.write_text("".join(json.dumps({"at": at + 0.3, "payload_sha256": f"p{i}", "payload_bytes": 100}) + "\n"
                             for i, at in enumerate(starts)))
    earlier = driver.parse_log(_log_of("read_picture", "ab", 1, 1))
    before = _proxy(tmp_path, "before.jsonl", driver, earlier, [("q1", 100)])
    problems = []
    report = driver.request_report(manifest, now, proxy, earlier, before, problems, epoch="first")
    assert problems == [] and report["a.html"]["reads"] == 1
    report = driver.request_report(manifest, now, proxy, earlier, before, problems, epoch="again")
    assert report["a.html"]["reads"] == 2 and any("2 reads" in problem for problem in problems)
    assert driver.epoch_window(now[:2], "again")[0] == float("inf")      # no later epoch ran: nothing to judge


def test_a_note_that_a_later_epoch_replaced_is_not_compared_with_mcp_bytes_saved_before(tmp_path):
    driver = _driver()
    digest = "d" * 64
    (tmp_path / f"{digest}.md").write_bytes(b"the note before again")

    class Stand:
        def note(self, _digest):
            return {"final": True, "stages": {"convert": {"state": "done"}},
                    "note": {"markdown": "the note after again", "header": {"converter": driver.CONVERTER}}}

        def step_finished(self, _digest):
            return [{"step": "convert", "route": driver.CONVERTER}]

        def receipt(self, *_):
            return None

    events = driver.parse_host_log([
        '{"block":"CONVERT_ROUTE_SELECTED","function":"convert","importance":9,"sha256":"' + digest +
        '","epoch":170,"route":"docling","reason":"qualified"}',
        '{"block":"CONVERT_ROUTE_FINISHED","function":"convert","importance":9,"sha256":"' + digest +
        '","epoch":170,"route":"docling","fallback":"none","outcome":"done"}'])
    entry = {"name": "a.pptx", "sha256": digest, "kind": "pptx", "expect": "docling"}
    problems, skipped = [], []
    driver.check_file(entry, Stand(), events, tmp_path, problems, "first", skipped)
    assert not any("MCP" in problem for problem in problems) and skipped == ["a.pptx"]
    problems = []
    driver.check_file(entry, Stand(), events, tmp_path, problems, "again", [])
    assert any("MCP note bytes differ" in problem for problem in problems)


def test_a_picture_file_without_a_quote_is_a_problem_with_a_clear_message(tmp_path):
    driver = _driver()
    digest = "e" * 64

    class Stand:
        def note(self, _digest):
            return {"final": True, "stages": {"convert": {"state": "done"}},
                    "note": {"markdown": "text", "header": {"converter": driver.CONVERTER}}}

        def step_finished(self, _digest):
            return []

    entry = {"name": "gale.png", "sha256": digest, "kind": "image", "expect": "docling", "quote": None}
    problems = []
    driver.check_file(entry, Stand(), [], None, problems)
    assert any("needs a quote in the manifest" in problem for problem in problems)
    assert any(entry["name"] == e["name"] and "quote" in e for e in driver.CORPUS)   # the manifest carries the slot


# --- a file that is still too large says why, and a worker the system killed is tried again ------------------------

LIMIT_ENDS = [
    ("scope", "comparison_office_pdf_page_limit", "page_limit"),
    ("scope", "character_limit", "character_limit"),
    ("normalize", "comparison_markdown_limit", "character_limit"),
    ("worker", "docling_item_limit", "character_limit"),
    ("worker", "docling_chunk_limit", "character_limit"),
    ("worker", "docling_response_size_limit", "character_limit"),
    ("worker", "comparison_reply_too_large", "character_limit"),
    ("scope", "comparison_office_receipt_limit", "character_limit"),
    ("render", "comparison_office_markdown_limit", "character_limit"),
    ("scope", "comparison_office_source_limit", "source_limit"),
    ("scope", "comparison_office_projection_limit", "source_limit"),
    ("scope", "comparison_office_picture_input_limit", "source_limit"),
    ("worker", "docling_image_byte_limit", "source_limit"),
    ("worker", "docling_source_size_limit", "source_limit"),
    ("worker", "comparison_worker_signal_9", "unexpected"),
    ("worker", "docling_response_invalid", "docling_failed"),
    ("worker", "comparison_worker_timeout", "docling_timeout"),
    ("scope", "comparison_office_word_table_ownership", "docling_held"),
]


@pytest.mark.parametrize("stage,code,reason", LIMIT_ENDS)
def test_under_the_profile_each_inner_code_of_a_limit_ends_the_file_with_its_reason(runtime, tmp_path, monkeypatch, stage, code, reason):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    path, digest = make_docx(tmp_path)
    earlier_must_not_run(monkeypatch)

    def refuse(*_args):
        raise docling_comparison.ComparisonError(stage, code)

    stub_office(monkeypatch, refuse)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason) == ("failed", reason)
    assert trace.one("UNIT_FAILED")["reason"] == reason and trace.one("UNIT_FAILED")["docling_reason"] == code


def test_a_file_over_its_source_limit_ends_source_limit_whatever_its_kind(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    path, digest = make_docx(tmp_path)
    earlier_must_not_run(monkeypatch)

    def refuse(*_args):
        raise SourceError("source_limit")

    stub_office(monkeypatch, refuse)
    result, _ = converts(path, digest)
    assert (result.outcome, result.reason) == ("failed", "source_limit")


def test_without_the_profile_a_limit_still_falls_back_to_the_earlier_reader(runtime, tmp_path, monkeypatch):
    path, digest = make_docx(tmp_path)
    ran = []

    def earlier(*_args):
        ran.append(True)
        raise RuntimeError("stop here")

    monkeypatch.setattr(door_steps, "_earlier_convert", earlier)

    def refuse(*_args):
        raise docling_comparison.ComparisonError("scope", "comparison_office_pdf_page_limit")

    stub_office(monkeypatch, refuse)
    try:
        converts(path, digest)
    except RuntimeError:
        pass
    assert ran == [True]


# ---- SPEC-337: a Word file with the pinned Docling worker (skipped without it; the only tests here that start one) ----

import zipfile
from io import BytesIO

import test_docling_holds_a10 as a10
from memory_os.converters import docx_copy

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
RUBY = "<w:p><w:r><w:t xml:space=\"preserve\">Before </w:t></w:r><w:r><w:ruby><w:rubyPr/><w:rt><w:r><w:t>furigana</w:t></w:r></w:rt><w:rubyBase><w:r><w:t>kanjiword</w:t></w:r></w:rubyBase></w:ruby></w:r></w:p>"


def clause(text):
    return f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def word_file(*paragraphs):
    """A small Word file whose clauses are numbered by the file's own list."""
    data = BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                         '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/></Types>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" '
                         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/_rels/document.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r2" '
                         'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/></Relationships>')
        archive.writestr("word/document.xml", f'<w:document {W_NS}><w:body>{"".join(paragraphs)}</w:body></w:document>')
        archive.writestr("word/numbering.xml", f'<w:numbering {W_NS}><w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:start w:val="1"/>'
                         '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num></w:numbering>')
    return data.getvalue()


@pytest.fixture
def real_word(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", a10.PYTHON)
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", a10.TOKENIZER)
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    folder = tmp_path / "docling"
    folder.mkdir(mode=0o700)
    docling_route.configure(folder)

    def convert(data):
        path = tmp_path / "word.docx"
        path.write_bytes(data)
        result, trace = converts(path, hashlib.sha256(data).hexdigest())
        digest = hashlib.sha256(data).hexdigest()
        receipt = folder / f"{digest}.3.json"
        return SimpleNamespace(result=result, trace=trace, note=(result.note or {}).get("markdown", ""),
                               receipt=json.loads(receipt.read_text()) if receipt.is_file() else None,
                               not_run={e["reason"]: e["units"] for e in (result.jobs_not_run or ())})

    return convert


@a10.needs_worker
def test_a_word_file_keeps_its_clauses_numbers_and_order_end_to_end(real_word):
    got = real_word(word_file(clause("Subject zeropoint"), "<w:p><w:r><w:t>Plain between</w:t></w:r></w:p>", clause("Liability zeropoint")))
    body = got.note.split("\n---\n", 1)[-1]
    assert got.result.outcome == "done" and got.not_run == {}
    assert body.index("1. Subject zeropoint") < body.index("Plain between") < body.index("2. Liability zeropoint")
    assert got.trace.one("DOCX_COPY_READ") == {"outcome": "written", "numbers": 2, "unknown": 0, "notes": 0, "missing": 0}


@a10.needs_worker
def test_a_word_file_with_a_word_that_docling_loses_is_partly_read_and_the_receipt_names_the_paragraph(real_word):
    got = real_word(word_file(clause("Alpha zeropoint"), RUBY))
    assert got.not_run == {"text_incomplete": 1} and got.trace.one("DOCX_COPY_READ")["missing"] == 1
    assert got.receipt["office"]["missing_paragraphs"] == [2]


@a10.needs_worker
def test_an_error_while_the_copy_is_written_gives_the_earlier_copy_and_one_text_incomplete(real_word, monkeypatch):
    def broken(*_args):
        raise ValueError("invented")

    monkeypatch.setattr(docx_copy, "word_copy", broken)
    got = real_word(word_file(clause("Alpha zeropoint")))
    assert got.result.outcome == "done" and got.not_run == {"text_incomplete": 1}
    assert got.trace.one("DOCX_COPY_READ")["outcome"] == "as_it_was" and "Alpha zeropoint" in got.note
    assert "1. Alpha" not in got.note


@a10.needs_worker
def test_deleted_words_and_the_instruction_of_a_field_are_not_in_the_note_and_the_result_of_the_field_stands_once(real_word):
    mixed = ('<w:p><w:r><w:t xml:space="preserve">Keep </w:t></w:r><w:del w:id="1"><w:r><w:delText>gonezeta words</w:delText></w:r></w:del>'
             '<w:ins w:id="2"><w:r><w:t xml:space="preserve">insertedomega </w:t></w:r></w:ins><w:r><w:t xml:space="preserve">see </w:t></w:r>'
             '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> REF _RefQuartz \\r </w:instrText></w:r>'
             '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>clause 2.2</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
    got = real_word(word_file(mixed))
    body = got.note.split("\n---\n", 1)[-1]
    assert got.result.outcome == "done" and got.not_run == {}
    assert "gonezeta" not in body and "RefQuartz" not in body and "REF " not in body
    assert body.count("insertedomega") == 1 and body.count("clause 2.2") == 1
