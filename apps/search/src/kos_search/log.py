"""The child's log: one event per line on stderr, in the pipeline's text form.

`YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value key=value`. Values hold counts, identifiers, reason codes and
booleans, never a query, note text, a file name, a path or an error's message (SPEC-063, "Log").
"""

from __future__ import annotations

import re
import sys
import threading
import time
import uuid

_LOCK = threading.Lock()
_BAD = re.compile(r"[\s=]+")
_OPERATION = re.compile(r"[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def new_operation_id() -> str:
    return str(uuid.uuid4())


def clean_operation_id(value: str | None) -> str:
    """The server's operation ID when it has the accepted form, else a new one."""
    if value and _OPERATION.fullmatch(value):
        return value
    return new_operation_id()


def _value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "none"
    if isinstance(value, float):
        return f"{value:.3f}"
    text = _BAD.sub("_", str(value))
    return text or "none"


def event(importance: int, function: str, block: str, **fields) -> None:
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f",{int(now * 1000) % 1000:03d}"
    body = " ".join(f"{key}={_value(value)}" for key, value in fields.items())
    line = f"{stamp} [IMP:{importance}][{function}][{block}]" + (f" {body}" if body else "")
    with _LOCK:
        try:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
        except Exception:
            # A detached pipe or failed collector must not replay an operation.
            pass
