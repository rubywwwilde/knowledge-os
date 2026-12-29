"""Whose a value on an object's page is (SPEC-070, "Projection"): the program's own, or one that a person set, removed or added in the app,
or an agent set for them over MCP.

The Lake shows the value that stands and not who put it there. An entry tells the two apart when it comes to a place, before it changes a
thing there or in the facts, and writes down what it saw: as the reason of a row of `asrt_status_changes` that changes no status, on a fact of
that value. From then on the note answers, whatever later readings find or miss. It holds until the person acts there again: the next entry
sees a page the note does not fit, and notes the new act. Only a person can cause that, for the program writes nothing where a hand is noted.
Taking the program's own value back gives the place back to the program.

What happened since the last entry the store tells: it holds every fact this module wrote, each status the fact had and the command that gave
it. So what the program left in a place is computed, with the rules that wrote it, from the facts of that time and the day of that entry. What
stands beyond it, and what is missing from it, is a person's work. An entry that left the place as it found it (no fact had begun, or the
winner is contradicted) says nothing of its own: the entry before it is asked.

An entry proves nothing when the rules of today do not give the statuses it stored. The class's present mark, one value or many, reads it when it
fits, and the other mark only when the present one does not. An entry that was cut off proves only what is the same whether it reached the page
or not. Where nothing is proven, only a value that was never the program's counts as a person's, and a missing link is written.
"""

from __future__ import annotations

import datetime as dt
from collections import namedtuple
from dataclasses import dataclass, field, replace
from functools import cached_property

from kos_graph import log, rules
from kos_graph.session import lake_key

SET, REMOVED = "set_by_hand", "removed_by_hand"
OWN = "programs_own"                 # it stands and is the program's: a person took it back, or the entry that wrote it lies far behind
IN_TRASH = "object_in_trash"         # the program did not write it: its object, or the page itself, was in the trash
HAND = (SET, REMOVED)
FAR, FARTHEST = 8, 50                # entries to ask before the answer is noted, and before the place is taken for unproven

Note = namedtuple("Note", "reason value at")

_MADE = """
SELECT m.key AS key, x.batch_id AS batch, x.run_id AS run, x.received_at AS at, r.started_at AS began FROM asrt_assertions a
  JOIN asrt_made_by m ON m.key=a.key JOIN asrt_batches x ON x.batch_id=m.batch_id LEFT JOIN asrt_runs r ON r.run_id=x.run_id
WHERE a.lake_marker=? AND a.subject_id=? AND a.relation_key=? ORDER BY x.batch_id"""

# The entry at work in a run at a time: its batch, if there was one. A command goes on, and hands over a note's run, only after an entry came
# to its end: every failure inside one ends the command.
_ENTRY = """
SELECT r.started_at AS began, b.batch_id AS batch, COALESCE(b.received_at, r.started_at) AS start, r.outcome='done'
  OR EXISTS (SELECT 1 FROM asrt_batches x WHERE x.run_id=r.run_id AND x.batch_id>COALESCE(b.batch_id,0) AND x.received_at>=:at)
  OR EXISTS (SELECT 1 FROM run_writes w JOIN run_runs n ON n.run=w.run WHERE n.run_id=r.run_id AND w.at>:at) AS finished
FROM asrt_runs r LEFT JOIN asrt_batches b ON b.batch_id=(SELECT MAX(x.batch_id) FROM asrt_batches x
  WHERE x.run_id=r.run_id AND x.received_at<=:at AND (:batch IS NULL OR x.batch_id<:batch))
WHERE r.run_id=:run"""


@dataclass
class Entry:
    run: str
    batch: int | None
    start: str
    day: dt.date
    finished: bool
    single: bool           # the class's mark under which the rules give the statuses it stored


@dataclass
class Past:
    """What the store tells of the facts of one place, read once and only when it is asked."""
    S: object
    place: tuple
    contradicted: dict = field(default_factory=dict)       # the keys of a group's facts -> those that contradict another: no day changes them

    @cached_property
    def made(self) -> list:
        return self.S.store.q(_MADE, self.place)

    @cached_property
    def projects(self) -> list:
        """The `project` runs, which go over every place and need not change a thing."""
        return self.S.store.q("SELECT run_id AS run, started_at AS at FROM asrt_runs WHERE command='project' AND run_id!=? ORDER BY started_at",
                              (log.run_id(),))


class Place:
    """The values of one class on one object, as the entry at hand finds them. `facts` are the class's assertions with the statuses they had
    then, `since` the last status change before the entry, `batch` its batch and `start` its time when it has one."""

    def __init__(self, S, subject: str, relation: str, single: bool, facts: list, since: int, batch: int | None, start: str | None = None,
                 past: Past | None = None):
        self.S, self.single, self.facts, self.since, self.batch, self.start = S, single, facts, since, batch, start
        self.past = past or Past(S, (S.marker, subject, relation))
        self.values: list = []
        self._seen = False
        self._singles: dict = {}

    # ---- what a person did here

    def see(self, values: list) -> None:
        """Takes the page's values and writes down what a person did here since the last entry."""
        if self._seen and values == self.values:
            return
        self._seen, self.values = True, values
        standing = {value for value in self.keys if self._standing(value)}
        found = self._field(standing) if self.single else [n for value in self.keys for n in self._link(value, value in standing)]
        if found:
            with self.S.store.tx():
                for value, reason in found:
                    self.note(value, reason)

    def claimed(self, key: str, value: tuple) -> None:
        """This entry makes the first fact of a value. What a person had put here before stays theirs. Runs in the transaction of the fact."""
        if value in self.keys:
            return
        self.keys[value] = key
        if self._standing(value):
            self.note(value, SET)
        elif self.single and not self.hand and self._strangers:
            self.note(value, REMOVED)

    def note(self, value: tuple, reason: str) -> None:
        self._notes.append(Note(reason, value, self.S.store.add_note(self.keys[value], log.run_id(), reason)))

    @property
    def hand(self) -> bool:
        """The place of a one-value class is a person's: the value that stands, or its being empty."""
        last = self._last()
        return last is not None and last.reason in HAND

    def by_hand(self, v: dict) -> bool:
        """A person put this standing value here."""
        value = next((value for value in self.keys if lake_key(value[0], v["object"]) == value[1]), None)
        if value is None:
            return True
        for note in reversed(self._notes):
            if note.value == value:
                return note.reason == SET
            if self.single and note.reason not in HAND:                                     # older notes are of a time before the program's
                return False
        return False

    def taken_away(self, value: tuple) -> bool:
        """A person removed this link, and it stays away."""
        last = self._last(value)
        return last is not None and last.reason == REMOVED

    @cached_property
    def keys(self) -> dict:
        """value -> the fact that carries its notes, a standing one before a withdrawn one."""
        return {a.value: a.key for a in sorted(self.facts, key=lambda a: a.status != "withdrawn")}

    @cached_property
    def _notes(self) -> list:
        values = {a.key: a.value for a in self.facts}
        return [Note(c["reason"], values[c["key"]], c["at"]) for c in self.S.store.changes(values) if c["reason"] in (*HAND, OWN, IN_TRASH)]

    def _last(self, value: tuple | None = None) -> Note | None:
        """The last note: of the value, or in a class of one value of the whole place."""
        return next((n for n in reversed(self._notes) if self.single or n.value == value), None)

    def _standing(self, value: tuple) -> bool:
        return any(lake_key(value[0], v["object"]) == value[1] for v in self.values)

    @property
    def _strangers(self) -> bool:
        """A value stands that no fact states."""
        return any(not any(lake_key(value[0], v["object"]) == value[1] for value in self.keys) for v in self.values)

    def _link(self, value: tuple, stands: bool) -> list:
        last = self._last(value)
        if last is None or last.reason not in HAND:
            return self._news(value, stands)
        if not stands:
            return [(value, REMOVED)] if last.reason == SET else []
        if last.reason == SET:
            return []
        return [(value, OWN if self._shows_now(value) else SET)]

    def _field(self, standing: set) -> list:
        last = self._last()
        if last is None or last.reason not in HAND:
            news = [n for value in self.keys for n in self._news(value, value in standing)]
            theirs = [n for n in news if n[1] == SET] or [n for n in news if n[1] == REMOVED]
            if not theirs and self._strangers and self.keys:                                 # a value of theirs that no fact can carry
                theirs = [(max(self.keys, key=lambda v: (v in standing, self._shows_now(v) is True)), REMOVED)]
            return theirs or news
        if last.reason == SET and last.value in standing:
            return []
        own = [value for value in standing if self._shows_now(value)]
        if self._strangers:
            own.append(last.value)                                                           # not stepped back yet: that entry was cut off
        elif own:
            return [(own[0], OWN)]
        return [(value, SET) for value in standing if value not in own] or ([(last.value, REMOVED)] if last.reason == SET else [])

    def _news(self, value: tuple, stands: bool) -> list:
        """What became of a value of the program's place since its last entry."""
        now = self._shows_now(value)
        if now is stands and self._steady:
            return []
        left, asked = self._left(value)
        if not stands:
            return [(value, REMOVED)] if left else []
        if not now and (left is False or left is None and value not in self._ever):        # what a current fact states now is the program's
            return [(value, SET)]
        return [(value, OWN)] if asked > FAR else []

    # ---- what the program left here

    @cached_property
    def _steady(self) -> bool:
        """No day on which a fact begins or ends came since the last note that made one: the facts say today what they said then."""
        began = max((m["began"] for m in self.past.made if m["began"] and (self.batch is None or m["batch"] < self.batch)), default=None)
        if began is None:
            return False
        day, today = dt.date.fromisoformat(began[:10]), self.S.today
        return not any((a.vf and day < a.vf <= today) or (a.vt and day <= a.vt < today) for a in self.facts)

    def _left(self, value: tuple) -> tuple:
        """(whether the page had this value after the program's last entry, a person's hand aside, None when the store does not prove it;
        how many entries were asked)."""
        place, note, known = self, self._last(value), set()
        for asked in range(1, FARTHEST + 1):
            entry = place._entry if place.facts else None
            if entry is None:
                if place.facts:
                    return None, asked
                known.add(False)
                break
            noted = note is not None and note.at >= entry.start
            if noted and note.reason == IN_TRASH:
                known.add(False)
                break
            shown = place._shows(value, entry.day, entry.single)
            if shown is not None:
                known.add(shown)
                if entry.finished:
                    break
            if noted:                                                                      # it tells how that entry found the place
                known.add(note == (OWN, value, note.at))
                break
            place = place._before
        else:
            return None, FARTHEST
        return (known.pop() if len(known) == 1 else None), asked

    def _shows_now(self, value: tuple) -> bool | None:
        return self._shows(value, self.S.today, self.single)

    def _shows(self, value: tuple, day: dt.date, single: bool) -> bool | None:
        if single:
            return rules.single_shows(self._single(day), value)
        return rules.multi_shows([a for a in self.facts if a.value == value and a.status != "withdrawn"], day)

    def _single(self, day: dt.date) -> rules.Single:
        if day not in self._singles:
            facts = [a for a in self.facts if a.status != "withdrawn"]
            group = tuple(a.key for a in facts)
            if group not in self.past.contradicted:
                self.past.contradicted[group] = {a.key for pair in rules.contradiction_pairs(facts) for a in pair}
            self._singles[day] = rules.single_group(facts, day, self.past.contradicted[group])
        return self._singles[day]

    @cached_property
    def _changes(self) -> list:
        return [c for c in self.S.store.changes([a.key for a in self.facts]) if c["n"] <= self.since and c["old"] != c["new"]]

    @cached_property
    def _entry(self) -> Entry | None:
        """The last entry that brought the place up to date, when the rules give the statuses it stored: a batch that made one of its facts, a
        change of a status, or a `project` run."""
        keys = {a.key for a in self.facts}
        events = [(m["at"], 1, m["run"]) for m in self.past.made if m["key"] in keys and (self.batch is None or m["batch"] < self.batch)][-1:]
        events += [(c["at"], 0, c["run_id"]) for c in self._changes[-1:]]
        events += [(p["at"], 2, p["run"]) for p in self.past.projects if self.start is None or p["at"] < self.start][-1:]
        at, _, run = max(events, default=(None, 0, None))
        e = run and self.S.store.one(_ENTRY, {"run": run, "at": at, "batch": self.batch})
        if not e:
            return None
        day = min(dt.date.fromisoformat(e["began"][:10]), self.S.today)
        facts = [a for a in self.facts if a.status != "withdrawn"]
        stored = {a.key: a.status for a in facts}
        for single in (self.single, not self.single):
            if stored == (self._single(day).statuses if single else rules.many_statuses(facts, day)):
                return Entry(run, e["batch"], e["start"], day, bool(e["finished"]), single)
        return None

    @cached_property
    def _before(self) -> Place:
        """The same place as its last entry found it."""
        e = self._entry
        changes = [c for c in self._changes if c["run_id"] == e.run and c["at"] >= e.start]
        old = {c["key"]: c["old"] for c in reversed(changes)}                              # the first change of each fact comes last
        facts = self.facts
        if e.batch is not None:
            known = {m["key"] for m in self.past.made if m["batch"] < e.batch}
            facts = [a for a in facts if a.key in known]
        return Place(self.S, *self.past.place[1:], self.single, [replace(a, status=old.get(a.key, a.status)) for a in facts],
                     changes[0]["n"] - 1 if changes else self.since, self.batch if e.batch is None else e.batch, e.start, self.past)

    @cached_property
    def _ever(self) -> set:
        """Every value a fact of this class ever was current with: what the program can have written here at any time."""
        once = {c["key"] for c in self._changes if "current" in (c["old"], c["new"])}
        return {a.value for a in self.facts if (a.status == "current" or a.key in once) and rules.known(a, self.S.today)}
