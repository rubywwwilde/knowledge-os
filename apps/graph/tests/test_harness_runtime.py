"""SPEC-089: the pins against the pipeline's Enrich runtime (when a tree is named), and the two container probes (when Docker and the image exist)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from kos_graph.harness import broker, pins, probe, runner

ENRICH = os.environ.get("KOS_GRAPH_ENRICH_RUNTIME") or (
    Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "src" / "memory_os"
)


def load(path):
    """The module-level literal constants of a file, read without importing it (the Enrich files use relative imports)."""
    import ast
    found = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = eval(compile(ast.Expression(node.value), "constant", "eval"), {"__builtins__": {}}, dict(found))
            except Exception:
                pass
    return type("Constants", (), found)


PART_D = ("PASSES_REQUEST_MAX_BYTES", "PASSES_MAX_REQUESTS", "CONTEXT_REFUSAL", "CONTEXT_WORDS")      # SPEC-095's part D: both sides name them alike


def check_amendment_f(other_broker, other_worker):
    """SPEC-096 Amendment (f), f5: what the graph's runtime shares with an Enrich tree, by name and value. Raises `AssertionError` on a difference.
    Returns the reason the part-D group was skipped (the tree defines none of its four names), or None when it ran."""
    assert broker.MAX_STREAM == other_broker.MAX_STREAM                           # always: both Enrich trees have it
    present = [name for name in PART_D if hasattr(other_broker, name)]
    skipped = None
    if not present:
        skipped = "Enrich's part D not built"
    else:
        missing = sorted(set(PART_D) - set(present))
        assert not missing, f"Enrich's broker defines {present} but not {missing}: a rename on one side must not turn the check off"
        assert (broker.PASSES_REQUEST_MAX_BYTES, broker.PASSES_MAX_REQUESTS, broker.CONTEXT_REFUSAL, broker.CONTEXT_WORDS) == (
            other_broker.PASSES_REQUEST_MAX_BYTES, other_broker.PASSES_MAX_REQUESTS, other_broker.CONTEXT_REFUSAL, other_broker.CONTEXT_WORDS)
    if hasattr(other_worker, "PASSES_MAX_STEPS"):
        assert runner.MAX_PASS_LINES == other_worker.PASSES_MAX_STEPS
    if hasattr(other_broker, "PASSES_MAX_MESSAGES"):
        assert broker.PASSES_MAX_MESSAGES == other_broker.PASSES_MAX_MESSAGES
    return skipped


def test_the_graphs_own_pins_of_amendment_f():
    assert (broker.PASSES_REQUEST_MAX_BYTES, broker.PASSES_MAX_REQUESTS, broker.PASSES_MAX_MESSAGES, broker.MAX_STREAM, runner.MAX_PASS_LINES) == (
        16 * 1024 * 1024, 4000, 8002, 4 * 1024 * 1024, 40_000)
    assert (broker.CONTEXT_REFUSAL, broker.CONTEXT_WORDS) == ("context_length_exceeded",
                                                              ("context_length_exceeded", "context length", "context window", "context_length"))
    assert (pins.REQUEST_MAX_BYTES, pins.PASS_REQUESTS, pins.BUNDLE_MAX_BYTES, pins.NOTE_USD) == (16 * 1024 * 1024, 4000, 24 * 1024 * 1024, 0.50)


@pytest.mark.skipif(not ENRICH or not (Path(ENRICH or ".") / "harness_broker.py").exists(), reason="no Enrich runtime named")
def test_amendment_f_pins_equal_the_enrich_runtime_s_where_it_has_them():
    reason = check_amendment_f(load(Path(ENRICH) / "harness_broker.py"), load(Path(ENRICH) / "harness_worker.py"))
    if reason:
        pytest.skip(reason)


@pytest.mark.skipif(not ENRICH or not (Path(ENRICH or ".") / "harness_broker.py").exists(), reason="no Enrich runtime named")
def test_the_part_d_group_is_skipped_when_none_of_its_names_is_defined_and_fails_when_only_some_are(tmp_path):
    import re
    text = (Path(ENRICH) / "harness_broker.py").read_text()
    if not all(re.search(rf"^{name} =", text, re.M) for name in PART_D):
        pytest.skip("Enrich's part D not built")
    worker = load(Path(ENRICH) / "harness_worker.py")
    everything = tmp_path / "none.py"
    everything.write_text(re.sub(rf"\b({'|'.join(PART_D)})\b", r"\1_RENAMED", text))
    assert check_amendment_f(load(everything), worker) == "Enrich's part D not built"
    one = tmp_path / "one.py"
    one.write_text(re.sub(r"\bCONTEXT_WORDS\b", "CONTEXT_WORDS_RENAMED", text))           # a rename on one side: the test fails
    with pytest.raises(AssertionError, match="CONTEXT_WORDS"):
        check_amendment_f(load(one), worker)
    changed = tmp_path / "changed.py"
    changed.write_text(text.replace("PASSES_MAX_REQUESTS = 4000", "PASSES_MAX_REQUESTS = 4001"))
    with pytest.raises(AssertionError):
        check_amendment_f(load(changed), worker)


@pytest.mark.skipif(not ENRICH or not (Path(ENRICH or ".") / "harness_broker.py").exists(), reason="no Enrich runtime named")
def test_the_pins_equal_the_enrich_runtime_s():
    other_broker, other_worker = load(Path(ENRICH) / "harness_broker.py"), load(Path(ENRICH) / "harness_worker.py")
    assert pins.IMAGE == other_worker.IMAGE
    assert broker.MODEL == other_broker.MODEL == pins.MODEL
    assert broker.PROVIDER == other_broker.PROVIDER
    # Both brokers stream replies. Older Enrich trees also declared a non-streaming bound.
    assert (broker.MAX_BYTES, broker.MAX_OUTPUT, broker.MAX_STREAM, broker.PROVIDERS, broker.MAX_IO_SECONDS) == (
        other_broker.MAX_BYTES, other_broker.MAX_OUTPUT, other_broker.MAX_STREAM, other_broker.PROVIDERS, other_broker.MAX_IO_SECONDS)
    if hasattr(other_broker, "MAX_RESPONSE"):
        assert broker.MAX_RESPONSE == other_broker.MAX_RESPONSE
    # SPEC-096 sets a pass at 600 s (`pins.PASS_SECONDS`); Enrich's worker bounds an attempt by its own `MAX_ATTEMPT_SECONDS`, which the
    # graph's pass no longer equals (reported in the build notes). The graph runs its own worker script, so no equality is asserted.
    assert pins.PASS_SECONDS == 600


def test_the_broker_file_is_stdlib_only_and_its_digest_is_in_the_runtime_pin():
    import ast
    names = {n.names[0].name.split(".")[0] if isinstance(n, ast.Import) else (n.module or "").split(".")[0]
             for n in ast.walk(ast.parse(Path(broker.__file__).read_text())) if isinstance(n, (ast.Import, ast.ImportFrom))}
    assert names and not names & {"kos_graph", "memory_os", "requests", "httpx"}
    assert len(pins.broker_sha256()) == 64


def docker_ready():
    """Docker answers and the pinned image is here, by the runner's own check (T-389: a refused connection is asked again, so a momentary
    refusal does not skip the live tests)."""
    if not shutil.which("docker"):
        return False
    try:
        runner.check_runtime()
    except runner.InfraError:
        return False
    return True


docker = pytest.mark.skipif(not docker_ready(), reason="no Docker or the pinned image is absent")


@docker
def test_the_workflow_tool_runs_in_the_worker_as_launched_with_a_stub_broker():
    result = probe.workflow_check()
    assert result["ok"] and result["tool_called"] and result["tool_result_status"] == "completed"


@docker
def test_the_worker_is_sealed_and_its_only_way_out_is_the_broker():
    result = probe.seal_check()
    assert result["ok"], result
    assert result["forwarded_requests"] == 0 and not result["worker"]["canary_in_env"]
