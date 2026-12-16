"""SPEC-096 Amendment (c), D1 and AC-16: a worker's exit has a visible, content-free cause. A scripted worker (the carrier and broker lines
`AttemptState` reads), the runtime's `exit.py` run on invented lines, and the route's `HARNESS_PASS_ENDED` line. No network, no key."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from harness_support import events
from test_amendment4 import CIDS
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import DIGEST, Steps, b64, broker_rows, part, reviewed, worker  # noqa: F401
from extraction_support import obj  # noqa: F401
from harness_support import items

from kos_graph.harness import runner
from kos_graph.harness.runner import AttemptState

SESSION = "session-" + "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
NOTE_SENTENCE = "Beatrix Quillfeather signed the harbour lease on a Tuesday afternoon"      # invented note text

LINES = {                                                 # `dsh: <CODE>: <message>` as the pinned image writes it, each with an invented message
    "output_limit": "error: reply stopped at the output token limit",          # a free-text form (the fallback patterns)
    "context_limit": "dsh: CONTEXT_WINDOW_EXCEEDED: invented words about a window",
    "provider_http": "dsh: SERVER: upstream",
    "network": "dsh: TRANSPORT: invented transport words",
    "timeout": "dsh: TIMEOUT: invented idle words",
    "interrupted": "dsh: ABORTED: invented abort words",
    "config": "error: unknown option --frobnicate",
    "other": NOTE_SENTENCE,
}
MORE = {"dsh: RATE_LIMIT: requests": "provider_http", "dsh: QUOTA: upstream": "provider_http", "dsh: AUTH: model": "provider_http",
        "dsh: INVALID_REQUEST: size": "provider_http", "dsh: HTTP_418: invented": "provider_http", "dsh: STREAM_CLOSED: invented": "network",
        "dsh: MALFORMED_RESPONSE: invented": "other",
        "dsh: UNKNOWN_MODEL: invented": "config", "dsh: INVALID_MODEL_NAME: invented": "config", "dsh: NO_ADAPTER: invented": "config",
        "dsh: UNSUPPORTED_REASONING_EFFORT: invented": "config"}


def exit_row(tmp_path, status, stage, text):
    """What the runtime's `exit.py` prints after a worker whose standard error ended with `text` (None: no file)."""
    source = runner.EXIT.replace("/work/dsh/worker-stderr", str(tmp_path / "worker-stderr"))
    script = tmp_path / "exit.py"
    script.write_text(source)
    target = tmp_path / "worker-stderr"
    if text is not None:
        target.write_text(("earlier line\n" if text else "") + text + "\n\n")
    done = subprocess.run([sys.executable, str(script), str(status), stage], capture_output=True, text=True, timeout=20)
    assert done.returncode == 0 and not target.exists()                        # the file is deleted either way
    return json.loads(done.stdout), done.stdout


def after(rows, *, returncode=1, final=None):
    state = AttemptState(DIGEST)
    state.receive_worker({"type": "session", "sessionId": SESSION})
    if final is not None:
        state.receive_worker({"type": "final", "sessionId": SESSION, "reason": {"kind": final}})
    for row in rows:
        state.receive_worker(row)
    return state.result(returncode=returncode, seconds=1.0)


def test_i_dsh_exits_1_after_a_failed_final_and_an_output_limit_line():
    row, _ = exit_row(Path(__import__("tempfile").mkdtemp()), 1, "dsh", LINES["output_limit"])
    result = after([row], final="max_output")
    assert (result.exit_status, result.exit_stage, result.final_kind, result.stderr_cause) == (1, "dsh", "max_output", "output_limit")


def test_i_a_cut_turn_ends_with_the_hyphenated_kind_max_tokens_and_an_empty_stderr(tmp_path):
    row, _ = exit_row(tmp_path, 1, "dsh", "")
    result = after([row], final="max-tokens")
    assert (result.final_kind, result.stderr_cause, result.exit_stage) == ("max-tokens", "empty", "dsh")


def test_ii_a_sentence_of_the_note_is_other_and_is_kept_nowhere(tmp_path):
    row, printed = exit_row(tmp_path, 1, "dsh", NOTE_SENTENCE)
    result = after([row], final="failed")
    assert result.stderr_cause == "other" and NOTE_SENTENCE not in printed and NOTE_SENTENCE not in repr(result)
    assert not [p for p in tmp_path.iterdir() if NOTE_SENTENCE in p.read_text()]


def test_iii_a_setup_failure_before_dsh_gives_stage_setup_and_final_kind_none(tmp_path):
    row, _ = exit_row(tmp_path, 1, "setup", None)
    state = AttemptState(DIGEST)
    state.receive_worker(row)
    result = state.result(returncode=1)
    assert (result.exit_stage, result.final_kind, result.stderr_cause, result.exit_status) == ("setup", "none", "empty", 1)      # no file: nothing was written


def test_iv_a_container_killed_from_outside_whose_client_exits_by_itself_gives_no_row_stage_dash_unread_and_the_clients_code():
    """Rewritten for Amendment (e), AC-19 (iv): the client's own code is logged only when it exited by itself; a host stop logs `-`."""
    result = after([], returncode=137)
    assert (result.exit_stage, result.stderr_cause, result.exit_status) == ("-", "unread", 137)
    assert after([], returncode=-9).exit_status == 137                         # unsigned: 128 + the signal's number
    state = AttemptState(DIGEST)
    assert state.result(returncode=1, exited=False).exit_status is None        # the host removed the container: the placeholder 1 is not logged


def test_v_the_first_row_counts_alone_and_an_out_of_list_value_leaves_the_values_unread():
    good = {"carrier_exit": {"status": 1, "stage": "dsh", "cause": "network"}}
    other = {"carrier_exit": {"status": 2, "stage": "export", "cause": "timeout"}}
    bad = {"carrier_exit": {"status": 1, "stage": "dsh", "cause": "my own cause"}}
    first = after([good, other, bad])
    assert (first.exit_stage, first.stderr_cause) == ("dsh", "network")
    unread = after([bad, good])
    assert (unread.exit_stage, unread.stderr_cause) == ("-", "unread")
    for wrong in ({"status": True, "stage": "dsh", "cause": "other"}, {"status": 1, "stage": "dsh"}, {"status": 300, "stage": "dsh", "cause": "other"},
                  {"status": 1, "stage": "dsh", "cause": "other", "text": "x"}, "text"):
        assert after([{"carrier_exit": wrong}]).stderr_cause == "unread"


def test_vi_status_0_gives_exit_status_0_cause_none_and_final_kind_completed(tmp_path):
    row, _ = exit_row(tmp_path, 0, "export", LINES["network"])                  # a line is not read into a cause when the status is 0
    result = after([row], returncode=0, final="completed")
    assert (result.exit_status, result.stderr_cause, result.final_kind, result.exit_stage) == (0, "none", "completed", "export")


@pytest.mark.parametrize("cause", sorted(LINES))
def test_vii_one_invented_line_per_code_of_the_closed_list(tmp_path, cause):
    row, _ = exit_row(tmp_path, 1, "dsh", LINES[cause])
    assert row["carrier_exit"] == {"status": 1, "stage": "dsh", "cause": cause} and cause in runner.EXIT_CAUSES


def test_vii_no_line_is_empty_and_only_the_last_4096_bytes_are_read(tmp_path):
    assert exit_row(tmp_path, 1, "dsh", "")[0]["carrier_exit"]["cause"] == "empty"
    source = runner.EXIT.replace("/work/dsh/worker-stderr", str(tmp_path / "e"))
    (tmp_path / "x.py").write_text(source)
    (tmp_path / "e").write_text(LINES["network"] + "\n" + "q" * 5000 + "\n")
    out = subprocess.run([sys.executable, str(tmp_path / "x.py"), "1", "dsh"], capture_output=True, text=True, timeout=20).stdout
    assert json.loads(out)["carrier_exit"]["cause"] == "other"


@pytest.mark.parametrize("line", sorted(MORE))
def test_vii_the_other_real_forms_of_dsh_map_by_their_code_token(tmp_path, line):
    assert exit_row(tmp_path, 1, "dsh", line)[0]["carrier_exit"]["cause"] == MORE[line]


def test_vii_final_kind_outside_its_pattern_is_other():
    for kind, want in (("max_output", "max_output"), ("max-tokens", "max-tokens"), ("-x", "other"), ("Failed", "other"), ("a" * 33, "other"), ("_x", "other"), ("a b", "other")):
        assert after([], final=kind).final_kind == want


def test_vii_the_worker_script_runs_exit_py_on_every_exit_and_keeps_its_stderr_in_a_private_file():
    text = runner.WORKER
    assert text.index("trap ") < text.index("mkdir -m 700 /work/dsh") and 'exit.py "$code" "$stage"' in text
    assert "stage=dsh" in text and "stage=export" in text and "2>>/work/dsh/worker-stderr" in text and "umask 077" in text
    assert text.rstrip().endswith('exit "$status"') and ".rt/exit.py" in runner.archive({}) .decode("latin-1")


def test_viii_the_pass_line_carries_the_four_fields_and_the_reasons_are_as_before(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: worker([part(1, 40), part(41, 40)], [3000, 16384], returncode=1), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    first = events(err, "HARNESS_PASS_ENDED")[0]
    assert (first["exit_status"], first["exit_stage"], first["final_kind"], first["stderr_cause"]) == ("1", "-", "none", "unread")
    assert (first["pass"], first["outcome"], first["reason"], first["cut"]) == ("1", "described", "-", "1")


def test_r5_1_a_failed_dsh_traps_with_stage_dsh_and_the_script_keeps_its_status(tmp_path):
    """The WORKER's own shell logic, run with a stubbed `dsh` and runtime files on temporary paths."""
    for status, want in ((0, "export"), (3, "dsh")):
        root = tmp_path / f"w{status}"
        rt = root / "work" / "inputs" / ".rt"
        rt.mkdir(parents=True)
        (root / "bin").mkdir()
        (rt / "bridge.py").write_text(f"import time\nopen({str(root / 'work' / 'bridge-ready')!r}, 'x').close()\ntime.sleep(30)\n")
        (rt / "export.py").write_text("")
        (rt / "exit.py").write_text(runner.EXIT.replace("/work/dsh/worker-stderr", str(root / "work" / "dsh" / "worker-stderr")))
        stub = root / "bin" / "dsh"
        stub.write_text(f"#!/bin/sh\necho 'dsh: SERVER: upstream' >&2\nexit {status}\n")
        stub.chmod(0o755)
        script = re.sub(r"/work(?=[/ ])", str(root / "work"), runner.WORKER)
        done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=30,
                              env={"PATH": f"{root / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin", "KOS_WORKER_SECONDS": "30"})
        row = json.loads(done.stdout.strip().splitlines()[-1])["carrier_exit"]
        assert done.returncode == status and row["status"] == status and row["stage"] == want, (done.stdout, done.stderr)
        assert row["cause"] == ("none" if status == 0 else "provider_http")
