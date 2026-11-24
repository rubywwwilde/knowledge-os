"""Schedule the local Door's requests and project its current state for callers."""

import json
import logging
import os
import re
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from sqlite3 import Row
from threading import Condition, Event, Thread
from time import monotonic
from uuid import UUID, uuid7

from . import door_steps
from .door_source import TAKE_MEDIA_SECONDS, MediaHashLane, SourceRefusal, check_media_source, hash_source
from .routes import HINTS
from .door_store import MAX_ATTEMPTS, SCHEMA_VERSION, DoorStore, pending, timestamp
from .model_roles import ModelError, ModelRoles
from .reader import SourceError, check_source_identity


CONTRACT = "memory-os-door/2"
QUEUE_LIMIT = 10_000
ENDED_LIMIT = 10_000
DIGEST = re.compile(r"[0-9a-f]{64}")
Barrier = Callable[[Event], None]
Cancellation = Callable[[], bool]
logger = logging.getLogger(__name__)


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
    """Read `MEMORY_OS_FAULT` (`raise:<sha256>:<step>` or `exit:<sha256>:<step>`) once at startup.

    Any other value raises ValueError; an unset or empty variable arms nothing.
    """
    value = (os.environ if environment is None else environment).get("MEMORY_OS_FAULT")
    if not value:
        return None
    mode, _, rest = value.partition(":")
    digest, _, step = rest.partition(":")
    if mode not in ("raise", "exit") or not DIGEST.fullmatch(digest) or step not in ("convert", "describe"):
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
    outcome: str = "queued"
    refusal: tuple[int, str] | None = None
    receipt: dict | None = None


@dataclass
class Restart:
    item_id: str
    baseline: int
    operation: str
    event: int | None = None
    step: str = "full"  # "describe" keeps the stored transcript and runs the description alone


def _trace(importance: int, function: str, block: str, operation: str, /, **facts) -> None:
    details = " ".join(f"{key}={value}" for key, value in facts.items())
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
        self.submissions: dict[tuple[str, str, str | None], Submission] = {}
        self.media_submissions: dict[str, Submission] = {}
        self.media_hash_lane = MediaHashLane()
        self.pending_digests: Counter[str] = Counter()
        self.restarts: dict[str, Restart] = {}
        self.ended: deque[Submission] = deque()
        self.last_refusals: dict[str, Submission] = {}
        self.worker_state = {"state": "idle"}
        self.close_requested = False
        self.worker_finished = False

    def start(self) -> None:
        self.store = DoorStore(self.instance)
        self.started_at = timestamp()
        _trace(8, "start", "STORE_OPENED", self.service_operation, head=self.store.head(),
               due=self.store.due_count(), schema_version=SCHEMA_VERSION,
               page_configured=bool(self.roles.page), text_configured=bool(self.roles.text))
        # A caller's own roles object (a test double) may not describe its recipients.
        for role, recipient, key_sent in getattr(self.roles, "configured", lambda: ())():
            _trace(8, "start", "MODEL_ROLE_CONFIGURED", self.service_operation,
                   role=role, recipient=recipient, key_sent=key_sent)
        if self.fault is not None:
            _trace(10, "start", "FAULT_ARMED", self.service_operation, sha256=self.fault.sha256,
                   step=self.fault.step, mode=self.fault.mode)
        self.worker.start()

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
               expected_sha256: str | None = None) -> dict:
        hinted = format is not None or expected_sha256 is not None
        if hinted and (format not in HINTS or not isinstance(expected_sha256, str)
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
            key = (path, digest, format)
            entry = self.submissions.get(key)
            if entry is None:
                self._capacity()
                entry = Submission(path, digest, operation, format, str(uuid7()) if format == "media" else None)
                self.submissions[key] = entry
                if entry.id is not None:
                    self.media_submissions[entry.id] = entry
                self.pending_digests[digest] += 1
                self.queue.append(entry)
                self.changed.notify_all()
                block = "QUEUED"
            else:
                block = "JOINED"
            _trace(9, "submit", block, operation, sha256=digest, queued=len(self.queue),
                   queued_operation=entry.operation, submission_id=entry.id or "-")

            if format == "media":
                return self._submission_note(entry)

            def snapshot() -> dict:
                if entry.refusal:
                    raise DoorError(*entry.refusal)
                result = self._note(digest, observe_refusal=False)
                result["submission"] = {"sha256": digest, "outcome": entry.outcome}
                return result

            return self._wait(snapshot, wait_seconds, operation, cancelled)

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
            cancelled: Cancellation | None = None, *, submission_id: str | None = None) -> dict:
        with self.changed:
            self._admitting()
            canonical = _ref(ref)
            if submission_id is not None:
                entry = self.media_submissions.get(submission_id)
                if entry is None or entry.digest != canonical:
                    raise DoorError(404, "submission_not_found")
                return self._wait(lambda: self._submission_note(entry), wait_seconds, operation, cancelled)
            return self._wait(lambda: self._note(canonical), wait_seconds, operation, cancelled)

    def again(self, ref: str, wait_seconds: int, operation: str,
              cancelled: Cancellation | None = None, *, step: str = "full") -> dict:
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
                entry = Restart(item_id, item["epoch"], operation, step=step)
                self.restarts[item_id] = entry
                self.queue.append(entry)
                self.changed.notify_all()
                block = "QUEUED"
            else:
                if step == "full":
                    entry.step = "full"  # a full request upgrades a pending describe-only restart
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

        Order: not media, epoch not final, no base, then whatever the description's authorization
        says for this digest now. A pending restart is joined instead (a non-media item is still refused).
        """
        refusal = None
        if item["kind"] != "media":
            refusal = (422, "step_not_supported")
        elif not pending_restart:
            provenance = json.loads(item["provenance"]) if item["provenance"] else {}
            if not self._final(item):
                refusal = (409, "epoch_not_final")
            elif item["convert"] != "done" or not provenance.get("note_sha256"):
                refusal = (409, "base_unavailable")
            else:
                try:
                    self.roles.authorized_speech_role(item["sha256"])
                except ModelError as error:
                    refusal = (409, str(error))
        if refusal is not None:
            _trace(9, "again", "REFUSED", operation, item_id=item["item_id"], sha256=item["sha256"],
                   step="describe", reason=refusal[1])
            raise DoorError(*refusal)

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
            "models": {"text": bool(self.roles.text), "page": bool(self.roles.page), "flag": False},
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
        reply.update(state=state, stage=stage, reason=reason, review=review, blocked=[],
                     stages={"convert": convert, "describe": describe}, **self._runtime())
        return reply

    def _final(self, item: Row) -> bool:
        return (not pending(item) and item["sha256"] not in self.pending_digests
                and item["item_id"] not in self.restarts)

    def changes(self, after_event: int, limit: int, item: str | None, operation: str) -> dict:
        with self.changed:
            self._admitting()
            if not 0 <= after_event <= self.store.head():
                raise DoorError(400, "invalid_cursor")
            if not 1 <= limit <= 1000:
                raise DoorError(400, "invalid_limit")
            item_id = self._recorded(item)["item_id"] if item is not None else None
            reply = self.store.changes(after_event, limit, item_id)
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
                "stages": ["convert", "describe"], "queued": len(self.queue), "not_final": not_final,
                "started_at": self.started_at, **self._runtime(),
            }

    def _work(self) -> None:
        operation = self.service_operation
        try:
            while not self.stopping.is_set():
                with self.changed:
                    if self.stopping.is_set():
                        break
                    if self.queue:
                        entry = self.queue[0]
                        item = None
                        operation = entry.operation
                    else:
                        entry = None
                        item = self.store.due()
                        if item is None:
                            self.changed.wait()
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
            _trace(8, "take", "DEQUEUED", entry.operation, queued=len(self.queue),
                   kind="submit" if isinstance(entry, Submission) else "again")
            if isinstance(entry, Restart):
                reused = None
                if entry.step == "describe":
                    reused = self.store.reopen_for_description(entry.item_id)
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
                    entry.event = self.store.restart(entry.item_id)
                restarted = self.store.item(entry.item_id)
                self.last_refusals.pop(restarted["sha256"], None)
                del self.restarts[entry.item_id]
                _trace(8, "take", "RESTART_COMMITTED", entry.operation, item_id=entry.item_id,
                       baseline=entry.baseline, epoch=entry.event)
                if reused is not None:
                    _trace(9, "take", "SPEECH_BASE_REUSED", entry.operation, item_id=entry.item_id,
                           sha256=restarted["sha256"], epoch=entry.event, unit=reused["unit"],
                           from_epoch=entry.baseline, note_sha256=reused["note_sha256"],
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
                expected_sha256=entry.digest if entry.hint else None, recognize_text=recognize_text,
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
        except DoorError as error:
            refusal = (error.status, error.code)
        except Exception as error:
            # Take-in is not a unit: an exception that escapes it ends this submission, not the worker.
            refusal, failure_class = (500, "unexpected"), _class(error)

        with self.changed:
            if self.stopping.is_set():
                return
            if refusal is None and media_deadline is not None and monotonic() >= media_deadline:
                refusal = (422, "media_timeout")
                _trace(10, "take", "MEDIA_BOUNDARY_FAILED", entry.operation, stage="take",
                       sha256=entry.digest, submission_id=entry.id, reason="media_timeout", error_class="Deadline")
            if refusal is None:
                try:
                    received = self.store.receive(entry.path, entry.digest, kind)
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
                       submission_id=entry.id or "-")
            else:
                entry.refusal = refusal
                if entry.id is None:
                    self.last_refusals[entry.digest] = entry
                _trace(10 if failure_class else 9, "take", "RECEIPT_REFUSED", entry.operation,
                       sha256=entry.digest, reason=refusal[1], submission_id=entry.id or "-",
                       **({"error_class": failure_class} if failure_class else {}))
            self.ended.append(entry)
            if len(self.ended) > ENDED_LIMIT:
                old = self.ended.popleft()
                if old.id is not None:
                    del self.media_submissions[old.id]
                if self.last_refusals.get(old.digest) is old:
                    del self.last_refusals[old.digest]
            del self.submissions[(entry.path, entry.digest, entry.hint)]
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
        if fault is None or (fault.sha256, fault.step) != (item["sha256"], step):
            return
        _trace(10, step, "FAULT_FIRED", self.service_operation, sha256=fault.sha256, step=step, mode=fault.mode)
        if fault.mode == "exit":
            os._exit(70)
        raise RuntimeError("injected fault")

    def _run_step(self, item: Row, step: str, unit: str, operation: str, started: float,
                  counted: int = 0) -> None:
        self._barrier(self.hooks.post_start)
        if self.stopping.is_set():
            return
        identifiers = {"item_id": item["item_id"], "sha256": item["sha256"],
                       "epoch": item["epoch"], "unit": unit}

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
                result = self._execute(item, step, unit, trace, started, deadline, media)
            except Exception as error:
                # A unit fails alone: whatever a step raised ends this unit, and the worker goes on.
                trace(10, "UNIT_FAILED", stage=step, reason="unexpected", error_class=_class(error))
                result = door_steps.StepResult("failed", "unexpected")
        with self.changed:
            if self.stopping.is_set():
                return
            if media and result.outcome == "done":
                try:
                    if monotonic() >= deadline:
                        raise SourceRefusal("media_timeout" if step == "convert" else "model_budget")
                    if result.source_identity is None:
                        raise SourceRefusal("source_changed")
                    check_source_identity(item["source"], result.source_identity)
                    if monotonic() >= deadline:
                        raise SourceRefusal("media_timeout" if step == "convert" else "model_budget")
                except (SourceRefusal, SourceError) as error:
                    trace(10, "MEDIA_BOUNDARY_FAILED", stage="publication", reason=str(error),
                          error_class=type(error).__name__)
                    result = door_steps.StepResult("failed", str(error))
                except Exception as error:
                    trace(10, "UNIT_FAILED", stage="publication", reason="unexpected", error_class=_class(error))
                    result = door_steps.StepResult("failed", "unexpected")
            duration = int((monotonic() - started) * 1000)
            if step == "convert":
                describe_due = result.outcome == "done" and (item["kind"] in ("text", "media") or bool(self.roles.text))
                staged = self.store.checkpoint_count(item) if media else 0
                seq = self.store.finish(
                    item, unit, result.outcome, result.reason, result.route, result.note, duration,
                    pages=result.pages, model=result.model, describe_due=describe_due,
                    provenance=result.provenance,
                )
                if media:
                    trace(8, "SPEECH_CHECKPOINT_CLEARED", cores=staged, event=seq)
                if result.outcome == "done":
                    trace(8, "DESCRIPTION_DECIDED", describe_due=describe_due)
            else:
                if result.outcome == "done" and monotonic() >= started + door_steps.DESCRIBE_SECONDS:
                    trace(10, "PUBLICATION_REFUSED", reason="model_budget")
                    result = door_steps.StepResult(
                        "failed", "model_budget", model=None if item["kind"] in ("text", "media") else result.model,
                    )
                model = result.model
                if media and result.outcome != "done" and self.store.describe_only(item):
                    # The note kept as current keeps its model (none for a base note).
                    model = json.loads(item["note"])["header"].get("enriched_by")
                seq = self.store.finish_description(
                    item, unit, result.outcome, result.reason, model, result.note, duration,
                )
            trace(8, "RESULT_COMMITTED", step=step, event=seq, outcome=result.outcome, ms=duration,
                  note_sha256=result.note["sha256"] if result.note else "-", reason=result.reason or "-")
            self._idle()

    def _execute(self, item: Row, step: str, unit: str, trace, started: float, deadline: float, media: bool):
        if step == "convert" and media:
            return door_steps.convert(
                item, self.roles, trace, checkpoints=self.store.fenced_checkpoints(item, unit, self.changed),
                deadline=deadline, cancelled=self.stopping.is_set,
            )
        if step == "convert":
            return door_steps.convert(item, self.roles, trace)
        return door_steps.describe(item, self.roles, trace, started + door_steps.DESCRIBE_SECONDS)
