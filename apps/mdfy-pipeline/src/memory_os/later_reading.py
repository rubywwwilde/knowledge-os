"""Pictures that an outage of the page model left unread are read when it is back, and the description of their file waits for them
(SPEC-327, B2 and B3).

The file is converted again from its stored original. This rewrites a finished note, so the rules are strict:

- only a file without a finished description is read by itself, and at most three times; a described one waits for a person;
- the start of a reading is an event, stored before the conversion, and its number is the epoch the reading converts and writes under.
  The file keeps its epoch, note, receipt and assets until the reading is published;
- the result is published in one transaction, as that epoch, with the description due, only when the receipts of both conversions show a
  picture gained and none lost, the reader is the one that made the stored note, the file's epoch has not changed and no person's
  start of the file is queued;
- a reading needs the page model and Docling. None starts while either is away, and a start that an outage of one of them ended is given
  back once, by the register, the checks and the rule of every other unit (SPEC-324, Amendment 1, C1);
- in every other case only the files of the reading's own number are removed. After a crash the next start of the service does it.

A description waits while a reading of its file is due, for a day at the most. Waiting uses no start and is no failure.

The store's part is the functions that take a `DoorStore`; the worker's part is `LaterReading`, which the Door calls. Which files have
unread pictures is kept in memory (`DoorStore.unread`), so neither a status read nor the worker's loop scans the store.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import NamedTuple
from uuid import uuid7

from . import dependencies, door_steps, failure_classes, methods, not_run, page_gate, page_outcomes, vision_trace
from .converters import docling_comparison, docling_route
from .reader import SourceError, check_source_identity

STARTED = "pages_reading_started"
ENDED = "pages_reading_ended"
HIDDEN = (STARTED, ENDED)      # kept out of the changes feed, as `retry_scheduled` is
MAX_READINGS = 3
SECONDS = 1200                 # the time of one conversion
PAGES = "pages_unread"
WAITING = "pages_waiting"
JUDGE_BATCH = 25                # receipts read between two turns of the worker
LAST = 1_000_000                # the place of a file behind every other (`places`)

# The picture was read, or there was nothing in it to read.
NOTHING_UNREAD = frozenset({"text_incomplete", "native_text_repeated", "no_ocr"})
# Not lost: nothing was there, or the owner chose it. The same list decides "Partly read" in the web app (`processingWords.ts`).
NOT_LOST = frozenset({"model_not_configured", "egress_not_allowed", "source_not_authorized", "page_not_authorized",
                      "visual_unit_not_authorized", "native_text_repeated", "no_ocr"})
# The word for a picture that the settings of its conversion kept from the page model, while those of today let the whole file go to it.
SET_UP_SINCE = "page_model_set_up_since"
# Another conversion of the same bytes is not expected to change these: "Partly read" on the file, and no group in Operations.
BUDGET = frozenset({"model_budget"})      # the calls and the time of one conversion ran out: another one reads the first pictures again
SAME_AGAIN = frozenset({"picture_beside", "picture_count_limit", "frame_limit", "frame_bytes_limit", "text_incomplete", "image_not_kept",
                        "region_geometry_unsupported"})


@dataclass(frozen=True)
class Unread:
    """A converted file with unread pictures: what the worker and the status need, without its note."""

    item_id: str
    sha256: str
    epoch: int
    receipt: int
    units: int            # pictures and pages nobody read, whatever the reason
    outage: int           # of them, those an outage of the page model left, by the counts beside the note
    cut: int              # texts the size bound cut short
    group: bool           # it has a loss that another conversion may change
    describe: str | None  # the state of its description
    again: bool           # a person, or the recovery of an earlier release, started the description alone and it has not ended
    starts: int           # readings started since the file was received or a person last started it whole
    last: str | None      # when the last of them began or ended
    closed: bool          # the last of them could not be compared with the stored note: there is no further one
    first: str | None     # when the file was first converted since then
    at: str               # when its note was made
    returned: bool = False  # one start was given back, because the page model or Docling was away; a later one counts
    keys: int = 0           # of the pictures an outage left, those that were not asked for at all: the model's key was not there


def rank(entry: Unread) -> tuple[int, int]:
    """Fewest readings first, then the oldest file."""
    return entry.starts, entry.receipt


class Now(NamedTuple):
    """One reading of the clocks. The worker takes it once per turn, so that what is due, what is checked and how long it sleeps are
    decided at the same moment: a file that falls due between two of them can be neither started without its check nor slept over."""

    steady: float
    wall: datetime


def now() -> Now:
    return Now(monotonic(), datetime.now(UTC))


def wait(entry: Unread, at: Now | None = None) -> float:
    """Seconds until the next reading of this file may start: 1 and 5 minutes after the last one, also across a restart."""
    if not entry.starts or entry.last is None:
        return 0.0
    delays = failure_classes.retry_delays()
    delay = delays[min(entry.starts, len(delays)) - 1]
    passed = ((at or now()).wall - datetime.fromisoformat(entry.last)).total_seconds()
    return min(delay, max(0.0, delay - passed))      # a clock that was set back never makes the wait longer


def places(db, item_id: str | None = None) -> dict[str, int]:
    """Where the files that a person started again stand among the waiting conversions, of all files or of one: by how many pictures the
    note that they replace has read, and at the end when only the budget of one conversion left something, because the same first
    pictures would be read again. So a spending limit goes to pictures that nobody has read. A file that is not named stands before them."""
    mark, params = ("", ()) if item_id is None else (" AND item_id = ?", (item_id,))
    found = {}
    for row in db.execute("SELECT item_id, previous_note FROM items WHERE convert = 'waiting' AND previous_note IS NOT NULL" + mark, params):
        try:
            beside = json.loads(row["previous_note"])["beside"]      # `DoorStore.replaced`
            unread = {entry["reason"] for entry in json.loads(beside["convert_jobs_not_run"] or "[]") if entry["job"] == "read_pages"}
            texts = door_steps.page_model_texts(json.loads(beside["provenance"] or "null"), beside["convert_model"])
        except (ValueError, TypeError, KeyError, AttributeError):
            continue      # as in `load`
        place = LAST if unread - NOT_LOST - SAME_AGAIN == BUDGET else 1 if texts is None else texts
        if place:
            found[row["item_id"]] = place
    return found


def unread_units(entries) -> int:
    return sum(entry["units"] for entry in entries or () if entry["job"] == "read_pages" and entry["reason"] not in NOTHING_UNREAD)


# ---- the store ---------------------------------------------------------------------------------------------------------------

def today(entries: list, digest: str, reads_whole) -> list:
    """The entries of a file in the words of today's settings. The store keeps the reason of the conversion, so a model that is removed
    again, or a rule, brings the earlier word back. `reads_whole(digest)`: whether every page of the file may go to a page model now."""
    of_settings = [entry["job"] == "read_pages" and entry["reason"] in page_gate.SETTINGS for entry in entries]
    if not any(of_settings) or not reads_whole(digest):
        return entries
    return [{**entry, "reason": SET_UP_SINCE} if changed else entry for entry, changed in zip(entries, of_settings)]


def still_unread(entries: list, reason: str, *, nothing_read: bool) -> list:
    """The count beside a note that stayed when a person started its file again (`door_steps.page_text_lost`): what nobody had read is
    still unread, now for the reason that kept the page model from it this time. Only when the model did not answer, or refused all of
    it (`nothing_read`): any other reason was said of one picture whose text would have been lost, and may be one that asks nothing of
    the person."""
    count: dict[tuple[str, str], int] = {}
    of_all = reason in page_gate.OUTAGE or reason == "model_refused" and nothing_read
    # What the budget of one file left is left for that also with room in the limit, and says where the file stands (`places`).
    own = NOT_LOST | SAME_AGAIN | (BUDGET if reason in page_gate.LIMIT else frozenset())
    for entry in entries:
        key = entry["job"], entry["reason"]
        if key[0] == "read_pages" and of_all and key[1] not in own:
            key = key[0], reason
        count[key] = count.get(key, 0) + entry["units"]
    return [{"job": job, "reason": why, "units": units} for (job, why), units in count.items()]


def load(db, item_id: str | None = None, reads_whole=lambda digest: False) -> dict[str, Unread]:
    """The files with unread pictures, by today's settings; every file, or one."""
    mark, params = ("", ()) if item_id is None else (" AND item_id = ?", (item_id,))
    found = {}
    for row in db.execute("SELECT item_id, sha256, epoch, receipt, describe, stage_at, convert_jobs_not_run FROM items "
                          "WHERE convert_jobs_not_run IS NOT NULL AND convert = 'done'" + mark, params).fetchall():
        try:
            entries = [entry for entry in today(json.loads(row["convert_jobs_not_run"]), row["sha256"], reads_whole)
                       if entry["job"] == "read_pages"]
        except (ValueError, TypeError, KeyError):
            continue      # one row that cannot be understood never stops the others, nor the start of the service
        lost = {entry["reason"] for entry in entries} - NOT_LOST
        if not lost:
            continue
        history = _readings(db, row["item_id"], row["epoch"])
        found[row["item_id"]] = Unread(
            row["item_id"], row["sha256"], row["epoch"], row["receipt"], unread_units(entries),
            sum(entry["units"] for entry in entries if entry["reason"] in page_gate.OUTAGE),
            sum(entry["units"] for entry in entries if entry["reason"] == "text_incomplete"), bool(lost - SAME_AGAIN),
            row["describe"], history.again and row["describe"] == "waiting", history.starts, history.last, history.closed, history.first,
            row["stage_at"], history.returned, sum(entry["units"] for entry in entries if entry["reason"] in page_gate.KEYS))
    return found


class _History(NamedTuple):
    starts: int
    returned: bool
    last: str | None
    closed: bool
    first: str | None
    again: bool


def _readings(db, item_id: str, epoch: int) -> _History:
    """What happened to the file since it was received or a person last started it whole. A reading that ended because the service was
    asked to stop does not count, as with every other unit, and was not tried; nor does the one that an outage gave back."""
    starts, returned, last, before, closed, first, again = 0, False, None, None, False, None, False
    for row in db.execute("SELECT seq, at, change, fields FROM events WHERE item_id = ? AND change IN "
                          f"('restarted', 'converted', '{STARTED}', '{ENDED}') ORDER BY seq", (item_id,)):
        fields = json.loads(row["fields"])
        if row["change"] == "restarted":
            again = row["seq"] == epoch and fields.get("step") == "describe" and not fields.get("given_back")
            if "step" not in fields and "epoch" not in fields:      # neither the description alone nor a published reading
                starts, returned, last, closed, first = 0, False, None, False, None
        elif row["change"] == "converted":
            first = first or row["at"]
        elif row["change"] == STARTED:
            starts, before, last = starts + 1, last, row["at"]
        elif fields["outcome"] == "stopped":
            starts, last = starts - 1, before
        elif fields.get("given_back"):
            starts, returned, last, closed = starts - 1, True, before, fields["outcome"] == "not_comparable"
        else:
            last, closed = row["at"], fields["outcome"] == "not_comparable"
    return _History(starts, returned, last, closed, first, again)


def begin(store, item, unit: str) -> int:
    """Store the start; its number is the epoch the reading converts and writes under."""
    with store.db:
        number = store._event(item["item_id"], STARTED, _now(), unit=unit, **{"from": item["epoch"]})
    store._refresh_skipped(item["item_id"])
    return number


def end(store, item_id: str, number: int, outcome: str, unread: int, *, left: list | None = None, **facts: int) -> None:
    """`left`: the count beside the note that stays, when it changes."""
    with store.db:
        if left is not None:
            store.db.execute("UPDATE items SET convert_jobs_not_run = ? WHERE item_id = ?", (json.dumps(left), item_id))
        _end(store, item_id, number, outcome, unread, **facts)
    store._refresh_skipped(item_id)


def _end(store, item_id, number, outcome, unread, **facts):
    store._event(item_id, ENDED, _now(), reading=number, outcome=outcome, unread=unread, **facts)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def stored_route(store, item_id: str) -> str | None:
    """The reader that made the file's base: the route of its last finished conversion that converted anything. A whole start that failed
    and gave the note back converted nothing."""
    for row in store.db.execute("SELECT fields FROM events WHERE item_id = ? AND change = 'step_finished' ORDER BY seq DESC", (item_id,)):
        fields = json.loads(row["fields"])
        if fields.get("step") == "convert" and fields.get("outcome") == "done" and fields.get("route") != "reused":
            return fields.get("route")
    return None


def publish(store, item, number: int, unit: str, result, duration: int, *, paid: bool = False, **facts: int) -> None:
    """In one transaction the file takes the reading's note, receipt and number, and its description is due. The old note stands until
    the commit. The visible start carries the number as its `epoch`: it is older than events a reader of the feed may have seen.
    `paid`: a start of the description costs money, so the count of one that is being tried goes on under the new number."""
    at, note, item_id = _now(), result.note, item["item_id"]
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        if paid:
            store.db.execute("UPDATE attempts SET epoch = ? WHERE item_id = ? AND epoch = ? AND step = 'describe' AND EXISTS "
                             "(SELECT 1 FROM items WHERE item_id = ? AND describe = 'waiting')", (number, item_id, item["epoch"], item_id))
        changed = store.db.execute(
            """UPDATE items SET epoch = ?, reason = NULL, stage_at = ?, note = ?, note_sha256 = ?, note_bytes = ?,
               convert_pages = ?, convert_model = ?, convert_jobs_not_run = ?, provenance = ?,
               describe = 'waiting', describe_reason = NULL, describe_at = ?, describe_model = NULL,
               legacy_description = 0, base_note = NULL,
               convert_method = ?, describe_method = NULL, describe_rules = NULL, reread_failed = NULL, reread_step = NULL
               WHERE item_id = ? AND epoch = ? AND convert = 'done' AND describe IS NOT 'done'""",
            (number, at, json.dumps(note, ensure_ascii=False), *store._note_size(note),
             json.dumps(result.pages) if result.pages is not None else None, result.model,
             json.dumps(list(result.jobs_not_run)) if result.jobs_not_run else None,
             json.dumps(result.provenance, ensure_ascii=False) if result.provenance is not None else None,
             at, methods.of_reading(item["kind"]), item_id, item["epoch"]))
        if changed.rowcount != 1:
            raise RuntimeError("the file's epoch has changed")
        store._event(item_id, "restarted", at, epoch=number)
        store._event(item_id, "step_started", at, epoch=number, unit=unit, step="convert")
        store._finished_events({"item_id": item_id, "epoch": number, "sha256": item["sha256"]}, unit, "convert", "converted", "done",
                               None, result.route, note, duration, at)
        _end(store, item_id, number, "published", unread_units(result.jobs_not_run), **facts)
    store._refresh_skipped(item_id)


def clean_up(store, say) -> None:
    """At the start of the service, before its worker: a reading that has a start and no end was cut by a crash, and its files go. A
    reading that was published before the files of the earlier epochs were removed is finished now."""
    readings: dict[int, tuple[str, str | None]] = {}
    for row in store.db.execute(f"SELECT seq, item_id, change, fields FROM events WHERE change IN ('{STARTED}', '{ENDED}') ORDER BY seq").fetchall():
        if row["change"] == STARTED:
            readings[row["seq"]] = (row["item_id"], None)
        else:
            fields = json.loads(row["fields"])
            readings[fields["reading"]] = (row["item_id"], fields["outcome"])
    latest: dict[str, int] = {}
    for number, (item_id, outcome) in readings.items():
        if outcome == "published":
            latest[item_id] = number
        elif outcome in (None, "stopped"):
            item = store.item_light(item_id)
            if item["epoch"] == number:
                continue      # never the files of the note that stands
            docling_route.remove_attempt(item["sha256"], number)
            if outcome is None:
                before = store.unread.get(item_id)
                end(store, item_id, number, "lost", before.units if before else 0)
                say(9, "PAGES_READING_ENDED", item_id=item_id, sha256=item["sha256"], reading=number, outcome="lost",
                    unread=before.units if before else 0)
    for item_id, number in latest.items():
        item = store.item(item_id)
        docling_route.prune(item["sha256"], min(number, store.used_from(item)))      # epochs only grow: nothing before them is in use


# ---- the worker --------------------------------------------------------------------------------------------------------------

class PageGate:
    """For one conversion: whether the page model may be asked. After the first outage of a picture its endpoint is checked, once and
    before the next picture; while it is down no picture is sent."""

    def __init__(self, reading):
        self._reading, self._checked = reading, False

    def closed(self) -> bool:
        return self._reading.is_down()

    def failed(self) -> None:
        if not self._checked:
            self._checked = True
            self._reading.check_after_failure(self._reading.row)


class LaterReading:
    """The worker's side. Methods are called under the Door's condition unless they say otherwise."""

    def __init__(self, door, row):
        self.door, self.row = door, row                       # the row of the page model; None without one that is ever asked again
        self.running: tuple[str, int] | None = None           # (item, number) while a reading runs
        self.released = False
        self._seen: dict[str, tuple[str, float]] = {}         # dependency -> its last verdict and when it was checked
        self._since = monotonic()                             # the start of the service, by the clock that nobody sets
        self._judged: dict[str, tuple[int, int | None]] = {}  # item -> (epoch, pictures an outage left, by its receipt; None: not known)
        self._held: dict[str, int] | None = None              # item -> epoch of the descriptions the trace said are waiting
        self._kept_back: set[str] = set()                     # descriptions of an earlier release that are opened after the pictures
        self._description_next = False                        # readings and descriptions take turns

    @property
    def needs(self) -> list:
        """The rows of what a reading needs: the page model and Docling. Empty when it cannot have both."""
        docling = next((row for row in self.door._rows if row.name == dependencies.DOCLING), None)
        return [self.row, docling] if self.row is not None and docling is not None and docling_route.configured() else []

    # -- what is left to read -----------------------------------------------------------------------------------------------------

    def _again(self, unread) -> int:
        """Of the pictures of a file (`Unread` or its receipt's outcomes), those to ask for again without a person: all that an outage of a
        local page model left; of a cloud one, which costs money, only those it was never asked for, because its key was not there."""
        return unread.outage if self.row.probed else unread.keys

    def _limit(self) -> int:
        """Readings a file has without a person: one with a cloud page model. A start that a stop of the service ended is not counted
        (`_readings`), as with a first conversion: what the model had answered by then is lost, and asked and paid for again."""
        return MAX_READINGS if self.row.probed else 1

    def judge(self) -> bool:
        """Outside the lock, between two turns: read the receipts of the next files whose counts name an outage. The receipt decides, the
        counts only find the files: a scan that the second local reader read has nothing left. True when there was something to do."""
        door = self.door
        if self.row is None:
            return False
        with door.changed:
            for item_id in [item_id for item_id in self._judged if item_id not in door.store.unread]:
                del self._judged[item_id]
            found = [(entry, door.store.db.execute("SELECT kind, provenance, note_sha256 FROM items WHERE item_id = ?", (entry.item_id,)).fetchone())
                     for entry in [entry for entry in door.store.unread.values() if self._again(entry) and entry.describe != "done"
                                   and self._judged.get(entry.item_id, (None,))[0] != entry.epoch][:JUDGE_BATCH]]
        for entry, row in found:
            outcomes = self._stored(entry.sha256, row)
            with door.changed:
                self._judged[entry.item_id] = entry.epoch, None if outcomes is None else self._again(outcomes)
            self._say(8, "PAGES_RECEIPT_READ", entry.item_id, entry.epoch, sha256=entry.sha256,
                      outcome="not_comparable" if outcomes is None else "judged", unread=0 if outcomes is None else self._again(outcomes))
        return bool(found)

    @staticmethod
    def _stored(digest: str, row):
        """The outcomes by picture of a stored note, or None."""
        try:
            return page_outcomes.read(docling_route.directory(), digest, row["kind"], json.loads(row["provenance"]), row["note_sha256"])
        except (TypeError, ValueError):
            return None

    def _left(self, entry: Unread) -> int:
        """Pictures an outage left. Until the receipt is read, the counts stand."""
        epoch, left = self._judged.get(entry.item_id, (None, None))
        return left or 0 if epoch == entry.epoch else self._again(entry)

    def _described_here(self) -> bool:
        """Whether a description is set up at all."""
        return any(row.scope == "step" and dependencies.DESCRIBE in row.steps and row.active() for row in self.door._rows)

    def _readable(self, entry: Unread) -> bool:
        """Whether an automatic reading is left, whatever the time and whether or not the page model and Docling are up; there is none where
        one of them is not set up. A published reading starts a new description, so one that failed or was skipped is not started again
        where that costs money."""
        if not self.needs or entry.again or entry.closed or entry.describe == "done" or not self._left(entry):
            return False
        if entry.starts >= self._limit() and not self._is_running(entry.item_id):
            return False
        return entry.describe == "waiting" or not self._described_here() or self.door._local_recipient()

    def _remaining(self, entry: Unread, at: Now) -> float:
        """Seconds that a description may still wait for the pictures: a day after the file's first conversion, and never more than a day
        after the start of the service by the clock that nobody sets."""
        day = failure_classes.pictures_wait()
        waited = (at.wall - datetime.fromisoformat(entry.first or entry.at)).total_seconds()
        return day - max(waited, at.steady - self._since)

    def _tried(self, entry: Unread, at: Now) -> bool:
        return entry.last is not None and (at.wall - datetime.fromisoformat(entry.last)).total_seconds() < failure_classes.pictures_wait()

    def _comes_first(self, entry: Unread, at: Now) -> bool:
        """Whether the file's description has to wait for a reading: one is left and the day is not over; or it is over, neither the page
        model nor Docling is known to be away and no reading was tried in the last day: then one reading goes first."""
        return self._readable(entry) and (self._remaining(entry, at) > 0 or not self._tried(entry, at) and self._state() != "down")

    def due(self, entry: Unread, at: Now) -> bool:
        """Whether the file will be read by itself. Once its description goes ahead, no further reading stands in its way."""
        return self._readable(entry) and (entry.describe != "waiting" or self._is_running(entry.item_id)
                                          or self._remaining(entry, at) > 0 or not self._tried(entry, at))

    def holds(self, entry: Unread, at: Now) -> bool:
        """Whether the file's description waits for its pictures now."""
        return entry.describe == "waiting" and self._described_here() and self._comes_first(entry, at)

    def waiting(self, at: Now | None = None) -> set[str]:
        """The files whose descriptions wait for their pictures: they are not due and have no place in the queue."""
        at = at or now()
        return {entry.item_id for entry in self.door.store.unread.values() if self.holds(entry, at)}

    def keeps_back(self, item_id: str, at: Now | None = None) -> bool:
        """Whether a description that an earlier release ended by mistake is not opened yet, because a reading of the file comes first."""
        entry = self.door.store.unread.get(item_id)
        return entry is not None and entry.describe != "waiting" and self._comes_first(entry, at or now())

    def kept_back(self, at: Now | None = None) -> set[str]:
        """The files that `keeps_back` keeps from the recovery now."""
        at = at or now()
        return {item_id for item_id in self.door.store.recoverable_descriptions() if self.keeps_back(item_id, at)}

    def gave_back(self, at: Now) -> bool:
        """Whether a file that `keeps_back` kept from the recovery of an earlier release's descriptions may be opened now."""
        kept = self.kept_back(at)
        gone, self._kept_back = self._kept_back - kept, kept
        return any(item_id in gone for item_id in self.door.store.recoverable_descriptions())

    def _is_running(self, item_id: str) -> bool:
        return self.running is not None and self.running[0] == item_id

    def _candidates(self, at: Now) -> list[Unread]:
        return [entry for entry in self.door.store.unread.values()
                if entry.item_id not in self.door.restarts and not self._is_running(entry.item_id) and self.due(entry, at)]

    def ready(self, at: Now | None = None) -> list[Unread]:
        """The readings the worker would take now, in its order; none while the page model and Docling are not known to be up."""
        if not self.door.store.unread or self._state() != "up":
            return []
        at = at or now()
        return sorted((entry for entry in self._candidates(at) if wait(entry, at) <= 0), key=rank)

    def in_turn(self, readings: list, descriptions: list) -> list:
        """The order in which the worker takes them: one of each in turn while both are there (SPEC-327, B3)."""
        first, second = (descriptions, readings) if self._description_next else (readings, descriptions)
        both = [one for pair in zip(first, second) for one in pair]
        return both + first[len(second):] + second[len(first):]

    def word(self, item_id: str, at: Now | None = None) -> str | None:
        """For the file's row: `first` while its description waits for the pictures, `due` when only they will be read by themselves,
        `person` when a person has to start the file again, None otherwise."""
        entry = self.door.store.unread.get(item_id)
        if entry is None:
            return None
        at = at or now()
        if entry.describe == "waiting":
            return "first" if self.holds(entry, at) else None
        return "due" if self.due(entry, at) else "person" if entry.group else None

    # -- the checks ---------------------------------------------------------------------------------------------------------------

    def _state(self, *rows) -> str:
        """Of everything a reading needs, or of `rows`: `down` when one is known to be away, `up` when each is known to be there, else
        empty. A launch of Docling that failed since its last check leaves nothing known: its route takes no file until it is asked."""
        rows = rows or self.needs
        states = {self._seen[row.name][0] if row.name in self._seen else "" for row in rows}
        if "down" in states:
            return "down"
        forgotten = any(row.name == dependencies.DOCLING for row in rows) and docling_route.failed()
        return "up" if states == {"up"} and not forgotten else ""

    def saw(self, name: str, state: str) -> None:
        needs = [row.name for row in self.needs]
        if name in needs or self.row is not None and name == self.row.name:      # the page model's is kept without Docling too: `checks`
            self._seen[name] = state, monotonic()
        elif state == "up" and self.door._dep[name].down:
            for need in needs:         # both were away: ask anew before the descriptions go on without the pictures
                if self._seen.get(need, ("",))[0] == "down":
                    del self._seen[need]

    def ask_anew(self) -> None:
        """A person starts a file again: a page model that was away is asked before the conversion, however lately it was looked at."""
        if self.row is not None:
            self._seen.pop(self.row.name, None)

    def is_down(self) -> bool:
        """The page model: while it is away no picture is sent."""
        return self.row is not None and self.door._dep[self.row.name].down

    def check_after_failure(self, row) -> None:
        """Outside the lock: from the conversion, or when a reading has ended."""
        verdict = self.door._run_check(row, "failure")
        with self.door.changed:
            self.door._apply_checks([(row, verdict, "failure")])

    def _next_check(self, row, at: Now) -> float | None:
        """Seconds until `row` must be asked before a reading may start; None when it is known to be up."""
        state = self._state(row)
        if not state:
            return 0.0
        left = max(0.0, self._seen[row.name][1] + failure_classes.dependency_recheck() - at.steady)
        return left if state != "up" or left <= 0 else None

    def _next_checks(self, at: Now) -> list[tuple[float, object]]:
        """What must be asked before a reading may start, and in how many seconds. While one is away the other is not asked for nothing."""
        needs = self.needs
        away = self._state() == "down"
        found = [(self._next_check(row, at), row) for row in needs if not away or self._state(row) == "down"]
        return [(left, row) for left, row in found if left is not None]

    def checks(self, others: list, at: Now) -> list:
        """The checks the worker must make before the next unit, for a reading that waits only for them, or because a file waits to be
        converted while the page model is down. An answer that is older than the recheck time is asked for anew."""
        found = []
        if any(wait(entry, at) <= 0 for entry in self._candidates(at)):
            found = [row for left, row in self._next_checks(at) if left <= 0]
        elif self.is_down() and self.door.store.step_waiting("convert"):
            left = self._next_check(self.row, at)
            found = [self.row] if left is not None and left <= 0 else []
        return [row for row in found if row not in others]

    def wake(self, at: Now) -> float | None:
        """Seconds until a reading may start, a check for it is due or a description has waited long enough; None when nothing of it waits."""
        times = []
        waits = [wait(entry, at) for entry in self._candidates(at)]
        if waits:
            soonest = min(waits)
            asked = [left for left, _ in self._next_checks(at)] if soonest <= 0 else []
            times.append(min(asked) if asked else soonest)
        for entry in self.door.store.unread.values():
            left = self._remaining(entry, at)
            if left > 0 and (self.holds(entry, at) or self.keeps_back(entry.item_id, at)):
                times.append(left)
        return min(times) if times else None

    def note(self, at: Now) -> None:
        """Once per turn: say in the trace which descriptions begin to wait and which go on, and why."""
        store = self.door.store
        if self._held is None and not store.unread:
            self._held = {}
        held = {entry.item_id: entry.epoch for entry in store.unread.values() if self.holds(entry, at)}
        for item_id in held.keys() - (self._held or {}).keys():
            self._say(9, "UNITS_HELD", item_id, held[item_id], stage=dependencies.DESCRIBE, dependency=self.row.name, reason=WAITING, counted=False)
        # The first turn also names those that an earlier process of the service left waiting and this one does not.
        before = (self._held.keys() if self._held is not None else
                  {entry.item_id for entry in store.unread.values() if entry.outage and not entry.again and self._described_here()})
        for item_id in before - held.keys():
            state, entry = store.step_state(item_id), store.unread.get(item_id)
            if state is None or state[1:] != ("done", "waiting"):
                continue
            if entry is None or not entry.outage or self._judged.get(item_id) == (entry.epoch, 0):
                cause = "read"
            else:
                cause = "time" if self._readable(entry) else "no_reading_left"
            self._say(9, "UNITS_RELEASED", item_id, state[0], stage=dependencies.DESCRIBE, dependency=dependencies.READ_PAGES, cause=cause)
        self._held = held

    def _say(self, importance: int, block: str, item_id: str, epoch: int, **facts) -> None:
        self.door._say(importance, block, item_id=item_id, epoch=epoch, **facts)

    @contextmanager
    def gate(self, step: str):
        """Outside the lock: around a conversion."""
        if step != dependencies.CONVERT or self.row is None:
            yield
            return
        with page_gate.installed(PageGate(self)):
            yield

    # -- one reading --------------------------------------------------------------------------------------------------------------

    def yields(self) -> bool:
        """Whether a due description goes before the next reading."""
        return self._description_next

    def description_started(self) -> None:
        self._description_next = False

    def start(self, at: Now) -> tuple | None:
        """Take the first reading and store its start; None when there is none."""
        ready = self.ready(at)
        if not ready:
            return None
        self._description_next = True
        door, item, unit, operation = self.door, self.door.store.item(ready[0].item_id), str(uuid7()), str(uuid7())
        number = begin(door.store, item, unit)
        self.running, self.released = (item["item_id"], number), False
        door.worker_state = {"state": "working", "item": item["item_id"], "unit": unit, "step": dependencies.CONVERT}
        door.changed.notify_all()
        trace = door._unit_trace(item, number, unit, operation, dependencies.CONVERT)
        trace(8, "PAGES_READING_STARTED", reading=number, from_epoch=item["epoch"], unread=ready[0].units, readings=ready[0].starts + 1,
              limit=self._limit())
        return item, number, unit, trace, monotonic(), ready[0].units

    def release(self) -> bool:
        """The service was asked to stop: this start does not count, and the reading publishes nothing."""
        if self.running is None or self.released:
            return False
        item_id, number = self.running
        self.released = True
        entry = self.door.store.unread.get(item_id)
        end(self.door.store, item_id, number, "stopped", entry.units if entry else 0)
        return True

    def run(self, item, number: int, unit: str, trace, started: float, before: int) -> None:
        """Outside the lock: convert the stored original under the reading's number, compare, then publish or drop."""
        door = self.door
        try:
            door._barrier(door.hooks.post_start)
            result = verdict = None
            if not door.stopping.is_set():
                result, cut = self._convert(item, number, unit, trace, started)
                verdict = self._compare(item, result, cut, trace)
            away = result is not None and not door.stopping.is_set() and self._ended_by_an_outage(result)
            with door.changed:
                # A stop leaves the reading without a word: the next start of the service removes its files.
                if result is not None and not door.stopping.is_set() and not self.released:
                    self._settle(item, number, unit, trace, started, before, result, verdict, away)
        finally:
            with door.changed:
                self.running = None
                door._idle()

    def _convert(self, item, number, unit, trace, started):
        """The result, and the pictures whose text it cut short."""
        door = self.door

        def confirm():
            with door.changed:
                if self.released or door.store.step_state(item["item_id"])[:2] != (item["epoch"], "done"):
                    raise RuntimeError("obsolete processing unit")

        with not_run.cut_short() as cut:
            try:
                door._inject(item, dependencies.CONVERT)
                with vision_trace.unit(trace), self.gate(dependencies.CONVERT):
                    return door_steps.convert({**dict(item), "epoch": number}, door.roles, trace, conversion_unit=unit,
                                              deadline=started + SECONDS, confirm_attempt=confirm, cancelled=door.stopping.is_set), cut
            except Exception as error:   # noqa: BLE001 - a reading fails alone, and the file stays as it is
                trace(10, "UNIT_FAILED", stage=dependencies.CONVERT, reason="unexpected", error_class=type(error).__name__)
                return door_steps.StepResult("failed", "unexpected"), cut

    def _ended_by_an_outage(self, result) -> bool:
        """Outside the lock, before the start is counted: whether something the reading needs is away now. What it seems to have missed is
        asked, once, unless this reading has found it down already."""
        pages, docling = self.needs or (None, None)
        missed = []
        if result.route != docling_comparison.READER or str(result.reason or "").startswith("docling"):
            missed.append(docling)
        if any(entry["job"] == "read_pages" and entry["reason"] in page_gate.OUTAGE for entry in result.jobs_not_run or ()):
            missed.append(pages)
        for row in missed:
            if row is not None and not self.door._dep[row.name].down:
                self.check_after_failure(row)
        return any(row is not None and self.door._dep[row.name].down for row in missed)

    def _compare(self, item, result, cut, trace) -> page_outcomes.Verdict:
        """Picture by picture, from the receipts of the stored note and of the new one. What raises here would raise again: the file is not
        read by itself any more."""
        if result.outcome != "done" or not result.note:
            return page_outcomes.Verdict("failed", 0, 0)
        try:
            entry = self.door.store.unread.get(item["item_id"])
            after = page_outcomes.read(docling_route.directory(), item["sha256"], item["kind"], result.provenance, result.note["sha256"])
            return page_outcomes.compare(self._stored(item["sha256"], item), after, entry.cut if entry is not None else 0, cut)
        except Exception as error:   # noqa: BLE001 - a reading fails alone, and the worker goes on
            trace(10, "UNIT_FAILED", stage="comparison", reason="unexpected", error_class=type(error).__name__)
            return page_outcomes.Verdict("not_comparable", 0, 0)

    def _refusal(self, item, result, verdict) -> str | None:
        """Why the result is not published, or None."""
        store, item_id = self.door.store, item["item_id"]
        state = store.step_state(item_id)
        if state is None or state[:2] != (item["epoch"], "done") or state[2] == "done" or item_id in self.door.restarts:
            return "superseded"
        if result.outcome != "done" or not result.note:
            return "failed"
        if result.route is None or result.route != stored_route(store, item_id):
            return "other_reader"
        if verdict.refusal is None and result.source_identity is not None:
            check_source_identity(item["source"], result.source_identity)
        return verdict.refusal

    def _settle(self, item, number, unit, trace, started, before, result, verdict, away) -> None:
        store, item_id = self.door.store, item["item_id"]
        unread, duration = unread_units(result.jobs_not_run), int((monotonic() - started) * 1000)
        pictures = {"gained": verdict.gained, "lost": verdict.lost}
        entry = store.unread.get(item_id)
        # Once, as A1 does; a file that ends each start so has an end. A cloud model may have been paid for some of the pictures: then only a
        # reading in which it accepted no request at all, because of its key, is given back.
        unpaid = result.model is None and all(entry["reason"] in page_gate.KEYS for entry in result.jobs_not_run or ())
        given_back = away and entry is not None and not entry.returned and (self.row.probed or unpaid)
        returned = {"given_back": True} if given_back else {}
        try:
            outcome = self._refusal(item, result, verdict)
        except SourceError:
            outcome = "failed"      # the original is gone or is not the one that was read
        except Exception as error:   # noqa: BLE001 - what cannot be judged is not published, and the worker goes on
            outcome = "failed"
            trace(10, "UNIT_FAILED", stage="publication", reason="unexpected", error_class=type(error).__name__)
        if outcome is None:
            try:
                publish(store, item, number, unit, result, duration, paid=not self.door._local_recipient(), **pictures, **returned)
            except Exception as error:   # noqa: BLE001
                # The store says whether the note was published: files of a published note are never removed.
                if store.step_state(item_id)[0] != number:
                    outcome = "failed"
                    trace(10, "UNIT_FAILED", stage="publication", reason="unexpected", error_class=type(error).__name__)
                else:
                    store._refresh_skipped(item_id)
        if outcome is None:
            docling_route.prune(item["sha256"], store.used_from(store.item(item_id)))      # as after every conversion
            trace(8, "PAGES_READ", reading=number, unread=unread, unread_before=before, **pictures, counted=not given_back,
                  note_sha256=result.note["sha256"], ms=duration)
            return
        docling_route.remove_attempt(item["sha256"], number)
        unread, left = unread if result.outcome == "done" else before, None
        spent = next((entry["reason"] for entry in result.jobs_not_run or () if entry["reason"] in page_gate.LIMIT), None)
        if spent is not None and outcome not in ("superseded", "failed"):      # the count said why the pictures were left before that
            left = still_unread(json.loads(item["convert_jobs_not_run"] or "[]"), spent, nothing_read=True)
        end(store, item_id, number, outcome, unread, left=left, **pictures, **returned)
        trace(9, "PAGES_READING_ENDED", reading=number, outcome=outcome, unread=unread, unread_before=before, **pictures,
              counted=not given_back, ms=duration)
