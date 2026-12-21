"""Content-free, bounded observation under the worker's own condition."""

from datetime import datetime
from time import monotonic

from .door import Door, DoorError, Restart
from .door_store import MAX_ATTEMPTS, timestamp

# Read only current due/failed steps through the store's partial indexes.
# No archived note, item name, event body, worker identifier or secret is returned.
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
LIMIT 10001
"""
_ERRORS = frozenset({"attempts_exhausted", "unsupported_format", "source_changed", "source_missing",
                     "model_timeout", "model_unreachable", "model_answer_invalid", "empty_source",
                     "unsupported", "conversion_failed", "description_failed", "unexpected"})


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

        def observe(stage, state, reason, attempts, since=None, retry_ms=None):
            key = stage, state, reason, attempts
            group = groups.setdefault(key, dict(stage=stage, state=state, reason=reason, attempts=attempts,
                                                count=0, oldestWaitMs=None, retryInMs=None))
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
        for number, (item, epoch, kind, stage, at, status, code) in enumerate(rows):
            if number >= 10000 or monotonic() >= deadline:
                raise DoorError(503, "observation_limit")
            attempts = door.store.db.execute(
                "SELECT count(*) FROM attempts WHERE item_id=? AND epoch=? AND step=? AND released=0",
                (item, epoch, stage)).fetchone()[0]
            if status != "waiting":
                reason = code if code in _ERRORS else ("unsupported" if status == "unsupported" else "step_failed")
                observe(stage, "exhausted" if reason == "attempts_exhausted" else "failed", reason, attempts)
                if latest is None or at > latest["at"]:
                    latest = dict(at=at, reason=reason)
            elif worker.get("item") == item:
                observe(stage, "running", "working", attempts)
            elif item in restart:
                continue
            elif attempts >= MAX_ATTEMPTS:
                observe(stage, "exhausted", "attempts_exhausted", attempts, at)
            elif item in door._held_deps and door._held_deps[item][:2] == (epoch, stage):
                # SPEC-324: held on the container runtime; read from the worker's own last observation, never probed here.
                observe(stage, "held", "harness_runtime_unavailable", attempts, at,
                        max(0, int((door._held_deps[item][2] - monotonic()) * 1000)))
            elif item in door._retry_at and door._retry_at[item][:2] == (epoch, stage):
                observe(stage, "eligible", "retry", attempts, at, max(0, int((door._retry_at[item][2] - monotonic()) * 1000)))
            elif kind == "media" and stage == "convert" and door._held_epochs.get(item) == epoch:
                # Only the worker decides that weights or policy hold an item. A read cannot probe or release it.
                text_only = getattr(door.roles.effective, "text_only", False)
                reason = "speech_disabled" if text_only else "weights_missing"
                observe(stage, "held", reason, attempts, at)
            else:
                observe(stage, "eligible", "retry" if attempts else "queued", attempts, at)
        return dict(activity="busy" if worker["state"] == "working" else "idle",
                    groups=list(groups.values()), latestError=latest, attemptLimit=MAX_ATTEMPTS)
