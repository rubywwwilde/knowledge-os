"""`memory-os serve` ends when its host is gone: with MEMORY_OS_EXIT_WITH_HOST=1 the close of its stdin is a stop."""

import json
import select
import signal
import subprocess
import sys

from service_env import clean_environment

TOKEN = "fictional-test-token-01234567890123"


def start(instance, **extra):
    process = subprocess.Popen(
        [sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance", str(instance)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN, **extra))
    assert select.select([process.stdout], [], [], 10)[0], "service did not report startup"
    assert json.loads(process.stdout.readline())["ready"] is True
    return process


def test_stdin_close_stops_the_service_and_frees_the_lock(tmp_path):
    process = start(tmp_path, MEMORY_OS_EXIT_WITH_HOST="1")
    try:
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        assert "HOST_GONE" in process.stderr.read()
        # The instance lock is free: a second service on the same instance starts.
        second = start(tmp_path, MEMORY_OS_EXIT_WITH_HOST="1")
        second.stdin.close()
        assert second.wait(timeout=10) == 0
        second.stdout.close(), second.stderr.close()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close(), process.stderr.close()


def test_without_the_variable_a_closed_stdin_does_not_stop_it(tmp_path):
    process = start(tmp_path)
    try:
        process.stdin.close()
        try:
            process.wait(timeout=2)
            raise AssertionError("the service stopped without the variable")
        except subprocess.TimeoutExpired:
            pass
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 0
        assert "HOST_GONE" not in process.stderr.read()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close(), process.stderr.close()
