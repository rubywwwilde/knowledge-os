"""The log: one event per line on stderr, `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value`.

Every event carries `run_id`. Values are counts, identifiers and reason codes; no caller names, texts or paths are passed in.
"""

from __future__ import annotations

import hashlib
import re
import sys
import threading
import time
import uuid

_LOCK = threading.Lock()
_BAD = re.compile(r"[\s=]+")
_STATE = {"run_id": "-", "level": 4, "command": "-", "operation_id": None, "run": None}


def setup(run_id: str, level: int = 4, command: str = "-", operation_id: str | None = None) -> None:
    _STATE.update(run_id=run_id, level=level, command=command, operation_id=operation_id)


def set_run(run: str | None) -> None:
    """The note run that every event carries while `enter_batches` works for it (SPEC-069)."""
    _STATE["run"] = run


def run_id() -> str:
    return _STATE["run_id"]


def command() -> str:
    return _STATE["command"]


def _value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "none"
    if isinstance(value, float):
        return f"{value:.3f}"
    if isinstance(value, dict):
        value = ",".join(f"{k}:{v}" for k, v in value.items())
    elif isinstance(value, (list, tuple)):
        value = ",".join(str(v) for v in value)
    text = _BAD.sub("_", str(value))
    return text or "none"


def event(importance: int, function: str, block: str, **fields) -> None:
    if importance < _STATE["level"]:
        return
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f",{int(now * 1000) % 1000:03d}"
    head = {"run_id": _STATE["run_id"]}
    if _STATE["operation_id"]:
        head["operation_id"] = _STATE["operation_id"]
    if _STATE["run"] and "run" not in fields:
        head["run"] = _STATE["run"]
    head.update(fields)
    body = " ".join(f"{k}={_value(v)}" for k, v in head.items())
    line = f"{stamp} [IMP:{importance}][{function}][{block}] {body}"
    with _LOCK:
        try:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            pass


def assertion_identity(key: str | None) -> dict:
    """The search service joins facts on a digest of the entire stored key."""
    return {"assertion_sha256": hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()} if key else {}


def holder(value: str | None) -> str:
    """A Lake UUID or a digest for a nonstandard identifier. Never log a file key."""
    if not isinstance(value, str) or not value:
        return "-"
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def short(key: str | None) -> str:
    """An assertion's key as logged: its first 16 hex digits."""
    if not key:
        return "-"
    return key.split(":", 1)[-1][:16]
