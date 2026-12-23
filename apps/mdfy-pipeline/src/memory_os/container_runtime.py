"""Whether the container runtime answers, and whether the pinned image is there (SPEC-324, Amendment 1, C1).

The Docker client prints `[]` and exits 1 for `image inspect` both when the daemon cannot be reached and when the image is absent, so
its output cannot tell the two apart. The daemon is asked itself: `docker version` with its server version. This file uses the standard
library only. The pipeline's worker and the graph module (which loads this file by path, as it loads `model_config.py`) each give it
their own way to run `docker`, so that both ask the same question the same way.

`run(args)` takes the arguments after `docker` and returns `(exit status, standard output as bytes)`. It may raise
`subprocess.TimeoutExpired` or `OSError`; the functions here turn those into answers.
"""
from __future__ import annotations

import subprocess

SERVER_VERSION = ("version", "--format", "{{.Server.Version}}")

PRESENT = "present"
MISSING = "missing"          # the daemon answered and the image is not there
UNAVAILABLE = "unavailable"  # the daemon does not answer, or the client cannot start
TIMEOUT = "timeout"          # a call outlasted its bound


def daemon_answers(run) -> str:
    """`present` when `docker version` answers with a non-empty server version, else `unavailable` or `timeout`."""
    try:
        status, out = run(list(SERVER_VERSION))
    except subprocess.TimeoutExpired:
        return TIMEOUT
    except OSError:
        return UNAVAILABLE
    return PRESENT if status == 0 and out.strip() else UNAVAILABLE


def image_state(run, image: str, arguments: tuple[str, ...] = ()) -> tuple[str, bytes]:
    """`(state, output of the successful inspect)`: `present`, `missing`, `unavailable` or `timeout`.

    When `image inspect` fails the daemon is asked. No answer: `unavailable` (or `timeout`). An answer: one more inspect, and only
    its failure is `missing`; so a daemon that came back between the two calls is not read as an absent image."""
    command = ["image", "inspect", *arguments, image]
    try:
        status, out = run(command)
        if status == 0:
            return PRESENT, out
    except subprocess.TimeoutExpired:
        return TIMEOUT, b""
    except OSError:
        return UNAVAILABLE, b""
    asked = daemon_answers(run)
    if asked != PRESENT:
        return asked, b""
    try:
        status, out = run(command)
    except subprocess.TimeoutExpired:
        return TIMEOUT, b""
    except OSError:
        return UNAVAILABLE, b""
    return (PRESENT, out) if status == 0 else (MISSING, b"")
