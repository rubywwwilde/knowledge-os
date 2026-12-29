"""SPEC-324, Amendment 1, test 13: every failure code the pipeline can produce has a class in the one table."""
import re
from pathlib import Path

from memory_os import door_health, failure_classes

SOURCE = Path(failure_classes.__file__).parent
PATTERNS = (
    re.compile(r'StepResult\(\s*"(?:failed|skipped|unsupported)",\s*"([a-z][a-z0-9_]+)"'),
    re.compile(r'HarnessFailure\(\s*"([a-z][a-z0-9_]+)"'),
)
# What a step may end on that is a state of the item, not a failure of work: described in the class table's own words.
NOT_CODES = frozenset({"described", "reused", "converted", "done", "model_not_configured"})   # the last takes its class from its check


def produced():
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        text = path.read_text()
        for pattern in PATTERNS:
            for match in pattern.finditer(text):
                found.setdefault(match.group(1), path.name)
    return found


def test_13_every_code_the_pipeline_produces_has_a_class():
    known = {code for codes in failure_classes.TABLE.values() for code in codes}
    # A code built from a prefix (`docling_` and a reason) is checked for each reason the source names.
    built = {"docling_" + reason for reason in ("held", "failed", "timeout", "unavailable")}
    missing = {code: where for code, where in {**produced(), **dict.fromkeys(built, "door_steps.py")}.items()
               if code not in known and code not in NOT_CODES and not code.endswith("_")}
    # A code that the table does not name is permanent by rule; this test makes that a decision, not an omission.
    assert not missing, missing


def test_13_the_status_shows_every_class_code_as_it_is():
    for codes in failure_classes.TABLE.values():
        assert codes <= door_health._ERRORS
    assert {"image_missing", "docker_unavailable"} <= door_health._ERRORS


GRAPH = SOURCE.parents[2] / "graph" / "src" / "kos_graph"
SERVER = SOURCE.parents[2] / "server" / "src"
GRAPH_PATTERNS = (
    re.compile(r'InfraError\(\s*"([a-z][a-z0-9_]+)"'),
    re.compile(r'"stopped":\s*"([a-z][a-z0-9_]+)"'),
    re.compile(r'\.skip = "([a-z][a-z0-9_]+)"'),
)


def test_13_every_code_the_graph_can_produce_has_a_class():
    """The graph's stops and skips, from its own source and from the sets the server reads them through."""
    known = {code for codes in failure_classes.TABLE.values() for code in codes} | {"model_not_configured"}
    found = {}
    for path in sorted(GRAPH.rglob("*.py")):
        for pattern in GRAPH_PATTERNS:
            for match in pattern.finditer(path.read_text()):
                found.setdefault(match.group(1), path.name)
    text = (SERVER / "GraphProcessResult.ts").read_text()
    for name in ("skipCodes", "stops", "failures"):
        block = re.search(rf"const {name} = new Set\(\[(.*?)\]\)", text, re.S).group(1)
        for code in re.findall(r'"([a-z][a-z0-9_]+)"', block):
            found.setdefault(code, "GraphProcessResult.ts")
    # A skip that only says the note is not ready, or that the file is not in a watched folder now, is no failure: the table need not
    # class what the run never reports as one.
    quiet = {"not_final", "not_enriched", "no_note", "not_watched", "reader_not_supported", "source_content_mismatch", "transcripts_not_allowed"}
    missing = {code: where for code, where in found.items() if code not in known and code not in quiet}
    assert not missing, missing
