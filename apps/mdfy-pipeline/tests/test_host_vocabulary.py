"""Every trace key and failure reason the module can emit is known to the host (SPEC-021, F).

Two collectors guard `tests/fixtures/host_vocabulary.json`: this static scan of the source, and the
session-wide runtime collector in `conftest.py`, which parses every trace line any test emits.
Each may find only listed keys with values in their form; a listed key that nothing finds is allowed.
"""

import ast
import re
from pathlib import Path

import pytest

from host_vocabulary import load

SOURCE = Path(__file__).resolve().parents[1] / "src" / "memory_os"
TRACE_NAMES = {"trace", "_trace", "_trace_guide", "emit", "_emit"}
REASON_CALLS = {"ModelError": 0, "SourceError": 0, "SourceRefusal": 0, "TextConversionError": 0,
                "DoorError": 1, "StepResult": 1}
# Keys that belong to a call's own signature, not to the trace line.
NOT_FACTS = {"importance", "function", "block", "operation"}
PAIR = re.compile(r"(?<![\w%])([a-z_][a-z0-9_]*)=%[sdr]")


def calls(path):
    return [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Call)]


def name_of(node):
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None


def block_literal(node):
    return any(isinstance(arg, ast.Constant) and isinstance(arg.value, str) and re.fullmatch(r"[A-Z][A-Z_0-9]+", arg.value)
               for arg in node.args)


def keys_in_source():
    """Literal keyword arguments of trace calls, and `key=%s` pairs of `[IMP:…]` format strings."""
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        for node in calls(path):
            if name_of(node) in TRACE_NAMES and block_literal(node):
                for keyword in node.keywords:
                    if keyword.arg is not None and keyword.arg not in NOT_FACTS:
                        found.setdefault(keyword.arg, f"{path.name}:{node.lineno}")
            for arg in node.args[:1]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "[IMP:" in arg.value:
                    for key in PAIR.findall(arg.value):
                        found.setdefault(key, f"{path.name}:{node.lineno}")
    return found


def reasons_in_source():
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        for node in calls(path):
            name = name_of(node)
            if name in REASON_CALLS and len(node.args) > REASON_CALLS[name]:
                arg = node.args[REASON_CALLS[name]]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.setdefault(arg.value, f"{path.name}:{node.lineno}")
            if name in TRACE_NAMES and block_literal(node):
                for keyword in node.keywords:
                    if keyword.arg == "reason" and isinstance(keyword.value, ast.Constant) \
                            and isinstance(keyword.value.value, str):
                        found.setdefault(keyword.value.value, f"{path.name}:{node.lineno}")
    return found


def test_the_vocabulary_names_one_form_per_key_and_the_forms_exist():
    data, forms = load()
    assert set(data["keys"].values()) <= set(forms)
    assert not set(data["reasons"]) & set(data["trace_only_reasons"])
    for entry in data["forms"].values():
        assert re.fullmatch(entry["pattern"], entry["sample"]), entry


def test_the_static_scan_finds_only_listed_trace_keys():
    data, _ = load()
    found = keys_in_source()
    assert len(found) > 100, "the scan should see the module's trace calls"
    assert {key: where for key, where in found.items() if key not in data["keys"]} == {}


def test_the_static_scan_finds_only_listed_reasons():
    data, _ = load()
    allowed = {*data["reasons"], *data["trace_only_reasons"]}
    found = reasons_in_source()
    assert len(found) > 40
    assert {reason: where for reason, where in found.items() if reason not in allowed} == {}


@pytest.mark.parametrize("key", ["raw_bytes", "frontmatter_unclosed", "mode", "role", "recipient", "key_sent"])
def test_keys_added_for_the_host_are_listed(key):
    assert key in load()[0]["keys"]
