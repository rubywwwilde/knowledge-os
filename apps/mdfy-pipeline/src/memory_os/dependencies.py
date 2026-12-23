"""The register of what a step needs from outside the process, and the worker's own checks of it (SPEC-324, Amendment 1, C1).

One row per dependency: its name, the steps that need it, how to check it. This file is the only place that runs a check, writes
`dependencies.json` and decides that a dependency is down. A finding of a later check (a page model, an embedder) is added as one
more row of `register`: a function that returns a `Dependency`, appended to `ROWS`.

A check goes only to an address the job itself calls, sends no content and makes no model call. It runs outside the worker's lock.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from . import model_endpoint

FILE = "dependencies.json"
DESCRIBE = "describe"
CONVERT = "convert"
CONTAINER = "container_runtime"
DOCLING = "docling_runtime"
READ_PAGES = "model_endpoint_read_pages"
SPEECH_WEIGHTS = "speech_weights"
OFFLINE = "MEMORY_OS_KWIZ_OFFLINE"
HARNESS_JOBS = ("harness_generate", "harness_review")
SANDBOX_DOWN = frozenset({"docker_unavailable", "docker_timeout"})
CONTAINER_CODES = frozenset({"harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable"})


@dataclass(frozen=True)
class Verdict:
    """`up`, `down` (with the code that says why) or `owner` (the dependency answers but its setup is the owner's: a missing image)."""

    state: str
    code: str = "-"


UP = Verdict("up")


@dataclass(frozen=True)
class Dependency:
    name: str
    steps: frozenset[str]                 # the steps whose units need it
    # `step`: one flag holds every waiting unit of the steps; `unit`: the converter holds single units; `pages` and `weights`: the generic
    # hold leaves them alone (SPEC-327): the page model holds no unit, and recordings are held by the Door's own rule for the weights.
    scope: str
    check: Callable[[Callable], Verdict]  # takes the worker's trace function (`importance, block, **facts`)
    active: Callable[[], bool]            # whether the configuration makes the steps need it at all
    uses: Callable[[str, object], bool]   # whether a failed unit of this step (with its result) used it


def _result_codes(result) -> set[str]:
    return {code for code in (getattr(result, "reason", None), getattr(result, "detail", None), getattr(result, "check", None)) if code}


# ---- the rows ------------------------------------------------------------------------------------------------------------------

def _container_check(trace) -> Verdict:
    from . import harness_worker

    try:
        harness_worker.sandbox_rechecked(trace)    # a fresh look: a stale verification must not hide an outage
    except harness_worker.SandboxRefused as refusal:
        return Verdict("down" if refusal.check in SANDBOX_DOWN else "owner", refusal.check)
    return UP


def container_row(configured: bool) -> Dependency:
    def uses(step, result):
        codes = _result_codes(result)
        return step == DESCRIBE and (configured or bool(codes & (CONTAINER_CODES | SANDBOX_DOWN)))

    return Dependency(CONTAINER, frozenset({DESCRIBE}), "step", _container_check, lambda: configured, uses)


def endpoint_row(job: str, base_url: str, opener=None) -> Dependency:
    def check(trace) -> Verdict:
        code = model_endpoint.check(base_url, opener)
        return UP if code is None else Verdict("down", code)

    return Dependency(f"model_endpoint_{job}", frozenset({DESCRIBE}), "step", check, lambda: True,
                      lambda step, result: step == DESCRIBE)


def _docling_check(trace) -> Verdict:
    from .converters import docling_route

    outcome, reason = docling_route.recheck()
    return UP if outcome == "available" else Verdict("down", "docling_unavailable")


def _docling_active() -> bool:
    """The route is set up: a Mac without Docling asks nothing of it."""
    from .converters import docling_route

    return docling_route.runtime()[1] != "not_configured"


def docling_row() -> Dependency:
    return Dependency(DOCLING, frozenset({CONVERT}), "unit", _docling_check, _docling_active,
                      lambda step, result: step == CONVERT and str(getattr(result, "reason", "")).startswith("docling"))


def pages_row(base_url: str, opener=None) -> Dependency:
    """SPEC-327 B2.2: the local page model. While it is down, conversions run and ask nothing; a later reading waits for it."""
    def check(trace) -> Verdict:
        code = model_endpoint.check(base_url, opener)
        return UP if code is None else Verdict("down", code)

    return Dependency(READ_PAGES, frozenset({CONVERT}), "pages", check, lambda: True, lambda step, result: False)


def weights_row(path: str) -> Dependency:
    """SPEC-327 B4, D4: the configured speech weights can be read."""
    from . import model_config

    return Dependency(SPEECH_WEIGHTS, frozenset({CONVERT}), "weights",
                      lambda trace: UP if model_config.weights_readable(path) else Verdict("down", "weights_missing"), lambda: True,
                      lambda step, result: False)


def register(roles, environ=None, opener=None) -> list[Dependency]:
    """The rows for this worker's configuration. The model endpoints are the local recipients of the Harness jobs; a cloud recipient
    has no row (its failures stay reversible), and a private offline run makes no connection of any kind."""
    environ = os.environ if environ is None else environ
    effective = getattr(roles, "effective", None)
    harness = False
    rows: list[Dependency] = []
    if getattr(effective, "jobs", None) is not None and getattr(effective, "providers", None) is not None:
        # The text route is the Harness's whenever the profile variable is present (`model_config.describe_routes`).
        harness = (environ.get("MEMORY_OS_DSH_PROFILE") is not None
                   and all(getattr(effective.jobs.get(name), "state", None) == "configured" for name in HARNESS_JOBS))
    rows.append(container_row(harness))
    if harness and OFFLINE not in environ:
        for name in HARNESS_JOBS:
            provider = effective.providers.get(effective.jobs[name].provider)
            if provider is not None and provider.locality == "local" and provider.http and provider.base_url:
                rows.append(endpoint_row(name, provider.base_url, opener))
    rows.append(docling_row())
    page = getattr(roles, "page_role", None)
    if page is not None and OFFLINE not in environ and roles._page_is_local():
        rows.append(pages_row(page.endpoint, opener))
    whisper = getattr(roles, "whisper", None)
    if whisper and whisper[0] and not getattr(effective, "text_only", False):
        rows.append(weights_row(whisper[0]))
    return rows


# ---- what the Operations view reads --------------------------------------------------------------------------------------------

def record(instance: Path, name: str, state: str, check: str | None = None) -> None:
    """The worker's own last observation of a dependency, with its time, for the Operations view. A read of health never probes.
    Codes only: no address, no path."""
    path = Path(instance) / FILE
    try:
        try:
            rows = json.loads(path.read_text())
        except (OSError, ValueError):
            rows = {}
        rows[name] = {"state": state, "check": check or "-", "observed_at": datetime.now(UTC).isoformat(timespec="seconds")}
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(rows, sort_keys=True))
        os.replace(temporary, path)
    except OSError:
        pass


def prune(instance: Path, names) -> None:
    """At each start: an endpoint row of a job that no longer has a local recipient is no longer observed, so its last answer is not
    kept to be shown as if it were current. Rows of the register stay."""
    path = Path(instance) / FILE
    try:
        rows = json.loads(path.read_text())
        kept = {name: row for name, row in rows.items() if not name.startswith("model_endpoint_") or name in set(names)}
        if kept != rows:
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_text(json.dumps(kept, sort_keys=True))
            os.replace(temporary, path)
    except (OSError, ValueError, AttributeError):
        pass
