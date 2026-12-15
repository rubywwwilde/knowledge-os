"""Every trace key and failure reason the module can emit is known to the host (SPEC-021, F).

Two collectors guard `tests/fixtures/host_vocabulary.json`: this static scan of the source, and the
session-wide runtime collector in `conftest.py`, which parses every trace line any test emits.
Each may find only listed keys with values in their form; a listed key that nothing finds is allowed.
"""

import ast
import re
from pathlib import Path

import pytest

from host_vocabulary import check_line, load

SOURCE = Path(__file__).resolve().parents[1] / "src" / "memory_os"
TRACE_NAMES = {"trace", "_trace", "_trace_guide", "emit", "_emit", "picture_event", "event"}
# A call of these names an outcome, not a block (`picture_event(event, "refused", ...)`): its keywords are trace keys.
OUTCOME_CALLS = {"picture_event"}
# Names the DOCX converter's own files use for the same things (SPEC-015, AC-14); other files keep their own names.
DOCX_TRACE_NAMES = {"event"}
DOCX_REASON_CALLS = {"DocxRefusal": 0, "refuse": 0}
REASON_CALLS = {"ModelError": 0, "SourceError": 0, "SourceRefusal": 0, "TextConversionError": 0, "PdfReadError": 0,
                "LocalDocumentError": 0,
                "SectionMapError": 0, "Rejection": 0, "_rejected": 0, "DoorError": 1, "StepResult": 1}
# Keys that belong to a call's own signature, not to the trace line.
NOT_FACTS = {"importance", "function", "block", "operation"}
PAIR = re.compile(r"(?<![\w%])([a-z_][a-z0-9_]*)=%[sdr]")


def calls(path):
    return [node for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Call)]


def trace_names(path):
    return TRACE_NAMES | (DOCX_TRACE_NAMES if path.name.startswith("docx") else set())


def reason_calls(path):
    return REASON_CALLS | (DOCX_REASON_CALLS if path.name.startswith("docx") else {})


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
            if name_of(node) in trace_names(path) and (name_of(node) in OUTCOME_CALLS or block_literal(node)):
                for keyword in node.keywords:
                    if keyword.arg is not None and keyword.arg not in NOT_FACTS:
                        found.setdefault(keyword.arg, f"{path.name}:{node.lineno}")
            for arg in node.args[:1]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "[IMP:" in arg.value:
                    for key in PAIR.findall(arg.value):
                        found.setdefault(key, f"{path.name}:{node.lineno}")
    return found


BUILTINS = {"ValueError", "RuntimeError", "TypeError", "KeyError", "IndexError", "AttributeError", "OSError", "Exception",
            "AssertionError", "NotImplementedError", "StopIteration", "RecursionError", "UnicodeError", "LookupError"}
SNAKE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")


# Strings that look like reasons but are names of fields.
NOT_REASONS = {"describe_reason"}


def reasons_in_source(root=SOURCE):
    """Every reason the code can state: literals handed to a failure class, to a stage result or a trace's `reason=`,
    and any snake-case string assigned to a name that says `reason` (a reason passed on through a variable)."""
    found = {}

    def add(value, path, node):
        if isinstance(value, str) and SNAKE.fullmatch(value) and value not in NOT_REASONS:
            found.setdefault(value, f"{path.name}:{node.lineno}")

    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = name_of(node)
                calls_here = reason_calls(path)
                if name in calls_here and len(node.args) > calls_here[name]:
                    arg = node.args[calls_here[name]]
                    if isinstance(arg, ast.Constant):
                        add(arg.value, path, node)
                elif name is not None and name not in BUILTINS and name.endswith(("Error", "Refusal", "Failure")) and node.args:
                    # Any other failure class of the module: its first argument is its stable code.
                    first = node.args[0]
                    if isinstance(first, ast.Constant):
                        add(first.value, path, node)
                if name in trace_names(path) and (name in OUTCOME_CALLS or block_literal(node)):
                    for keyword in node.keywords:
                        if keyword.arg == "reason" and isinstance(keyword.value, ast.Constant):
                            add(keyword.value.value, path, node)
            # A (status, "code") pair, as `refusal = (409, "epoch_not_final")` or a returned refusal.
            if isinstance(node, ast.Tuple) and len(node.elts) == 2 and isinstance(node.elts[0], ast.Constant) \
                    and type(node.elts[0].value) is int and node.elts[0].value >= 100 and isinstance(node.elts[1], ast.Constant):
                add(node.elts[1].value, path, node)
            # A `{"reason": "code"}` value.
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "reason" and isinstance(value, ast.Constant):
                        add(value.value, path, node)
            targets = []
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                targets, value = [node.target], node.value
            for target in targets:
                if isinstance(target, ast.Name) and "reason" in target.id.lower():
                    for part in ast.walk(value):
                        if isinstance(part, ast.Constant):
                            add(part.value, path, part)
    return found


def test_the_vocabulary_names_one_form_per_key_and_the_forms_exist():
    data, forms = load()
    assert set(data["keys"].values()) <= set(forms)
    assert not set(data["reasons"]) & set(data["trace_only_reasons"])
    for entry in data["forms"].values():
        assert re.fullmatch(entry["pattern"], entry["sample"]), entry


def test_the_docling_route_s_name_passes_the_route_form_as_the_host_relays_it():
    """The Docling route names itself `docling-comparison` (`docling_comparison.READER`) on its `UNIT_FAILED` and
    `CONVERT_ROUTE_*` lines; the host relays that one hyphenated `route` (`PipelineProcess.ts`), so the module's
    collector must accept it too, and nothing else outside the code form (T-155)."""
    from memory_os.converters import docling_comparison
    data, forms = load()
    line = (f"[IMP:10][convert][UNIT_FAILED] operation={'0' * 32} stage=runtime route={docling_comparison.READER} "
            "reason=docling_unavailable")
    assert check_line(line, data["keys"], forms) == []
    assert check_line(line.replace("route=docling-comparison", "route=docling-other"), data["keys"], forms) == [
        ("bad_value", "route", "docling-other")]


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


def test_the_scan_sees_a_reason_that_is_passed_on_through_a_variable_or_a_module_failure_class(tmp_path):
    """The blind spot of the first scan: `PdfReadError("x")`, `visual_reason = "y"` and a reason chosen by a conditional."""
    (tmp_path / "pages.py").write_text(
        "class PdfReadError(Exception):\n    pass\n\n"
        "def read(error, calls):\n"
        "    if calls:\n        raise PdfReadError('invalid_page_answer')\n"
        "    visual_reason = 'page_call_limit'\n"
        "    visual_reason = error.args[0] if error.args else 'model_error'\n"
        "    stable_reason = None or 'native_text_repeated'\n"
        "    raise SomethingFailure('model_abstained')\n"
        "    raise ValueError('not_a_reason_at_all')\n"
    )
    found = reasons_in_source(tmp_path)
    assert {"invalid_page_answer", "page_call_limit", "model_error", "native_text_repeated", "model_abstained"} <= set(found)
    assert "not_a_reason_at_all" not in found


def test_every_reason_the_pdf_code_emits_is_listed():
    data, _ = load()
    listed = {*data["reasons"], *data["trace_only_reasons"]}
    for reason in ("model_abstained", "model_output_limit", "invalid_page_answer", "model_error", "native_text_repeated"):
        assert reason in listed and reason in reasons_in_source()


def test_the_scan_sees_reasons_in_rejections_tuples_and_dicts(tmp_path):
    (tmp_path / "more.py").write_text(
        "def a(window):\n"
        "    raise Rejection('model_timeout_x', 0, 'answer', 'timeout')\n"
        "def b():\n"
        "    return _rejected('window_incomplete', 1)\n"
        "def c():\n"
        "    refusal = (409, 'epoch_not_final_x')\n"
        "    return (422, 'step_not_supported_x')\n"
        "def d():\n"
        "    return {'reason': 'budget_spent_x', 'ok': False}\n"
        "pair = (1, 'not_a_status_pair')\n"
    )
    found = reasons_in_source(tmp_path)
    assert {"model_timeout_x", "window_incomplete", "epoch_not_final_x", "step_not_supported_x", "budget_spent_x"} <= set(found)
    assert "not_a_status_pair" not in found


# SPEC-031 (signal amendment, POSIX only): the host reads a worker killed by a signal as `uv run`'s exit status
# 128 + the signal's number, which is exact only while no exit status of the service reaches 128. The statuses are
# read from their sources: the startup refusals, `main` and `serve`, the abort status and the fault setting's exit.

def _branches(node):
    """A conditional expression is both of its branches."""
    if isinstance(node, ast.IfExp):
        return [*_branches(node.body), *_branches(node.orelse)]
    return [node]


def _int(node, constants):
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    return None


# The returns of `main` and `serve` that carry a status computed elsewhere in the same file: a refusal's own status
# (read from the `StartupRefused(...)` calls) and `serve`'s result.
DERIVED = {"refusal.status", "status", "config_check(arguments, operation)"}   # the last one is read below


def _statuses():
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                value = _int(node.value, {})
                if value is not None:
                    constants[node.targets[0].id] = value
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                if ast.unparse(node.args[0] if node.args else node) == "main()":
                    continue  # `sys.exit(main())`: main's returns are read below
                if name in {"os._exit", "sys.exit", "exit", "StartupRefused"} and node.args:
                    for branch in _branches(node.args[0]):
                        found.append((path.name, name, _int(branch, constants), node.lineno))
        if path.name == "cli.py":
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name in {"main", "serve", "migrate", "config_check"}:
                    for inner in ast.walk(node):
                        if isinstance(inner, ast.Return) and inner.value is not None and node.name == "main":
                            if ast.unparse(inner.value) in DERIVED:
                                continue
                            found.append((path.name, "main return", _int(inner.value, constants), inner.lineno))
                    if node.name == "config_check":
                        for inner in ast.walk(node):
                            if isinstance(inner, ast.Return) and inner.value is not None:
                                for branch in _branches(inner.value):
                                    found.append((path.name, "main return", _int(branch, constants), inner.lineno))
                    if node.name == "migrate":
                        for inner in ast.walk(node):
                            if isinstance(inner, ast.Return) and inner.value is not None:
                                found.append((path.name, "migrate return", _int(inner.value, constants), inner.lineno))
                    if node.name == "serve":
                        last = node.body[-1]
                        assert isinstance(last, ast.Return) and isinstance(last.value, ast.IfExp)
                        for branch in (last.value.body, last.value.orelse):
                            found.append((path.name, "serve return", _int(branch, constants), last.lineno))
    return found


def test_every_exit_status_in_the_module_is_a_literal_below_128():
    found = _statuses()
    assert found, "no exit statuses found: the reader lost its sources"
    names = {name for _file, name, _status, _line in found}
    # The sources the amendment names: the startup refusals, main's returns, the abort status, the fault setting's exit.
    assert {"StartupRefused", "main return", "serve return", "migrate return", "os._exit"} <= names
    for file, name, status, line in found:
        assert status is not None, f"{file}:{line} {name} has a status that is not a literal"
        assert 0 <= status < 128, f"{file}:{line} {name} exits with {status}: a status of 128 or more reads as a signal"


def test_the_statuses_are_the_ones_the_spec_lists():
    # The service's own statuses (SPEC-031 C), 6 for a refused model configuration (SPEC-064), plus 77: the status of a picture child the watchdog ended (SPEC-014).
    assert {status for _f, _n, status, _l in _statuses()} <= {0, 1, 2, 3, 4, 5, 6, 70, 77}
def test_the_picture_route_writes_only_listed_keys_forms_and_reasons():
    data, forms = load()
    assert "zero_one_none" in forms and data["keys"]["declared_matches"] == "zero_one_none"
    for key in ("nodes", "edges", "groups", "callouts", "values", "dropped_nodes", "dropped_edges", "dropped_labels",
                "dropped_callouts", "dropped_values", "legend_lines_merged", "number_lines_merged",
                "legend_rows_unmerged", "merge_dropped_claims", "merge_dropped_credits", "readings", "first_picture"):
        assert data["keys"][key] == "counter", key
    assert data["keys"]["fallback"] == "code" and data["keys"]["memory_guard"] == "code"
    assert not set(data["reasons"]) & set(data["trace_only_reasons"])
    assert {"visual_unit_not_authorized", "invalid_mode"} <= set(data["trace_only_reasons"])
    assert {"visual_image_limit", "invalid_page_answer", "model_abstained", "native_text_repeated",
            "model_output_limit", "structure_too_small", "structure_invalid", "model_error"} <= {
        *data["reasons"], *data["trace_only_reasons"]}
    assert "model_describe_unavailable" not in {*data["reasons"], *data["trace_only_reasons"]}


def test_every_picture_outcome_call_is_in_the_scan():
    found = keys_in_source()
    assert {"language", "transcription", "error_class"} <= set(found)
