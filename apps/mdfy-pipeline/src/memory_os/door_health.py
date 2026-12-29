"""Content-free, bounded observation under the worker's own condition."""

import os
from datetime import datetime
from time import monotonic

from . import failure_classes, later_reading
from .door import Door, DoorError, Restart
from .door_store import MAX_ATTEMPTS, timestamp

# Read only current due/failed steps through the store's partial indexes. The last part: files whose note stands and whose last whole
# start failed; they are offered with the failures of their reason, for another start.
# No archived note, item name, event body, worker identifier or secret is returned.
# A file that a renewal left with its old note is no failure to repair one by one: `older_methods` lists it, with the reason.
_STEPS = """
SELECT item_id, epoch, kind, 'convert', stage_at, convert, substr(reason, 1, 64)
FROM items INDEXED BY due_convert WHERE convert = 'waiting'
UNION ALL
SELECT item_id, epoch, kind, 'describe', describe_at, describe, substr(describe_reason, 1, 64)
FROM items INDEXED BY due_describe WHERE describe = 'waiting'
UNION ALL
SELECT item_id, epoch, kind, 'convert', stage_at, convert, substr(reason, 1, 64)
FROM items INDEXED BY failed_convert WHERE convert IN ('failed', 'unsupported')
UNION ALL
SELECT item_id, epoch, kind, 'describe', describe_at, describe, substr(describe_reason, 1, 64)
FROM items INDEXED BY failed_describe WHERE describe = 'failed'
UNION ALL
SELECT item_id, epoch, kind, reread_step, stage_at, 'given_back', substr(reread_failed, 1, 64)
FROM items INDEXED BY failed_reread WHERE reread_failed IS NOT NULL
AND NOT EXISTS (SELECT 1 FROM events WHERE seq = items.epoch AND json_extract(fields, '$.renewal'))
LIMIT 10001
"""
# SPEC-324, Amendment 1, C3: every code of the class table and every check code is shown as it is; `step_failed` stands only for a
# code that is in neither (a new code with no row yet), so no known reason is lost on its way to the status.
# The last two are not of the container runtime: they say why a local reread of a file was refused.
CHECK_CODES = frozenset({"docker_unavailable", "docker_timeout", "docker_missing", "context_not_local", "image_missing", "image_mismatch",
                         "page_model_text_would_be_lost", "text_would_be_lost"})
_ERRORS = frozenset({code for codes in failure_classes.TABLE.values() for code in codes} | CHECK_CODES
                    | {"unsupported", "conversion_failed", "description_failed", "model_not_configured"})
# A skipped step that is no news for the person: nothing to read, or no description model was ever set up.
_QUIET = frozenset({"no_eligible_text"})


def summary(door: Door) -> dict:
    with door.changed:
        door._admitting()
        # Abort an expensive read before it can monopolise the worker.
        deadline = monotonic() + 0.2
        worker = door.worker_state
        rows = door.store.db.execute(_STEPS)
        groups = {}
        restart = set()
        latest = None
        now = datetime.fromisoformat(timestamp())

        def observe(stage, state, reason, attempts, since=None, retry_ms=None, check=None):
            key = stage, state, reason, attempts, check
            group = groups.setdefault(key, dict(stage=stage, state=state, reason=reason, attempts=attempts,
                                                count=0, oldestWaitMs=None, retryInMs=None, check=check))
            group["count"] += 1
            if since is not None:
                elapsed = int((now - datetime.fromisoformat(since)).total_seconds() * 1000)
                if elapsed < 0:
                    raise DoorError(503, "clock_skew")
                group["oldestWaitMs"] = max(group["oldestWaitMs"] or 0, elapsed)
            if retry_ms is not None:
                group["retryInMs"] = retry_ms if group["retryInMs"] is None else min(group["retryInMs"], retry_ms)

        for entry in door.queue:
            if isinstance(entry, Restart):
                restart.add(entry.item_id)
                observe("restart", "eligible", "restart", 0, entry.enqueued_at)
            else:
                observe("submission", "eligible", "queued", 0, entry.enqueued_at)
        if door.taking is not None:
            observe("submission", "running", "taking_in", 1)
        for_pictures = door._reading.waiting()
        reading = door._reading.running[0] if door._reading.running is not None else None
        if reading is not None:
            observe("convert", "running", "working", 0)
        for number, (item, epoch, kind, stage, at, status, code) in enumerate(rows):
            if number >= 10000 or monotonic() >= deadline:
                raise DoorError(503, "observation_limit")
            check = None
            if status == "given_back":      # the note stands under an epoch of its own: the starts are those of the last epoch that had one
                epoch = door.store.db.execute("SELECT max(epoch) FROM attempts WHERE item_id=? AND step=?", (item, stage)).fetchone()[0]
                # and so is the check that failed there: it says what to repair, as for a step that was skipped
                ended = door.store.db.execute(
                    "SELECT json_extract(fields, '$.check') FROM events WHERE item_id=? AND change='step_finished' "
                    "AND json_extract(fields, '$.epoch')=? AND json_extract(fields, '$.step')=? ORDER BY seq DESC LIMIT 1",
                    (item, epoch, stage)).fetchone()
                check = ended[0] if ended else None
            attempts = door.store.db.execute(
                "SELECT count(*) FROM attempts WHERE item_id=? AND epoch=? AND step=? AND released=0",
                (item, epoch, stage)).fetchone()[0]
            if status != "waiting":
                reason = code if code in _ERRORS else ("unsupported" if status == "unsupported" else "step_failed")
                observe(stage, "exhausted" if reason == "attempts_exhausted" else "failed", reason, attempts, check=check)
                if latest is None or at > latest["at"]:
                    latest = dict(at=at, reason=reason)
            elif worker.get("item") == item and item != reading:
                observe(stage, "running", "working", attempts)
            elif item in restart:
                continue
            elif attempts >= MAX_ATTEMPTS:
                observe(stage, "exhausted", "attempts_exhausted", attempts, at)
            elif item in door._held_deps and door._held_deps[item][:2] == (epoch, stage):
                # SPEC-324: held on a dependency; read from the worker's own last observation, never probed here.
                held = door._dep.get(door._held_deps[item][3])
                observe(stage, "held", held.code if held and held.code != "-" else "harness_runtime_unavailable", attempts, at,
                        max(0, int((door._held_deps[item][2] - monotonic()) * 1000)))
            elif stage == "describe" and door._held_by("describe") is not None:
                code, seconds = door._held_by("describe")
                observe(stage, "held", code, attempts, at, seconds * 1000)
            elif stage == "describe" and item in for_pictures:
                # SPEC-327 B2.6: the description waits for pictures that an outage of the page model left.
                observe(stage, "held", later_reading.WAITING, attempts, at)
            elif item in door._retry_at and door._retry_at[item][:2] == (epoch, stage):
                observe(stage, "eligible", "retry", attempts, at, max(0, int((door._retry_at[item][2] - monotonic()) * 1000)))
            elif kind == "media" and stage == "convert" and door._held_epochs.get(item) == epoch:
                # Only the worker decides that weights or policy hold an item. A read cannot probe or release it.
                text_only = getattr(door.roles.effective, "text_only", False)
                reason = "speech_disabled" if text_only else "weights_missing"
                observe(stage, "held", reason, attempts, at)
            else:
                observe(stage, "eligible", "retry" if attempts else "queued", attempts, at)
        for entry in door.store.unread.values():
            # SPEC-327 B2.6: pictures nobody will read by itself wait for a person, in one group.
            if door._reading.word(entry.item_id) == "person":
                observe("convert", "failed", later_reading.PAGES, 0, entry.at)
        configured = os.environ.get("MEMORY_OS_DSH_PROFILE") is not None
        recovering = set(door._recover_ids)     # opened again in the turns that follow: waiting for its turn, not for an image
        kept_back = door._reading.kept_back()   # opened again after their pictures: they wait as the other descriptions of that group do
        for (item, stage), (_epoch, reason, check, _daemon, at) in door.store.skipped.items():
            if item in recovering:
                observe(stage, "eligible", "queued", 0, at)
                continue
            if item in kept_back:
                observe(stage, "held", later_reading.WAITING, 0, at)
                continue
            if reason in _QUIET or (reason == "model_not_configured" and not configured):
                continue
            observe(stage, "skipped", reason if reason in _ERRORS else "step_failed", 0, at, check=check)
        return dict(activity="busy" if worker["state"] == "working" else "idle",
                    groups=list(groups.values()), latestError=latest, attemptLimit=MAX_ATTEMPTS)
