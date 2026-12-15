"""`kos-search serve` ends when its host is gone: with KOS_SEARCH_EXIT_WITH_HOST=1 the close of its stdin is a stop."""

from __future__ import annotations

import json
import os
import signal
import subprocess

import pytest

from support import COMMAND, TOKEN


def start(index_dir, tmp_path, **extra):
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONDONTWRITEBYTECODE": "1", "KOS_SEARCH_TOKEN": TOKEN, **extra}
    err = open(tmp_path / "err.txt", "ab")
    process = subprocess.Popen([*COMMAND, "serve", "--index", str(index_dir), "--port", "0"], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=err, env=env, text=True)
    assert json.loads(process.stdout.readline())["ready"] is True
    return process, err


def stderr(tmp_path) -> str:
    return (tmp_path / "err.txt").read_text()


def test_stdin_close_stops_the_service_and_frees_the_index(tmp_path):
    index = tmp_path / "index"
    process, err = start(index, tmp_path, KOS_SEARCH_EXIT_WITH_HOST="1")
    try:
        process.stdin.close()
        assert process.wait(10) == 0
        assert "HOST_GONE" in stderr(tmp_path)
        second, err2 = start(index, tmp_path, KOS_SEARCH_EXIT_WITH_HOST="1")
        second.stdin.close()
        assert second.wait(10) == 0
        err2.close()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        err.close()


def test_without_the_variable_a_closed_stdin_does_not_stop_it(tmp_path):
    process, err = start(tmp_path / "index", tmp_path)
    try:
        process.stdin.close()
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(2)
        process.send_signal(signal.SIGTERM)
        assert process.wait(10) == 0
        assert "HOST_GONE" not in stderr(tmp_path)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        err.close()


def test_a_stop_while_the_host_keeps_stdin_open_exits_cleanly(tmp_path):
    # T-153: the host stops the service with SIGTERM while its pipe on stdin is still open. The watch of stdin must not
    # hold the interpreter's stdin lock at shutdown, or Python aborts ("could not acquire lock ... at interpreter
    # shutdown"), status -6 (134 in a shell), and macOS writes a crash report.
    for _ in range(3):
        process, err = start(tmp_path / "index", tmp_path, KOS_SEARCH_EXIT_WITH_HOST="1")
        try:
            process.send_signal(signal.SIGTERM)
            assert process.wait(10) == 0, stderr(tmp_path)[-400:]
            assert "Fatal Python error" not in stderr(tmp_path)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdin.close(), process.stdout.close()
            err.close()
