"""The ceilings of the paid acceptance runs of SPEC-326, as a guard the runner passes every call through.

Rules (nothing here calls a provider):
- `reserve` books the route's MAXIMUM per call (never the caller's estimate) BEFORE the call, one reservation for every hedged copy of a step, and refuses (raises `Ceiling`) when the route's ceiling, the task's total or the shared
  stand's total would pass. A refused call is never sent.
- `settle` replaces the reservation with the real cost; a cost that is missing, unreadable or negative is booked at the route's
  conservative maximum per call (`MAX_CALL_USD`), never at zero; a call that failed after it may have been sent settles the same way.
- Counters are lock-safe and persistent: one lock inside the process (hedged calls run in threads) and a file lock around a
  read-modify-write of the stand file, which holds the stand total and every route's calls, spend and holds; a restart or a second runner
  starts from them, and a file with no readable `spent` stops the run. The stand ceiling is the owner's grant for the two specs together (DEC-434).
Figures: the spec's "Paid run" table (expected spend about USD 0.5, ceiling USD 2.5)."""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import sys
import threading
from pathlib import Path

# route -> (expected calls, ceiling in USD, conservative maximum per call in USD)
ROUTES = {
    "harness_extract_flash": (208, 1.0, 0.03),    # the candidate on 4 T-388 originals (64) and the 6d7b4fb baseline on 9 public notes (144)
    "direct_extract_qwen": (37, 0.3, 0.03),       # the candidate on 13 notes (30) and the hidden part's about 3 notes (7)
    "answers_candidate": (264, 0.6, 0.02),        # 24 T-388 answers, 5 to 11 calls each (120 to 264)
    "judge_qwen": (300, 0.6, 0.01),               # link-object paraphrases, 26 same-fact checks, answer scoring
}
TOTAL_USD = 2.5            # this task
STAND_USD = 3.8            # both specs on the shared stand (the owner's grant of DEC-434)
CALLS_FACTOR = 2           # a route may make at most this many times its expected calls


class Ceiling(Exception):
    """A call or a spend that would pass a ceiling."""


class Reservation:
    def __init__(self, route: str, usd: float):
        self.route, self.usd, self.done = route, usd, False


class Budget:
    """With a `stand_file` the file is the one record: its totals and per-route counters are read at every reservation, so a restart or
    a second runner starts from what was already booked. Without one the counters live in memory (tests, dry runs)."""

    def __init__(self, routes=None, total=TOTAL_USD, stand_file: Path | None = None, stand_total=STAND_USD):
        self.routes = dict(routes or ROUTES)
        self.total, self.stand_total, self.stand_file = total, stand_total, Path(stand_file) if stand_file else None
        self._memory = {"spent": 0.0, "routes": {}}
        self._lock = threading.RLock()

    @property
    def spent(self) -> dict:
        with self._lock, self._stand() as (state, _save):
            return {r: float(state["routes"].get(r, {}).get("spent", 0.0)) for r in self.routes}

    @property
    def held(self) -> dict:
        with self._lock, self._stand() as (state, _save):
            return {r: float(state["routes"].get(r, {}).get("held", 0.0)) for r in self.routes}

    @property
    def calls(self) -> dict:
        with self._lock, self._stand() as (state, _save):
            return {r: int(state["routes"].get(r, {}).get("calls", 0)) for r in self.routes}

    # -- the record, shared across processes --------------------------------------------------------------------------------
    @contextlib.contextmanager
    def _stand(self):
        if self.stand_file is None:
            yield self._memory, lambda new: self._memory.update(new)
            return
        self.stand_file.parent.mkdir(parents=True, exist_ok=True)
        self.stand_file.touch(exist_ok=True)
        with open(self.stand_file, "r+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                handle.seek(0)
                text = handle.read().strip()
                state = json.loads(text) if text else {"spent": 0.0, "routes": {}}
                if not isinstance(state, dict) or not _good(state.get("spent")):
                    raise Ceiling("the stand file holds no readable `spent`: refusing to spend")
                state.setdefault("routes", {})

                def save(new):
                    handle.seek(0)
                    handle.truncate()
                    handle.write(json.dumps(new))
                    handle.flush()
                yield state, save
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    # -- the guard ------------------------------------------------------------------------------------------------------------
    def reserve(self, route: str) -> Reservation:
        """Book the route's maximum for one call (never an estimate of the caller) or raise `Ceiling`."""
        return self.reserve_many(route, 1)[0]

    def reserve_many(self, route: str, copies: int) -> list:
        """Book the maximum of `copies` calls at once (the hedged copies of one step), all or none."""
        if route not in self.routes:
            raise Ceiling(f"unknown route {route}")
        calls, ceiling, maximum = self.routes[route]
        usd = maximum * copies
        with self._lock, self._stand() as (state, save):
            mine = state["routes"].setdefault(route, {"calls": 0, "spent": 0.0, "held": 0.0})
            if mine["calls"] + copies > calls * CALLS_FACTOR:
                raise Ceiling(f"{route}: calls over {calls * CALLS_FACTOR}")
            if mine["spent"] + mine["held"] + usd > ceiling + 1e-12:
                raise Ceiling(f"{route}: spend over the route ceiling {ceiling}")
            used = sum(r["spent"] + r["held"] for r in state["routes"].values())
            if used + usd > self.total + 1e-12:
                raise Ceiling(f"total over {self.total}")
            if state["spent"] + usd > self.stand_total + 1e-12:
                raise Ceiling(f"stand total over {self.stand_total}")
            mine["calls"] += copies
            mine["held"] += usd
            save({**state, "spent": state["spent"] + usd})
            return [Reservation(route, maximum) for _ in range(copies)]

    def settle(self, reservation: Reservation, actual_usd) -> float:
        """Replace the reservation by the real cost, or by the route's maximum per call when the cost is missing or unreadable."""
        with self._lock:
            if reservation.done:
                raise Ceiling("a reservation is settled once")
            reservation.done = True
            maximum = self.routes[reservation.route][2]
            booked = float(actual_usd) if _good(actual_usd) and float(actual_usd) >= 0 else maximum
            with self._stand() as (state, save):
                mine = state["routes"].setdefault(reservation.route, {"calls": 0, "spent": 0.0, "held": 0.0})
                mine["held"] = max(0.0, mine["held"] - reservation.usd)
                mine["spent"] += booked
                save({**state, "spent": max(0.0, state["spent"] - reservation.usd + booked)})
            return booked


def _good(value) -> bool:
    try:
        return value is not None and math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def main(argv=None) -> int:
    json.dump({"routes": {r: {"expectedCalls": c, "ceilingUsd": u, "maxPerCallUsd": m} for r, (c, u, m) in ROUTES.items()},
               "totalUsd": TOTAL_USD, "standUsd": STAND_USD}, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
