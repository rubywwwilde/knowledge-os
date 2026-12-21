"""Schedule the local Door's requests and project its current state for callers."""

import json
import logging
import os
import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from sqlite3 import Row
from threading import Condition, Event, Thread
from time import monotonic
from uuid import UUID, uuid7

from . import door_steps, failure_classes, vision_trace
from .converters import docling_route, granite_route
from .door_source import (TAKE_MEDIA_SECONDS, MediaHashLane, SourceRefusal, check_document_source,
                          check_media_source, hash_source)
from .routes import HINTS, SHEET_KINDS
from .door_store import MAX_ATTEMPTS, SCHEMA_VERSION, DoorStore, pending, timestamp
from .fragment_metadata import FragmentMetadata
from . import model_config
from .model_roles import ModelRoles
from .reader import SourceError, check_source_identity


CONTRACT = "memory-os-door/2"
QUEUE_LIMIT = 10_000
ENDED_LIMIT = 10_000
DIGEST = re.compile(r"[0-9a-f]{64}")
SUBMISSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
Barrier = Callable[[Event], None]
Cancellation = Callable[[], bool]
logger = logging.getLogger(__name__)


# The facts every line of a unit carries (`Door._run_step`): a route's own trace call must not name them again.
UNIT_IDENTIFIERS = ("item_id", "sha256", "epoch", "unit")


class DoorError(Exception):
    """A failed Door call with its HTTP status and stable error code."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class DoorHooks:
    """Optional synchronization points for an in-process test harness.

    Blocking callbacks must release when the passed shutdown event is set.
    """

    pre_take: Barrier | None = None
    post_start: Barrier | None = None
    wait_entered: Barrier | None = None


@dataclass(frozen=True)
class Fault:
    """A test setting that makes acceptance reach the failure paths on real, invented input."""

    sha256: str
    step: str
    mode: str


def parse_fault(environment=None) -> Fault | None:
    """Read `MEMORY_OS_FAULT` (`raise:<sha256>:<step>`, `exit:<sha256>:<step>` or `cap:<sha256>:describe`) once at startup.

    `raise:<sha256>:granite` (SPEC-115) is read by the Granite route, not by a unit's start: it makes the Granite call of
    that digest end as if Metal were gone, before any worker starts.

    `cap` ends the description after its first pass as if the spend cap had cut it (SPEC-114); it has no `convert` step.
    Any other value raises ValueError; an unset or empty variable arms nothing.
    """
    value = (os.environ if environment is None else environment).get("MEMORY_OS_FAULT")
    if not value:
        return None
    mode, _, rest = value.partition(":")
    digest, _, step = rest.partition(":")
    if (mode not in ("raise", "exit", "cap") or not DIGEST.fullmatch(digest) or step not in ("convert", "describe", "granite")
            or (mode == "cap" and step != "describe") or (step == "granite" and mode != "raise")):
        raise ValueError("invalid_fault_config")
    return Fault(digest, step, mode)


def _class(error: BaseException) -> str:
    """A class name that fits the host's code form: letters, digits and underscores, at most 30."""
    name = re.sub(r"[^A-Za-z0-9_]", "_", type(error).__name__)[:30]
    return name if name[:1].isalpha() else "Error"


@dataclass
class Submission:
    path: str
    digest: str
    operation: str
    hint: str | None = None
    id: str | None = None
    request_id: str | None = None
    outcome: str = "queued"
    refusal: tuple[int, str] | None = None
    receipt: dict | None = None
    names: tuple[str, ...] | None = None   # SPEC-113: None leaves the item's kept list as it is, a list replaces it at the commit
    enqueued_at: str = field(default_factory=timestamp, compare=False, repr=False)


@dataclass
class Restart:
    item_id: str
    baseline: int
    operation: str
    event: int | None = None
    step: str = "full"  # "describe" keeps the stored transcript and runs the description alone
    names: tuple[str, ...] | None = None   # SPEC-113, as `Submission.names`
    enqueued_at: str = field(default_factory=timestamp, compare=False, repr=False)


# The keys the host's relay writes itself: a fact that carries one would be dropped with its whole line (SPEC-090).
RESERVED_KEYS = frozenset({"timestamp", "importance", "function", "block", "source", "child_timestamp"})


def _update_paused() -> bool:
    """SPEC-324, B5: the updater's marker, named by the launcher, outside every protected store. No unit starts while it stands."""
    marker = os.environ.get("MEMORY_OS_PAUSE_FILE")
    return bool(marker) and Path(marker).exists()


def _trace(importance: int, function: str, block: str, operation: str, /, **facts) -> None:
    facts = {key: value for key, value in facts.items() if key not in RESERVED_KEYS}
    # A missing value is `-`, as everywhere in these lines; never the word `None`.
    details = " ".join(f"{key}={'-' if value is None else value}" for key, value in facts.items())
    level = logging.ERROR if importance == 10 else logging.INFO
    logger.log(level, "[IMP:%d][%s][%s] operation=%s %s", importance, function, block, operation, details)


def _ref(ref: str) -> str:
    if DIGEST.fullmatch(ref):
        return ref
    try:
        parsed = UUID(ref)
    except ValueError:
        raise DoorError(400, "invalid_ref") from None
    if len(ref) != 36 or str(parsed) != ref.lower():
        raise DoorError(400, "invalid_ref")
    return str(parsed)


class Door:
    """Coordinate concurrent calls, a single worker and one durable store.

    The entry point owns the instance lock for the lifetime of this object.
    """

    def __init__(self, instance: Path, hooks: DoorHooks | None = None, *, roles: ModelRoles | None = None,
                 fault: Fault | None = None):
        self.instance = Path(instance).resolve(strict=True)
        self.hooks = hooks or DoorHooks()
        self.roles = roles or ModelRoles()
        self.fault = fault
        self.aborted = False
        self.changed = Condition()
        self.stopping = Event()
        self.worker = Thread(target=self._work, name="door-worker", daemon=True)
        self.service_operation = str(uuid7())
        self.engine_version = version("mdfy-pipeline")
        self.store: DoorStore
        self.started_at: str
        self.queue: deque[Submission | Restart] = deque()
        self.submissions: dict[tuple[str, str, str | None, str | None], Submission] = {}
        self.receipted_submissions: dict[str, Submission] = {}
        self.media_hash_lane = MediaHashLane()
        self.pending_digests: Counter[str] = Counter()
        self.restarts: dict[str, Restart] = {}
        self.ended: deque[Submission] = deque()
        self.last_refusals: dict[str, Submission] = {}
        # SPEC-031: per digest, the last submission to end (every kind, media included), for the status routes only.
        self.last_ended: dict[str, Submission] = {}
        self.worker_state = {"state": "idle"}
        # The submission the worker has taken out of `queue` and is hashing: recorded under the condition before it is
        # released to hash, cleared with the receipt or the refusal.
        self.taking: Submission | None = None
        self.close_requested = False
        self.worker_finished = False
        self.whisper_configured = False
        self._weights_retry_at = 0.0
        self._held_epochs: dict[str, int] = {}
        # SPEC-324: item -> (epoch, step, monotonic time it is due again) for a scheduled retry, and the same for a unit
        # held on a dependency (it also carries the check that held it). Neither uses an attempt while it waits.
        self._retry_at: dict[str, tuple[int, str, float]] = {}
        self._held_deps: dict[str, tuple[int, str, float, str]] = {}   # item -> (epoch, step, recheck at, the dependency waited on)
        self.docling_folder: Path | None = None
        self.granite_state = None   # the state this door installed at start (SPEC-115); reset only if still current

    def start(self) -> None:
        self.store = DoorStore(self.instance, self.service_operation)
        self.started_at = timestamp()
        self._restore_retries()
        _trace(8, "start", "STORE_OPENED", self.service_operation, head=self.store.head(),
               due=self.store.due_count(), schema_version=SCHEMA_VERSION,
               page_configured=bool(self.roles.page),
               text_configured=model_config.describe_routes(getattr(self.roles, "effective", None), os.environ)["text"]
               == "harness")
        effective = getattr(self.roles, "effective", None)
        if effective is not None:
            # SPEC-064: which model does which job, said once per start; never a key, a path or an address.
            model_config.log_loaded(effective, self.service_operation, "start")
            model_config.log_jobs(effective, self.service_operation, "start")
            if getattr(effective, "text_only", False):
                self.worker.start()
                return
            from .speech import recognizer
            whisper = self.roles.whisper
            recognizer.configure((whisper[0], whisper[1]) if whisper else (None, False))
            self.whisper_configured = True
        # A caller's own roles object (a test double) may not describe its recipients.
        for role, recipient, key_sent in getattr(self.roles, "configured", lambda: ())():
            _trace(8, "start", "MODEL_ROLE_CONFIGURED", self.service_operation,
                   role=role, recipient=recipient, key_sent=key_sent)
        if self.fault is not None:
            _trace(10, "start", "FAULT_ARMED", self.service_operation, sha256=self.fault.sha256,
                   step=self.fault.step, mode=self.fault.mode)
        docling_available = self._start_docling()
        self._start_granite(docling_available)
        self._start_diagnostics_sweep()
        self._start_leftovers_sweep()
        self.worker.start()

    def _start_leftovers_sweep(self) -> None:
        """SPEC-109, C2 and C3: with the Harness profile, this process labels what its Harness calls create, and a background
        thread removes what an earlier process of this instance left. It never delays or refuses the start."""
        from . import harness_worker

        if not os.environ.get(harness_worker.PROFILE_ENV):
            return
        harness_worker.configure_labels(self.instance)
        layer = getattr(getattr(self.roles, "effective", None), "layer", None) or "-"

        def say(importance: int, block: str, **facts) -> None:
            _trace(importance, "start", block, self.service_operation, **facts)

        def sweep() -> None:
            try:
                harness_worker.sweep_leftovers(say, layer)
            except Exception:  # noqa: BLE001 - a sweep that fails never stops the service
                say(8, "HARNESS_LEFTOVERS_SWEPT", containers=0, volumes=0, failed=1, reason="sweep_failed")

        Thread(target=sweep, name="harness-leftovers", daemon=True).start()

    def _start_diagnostics_sweep(self) -> None:
        """SPEC-081 amendment 12, part 4: says the diagnostics mode once and keeps the retention of
        the Harness's kept files while the service runs. Every line carries the service's operation."""
        from . import harness_enrich

        def say(importance: int, block: str, **facts) -> None:
            function = "start" if block == "HARNESS_DIAGNOSTICS_MODE" else "diagnostics_sweep"
            _trace(importance, function, block, self.service_operation, **facts)

        layer = getattr(getattr(self.roles, "effective", None), "layer", None)
        try:
            harness_enrich.sweep(self.instance, layer, os.environ, self.stopping, say)
        except Exception:  # noqa: BLE001 - a diagnostics setting never stops the service
            pass

    def _start_docling(self) -> bool:
        """SPEC-090: the receipts folder (mode 700) is handed to the Docling route, and the runtime is checked.

        The files are checked, then the interpreter is probed once (`interpreter_broken`); no conversion process starts."""
        folder: Path | None = self.instance / docling_route.FOLDER
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            folder.chmod(0o700)
        except OSError:
            folder = None
        self.docling_folder = folder
        docling_route.configure(folder)
        for block, facts in docling_route.settings_at_start():
            _trace(9, "start", block, self.service_operation, **facts)
        docling_route.probe_interpreter()   # one bounded import check of the interpreter, never per file
        outcome, reason = docling_route.runtime()
        _trace(9, "start", "DOCLING_RUNTIME_CHECKED", self.service_operation, outcome=outcome, reason=reason)
        return outcome == "available"

    def _start_granite(self, docling_available: bool) -> None:
        """SPEC-115: check the Granite runtime once, after Docling's; the route reads the state it installs.

        Logs `GRANITE_RUNTIME_CHECKED`. Never raises: a Granite problem leaves the route off."""
        fault = self.fault
        digests = (fault.sha256,) if fault is not None and fault.step == "granite" else ()

        def trace(importance, block, **facts):
            _trace(importance, "start", block, self.service_operation, **facts)

        try:
            self.granite_state = granite_route.start_check(
                trace, docling_available=docling_available, fault_digests=digests)
        except Exception:  # noqa: BLE001 - a start check that raised leaves Granite off, never the service
            granite_route.reset()
            self.granite_state = None
            _trace(9, "start", "GRANITE_RUNTIME_CHECKED", self.service_operation, outcome="unavailable",
                   reason="check_failed")

    def request_stop(self) -> None:
        """Stop because the service was asked to (SIGINT or SIGTERM).

        The unit that is running is recorded first, so that its start does not count as an attempt
        even if the process is killed before it can drain. A stop after `WORK_ABORTED` is not this.
        """
        with self.changed:
            unit = self.worker_state.get("unit")
            if unit is not None:
                released = self.store.release_attempt(unit)
                _trace(8, "stop", "ATTEMPT_RELEASED", self.service_operation, unit=unit, released=released)
        self.stop()

    def stop(self) -> None:
        with self.changed:
            if self.stopping.is_set():
                return
            self.stopping.set()
            _trace(8, "stop", "STOPPING", self.service_operation, queued=len(self.queue))
            self.changed.notify_all()

    def close(self) -> None:
        """Release the database once the stopped worker and caller handlers are done."""
        self.stop()
        with self.changed:
            self.close_requested = True
            if self.worker_finished:
                self.store.close()
        self.worker.join(timeout=0.2)
        if self.docling_folder is not None and docling_route.directory() == self.docling_folder:
            docling_route.configure(None)
        if self.granite_state is not None and granite_route.current() is self.granite_state:
            granite_route.reset()   # only the state this door installed, as Docling's reset is guarded
        if self.whisper_configured:
            from .speech import recognizer
            recognizer.configure(None)
            self.whisper_configured = False

    def _admitting(self) -> None:
        if self.stopping.is_set():
            raise DoorError(503, "stopping")

    def _capacity(self) -> None:
        if len(self.queue) >= QUEUE_LIMIT:
            raise DoorError(503, "queue_full")

    def _barrier(self, hook: Barrier | None) -> None:
        if hook is not None:
            hook(self.stopping)

    def _hash(self, path: str, operation: str, phase: str, *, expected_sha256: str | None = None,
              recognize_text: bool = False, hint: str | None = None,
              media_deadline: float | None = None) -> tuple[str, str]:
        try:
            return hash_source(
                path, self.instance,
                lambda importance, block, /, **details: _trace(importance, phase, block, operation, **details),
                expected_sha256=expected_sha256, recognize_text=recognize_text, hint=hint,
                media_deadline=media_deadline,
                cancelled=self.stopping.is_set,
                media_hash_lane=self.media_hash_lane,
            )
        except SourceRefusal as error:
            code = str(error)
            block = "MEDIA_BOUNDARY_FAILED" if media_deadline is not None else "SOURCE_REFUSED"
            identifiers = {"sha256": expected_sha256} if media_deadline is not None else {}
            _trace(10, phase, block, operation, reason=code, stage=phase,
                   error_class=type(error.__cause__ or error).__name__, **identifiers)
            raise DoorError(422, code) from None

    def submit(self, path: str, wait_seconds: int, operation: str,
               cancelled: Cancellation | None = None, *, format: str | None = None,
               expected_sha256: str | None = None, submission_id: str | None = None,
               names: tuple[str, ...] | None = None) -> dict:
        if submission_id is not None:
            if (not isinstance(submission_id, str) or not SUBMISSION_ID.fullmatch(submission_id) or wait_seconds != 0
                    or format == "media" or format is not None and (not isinstance(format, str) or format not in HINTS)
                    or not isinstance(expected_sha256, str) or not DIGEST.fullmatch(expected_sha256)):
                raise DoorError(400, "usage")
            return self._submit_document(path, expected_sha256, format, submission_id, operation, names)
        hinted = format is not None or expected_sha256 is not None
        if hinted and (not isinstance(format, str) or format not in HINTS or not isinstance(expected_sha256, str)
                          or not DIGEST.fullmatch(expected_sha256)):
            raise DoorError(400, "usage")
        with self.changed:
            self._admitting()
        if format == "media":
            try:
                size = check_media_source(path, self.instance)
            except SourceRefusal as error:
                _trace(10, "submit", "MEDIA_BOUNDARY_FAILED", operation, stage="submit",
                       sha256=expected_sha256, reason=str(error), error_class=type(error).__name__)
                raise DoorError(422, str(error)) from None
            digest, kind = expected_sha256, "media"
            _trace(8, "submit", "MEDIA_SOURCE_CHECKED", operation, size_bytes=size, sha256=digest)
        else:
            digest, kind = self._hash(path, operation, "submit", expected_sha256=expected_sha256, hint=format)
        if hinted and digest != expected_sha256:
            _trace(9, "submit", "DIGEST_MISMATCH", operation, sha256=expected_sha256, verified=digest)
            raise DoorError(409, "changed_since_submitted")
        _trace(9, "submit", "ROUTE_SELECTED", operation, sha256=digest, kind=kind, text_hint=format == "text",
               format=format or "-")
        with self.changed:
            self._admitting()
            entry = self._enqueue_submission(path, digest, format, operation, names=names)

            if format == "media":
                return self._submission_note(entry)

            def snapshot() -> dict:
                if entry.refusal:
                    raise DoorError(*entry.refusal)
                result = self._note(digest, observe_refusal=False)
                result["submission"] = {"sha256": digest, "outcome": entry.outcome}
                return result

            return self._wait(snapshot, wait_seconds, operation, cancelled)

    def _submit_document(self, path: str, digest: str, hint: str | None, request_id: str, operation: str,
                         names: tuple[str, ...] | None = None) -> dict:
        def acknowledged(entry):
            return {**self._waiting_note(entry.digest),
                    "submission": {"id": request_id, "sha256": entry.digest, "outcome": "queued"}}

        with self.changed:
            self._admitting()
            entry = self._document_replay(path, digest, hint, request_id, operation, names)
            if entry is not None:
                return acknowledged(entry)
        try:
            size = check_document_source(path, self.instance)
        except SourceRefusal as error:
            _trace(10, "submit", "SOURCE_REFUSED", operation, sha256=digest, stage="submit",
                   reason=str(error), error_class=type(error).__name__)
            raise DoorError(422, str(error)) from None
        _trace(8, "submit", "SOURCE_CHECKED", operation, size_bytes=size, sha256=digest, format=hint or "-")
        with self.changed:
            self._admitting()
            entry = self._document_replay(path, digest, hint, request_id, operation, names)
            return acknowledged(entry if entry is not None
                                else self._enqueue_submission(path, digest, hint, operation, request_id, names))

    def _document_replay(self, path: str, digest: str, hint: str | None, request_id: str, operation: str,
                         names: tuple[str, ...] | None = None):
        entry = self.receipted_submissions.get(request_id)
        if entry is None:
            return None
        if (entry.path, entry.digest, entry.hint, entry.request_id) != (path, digest, hint, request_id):
            raise DoorError(400, "usage")
        self._submission_trace("JOINED", operation, entry)
        self._replace_names(entry, names)
        return entry

    def _replace_names(self, entry: Submission, names: tuple[str, ...] | None) -> None:
        """SPEC-113, part 2: a request that carries the key replaces the list of the entry it joins, while the entry is
        pending; the caller holds the condition. An entry already committed or refused keeps what it wrote."""
        key = (entry.path, entry.digest, entry.hint, entry.request_id)
        if names is not None and self.submissions.get(key) is entry:
            entry.names = names

    def _submission_trace(self, block: str, operation: str, entry: Submission) -> None:
        _trace(9, "submit", block, operation, sha256=entry.digest, queued=len(self.queue),
               queued_operation=entry.operation, submission_id=entry.id or "-")

    def _enqueue_submission(self, path: str, digest: str, hint: str | None, operation: str,
                            request_id: str | None = None, names: tuple[str, ...] | None = None) -> Submission:
        key = (path, digest, hint, request_id)
        entry = self.submissions.get(key)
        if entry is not None:
            self._submission_trace("JOINED", operation, entry)
            self._replace_names(entry, names)
            return entry
        self._capacity()
        entry = Submission(path, digest, operation, hint,
                           id=request_id if request_id is not None else str(uuid7()) if hint == "media" else None,
                           request_id=request_id, names=names)
        self.submissions[key] = entry
        if entry.id is not None:
            self.receipted_submissions[entry.id] = entry
        self.pending_digests[digest] += 1
        self.queue.append(entry)
        self.changed.notify_all()
        self._submission_trace("QUEUED", operation, entry)
        return entry

    def _submission_note(self, entry: Submission) -> dict:
        if entry.refusal:
            raise DoorError(*entry.refusal)
        submission = {"id": entry.id, "sha256": entry.digest, "outcome": entry.outcome}
        if entry.receipt is None:
            result = self._waiting_note(entry.digest)
        else:
            result = self._note(entry.digest, observe_refusal=False)
            submission["receipt"] = entry.receipt
        return {**result, "submission": submission}

    def get(self, ref: str, wait_seconds: int, operation: str,
            cancelled: Cancellation | None = None, *, submission_id: str | None = None,
            include_fragment_metadata: bool = False) -> dict:
        with self.changed:
            self._admitting()
            canonical = _ref(ref)
            if submission_id is not None:
                entry = self.receipted_submissions.get(submission_id)
                if entry is None or entry.digest != canonical:
                    raise DoorError(404, "submission_not_found")
                reply = self._wait(lambda: self._submission_note(entry), wait_seconds, operation, cancelled)
            else:
                reply = self._wait(lambda: self._note(canonical), wait_seconds, operation, cancelled)
            if include_fragment_metadata:
                reply["publisher_id"] = self.store.publisher_id
                if reply["note"] is not None and (item := self.store.item_light(canonical)) is not None:
                    if (item["epoch"] == reply["epoch"] and item["note_sha256"] == reply["note"]["sha256"]
                            and item["publication_seq"] is not None):
                        reply["publication_seq"] = item["publication_seq"]
                        metadata = self.store.fragment_metadata(item["sha256"], item["note_sha256"])
                        if metadata is not None:
                            reply["note"]["fragment_metadata"] = metadata
            return reply

    def fill_fragment_metadata(self, ref: str, epoch: int, metadata: FragmentMetadata, operation: str) -> str:
        """Complete the trusted publisher's optional metadata for a still-current note."""
        with self.changed:
            self._admitting()
            item = self._recorded(ref)
            outcome, seq = self.store.fill_fragment_metadata(item["item_id"], epoch, metadata)
            digest = metadata.sha256.removeprefix("sha256:")
            _trace(9, "fill_fragment_metadata", "FRAGMENT_METADATA_FILL", operation,
                   item_id=item["item_id"], epoch=epoch, note_sha256=metadata.note_content_id,
                   metadata_sha256=digest if DIGEST.fullmatch(digest) else "-", outcome=outcome, event=seq or 0)
            if seq is not None:
                self.changed.notify_all()
            return outcome

    def again(self, ref: str, wait_seconds: int, operation: str,
              cancelled: Cancellation | None = None, *, step: str = "full",
              names: tuple[str, ...] | None = None) -> dict:
        if step not in ("full", "describe"):
            raise DoorError(400, "usage")
        with self.changed:
            self._admitting()
            item = self._recorded(ref)
            item_id = item["item_id"]
            entry = self.restarts.get(item_id)
            if step == "describe":
                self._check_describe_only(item, entry is not None, operation)
            if entry is None:
                self._capacity()
                entry = Restart(item_id, item["epoch"], operation, step=step, names=names)
                self.restarts[item_id] = entry
                self.queue.append(entry)
                self.changed.notify_all()
                block = "QUEUED"
            else:
                if step == "full":
                    entry.step = "full"  # a full request upgrades a pending describe-only restart
                if names is not None:
                    entry.names = names   # SPEC-113: the joining request's list replaces the pending entry's
                block = "JOINED"
            marked = {"step": entry.step} if "describe" in (step, entry.step) else {}
            _trace(9, "again", block, operation, item_id=item_id, sha256=item["sha256"],
                   baseline=entry.baseline, queued=len(self.queue), queued_operation=entry.operation, **marked)

            def snapshot() -> dict:
                result = self._note(item_id)
                restart: dict = {"from": entry.baseline, "outcome": "queued", "step": entry.step}
                if entry.event is not None:
                    restart.update(outcome="restarted", event=entry.event)
                result["again"] = restart
                return result

            return self._wait(snapshot, wait_seconds, operation, cancelled)

    def _check_describe_only(self, item: Row, pending_restart: bool, operation: str) -> None:
        """Refuse a describe-only request before any epoch opens; the caller holds the condition.

        Order (SPEC-114, P1): the kind is `unknown` (checked first, even with a restart pending), then a pending restart
        is joined; otherwise epoch not final, no stored base, then whatever the description's route and authorization
        say for this digest now. Nothing is sent and no `preflight` runs.
        """
        refusal = None
        if item["kind"] == "unknown":
            refusal = (422, "step_not_supported")
        elif not pending_restart:
            if not self._final(item):
                refusal = (409, "epoch_not_final")
            elif not self.store.base_available(item):
                refusal = (409, "base_unavailable")
            else:
                refusal = self._describe_refusal(item)
        if refusal is not None:
            _trace(9, "again", "REFUSED", operation, item_id=item["item_id"], sha256=item["sha256"],
                   step="describe", reason=refusal[1])
            raise DoorError(*refusal)

    def _describe_refusal(self, item: Row):
        """Why a description of this item may not run now: the route is not the Harness's, or its authorization is refused."""
        if item["kind"] == "media":
            return self._media_describe_refusal(item["sha256"])
        if model_config.describe_routes(getattr(self.roles, "effective", None), os.environ)["text"] != "harness":
            return (409, "model_not_configured")
        from . import harness_enrich
        try:
            harness_enrich.authorize(self.roles, os.environ.get("MEMORY_OS_DSH_PROFILE"), item["sha256"], "text")
        except harness_enrich.HarnessFailure as error:
            return (409, error.reason if error.reason in ("egress_not_allowed", "model_not_configured")
                    else "egress_not_allowed")
        return None

    def _media_describe_refusal(self, digest):
        """Why a media description may not run now (SPEC-099, B5): the route is not the Harness's, or its authorization is
        refused. Nothing starts: no container, no request."""
        if model_config.describe_routes(getattr(self.roles, "effective", None), os.environ)["media"] != "harness":
            return (409, "model_not_configured")
        from . import harness_enrich
        try:
            harness_enrich.authorize(self.roles, os.environ.get("MEMORY_OS_DSH_PROFILE"), digest, "transcripts")
        except harness_enrich.HarnessFailure:
            return (409, "speech_text_not_authorized")
        return None

    def _wait(self, snapshot: Callable[[], dict], seconds: int, operation: str,
              cancelled: Cancellation | None) -> dict:
        # The caller holds the condition; every snapshot sees a consistent queue and database.
        reply = snapshot()
        if seconds == 0 or reply["final"] or self.stopping.is_set():
            _trace(9, "wait", "RETURNED", operation, sha256=reply["sha256"], epoch=reply["epoch"],
                   final=reply["final"], wait_seconds=seconds)
            return reply

        deadline = monotonic() + seconds
        _trace(8, "wait", "ENTERED", operation, sha256=reply["sha256"], epoch=reply["epoch"],
               wait_seconds=seconds)
        if self.hooks.wait_entered is not None:
            self.changed.release()
            try:
                self._barrier(self.hooks.wait_entered)
            finally:
                self.changed.acquire()
        try:
            while True:
                reply = snapshot()
                if reply["final"]:
                    outcome = "final"
                    break
                if self.stopping.is_set():
                    outcome = "stopping"
                    break
                if cancelled is not None and cancelled():
                    outcome = "disconnected"
                    break
                remaining = deadline - monotonic()
                if remaining <= 0:
                    outcome = "timeout"
                    break
                self.changed.wait(min(remaining, 0.1) if cancelled is not None else remaining)
        except DoorError as error:
            _trace(9, "wait", "REFUSED", operation, sha256=reply["sha256"], reason=error.code)
            raise
        _trace(9, "wait", "RETURNED", operation, sha256=reply["sha256"], epoch=reply["epoch"],
               final=reply["final"], outcome=outcome)
        return reply

    def _recorded(self, ref: str) -> Row:
        item = self.store.item(_ref(ref))
        if item is None:
            raise DoorError(404, "item_not_found")
        return item

    def _runtime(self) -> dict:
        return {
            "models": {"text": model_config.describe_routes(getattr(self.roles, "effective", None), os.environ)["text"] == "harness", "page": bool(self.roles.page), "flag": False},
            "paused": {},
            "workers": [self.worker_state.copy()],
        }

    def _waiting_note(self, digest: str) -> dict:
        return {
            **dict.fromkeys(("item_id", "source", "received_at", "kind", "note")),
            "sha256": digest, "epoch": 0, "final": False, "state": "waiting",
            "stage": "convert", "reason": "queued", "review": [], "blocked": [],
            "stages": {"convert": {"state": "waiting", "reason": "queued"},
                       "describe": {"state": "skipped", "reason": "not_converted"}},
            **self._runtime(),
        }

    def _note(self, ref: str, *, observe_refusal: bool = True) -> dict:
        item = self.store.item(ref)
        if observe_refusal and ref not in self.pending_digests:
            retained = self.last_refusals.get(ref)
            if retained is not None and (item is None or
                                         (retained.hint is not None and item["item_id"] not in self.restarts)):
                raise DoorError(*retained.refusal)
        if item is None:
            if ref not in self.pending_digests:
                raise DoorError(404, "item_not_found")
            return self._waiting_note(ref)
        else:
            reply = {key: item[key] for key in ("item_id", "sha256", "epoch", "source", "received_at", "kind")}
            reply["final"] = self._final(item)
            reply["note"] = json.loads(item["note"]) if item["note"] is not None else None
            if item["note"] is None and item["previous_note"] is not None:
                reply["previous_note"] = {"epoch": item["previous_epoch"],
                                          "note": json.loads(item["previous_note"])}
            state, stage, reason, convert, describe, review = self._stages(item)
        reply.update(state=state, stage=stage, reason=reason, review=review, blocked=[],
                     stages={"convert": convert, "describe": describe}, **self._runtime())
        return reply

    @staticmethod
    def _stages(item: Row) -> tuple:
        """The item's top-level state, stage and reason, and its two stage views."""
        convert = {"state": item["convert"]}
        convert["since" if item["convert"] == "waiting" else "at"] = item["stage_at"]
        if item["convert"] == "waiting":
            convert["reason"] = "intake_unfinished"
        elif item["reason"] is not None:
            convert["reason"] = item["reason"]
        if item["convert_pages"] is not None:
            convert["pages"] = json.loads(item["convert_pages"])
        if item["convert_model"] is not None:
            convert["model"] = item["convert_model"]
        if item["convert_jobs_not_run"] is not None:
            convert["jobs_not_run"] = json.loads(item["convert_jobs_not_run"])

        describe = {"state": "skipped", "reason": "not_converted"}
        review = []
        state, stage = "waiting", "convert"
        reason = convert.get("reason")
        if convert["state"] == "done":
            stage = "describe"
            description_state = item["describe"] or "waiting"
            reason = item["describe_reason"] or "not_described"
            describe = {"state": description_state, "reason": reason}
            if description_state == "waiting":
                describe["since"] = item["describe_at"] or convert["at"]
            else:
                describe["at"] = item["describe_at"]
                state = "failed" if description_state == "failed" else "done"
                if state == "failed":
                    review = [reason]
            if item["describe_model"] is not None:
                describe["model"] = item["describe_model"]
        elif convert["state"] in {"failed", "unsupported"}:
            state = "failed"
            review = [reason]
        elif convert["state"] == "skipped":
            # No converter reads this kind: the item is final and nothing failed.
            state = "done"
        return state, stage, reason, convert, describe, review


    # ---- the body-less reads of a status screen (SPEC-031) --------------------------------------------------------

    def _context(self, item_ids: tuple | list = ()) -> SimpleNamespace:
        """One consistent moment of the worker's order, under the condition: who runs, who waits where.

        Attempts and lost units are read for `item_ids` (the page asked for) and the running item only.
        """
        state = self.worker_state
        running_item = state.get("item") if state.get("state") == "working" else None
        running_unit = state.get("unit") if running_item is not None else None
        entries = []
        restart_position: dict[str, int | None] = {}
        for position, entry in enumerate(self.queue, 1):
            entries.append((position, entry))
            if isinstance(entry, Restart):
                restart_position[entry.item_id] = position
        # An item that is a queued restart and still due is listed once, as the restart.
        due_rows = [row for row in self.store.due_rows() if row[1] != running_item and row[1] not in restart_position]
        held = self._held_media(running_item)
        if held:
            due_rows.sort(key=lambda row: row[1] in held)  # stable within both groups
        due = [row[1] for row in due_rows]
        due_position = {item_id: len(entries) + index for index, item_id in enumerate(due, 1)}
        ids = list({*item_ids, *([running_item] if running_item is not None else [])})
        lost = self.store.lost_units(ids)
        if running_unit is not None and self.store.unit_is_lost_candidate(running_unit):
            lost[running_item] = max(0, lost.get(running_item, 0) - 1)
        return SimpleNamespace(
            running_item=running_item, running_step=state.get("step") if running_item is not None else None,
            running_unit=running_unit, entries=entries, restart_position=restart_position,
            due_position=due_position, due=due, due_rows=due_rows, attempts=self.store.attempt_counts(ids), lost=lost)

    def _refusal_of(self, digest: str | None) -> dict | None:
        kept = self._kept_refusal(digest)
        if kept is None:
            return None
        return {"reason": kept.refusal[1], **({"hint": kept.hint} if kept.hint else {}),
                **({"submission_id": kept.request_id} if kept.request_id else {})}

    def _kept_refusal(self, digest: str | None) -> Submission | None:
        """The digest's last take-in when it was refused (a later receipt replaced it), for the status routes."""
        ended = self.last_ended.get(digest) if digest is not None else None
        return ended if ended is not None and ended.refusal else None

    def _row(self, item: Row | None, ctx: SimpleNamespace, *, digest: str | None = None,
             taking: bool = False, position: int | None = None) -> dict:
        """The body-less description of one item (or of a submission that has none yet)."""
        if item is None:
            return {
                "item_id": None, "sha256": digest, "kind": None, "epoch": 0, "received_at": None, "final": False,
                "state": "waiting", "stage": "convert", "reason": "queued",
                "stages": {"convert": {"state": "waiting", "reason": "queued"},
                           "describe": {"state": "skipped", "reason": "not_converted"}},
                "activity": "taking_in" if taking else "queued", "running": None,
                "position": None if taking else position, "attempts": {"convert": 0, "describe": 0}, "lost": 0,
                "note": None, "previous_note": None, "refusal": self._refusal_of(digest),
            }
        item_id = item["item_id"]
        state, stage, reason, convert, describe, _review = self._stages(item)
        if ctx.running_item == item_id:
            activity, running, position = "running", ctx.running_step, None
        elif item_id in ctx.restart_position:
            activity, running, position = "waiting", None, ctx.restart_position[item_id]
        elif item_id in ctx.due_position:
            activity, running, position = "waiting", None, ctx.due_position[item_id]
        else:
            # Nothing due: final, even while another submission of the same content is pending.
            activity, running, position = "idle", None, None
        note = None
        if item["note_sha256"] is not None:
            note = {"sha256": item["note_sha256"], "bytes": item["note_bytes"] or 0}
        previous = None
        if item["note_sha256"] is None and item["previous_note_sha256"] is not None:
            previous = {"epoch": item["previous_epoch"], "sha256": item["previous_note_sha256"]}
        return {
            "item_id": item_id, "sha256": item["sha256"], "kind": item["kind"], "epoch": item["epoch"],
            "received_at": item["received_at"], "final": self._final(item), "state": state, "stage": stage,
            "reason": reason, "stages": {"convert": convert, "describe": describe}, "activity": activity,
            "running": running, "position": position,
            "attempts": {step: ctx.attempts.get((item_id, item["epoch"], step), 0) for step in ("convert", "describe")},
            "lost": ctx.lost.get(item_id, 0), "note": note, "previous_note": previous,
            "refusal": self._refusal_of(item["sha256"]),
        }

    def _queued_rows(self, ctx: SimpleNamespace) -> list[dict]:
        rows = []
        if self.taking is not None and not self.store.has_item(self.taking.digest):
            rows.append(self._row(None, ctx, digest=self.taking.digest, taking=True))
        for position, entry in ctx.entries:
            if isinstance(entry, Submission) and not self.store.has_item(entry.digest):
                rows.append(self._row(None, ctx, digest=entry.digest, position=position))
        return rows

    def items(self, after: int, limit: int, operation: str, *, include_fragment_metadata: bool = False) -> dict:
        with self.changed:
            self._admitting()
            if not 1 <= limit <= 1000:
                raise DoorError(400, "invalid_limit")
            if after > self.store.head():
                raise DoorError(400, "invalid_cursor")
            found = self.store.item_rows(after, limit + 1, include_fragment_metadata=include_fragment_metadata)
            more = len(found) > limit
            page = found[:limit]
            ctx = self._context([item["item_id"] for item in page])
            rows = [self._row(item, ctx) for item in page]
            if include_fragment_metadata:
                for item, row in zip(page, rows, strict=True):
                    if item["publication_seq"] is not None:
                        row["publication_seq"] = item["publication_seq"]
                    if item["fragment_metadata_sha256"] is not None:
                        row["fragment_metadata_sha256"] = item["fragment_metadata_sha256"]
            queued = self._queued_rows(ctx) if after == 0 else []
            refused, refused_total, refused_more = self._refused_digests()
            reply = {
                "rows": rows, "queued": queued, "next": page[-1]["receipt"] if page else after, "more": more,
                "head": self.store.head(), "worker": self.worker_state.copy(),
                "counts": {**self._counts(ctx), "refused": refused_total},
            }
            if after == 0:
                reply.update(refused=refused, refused_more=refused_more)
            if include_fragment_metadata:
                reply["publisher_id"] = self.store.publisher_id
            _trace(8, "items", "ITEMS_LISTED", operation, count=len(rows), more=more)
            return reply

    REFUSED_LIMIT = 1000

    def _refused_digests(self) -> tuple[list[dict], int, bool]:
        """Digests with no item whose last take-in was refused, newest first (at most REFUSED_LIMIT), and their count."""
        found = []
        total = 0
        for entry in reversed(self.last_ended.values()):
            if not entry.refusal or entry.digest in self.pending_digests or self.store.has_item(entry.digest):
                continue
            total += 1
            if len(found) < self.REFUSED_LIMIT:
                found.append({"sha256": entry.digest, "refused": entry.refusal[1],
                              **({"hint": entry.hint} if entry.hint else {})})
        return found, total, total > len(found)

    def _counts(self, ctx: SimpleNamespace) -> dict:
        items = self.store.item_count()
        waiting = set(ctx.due) | set(ctx.restart_position)
        waiting.discard(ctx.running_item)
        running = 1 if ctx.running_item is not None and self.store.has_item(ctx.running_item) else 0
        pending_items = {item["item_id"] for digest in self.pending_digests
                         if (item := self.store.item_light(digest)) is not None}
        busy = waiting | pending_items | ({ctx.running_item} if running else set())
        failed = self.store.failed_ids() - busy
        queued = sum(1 for entry in ([self.taking] if self.taking else []) if not self.store.has_item(entry.digest))
        queued += sum(1 for _position, entry in ctx.entries
                      if isinstance(entry, Submission) and not self.store.has_item(entry.digest))
        return {"items": items, "queued": queued, "waiting": len(waiting), "running": running,
                "idle": items - len(waiting) - running, "final": items - len(busy), "failed": len(failed)}

    def lookup(self, digests: list[str], operation: str) -> dict:
        with self.changed:
            self._admitting()
            found = {digest: self.store.row_item(digest) for digest in dict.fromkeys(digests)}
            ctx = self._context([item["item_id"] for item in found.values() if item is not None])
            answers = []
            for digest in digests:
                item = found[digest]
                if item is not None:
                    answers.append(self._row(item, ctx))
                elif self.taking is not None and self.taking.digest == digest:
                    answers.append(self._row(None, ctx, digest=digest, taking=True))
                elif digest in self.pending_digests:
                    position = next((p for p, e in ctx.entries if isinstance(e, Submission) and e.digest == digest), None)
                    answers.append(self._row(None, ctx, digest=digest, position=position))
                elif (kept := self._kept_refusal(digest)) is not None:
                    answers.append({"refused": kept.refusal[1],
                                    **({"submission_id": kept.request_id} if kept.request_id else {})})
                else:
                    answers.append(None)
            _trace(8, "lookup", "ITEMS_LOOKED_UP", operation, count=len(digests))
            return {"rows": answers}

    def queue_view(self, limit: int, operation: str) -> dict:
        with self.changed:
            self._admitting()
            if not 1 <= limit <= 1000:
                raise DoorError(400, "invalid_limit")
            ctx = self._context()
            running = None
            if ctx.running_item is not None:
                item = self.store.item_light(ctx.running_item)
                if item is not None:
                    running = {"item_id": item["item_id"], "sha256": item["sha256"], "step": ctx.running_step,
                               "unit": ctx.running_unit, "epoch": item["epoch"]}
            taking = None
            if self.taking is not None:
                taking = {"sha256": self.taking.digest, **({"hint": self.taking.hint} if self.taking.hint else {}),
                          **({"submission_id": self.taking.id} if self.taking.id else {})}
            entries = []
            for position, entry in ctx.entries:
                if isinstance(entry, Submission):
                    entries.append({"position": position, "kind": "submission", "sha256": entry.digest,
                                    **({"hint": entry.hint} if entry.hint else {})})
                else:
                    item = self.store.item_light(entry.item_id)
                    entries.append({"position": position, "kind": "restart", "sha256": item["sha256"] if item else None,
                                    "item_id": entry.item_id, "step": entry.step})
            total = len(ctx.entries) + len(ctx.due)
            for _receipt, item_id, sha256, convert in ctx.due_rows:
                if len(entries) >= limit:
                    break
                entries.append({"position": ctx.due_position[item_id], "kind": "due", "sha256": sha256,
                                "item_id": item_id, "step": "convert" if convert == "waiting" else "describe"})
            _trace(8, "queue", "QUEUE_LISTED", operation, count=len(entries), total=total)
            return {"running": running, "taking_in": taking, "entries": entries[:limit], "total": total}

    def log(self, ref: str, after_event: int, limit: int, operation: str) -> dict:
        with self.changed:
            self._admitting()
            if not 1 <= limit <= 1000:
                raise DoorError(400, "invalid_limit")
            if not 0 <= after_event <= self.store.head():
                raise DoorError(400, "invalid_cursor")
            digest = _ref(ref)
            item = self.store.item_light(digest)
            if item is None:
                # A digest pending take-in or conversion has no item yet: its row, no units and no events.
                if self.taking is not None and self.taking.digest == digest:
                    row = self._row(None, self._context(), digest=digest, taking=True)
                elif digest in self.pending_digests:
                    ctx = self._context()
                    position = next((p for p, e in ctx.entries if isinstance(e, Submission) and e.digest == digest), None)
                    row = self._row(None, ctx, digest=digest, position=position)
                elif (kept := self._kept_refusal(digest)) is not None:
                    row = {"refused": kept.refusal[1]}
                else:
                    raise DoorError(404, "item_not_found")
                _trace(8, "log", "LOG_READ", operation, count=0, more=False, item_id="-")
                return {"item_id": None, "sha256": digest, "row": row, "events": [], "units": [],
                        "next": 0, "more": False}
            page = self.store.changes(after_event, limit, item["item_id"])
            units = self.store.units(item["item_id"], running_unit=self.worker_state.get("unit")
                                     if self.worker_state.get("item") == item["item_id"] else None)
            _trace(8, "log", "LOG_READ", operation, count=len(page["items"]), more=page["more_items"],
                   item_id=item["item_id"])
            row = self._row(item, self._context([item["item_id"]]))
            return {"item_id": item["item_id"], "sha256": item["sha256"], "row": row, "events": page["items"], "units": units,
                    "next": page["next_event"], "more": page["more_items"]}

    def _final(self, item: Row) -> bool:
        return (not pending(item) and item["sha256"] not in self.pending_digests
                and item["item_id"] not in self.restarts)

    def changes(self, after_event: int, limit: int, item: str | None, operation: str, *,
                include_fragment_metadata: bool = False) -> dict:
        with self.changed:
            self._admitting()
            if not 0 <= after_event <= self.store.head():
                raise DoorError(400, "invalid_cursor")
            if not 1 <= limit <= 1000:
                raise DoorError(400, "invalid_limit")
            item_id = self._recorded(item)["item_id"] if item is not None else None
            reply = self.store.changes(after_event, limit, item_id, include_fragment_metadata=include_fragment_metadata)
            _trace(8, "changes", "EVENTS_READ", operation, after_event=after_event,
                   next_event=reply["next_event"], count=len(reply["items"]), more=reply["more_items"],
                   item_id=item_id or "-")
            return reply

    def status(self, operation: str) -> dict:
        with self.changed:
            self._admitting()
            active = set()
            for ref in (*self.pending_digests, *self.restarts):
                item = self.store.item(ref)
                if item is not None and not pending(item):
                    active.add(item["item_id"])
            not_final = self.store.due_count() + len(active)
            _trace(8, "status", "STATE_READ", operation, queued=len(self.queue), not_final=not_final,
                   worker=self.worker_state["state"])
            return {
                "contract": CONTRACT, "engine_version": self.engine_version, "schema_version": SCHEMA_VERSION,
                "publisher_id": self.store.publisher_id,
                "capabilities": {"ordered_publication": True, "fragment_metadata_versions": [1]},
                "stages": ["convert", "describe"], "queued": len(self.queue), "not_final": not_final,
                "started_at": self.started_at, **self._runtime(),
            }

    def _held_media(self, running_item: str | None = None) -> dict[str, int]:
        """Under changed, share the same outage and ordering between the worker and queue projections."""
        if not getattr(getattr(self.roles, "effective", None), "offline", False):
            return {}
        waiting = self.store.waiting_media()
        if running_item is not None:
            waiting.pop(running_item, None)
        if getattr(self.roles.effective, "text_only", False):
            return waiting
        if waiting and monotonic() >= self._weights_retry_at:
            if model_config.weights_readable(self.roles.whisper[0]):
                self._held_epochs.clear()
                self._weights_retry_at = 0.0
                return {}
            self._weights_retry_at = monotonic() + 1.0
        return waiting

    def _hold_media(self) -> bool:
        # Only the worker emits the event. A quiet status read must never swallow the only trace of a hold.
        waiting = self._held_media()
        for item_id, epoch in waiting.items():
            if self._held_epochs.get(item_id) != epoch:
                disabled = (getattr(self.roles.effective, "text_only", False)
                            and model_config.weights_readable(self.roles.whisper[0]))
                _trace(9, "worker", "MEDIA_WAITING_FOR_POLICY" if disabled else "MEDIA_WAITING_FOR_WEIGHTS",
                       self.service_operation, item_id=item_id, epoch=epoch,
                       reason="speech_disabled" if disabled else "weights_missing")
        self._held_epochs = waiting
        return bool(waiting)

    def _restore_retries(self) -> None:
        """A restart keeps each scheduled retry, with the time left, and the counted starts (SPEC-324, B6)."""
        now = datetime.now(UTC)
        for item_id, fields in self.store.scheduled_retries().items():
            try:
                left = max(0.0, (datetime.fromisoformat(fields["due"]) - now).total_seconds())
            except (KeyError, ValueError):
                left = 0.0
            self._retry_at[item_id] = (fields["epoch"], fields["step"], monotonic() + left)
            _trace(8, "start", "RETRY_RESTORED", self.service_operation, item_id=item_id, epoch=fields["epoch"],
                   step=fields["step"], in_seconds=int(left), used=fields.get("used", "-"))

    def _not_due_now(self) -> frozenset[str]:
        """Under changed: the items that wait for a retry time or a dependency; an entry of an older epoch is dropped."""
        now = monotonic()
        skip = set()
        for registry in (self._retry_at, self._held_deps):
            for item_id, (epoch, _step, due, *_rest) in list(registry.items()):
                item = self.store.item(item_id)
                if item is None or item["epoch"] != epoch or not pending(item):
                    del registry[item_id]
                elif registry is self._held_deps or due > now:
                    skip.add(item_id)
        return frozenset(skip)

    def _next_wake(self) -> float | None:
        """Seconds until the earliest scheduled retry or dependency recheck, or None when nothing is scheduled."""
        times = [entry[2] for entry in (*self._retry_at.values(), *self._held_deps.values())]
        return max(0.0, min(times) - monotonic()) if times else None

    def _observe(self, dependency: str, state: str, check: str | None = None) -> None:
        """The worker's own last observation of a dependency, with its time, for the Operations view (SPEC-324, B1). The host
        reads this file; a read of health never probes. Codes only: no address, no path."""
        path = self.instance / "dependencies.json"
        try:
            try:
                rows = json.loads(path.read_text())
            except (OSError, ValueError):
                rows = {}
            rows[dependency] = {"state": state, "check": check or "-",
                                "observed_at": datetime.now(UTC).isoformat(timespec="seconds")}
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_text(json.dumps(rows, sort_keys=True))
            os.replace(temporary, path)
        except OSError:
            pass

    def _recheck_dependencies(self) -> None:
        """Under changed: at most once per interval and per dependency, the worker's own check of that dependency for the units
        held on it; a pass releases those units only. A read of health never calls this."""
        if not self._held_deps:
            return
        now = monotonic()
        for dependency in sorted({entry[3] for entry in self._held_deps.values()}):
            held = {item_id: entry for item_id, entry in self._held_deps.items() if entry[3] == dependency}
            if min(entry[2] for entry in held.values()) > now:
                continue
            interval = failure_classes.dependency_recheck()
            check = self._check_dependency(dependency)
            if check is not None:
                self._observe(dependency, "down", check)
                _trace(9, "worker", "DEPENDENCY_CHECKED", self.service_operation, dependency=dependency,
                       outcome="down", check=check, held=len(held))
                for item_id, (epoch, step, _due, _dep) in held.items():
                    self._held_deps[item_id] = (epoch, step, monotonic() + interval, dependency)
                continue
            self._observe(dependency, "up")
            _trace(9, "worker", "DEPENDENCY_CHECKED", self.service_operation, dependency=dependency,
                   outcome="up", check="-", held=len(held))
            for item_id, (epoch, step, _due, _dep) in held.items():
                _trace(9, "worker", "UNITS_RELEASED", self.service_operation, item_id=item_id, epoch=epoch, step=step,
                       dependency=dependency)
                del self._held_deps[item_id]

    def _check_dependency(self, dependency: str) -> str | None:
        """The check of one dependency: None when it passes, else the code of the check that failed."""
        if dependency == "docling_runtime":
            from .converters import docling_route

            return None if docling_route.runtime()[0] == "available" else "docling_unavailable"
        from . import harness_worker

        harness_worker.SANDBOX_ENDPOINT = None   # a stale verification must not hide an outage
        try:
            harness_worker.sandbox_checked(lambda i, block, **facts: _trace(i, "worker", block, self.service_operation, **facts))
        except harness_worker.SandboxRefused as refusal:
            return refusal.check
        return None

    def _retry_or_hold(self, item: Row, step: str, unit: str, counted: int, result, trace) -> bool:
        """Under changed. A reversible failure is re-queued in the same epoch, at most `MAX_ATTEMPTS` starts in all; a failure
        that waits on a dependency is held with no attempt used. True when the result was taken here and nothing is
        finished. The class is chosen by `failure_classes.class_of` (SPEC-324, B2)."""
        if result.outcome not in ("failed", "skipped"):
            return False
        kind = failure_classes.class_of(result.reason, getattr(result, "detail", None), getattr(result, "check", None))
        dependency = "docling_runtime" if str(result.reason).startswith("docling") else "container_runtime"
        if dependency == "docling_runtime":
            self._observe("docling_runtime", "failing", result.reason)
        if kind == "dependency":
            self.store.release_attempt(unit)
            interval = failure_classes.dependency_recheck()
            self._held_deps[item["item_id"]] = (item["epoch"], step, monotonic() + interval, dependency)
            if dependency == "container_runtime":
                self._observe("container_runtime", "down", getattr(result, "check", None))
            trace(9, "UNITS_HELD", stage=step, dependency=dependency, reason=result.reason,
                  check=getattr(result, "check", None) or "-", recheck_s=int(interval))
            return True
        if kind != "reversible" or result.outcome != "failed":
            return False
        used = counted + 1
        if used >= MAX_ATTEMPTS:
            return False
        delay = failure_classes.retry_delays()[used - 1]
        due_at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat(timespec="microseconds")
        seq = self.store.schedule_retry(item, step, result.reason, due_at, used)
        self._retry_at[item["item_id"]] = (item["epoch"], step, monotonic() + delay)
        trace(9, "RETRY_SCHEDULED", stage=step, reason=result.reason, event=seq, used=used, limit=MAX_ATTEMPTS,
              delay_s=int(delay))
        return True

    def _work(self) -> None:
        operation = self.service_operation
        try:
            while not self.stopping.is_set():
                with self.changed:
                    if self.stopping.is_set():
                        break
                    if _update_paused():
                        # SPEC-324, B5: while an update closes the app, no queued request, no watched-folder intake and no unit starts.
                        self.changed.wait(1.0)
                        continue
                    if self.queue:
                        entry = self.queue[0]
                        item = None
                        operation = entry.operation
                    else:
                        entry = None
                        held = self._hold_media()
                        self._recheck_dependencies()
                        item = self.store.due(hold_media=held, skip=self._not_due_now())
                        if item is None:
                            timed = held and not getattr(self.roles.effective, "text_only", False)
                            waits = [value for value in (max(0.0, self._weights_retry_at - monotonic()) if timed else None,
                                                         self._next_wake()) if value is not None]
                            self.changed.wait(min(waits) if waits else None)
                            continue
                        operation = str(uuid7())
                        unit = str(uuid7())
                        step = "convert" if item["convert"] == "waiting" else "describe"
                        started = monotonic()
                        seq, recovering, counted = self.store.started(item, unit, step)
                        self.worker_state = {
                            "state": "working", "item": item["item_id"], "unit": unit, "step": step,
                        }
                        self.changed.notify_all()
                        _trace(8, step, "START_COMMITTED", operation, item_id=item["item_id"],
                               sha256=item["sha256"], epoch=item["epoch"], unit=unit,
                               step=step, event=seq, recovering=recovering)
                if entry is not None:
                    self._take(entry)
                else:
                    self._run_step(item, step, unit, operation, started, counted)
        except Exception as error:
            _trace(10, "worker", "WORK_ABORTED", operation, reason="unexpected",
                   error_class=_class(error))
            self.aborted = True
            self.stop()
        finally:
            with self.changed:
                self.worker_finished = True
                if self.close_requested:
                    self.store.close()
                self.changed.notify_all()
                _trace(8, "worker", "STOPPED", self.service_operation)

    def _take(self, entry: Submission | Restart) -> None:
        self._barrier(self.hooks.pre_take)
        with self.changed:
            if self.stopping.is_set():
                return
            self.queue.popleft()
            self.worker_state = {"state": "working"}
            if isinstance(entry, Submission):
                self.taking = entry
            _trace(8, "take", "DEQUEUED", entry.operation, queued=len(self.queue),
                   kind="submit" if isinstance(entry, Submission) else "again")
            if isinstance(entry, Restart):
                reused = held = None
                if entry.step == "describe":
                    reused = self.store.reopen_for_description(entry.item_id, entry.names)
                    if reused is None:
                        # No stored base to reuse: the request is dropped, never made a full restart
                        # (that would clear the note, and an earlier guide with it).
                        del self.restarts[entry.item_id]
                        kept = self.store.item(entry.item_id)
                        _trace(9, "again", "DROPPED", entry.operation, item_id=entry.item_id,
                               sha256=kept["sha256"] if kept is not None else "-", step="describe",
                               reason="base_unavailable")
                        self._idle()
                        return
                    entry.event = reused["epoch"]
                else:
                    held = self.store.item(entry.item_id)["base_note"]
                    entry.event = self.store.restart(entry.item_id, entry.names)
                restarted = self.store.item(entry.item_id)
                self.last_refusals.pop(restarted["sha256"], None)
                self.last_ended.pop(restarted["sha256"], None)
                del self.restarts[entry.item_id]
                _trace(8, "take", "RESTART_COMMITTED", entry.operation, item_id=entry.item_id,
                       baseline=entry.baseline, epoch=entry.event, names=len(self.store.names(entry.item_id)))
                if reused is None and held is not None:
                    # SPEC-114: a conversion drops the base a capped description kept.
                    _trace(8, "take", "BASE_DROPPED", entry.operation, item_id=entry.item_id,
                           sha256=restarted["sha256"], epoch=entry.event,
                           base_note_sha256=json.loads(held).get("sha256"))
                if reused is not None:
                    facts = {} if reused["base_epoch"] is None else {"base_epoch": reused["base_epoch"]}
                    _trace(9, "take", "SPEECH_BASE_REUSED" if reused["base_epoch"] is None else "BASE_REUSED",
                           entry.operation, item_id=entry.item_id,
                           sha256=restarted["sha256"], epoch=entry.event, unit=reused["unit"],
                           from_epoch=entry.baseline, **facts, note_sha256=reused["note_sha256"],
                           base_note_sha256=reused["base_sha256"])
                self._idle()
                return
            previous = self.store.item(entry.digest)

        media_deadline = monotonic() + TAKE_MEDIA_SECONDS if entry.hint == "media" else None
        refusal = None
        failure_class = None
        try:
            recognize_text = entry.hint == "text" and previous is not None and previous["kind"] == "unknown"
            digest, kind = self._hash(
                entry.path, entry.operation, "take",
                expected_sha256=entry.digest, recognize_text=recognize_text,
                hint=entry.hint, media_deadline=media_deadline,
            )
            if digest != entry.digest:
                refusal = (409, "changed_since_submitted")
                if media_deadline is None:
                    _trace(9, "take", "DIGEST_MISMATCH", entry.operation, sha256=entry.digest, verified=digest)
                else:
                    _trace(10, "take", "MEDIA_BOUNDARY_FAILED", entry.operation, stage="take",
                           sha256=entry.digest, verified=digest, submission_id=entry.id,
                           reason=refusal[1], error_class="DigestMismatch")
            elif entry.request_id is not None:
                _trace(9, "take", "ROUTE_SELECTED", entry.operation, sha256=digest, kind=kind,
                       text_hint=entry.hint == "text", format=entry.hint or "-")
        except DoorError as error:
            refusal = (error.status, error.code)
        except Exception as error:
            # Take-in is not a unit: an exception that escapes it ends this submission, not the worker.
            refusal, failure_class = (500, "unexpected"), _class(error)

        with self.changed:
            self.taking = None
            if self.stopping.is_set():
                return
            if refusal is None and media_deadline is not None and monotonic() >= media_deadline:
                refusal = (422, "media_timeout")
                _trace(10, "take", "MEDIA_BOUNDARY_FAILED", entry.operation, stage="take",
                       sha256=entry.digest, submission_id=entry.id, reason="media_timeout", error_class="Deadline")
            if refusal is None:
                try:
                    received = self.store.receive(entry.path, entry.digest, kind,
                                                   **({} if entry.names is None else {"names": entry.names}))
                except Exception as error:
                    refusal, failure_class = (500, "unexpected"), _class(error)
            if refusal is None:
                entry.outcome, item_id, epoch, seq = received
                self.last_refusals.pop(entry.digest, None)
                promoted = previous is not None and epoch != previous["epoch"]
                stored_kind = kind if previous is None or promoted else previous["kind"]
                if entry.id is not None:
                    entry.receipt = {"item_id": item_id, "epoch": epoch, "kind": stored_kind, "event": seq}
                _trace(8, "take", "RECEIPT_COMMITTED", entry.operation, sha256=entry.digest,
                       item_id=item_id, epoch=epoch, event=seq, outcome=entry.outcome,
                       kind=stored_kind, promoted=promoted,
                       previous_epoch=previous["epoch"] if previous is not None else "-",
                       submission_id=entry.id or "-", names=len(self.store.names(item_id)))
            else:
                entry.refusal = refusal
                if entry.id is None or (entry.request_id is not None and (previous is None or previous["kind"] == "unknown")):
                    self.last_refusals[entry.digest] = entry
                _trace(10 if failure_class else 9, "take", "RECEIPT_REFUSED", entry.operation,
                       sha256=entry.digest, reason=refusal[1], submission_id=entry.id or "-",
                       **({"error_class": failure_class} if failure_class else {}))
            self.ended.append(entry)
            self.last_ended.pop(entry.digest, None)
            self.last_ended[entry.digest] = entry
            if len(self.ended) > ENDED_LIMIT:
                old = self.ended.popleft()
                if self.last_ended.get(old.digest) is old:
                    del self.last_ended[old.digest]
                if old.id is not None:
                    del self.receipted_submissions[old.id]
                if self.last_refusals.get(old.digest) is old:
                    del self.last_refusals[old.digest]
            del self.submissions[(entry.path, entry.digest, entry.hint, entry.request_id)]
            self.pending_digests[entry.digest] -= 1
            if self.pending_digests[entry.digest] == 0:
                del self.pending_digests[entry.digest]
            self._idle()

    def _idle(self) -> None:
        self.worker_state = {"state": "idle"}
        self.changed.notify_all()

    def _inject(self, item: Row, step: str) -> None:
        """The test setting `MEMORY_OS_FAULT`: fail this unit, or end the process, after the start is durable."""
        fault = self.fault
        if fault is None or fault.mode == "cap" or (fault.sha256, fault.step) != (item["sha256"], step):
            return   # `cap` fires inside the description's passes, after the first pass (SPEC-114)
        _trace(10, step, "FAULT_FIRED", self.service_operation, sha256=fault.sha256, step=step, mode=fault.mode)
        if fault.mode == "exit":
            os._exit(70)
        raise RuntimeError("injected fault")

    def _run_step(self, item: Row, step: str, unit: str, operation: str, started: float,
                  counted: int = 0) -> None:
        self._barrier(self.hooks.post_start)
        if self.stopping.is_set():
            return
        identifiers = dict(zip(UNIT_IDENTIFIERS, (item["item_id"], item["sha256"], item["epoch"], unit)))

        def trace(importance, block, /, **facts):
            _trace(importance, step, block, operation, **identifiers, **facts)

        media = item["kind"] == "media"
        deadline = started + (1200 if step == "convert" else door_steps.DESCRIBE_SECONDS)
        if counted >= MAX_ATTEMPTS:
            # Three starts of this epoch's step did not finish it: give the unit up without reading the source.
            trace(10, "UNIT_FAILED", stage=step, reason="attempts_exhausted", attempt=counted)
            result = door_steps.StepResult("failed", "attempts_exhausted")
        else:
            try:
                self._inject(item, step)
                with vision_trace.unit(trace):
                    result = self._execute(item, step, unit, trace, started, deadline, media)
            except Exception as error:
                # A unit fails alone: whatever a step raised ends this unit, and the worker goes on.
                trace(10, "UNIT_FAILED", stage=step, reason="unexpected", error_class=_class(error))
                result = door_steps.StepResult("failed", "unexpected")
        with self.changed:
            if self.stopping.is_set():
                return
            if item["item_id"] in self._retry_at and self._retry_at[item["item_id"]][:2] == (item["epoch"], step):
                del self._retry_at[item["item_id"]]
            if result.outcome == "done" and getattr(result, "route", None) == "docling":
                self._observe("docling_runtime", "up")
            if self._retry_or_hold(item, step, unit, counted, result, trace):
                self._idle()
                return
            if (counted + 1 >= MAX_ATTEMPTS and result.outcome == "failed"
                    and failure_classes.class_of(result.reason, getattr(result, "detail", None)) == "reversible"):
                # The third start of a reversible failure: the unit ends exhausted, the last code stays in the trace.
                trace(10, "UNIT_FAILED", stage=step, reason="attempts_exhausted", attempt=counted + 1, last_reason=result.reason)
                result = door_steps.StepResult("failed", "attempts_exhausted")
            if media and result.outcome == "done":
                try:
                    completed = result.media_completed_at
                    if (monotonic() if completed is None else completed) >= deadline:
                        raise SourceRefusal("media_timeout" if step == "convert" else "model_budget")
                    if result.source_identity is None:
                        raise SourceRefusal("source_changed")
                    check_source_identity(item["source"], result.source_identity)
                    if completed is None and monotonic() >= deadline:
                        raise SourceRefusal("media_timeout" if step == "convert" else "model_budget")
                except (SourceRefusal, SourceError) as error:
                    trace(10, "MEDIA_BOUNDARY_FAILED", stage="publication", reason=str(error),
                          error_class=type(error).__name__)
                    result = door_steps.StepResult("failed", str(error))
                except Exception as error:
                    trace(10, "UNIT_FAILED", stage="publication", reason="unexpected", error_class=_class(error))
                    result = door_steps.StepResult("failed", "unexpected")
            duration = int((monotonic() - started) * 1000)
            # A description whose budget grew with its windows is checked against its own deadline (SPEC-072).
            if step == "describe" and result.outcome == "done" and monotonic() >= (deadline if result.deadline is None else result.deadline):
                trace(10, "PUBLICATION_REFUSED", reason="model_budget")
                result = door_steps.StepResult(
                    "failed", "model_budget",
                    # The base the failure leaves names no model (SPEC-114, P1); a recording kept as current gets its note's model
                    # back where the result is committed below.
                    model=None,
                )
            needs_identity = step == "describe" and item["kind"] in ({"pptx"} | SHEET_KINDS)
            if not media and result.outcome == "done" and (needs_identity or result.source_identity is not None):
                try:
                    if result.source_identity is None:
                        raise SourceError("source_changed")
                    check_source_identity(item["source"], result.source_identity)
                except SourceError as error:
                    trace(10, "PUBLICATION_REFUSED", reason=str(error), error_class=type(error).__name__)
                    result = door_steps.StepResult("failed", str(error), route=result.route)
            if step == "convert":
                # A description is due after every conversion that ends `done`: with no text role its unit ends at
                # once `skipped / model_not_configured`, for a PDF as for text and media.
                describe_due = result.outcome == "done"
                staged = self.store.checkpoint_count(item) if media else 0
                seq = self.store.finish(
                    item, unit, result.outcome, result.reason, result.route, result.note, duration,
                    pages=result.pages, model=result.model, describe_due=describe_due,
                    provenance=result.provenance, jobs_not_run=result.jobs_not_run,
                    check=getattr(result, "check", None),
                )
                if result.outcome == "done":
                    # A new note is stored: the receipts and assets of this digest's earlier epochs go (SPEC-090).
                    docling_route.prune(item["sha256"], item["epoch"])
                if media:
                    trace(8, "SPEECH_CHECKPOINT_CLEARED", cores=staged, event=seq)
                if result.outcome == "done":
                    trace(8, "DESCRIPTION_DECIDED", describe_due=describe_due)
            else:
                model = result.model
                if media and result.outcome != "done" and self.store.describe_only(item):
                    # The note kept as current keeps its model (none for a base note).
                    model = json.loads(item["note"])["header"].get("enriched_by")
                if result.route == "harness" and result.outcome == "done":
                    from .harness_note_reader import read_note

                    seq = self.store.finish_accepted_harness_description(
                        item, unit, result.note["markdown"].encode("utf-8"), model, duration,
                        read_note=read_note, item_map=result.harness_item_map, reason=result.reason or "described",
                    )
                else:
                    seq = self.store.finish_description(
                        item, unit, result.outcome, result.reason, model, result.note, duration,
                        fragment_metadata=getattr(result, "fragment_metadata", None),
                        check=getattr(result, "check", None),
                    )
            kept = {} if step == "convert" else {"base_kept": int(self.store.keeps_base(item, result.outcome, result.reason))}
            trace(8, "RESULT_COMMITTED", step=step, event=seq, outcome=result.outcome, ms=duration,
                  note_sha256=result.note["sha256"] if result.note else "-", reason=result.reason or "-", **kept)
            self._idle()

    def _execute(self, item: Row, step: str, unit: str, trace, started: float, deadline: float, media: bool):
        def confirm_attempt():
            with self.changed:
                self.store.require_unit(item, unit, "convert")

        if step == "convert" and media:
            return door_steps.convert(
                item, self.roles, trace, checkpoints=self.store.fenced_checkpoints(item, unit, self.changed),
                deadline=deadline, cancelled=self.stopping.is_set, conversion_unit=unit,
                confirm_attempt=confirm_attempt,
            )
        if step == "convert" and item["kind"] in docling_route.SWITCHED:
            # The kinds that Docling converts by default take the unit's deadline, its fence and the service's stop.
            return door_steps.convert(item, self.roles, trace, conversion_unit=unit, deadline=deadline,
                                      confirm_attempt=confirm_attempt, cancelled=self.stopping.is_set)
        if step == "convert":
            return door_steps.convert(item, self.roles, trace, conversion_unit=unit)
        capped = self.fault is not None and self.fault.mode == "cap" and self.fault.sha256 == item["sha256"]
        with self.changed:
            names = self.store.names(item["item_id"])   # SPEC-113: read once, when the unit starts; no later write changes a pass
        return door_steps.describe(item, self.roles, trace, started + door_steps.DESCRIBE_SECONDS,
                                   self.stopping.is_set, self.instance,
                                   **({"names": names} if names else {}), **({"fault_cap": True} if capped else {}))
