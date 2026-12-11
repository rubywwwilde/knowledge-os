"""The test setting KOS_GRAPH_FAULT: `exit:after_object:<n>`, `exit:after_value:<n>` or `malformed_first` (SPEC-069's), and
SPEC-074's `malformed_stage:<stage>` (`roots`, `subtypes`, `links`, `backfill`) and `exit:after_fill:<n>`; SPEC-089's `harness_quota` (the first
broker outcome of the Harness route is read as HTTP 402) and `harness_upstream` (every one is read as HTTP 503), neither starting a worker."""

from __future__ import annotations

import os
import re

from kos_graph import log

_STATE = {"spec": None, "objects": 0, "values": 0, "fills": 0, "malformed": set(), "requests": 0, "harness": 0}
_PATTERN = re.compile(r"^(exit:after_object:[1-9][0-9]*|exit:after_value:[1-9][0-9]*|exit:after_fill:[1-9][0-9]*|quota_at:[1-9][0-9]*|harness_quota|harness_upstream|malformed_first|"
                      r"malformed_stage:(roots|subtypes|links|backfill))$")


def valid(spec: str) -> bool:
    return bool(_PATTERN.match(spec))


def arm(spec: str | None) -> None:
    _STATE.update(spec=spec or None, objects=0, values=0, fills=0, malformed=set(), requests=0, harness=0)


def armed() -> str | None:
    return _STATE["spec"]


def _fire(count: int) -> None:
    log.event(10, "cli", "FAULT_FIRED", command=log.command(), fault=_STATE["spec"], count=count,
              reason="test_setting", error_class="-")
    os._exit(70)


def after_object() -> None:
    spec = _STATE["spec"]
    if not spec or not spec.startswith("exit:after_object:"):
        return
    _STATE["objects"] += 1
    if _STATE["objects"] == int(spec.rsplit(":", 1)[1]):
        _fire(_STATE["objects"])


def after_value() -> None:
    spec = _STATE["spec"]
    if not spec or not spec.startswith("exit:after_value:"):
        return
    _STATE["values"] += 1
    if _STATE["values"] == int(spec.rsplit(":", 1)[1]):
        _fire(_STATE["values"])


def new_note_run() -> None:
    """A note run begins: its passes' first real answers count again."""
    _STATE["malformed"] = set()


def malformed_stage(stage: str) -> bool:
    """Whether the first real answer of this pass in the note run is to be counted malformed: `malformed_stage:<stage>`, or
    `malformed_first` on the roots pass of a staged run. Fires once per pass in each note run."""
    spec = _STATE["spec"]
    if not spec or stage in _STATE["malformed"]:
        return False
    if spec == f"malformed_stage:{stage}" or (spec == "malformed_first" and stage == "roots"):
        _STATE["malformed"].add(stage)
        return True
    return False


def quota_due() -> bool:
    """`quota_at:<n>` (SPEC-074 Amendment 3): the n-th model request of the command, real or injected, is not sent and is answered as
    HTTP 429 with the error code `insufficient_quota`. Counts every request, retries included."""
    spec = _STATE["spec"]
    if not spec or not spec.startswith("quota_at:"):
        return False
    _STATE["requests"] += 1
    if _STATE["requests"] == int(spec.rsplit(":", 1)[1]):
        log.event(10, "cli", "FAULT_FIRED", command=log.command(), fault=spec, count=_STATE["requests"], reason="test_setting",
                  error_class="-")
        return True
    return False


def after_fill() -> None:
    """`exit:after_fill:<n>`: the process exits right after the n-th fill run's draft is stored, before its hand-off."""
    spec = _STATE["spec"]
    if not spec or not spec.startswith("exit:after_fill:"):
        return
    _STATE["fills"] += 1
    if _STATE["fills"] == int(spec.rsplit(":", 1)[1]):
        _fire(_STATE["fills"])


def harness_status() -> int | None:
    """SPEC-089: the broker outcome the Harness route reads instead of starting a worker: 402 for the first attempt under `harness_quota`,
    503 for every attempt under `harness_upstream`, else None."""
    spec = _STATE["spec"]
    if spec not in ("harness_quota", "harness_upstream"):
        return None
    if spec == "harness_quota" and _STATE["harness"] >= 1:
        return None
    _STATE["harness"] += 1
    log.event(10, "cli", "FAULT_FIRED", command=log.command(), fault=spec, count=_STATE["harness"], reason="test_setting", error_class="-")
    return 402 if spec == "harness_quota" else 503
