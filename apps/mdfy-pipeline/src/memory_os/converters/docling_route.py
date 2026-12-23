"""The routing decision of the Docling default route (SPEC-090).

Standard library only at import time. Docling converts a new file of a switched kind unless a reason keeps the
earlier reader: the kind is not switched, the Docling runtime is unavailable, or the item is page-limited. The Door configures the folder of the receipts once at start.
A trial-listed digest (`MEMORY_OS_T325_DIRECTORY`) is decided by the comparison trial, not here.
"""

import os
from pathlib import Path
import re
import subprocess
from threading import Lock

PYTHON_SETTING = "MEMORY_OS_DOCLING_PYTHON"
TOKENIZER_SETTING = "MEMORY_OS_DOCLING_TOKENIZER"
TIMEOUT_SETTING = "MEMORY_OS_DOCLING_TIMEOUT_SECONDS"
RETIRED_SETTING = "MEMORY_OS_DOCLING_ALLOWED_SHA256"
SANDBOX = "/usr/bin/sandbox-exec"
DEFAULT_TIMEOUT = 240
MAX_TIMEOUT = 1_200
# A PDF's worker may take 10 seconds a page, up to 900 s (the conversion unit's 1,200 s leaves Granite its own 240 s).
PAGE_SECONDS = 10
PAGES_TIMEOUT = 900
FOLDER = "docling"
# The probe imports only the top-level packages (about 0.03 s measured), not the converter's own ~7 s import.
PROBE_TIMEOUT = 10
PROBE_CODE = "import docling, docling_core"

# The kinds that switch, with the mode of the route that reads each (the log's `mode`).
OFFICE, WEB, DELIMITED, IMAGE = "office", "web", "delimited", "image"
SWITCHED = {"pdf": OFFICE, "docx": OFFICE, "pptx": OFFICE, "xlsx": OFFICE, "html": WEB, "epub": WEB,
            "csv": DELIMITED, "image": IMAGE}
# The comparison modes that the stored receipts and the Harness know (`Trial.mode`).
TRIAL_MODES = {"pdf": "local-office", "docx": "local-office", "pptx": "local-office", "xlsx": "local-office",
               "html": "local-web", "epub": "local-web", "image": "local-image"}
# The kinds whose default-route receipts the Harness reads (SPEC-081, from receipts): `select` answers for these.
RECEIPT_KINDS = frozenset({"html", "pdf"})

# `read_worker` names a runtime that is not there with one of these codes (SPEC-090, "Runtime unavailable").
RUNTIME_UNAVAILABLE = frozenset({
    "comparison_runtime_unavailable", "comparison_network_sandbox_unavailable",
    "docling_worker_modulenotfounderror", "docling_worker_packagenotfounderror",
    "docling_model_weights_unavailable", "docling_tokenizer_unavailable", "docling_model_cache_unconfigured",
})
# A whole-attempt cap or a worker's deadline.
TIMEOUTS = frozenset({"comparison_worker_timeout", "comparison_image_timeout"})
# The two codes of a unit that another unit has replaced.
SUPERSEDED = frozenset({"comparison_image_obsolete_unit", "comparison_unit_obsolete"})

_lock = Lock()
_state = {"directory": None, "unavailable": False, "broken": False}


def configure(directory):
    """Hand the receipts folder to the route and clear a runtime that an earlier run marked unavailable."""
    with _lock:
        _state["directory"] = Path(directory) if directory is not None else None
        _state["unavailable"] = False
        _state["broken"] = False


def probe_interpreter():
    """Once at start: run the configured interpreter, isolated, to import `docling` and `docling_core`.

    Only when the file checks of `runtime()` pass. A failure, a timeout or an interpreter that cannot start marks
    the route unavailable with the reason `interpreter_broken` until the service restarts. Nothing is logged here
    and no path or package output is kept."""
    # No interpreter named in the environment (the in-process route): there is nothing to run, so nothing is probed and nothing is marked.
    if runtime()[0] != "available" or PYTHON_SETTING not in os.environ:
        return
    env = {"PATH": os.defpath, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "DO_NOT_TRACK": "1"}
    try:
        broken = subprocess.run([os.environ[PYTHON_SETTING], "-I", "-B", "-c", PROBE_CODE], env=env, check=False,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=PROBE_TIMEOUT).returncode != 0
    except (OSError, subprocess.SubprocessError):
        broken = True
    if broken:
        with _lock:
            _state["broken"] = True


def recheck():
    """The worker's check of the runtime while units wait on it (SPEC-324, Amendment 1, C1): the memory of an earlier failure is
    cleared, the interpreter is probed again, then the runtime is judged. `(outcome, reason)` as `runtime()`."""
    with _lock:
        _state["unavailable"] = False
        _state["broken"] = False
    probe_interpreter()
    return runtime()


def directory():
    return _state["directory"]


def mark_unavailable():
    """Treat Docling as unavailable until the service restarts. True when this call made the change."""
    with _lock:
        changed = not _state["unavailable"]
        _state["unavailable"] = True
    return changed


def failed():
    """Whether a launch or a probe failed since the runtime was last asked: until it is asked again the route takes no file."""
    return _state["unavailable"] or _state["broken"]


def configured():
    """Whether the route is set up at all, by the settings alone: no file is looked at."""
    return _state["directory"] is not None and bool(os.environ.get(PYTHON_SETTING)) and bool(os.environ.get(TOKENIZER_SETTING))


def timeout_setting():
    """`(seconds, valid)`: the setting's value, or the default with `valid` false when it is set to nonsense."""
    raw = os.environ.get(TIMEOUT_SETTING)
    if raw is None:
        return DEFAULT_TIMEOUT, True
    if re.fullmatch(r"[0-9]{1,4}", raw) and 1 <= int(raw) <= MAX_TIMEOUT:
        return int(raw), True
    return DEFAULT_TIMEOUT, False


def timeout_seconds():
    return timeout_setting()[0]


def worker_seconds(pages=None):
    """The time a PDF's worker may take: the larger of the setting and 10 s a page, the latter at most 900 s."""
    return max(timeout_seconds(), min(PAGES_TIMEOUT, PAGE_SECONDS * pages)) if pages else timeout_seconds()


def runtime():
    """`(outcome, reason)`: `available` with `-`, or `unavailable` with the first reason found."""
    if _state["directory"] is None:
        return "unavailable", "not_configured"
    if _state["unavailable"]:
        return "unavailable", "runtime_unavailable"
    if _state["broken"]:
        return "unavailable", "interpreter_broken"
    python, tokenizer = os.environ.get(PYTHON_SETTING), os.environ.get(TOKENIZER_SETTING)
    if not python or not tokenizer:
        return "unavailable", "not_configured"
    if not Path(python).is_absolute() or not Path(python).is_file() or not os.access(python, os.X_OK):
        return "unavailable", "interpreter_missing"
    if not Path(tokenizer).is_absolute() or not Path(tokenizer).is_file():
        return "unavailable", "tokenizer_missing"
    if not Path(SANDBOX).is_file():
        return "unavailable", "sandbox_missing"
    return "available", "-"


def settings_at_start():
    """The start lines that the settings call for: `[(block, facts)]` (SPEC-090, "What the log says")."""
    lines = []
    if os.environ.get(RETIRED_SETTING) is not None:
        lines.append(("DOCLING_SETTING_RETIRED", {"variable": RETIRED_SETTING}))
    if not timeout_setting()[1]:
        lines.append(("DOCLING_SETTING_INVALID", {"variable": TIMEOUT_SETTING}))
    return lines


def trial_for(kind, *, default=True):
    """The `Trial` of a default-route conversion of `kind`, or None when no receipts folder is configured."""
    from .docling_comparison import Trial

    folder = _state["directory"]
    if folder is None or kind not in SWITCHED:
        return None
    return Trial(folder, Path(os.environ.get(PYTHON_SETTING, "")), Path(os.environ.get(TOKENIZER_SETTING, "")),
                 TRIAL_MODES.get(kind), default)


def receipt_trial(kind):
    """What `select` answers for a stored default-route HTML or PDF: the mode and the folder, whatever the runtime."""
    return trial_for(kind) if kind in RECEIPT_KINDS else None


def page_limited(roles, digest):
    """Restricted mode, or a models-file rule that lists pages for this source."""
    if getattr(roles, "allowed_digest", None) is not None:
        return True
    policy = getattr(roles, "policy", None)
    if policy is not None:
        role = getattr(roles, "page_role", None)
        if role is not None:
            decision = policy.decide(role.provider, "pages", role.name, digest)
            if decision.allowed and decision.pages is not None:
                return True
    return False


def decide(kind, roles, digest):
    """`(route, reason)` for a conversion that is not trial-listed: `docling` or `earlier`, with the first reason."""
    if kind not in SWITCHED:
        return "earlier", "kind_not_switched"
    if runtime()[0] != "available":
        return "earlier", "docling_unavailable"
    if page_limited(roles, digest):
        return "earlier", "source_restricted"
    return "docling", "qualified"


def mode_of(kind):
    return SWITCHED.get(kind)


def classify(error):
    """What an ended Docling attempt means, as `(action, fallback, stage, docling_reason)`.

    `action` is `fallback` (the earlier reader converts), `source` (the unit ends with the source's reason),
    `superseded` (the unit ends as today and its result is discarded) or `configure` (a defect of the default
    route: the unit fails visibly). `fallback` is one of `held`, `failed`, `timeout`, `unavailable`.
    """
    from . import csv_table
    from .docling_comparison import ComparisonError
    from ..reader import SourceError

    if isinstance(error, SourceError):
        if str(error) == "source_limit":
            return "fallback", "held", "source", "source_limit"
        return "source", None, "source", str(error)
    if isinstance(error, ComparisonError):
        reason, stage = error.reason, error.stage
        if reason in SUPERSEDED:
            return "superseded", None, stage, reason
        if stage == "configure" and reason != "comparison_runtime_unavailable":
            return "configure", None, stage, reason
        if reason in RUNTIME_UNAVAILABLE:
            return "fallback", "unavailable", stage, reason
        if reason in TIMEOUTS:
            return "fallback", "timeout", stage, reason
        if stage in {"scope", "unsupported", "normalize"}:
            return "fallback", "held", stage, reason
        return "fallback", "failed", stage, reason
    if isinstance(error, csv_table.CsvError):
        return "fallback", "held", "admission", str(error)
    # Any other exception the route raises is a failed attempt, not a failed unit.
    return "fallback", "failed", "convert", "exception_" + re.sub(r"[^a-z0-9]", "", type(error).__name__.lower())[:40]


def remove_attempt(digest, epoch):
    """Remove the receipt and the per-epoch assets that an attempt of this epoch wrote (a fallback keeps none)."""
    folder = _state["directory"]
    if folder is None:
        return 0
    return _remove(folder, [folder / f"{digest}.{epoch}.json", folder / f"{digest}.{epoch}.assets"])


def prune(digest, epoch):
    """After a note of `epoch` is stored: remove the receipts and per-epoch assets of earlier epochs of the digest."""
    folder = _state["directory"]
    if folder is None:
        return 0
    pattern = re.compile(re.escape(digest) + r"\.([0-9]{1,15})(?:\.json|\.assets)")
    stale = []
    try:
        for entry in folder.iterdir():
            found = pattern.fullmatch(entry.name)
            if found and int(found[1]) < epoch:
                stale.append(entry)
    except OSError:
        return 0
    return _remove(folder, stale)


def _remove(folder, paths):
    removed = 0
    for path in paths:
        try:
            if path.parent != folder or path.is_symlink():
                continue
            if path.is_dir():
                for child in path.iterdir():
                    child.unlink(missing_ok=True)
                path.rmdir()
                removed += 1
            elif path.exists():
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed
