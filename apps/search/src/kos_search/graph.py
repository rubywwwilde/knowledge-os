"""The graph beside the answer (SPEC-105): a read-only reader of the graph module's store, the join of a graph fact to the passage
that holds its quote, the seeds, the walk and the block of links the answer's model reads.

The store (`graph.sqlite` in the folder `KOS_GRAPH_DATA_DIR` names) is opened `mode=ro` with `query_only`, one deferred
transaction per answer, and never written, locked or migrated. The reader asks for the columns of a declared contract
(`CONTRACT`) and not for the graph module's code: a store of any schema version that holds them is read. The graph's own name
keys (`extraction/normalize.py`) are loaded by their path, as `readers.py` loads the offline readers; nothing is copied.
Nothing here logs a name, a quote, a passage, a value, a path or an identifier of the graph: the log holds counts and codes.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import sqlite3
import time
import urllib.parse
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from kos_search import claim_evidence, fact_line, log, trace
from kos_search.cut import unit_form
from kos_search.fact_line import FIXED, NAME, NAMED, NOTE, OWN, REGISTRY, FactLine, Field, Part, one_line
from kos_search.jobs import as_consent, format_number
from kos_search.name_words import Keys, Text, Words
from kos_search.normal import check_form
from kos_search.rank import TEXT_CHARS
from kos_search.textproc import COMMON_FLOOR, COMMON_SHARE

def _setting(name: str, default, cast=int):
    """A limit of the graph read (SPEC-326 B6): `KOS_SEARCH_GRAPH_<NAME>` when set and valid, else the default."""
    raw = os.environ.get("KOS_SEARCH_GRAPH_" + name)
    try:
        return cast(raw) if raw not in (None, "") else default
    except ValueError:
        return default


GRAPH_DEADLINE = 1.5
MAX_ASSERTIONS = 200_000
NOT_HOPPED = frozenset({"same_as", "possibly_same_as", "mentioned_in", "records"})
MAX_FACTS = _setting("MAX_FACTS", 12)                  # SPEC-106: the block holds at most 12 facts
CANDIDATES_PER_SEED = 24
VALUES_PER_SEED = 6
RERANK_FACTS = 48               # the candidates the reranker scores
FACT_SCORE_MIN = _setting("FACT_SCORE_MIN", 0.5, float)
QUOTE_CHARS = 300
MAX_GRAPH_PASSAGES = 6
MAX_GRAPH_BYTES = 12_000
GRAPH_PASSAGE_BYTES = 6000
MAX_SEEDS = _setting("MAX_SEEDS", 8)
OWNER_FACTS_MAX = _setting("OWNER_FACTS_MAX", 3)       # SPEC-326 B6: the owner seed's facts, when another seed gave one
WORD_PREFIX_MIN = _setting("WORD_PREFIX_MIN", 4)       # SPEC-326 B1: the prefix match of two word keys
PREFIX_SHORT_TAIL = _setting("PREFIX_SHORT_TAIL", 1)
PREFIX_LONG_TAIL_AT_MIN = _setting("PREFIX_LONG_TAIL_AT_MIN", 1)
PREFIX_LONG_TAIL = _setting("PREFIX_LONG_TAIL", 3)
TICK_ROWS = 256
NOTES_ASKED = 50                # the notes read to see whether an open name holds a word; further ones do not open it
OBJECTS_PER_PASSAGE = 12
LINE_BYTES = 300
NAME_CHARS = 80
VALUE_TEXT_CHARS = 80
FACT_TEXT_CHARS = 300
LINK_ORDER = ("assigned_to", "part_of", "member_of", "participant_of", "about")
VALUE_ORDER = ("state", "due_date", "role", "date")
NORMALIZER = Path(__file__).resolve().parents[3] / "graph" / "src" / "kos_graph" / "extraction" / "normalize.py"
STATES = ("used", "none_found", "off", "not_read", "not_configured", "absent", "unreadable", "schema_mismatch", "empty",
          "timed_out", "too_large")

# The columns this reader asks for, by table (SPEC-105, "The column contract"). A table or a column missing is `schema_mismatch`.
CONTRACT = {
    "meta": ("key", "value"),
    "asrt_assertions": ("key", "lake_marker", "state", "subject_id", "relation_key", "relation_kind", "value_kind", "value",
                        "valid_from", "valid_to", "time_kind", "origin", "content_id", "note_epoch", "unit", "byte_range", "quote",
                        "status", "entry_order"),
    "idx_objects": ("object_id", "type_key", "name", "lake_id", "owner"),
    "idx_keys": ("object_id", "norm_key", "latin_key", "form", "form_kind", "run"),
    "asrt_registry_ids": ("lake_marker", "kind", "key", "lake_id"),
    "run_runs": ("run", "source_content_id"),
}
OPTIONAL = {"asrt_emptied": ("lake_marker", "lake_id", "trashed_at", "restored_at")}
OPTIONAL_COLUMNS = {"run_runs": ("material",)}       # read when present; absent, no run reads as a recording by its material
COUNTERS = ("assertions", "objects", "seeds_named", "seeds_prefix", "seeds_passage", "seeds_owner", "seeds_ambiguous",
            "facts_marked", "facts_owner", "objects_visited", "depth", "facts_found", "facts_sent",
            "facts_no_source", "facts_not_allowed", "facts_trashed", "facts_kind_other", "facts_duplicate", "facts_beyond_text",
            "facts_capped", "facts_withheld", "facts_stale_epoch", "facts_name_withheld", "facts_value_withheld", "facts_moment_withheld", "objects_name_withheld", "join_unit", "join_quote", "join_none", "graph_passages",
            "graph_passage_bytes", "graph_ms", "facts_not_selected", "facts_earlier_sent", "facts_scored", "facts_below_score",
            "facts_rerank_withheld", "select_ms")


class GraphFault(Exception):
    """The graph cannot be used for this answer: a state of `STATES` and a reason code."""

    def __init__(self, state: str, reason: str = "-") -> None:
        super().__init__(state)
        self.state, self.reason = state, reason


_NORMALIZERS: dict[str, object] = {}


def load_normalizer(path: Path):
    """`normalise`, `word_key` and `prefix_match` of the graph's `normalize.py`, loaded by its path once."""
    key = str(path)
    if key in _NORMALIZERS:
        return _NORMALIZERS[key]
    try:
        spec = importlib.util.spec_from_file_location("kos_search_graph_normalize", path)
        if spec is None or spec.loader is None:
            raise ImportError("normalizer_unloadable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not all(hasattr(module, name) for name in ("normalise", "word_key", "prefix_match", "latin_key")):
            raise ImportError("normalizer_unloadable")
    except Exception:
        raise GraphFault("unreadable", "normalizer_unloadable") from None
    _NORMALIZERS[key] = module
    return module


# -- opening and reading the store -------------------------------------------------------------------------------------------


def _open(path: Path, end: float) -> sqlite3.Connection:
    connection = sqlite3.connect("file:" + urllib.parse.quote(str(path)) + "?mode=ro", uri=True, timeout=2, isolation_level=None)
    connection.row_factory = None
    connection.execute("PRAGMA query_only = ON")
    connection.set_progress_handler(lambda: 1 if time.monotonic() > end else 0, 10_000)
    connection.execute("BEGIN")
    return connection


def _contract(db: sqlite3.Connection) -> None:
    for table, columns in {**CONTRACT, **OPTIONAL}.items():
        have = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if not have:
            if table in OPTIONAL:
                continue
            raise GraphFault("schema_mismatch", f"{table}")
        for column in columns:
            if column not in have:
                raise GraphFault("schema_mismatch", f"{table}-{column}")


def _marker(db: sqlite3.Connection) -> tuple[str, int]:
    meta = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('schema_version', 'test_lake_marker')").fetchall())
    try:
        version = int(meta.get("schema_version") or 0)
    except ValueError:
        version = 0
    marker = meta.get("test_lake_marker")
    if not marker:
        raise GraphFault("empty", "no_lake_marker")
    return marker, version


@dataclass
class Loaded:
    schema_version: int
    assertions: list[dict]
    objects: dict[str, dict]                    # by Lake ID
    keys: list[tuple]                           # (object Lake ID, form, norm_key, latin_key, form_kind, run), in the store's order
    runs: dict[str, tuple]                      # run -> (source_content_id, material or None)
    members: dict[str, str]                     # registry member's Lake ID -> its key
    trashed: set[str]
    by_object_id: dict[str, str]                # object_id -> Lake ID
    review: list[dict] = field(default_factory=list)


def load(path: Path, end: float) -> Loaded:
    """Everything one answer reads, from one snapshot. Raises `GraphFault`."""
    db = None
    try:
        db = _open(path, end)
        _contract(db)
        marker, version = _marker(db)
        count = db.execute("SELECT count(*) FROM asrt_assertions WHERE lake_marker = ? AND state = 'written' "
                           "AND status IN ('current', 'superseded') AND relation_kind IN ('link', 'value')", (marker,)).fetchone()[0]
        if count > MAX_ASSERTIONS:
            raise GraphFault("too_large", "assertions")
        rows = db.execute("SELECT key, subject_id, relation_key, relation_kind, value_kind, value, valid_from, valid_to, time_kind, "
                          "origin, content_id, note_epoch, unit, byte_range, quote, entry_order, status FROM asrt_assertions "
                          "WHERE lake_marker = ? AND state = 'written' AND status IN ('current', 'superseded') "
                          "AND relation_kind IN ('link', 'value') "
                          "ORDER BY entry_order, key", (marker,)).fetchall()
        names = ("key", "subject", "relation", "kind", "value_kind", "value", "valid_from", "valid_to", "time_kind", "origin",
                 "content_id", "note_epoch", "unit", "byte_range", "quote", "entry_order", "status")
        assertions = [dict(zip(names, row)) for row in rows]
        objects, by_object_id = {}, {}
        for object_id, type_key, name, lake_id, owner in db.execute(
                "SELECT object_id, type_key, name, lake_id, owner FROM idx_objects WHERE lake_id IS NOT NULL ORDER BY object_id"):
            objects[lake_id] = {"object_id": object_id, "type": type_key, "name": name, "lake_id": lake_id, "owner": bool(owner)}
            by_object_id[object_id] = lake_id
        keys = [(by_object_id[object_id], form, norm_key, latin_key, form_kind, run)
                for object_id, norm_key, latin_key, form, form_kind, run in db.execute(
                    "SELECT object_id, norm_key, latin_key, form, form_kind, run FROM idx_keys ORDER BY rowid")
                if object_id in by_object_id]
        material = any(row[1] == "material" for row in db.execute("PRAGMA table_info(run_runs)"))
        runs = {run: (source, kind) for run, source, kind in db.execute(
            "SELECT run, source_content_id, " + ("material" if material else "NULL") + " FROM run_runs")}
        members = {lake_id: key for key, lake_id in db.execute(
            "SELECT key, lake_id FROM asrt_registry_ids WHERE lake_marker = ? AND kind = 'member'", (marker,))}
        trashed: set[str] = set()
        if db.execute("PRAGMA table_info(asrt_emptied)").fetchall():
            trashed = {row[0] for row in db.execute("SELECT lake_id FROM asrt_emptied WHERE lake_marker = ? AND trashed_at IS NOT NULL "
                                                   "AND restored_at IS NULL", (marker,))}
        review = claim_evidence.load(db, assertions)
        db.execute("COMMIT")
        return Loaded(version, assertions, objects, keys, runs, members, trashed, by_object_id, review)
    except GraphFault:
        raise
    except sqlite3.Error:
        raise GraphFault("timed_out" if time.monotonic() > end else "unreadable", "sqlite_error") from None
    finally:
        if db is not None:
            try:
                db.close()
            except sqlite3.Error:
                pass


# -- what one read gives -----------------------------------------------------------------------------------------------------


@dataclass
class GraphOutcome:
    state: str = "not_read"
    reason: str = "-"
    schema_version: int = 0
    counters: dict = field(default_factory=lambda: {name: 0 for name in COUNTERS})
    owner_seed: bool = False
    facts: list[dict] = field(default_factory=list)          # the public facts, numbered G1.. in the order sent
    passages: list[dict] = field(default_factory=list)       # the graph passages made, numbered after the search passages
    lines: list[str] = field(default_factory=list)           # the block of links, one line per fact
    objects: dict[int, list[dict]] = field(default_factory=dict)   # passage number -> its objects
    selected_by: str = "-"                                   # who chose the facts: `rerank` or a `code_*` fallback (SPEC-106)
    select_cost: float | None = None
    review: list[dict] = field(default_factory=list)

    def public(self, cited: set[int] | None = None) -> dict:
        """The `graph` object of the answer's shape."""
        cited = cited or set()
        facts = [{**{key: value for key, value in fact.items() if not key.startswith("_")}, "cited": fact["n"] in cited}
                 for fact in self.facts]
        return {"state": self.state, "seeds": {"named": self.counters["seeds_named"], "owner": self.owner_seed,
                                               "passages": self.counters["seeds_passage"]},
                "objectsVisited": self.counters["objects_visited"], "facts": facts,
                **({"review": self.review} if self.review else {})}


def empty_graph(state: str) -> dict:
    return {"state": state, "seeds": {"named": 0, "owner": False, "passages": 0}, "objectsVisited": 0, "facts": []}


@dataclass
class Seeds:
    """The objects a question asks about, in the order of SPEC-326 B2: the named ones, the passage objects, and the owner (or None)
    last, with all its relations."""
    named: list[str] = field(default_factory=list)
    passage: list[str] = field(default_factory=list)
    owner: str | None = None

    @property
    def order(self) -> list[str]:
        return [*self.named, *self.passage, *([self.owner] if self.owner else [])]


@dataclass
class Candidate:
    """A fact the read can send, as the selection sees it (SPEC-106): nothing else of the store."""
    key: str                          # the assertion key
    subject: dict                     # {objectId, name, type}
    relation: str
    object: dict | None               # {objectId, name, type} of a link's other end or an object value
    value: str | None                 # a text, date or number value, or a registry member's key
    valueKind: str
    validFrom: str | None
    validTo: str | None
    timeKind: str
    current: bool
    seeds: tuple                      # the seeds it touches (Lake IDs)
    sourced: bool                     # its passage is a search passage
    rank: int                         # its place in the candidates' order
    quote: str                        # through `unit_form`, at most 300 characters
    line: str                         # the block's line without `[Gn]` and the passage part, as the answer's job may have it
    parts: FactLine                   # what it is made of (SPEC-327 B5): another job's line is built from them with that job's consent
    private: dict = field(default_factory=dict, repr=False, compare=False)    # what `finish` needs: never read by a selection


@dataclass
class GraphRead:
    """What `GraphReader.read` returns: the outcome so far, the sendable candidates and the seeds. `done` when the read ended
    there (a fault, or no seed) and `GRAPH_READ` is logged."""
    outcome: GraphOutcome
    candidates: list[Candidate] = field(default_factory=list)
    seeds: Seeds = field(default_factory=Seeds)
    done: bool = True
    run: object = None
    operation_id: str = "-"
    graph_ms: int = 0


# -- the quote's forms --------------------------------------------------------------------------------------------------------

def needle_forms(quote: str) -> list[str]:
    """`check_form(quote)` and `check_form(unit_form(quote))`, the second only when it is not empty and differs."""
    forms = [check_form(quote)]
    second = check_form(unit_form(quote))
    if second and second not in forms:
        forms.append(second)
    return forms


# -- the reader --------------------------------------------------------------------------------------------------------------


class GraphReader:
    """One per child: the folder of the graph's store (from `KOS_GRAPH_DATA_DIR`) and what is known about it from the start."""

    def __init__(self, directory: str | None = None, normalizer_path: Path | None = None) -> None:
        given = directory if isinstance(directory, str) and directory and os.path.isabs(directory) else None
        self.directory = Path(given) if given else None
        self.normalizer_path = normalizer_path or NORMALIZER
        self.start_state, self.start_reason, self.start_version = "not_configured", "-", 0

    @classmethod
    def from_environment(cls, env) -> "GraphReader":
        return cls(env.get("KOS_GRAPH_DATA_DIR"))

    @property
    def path(self) -> Path | None:
        return self.directory / "graph.sqlite" if self.directory else None

    def probe(self) -> tuple[str, str, int]:
        """The state the store has now, by the contract alone: (configured | not_configured | absent | unreadable |
        schema_mismatch | empty, reason, schema version). Nothing is loaded."""
        if self.directory is None:
            return "not_configured", "-", 0
        path = self.path
        if not path.is_file():
            return "absent", "-", 0
        db = None
        try:
            db = _open(path, time.monotonic() + GRAPH_DEADLINE)
            _contract(db)
            version = _marker(db)[1]
            return "configured", "-", version
        except GraphFault as fault:
            return fault.state, fault.reason, 0
        except sqlite3.Error:
            return "unreadable", "sqlite_error", 0
        finally:
            if db is not None:
                try:
                    db.close()
                except sqlite3.Error:
                    pass

    def start(self) -> dict:
        """Logs `GRAPH_CONFIGURED` and returns what `/v1/status` says."""
        self.start_state, self.start_reason, self.start_version = self.probe()
        log.event(9, "graph", "GRAPH_CONFIGURED", operation_id=log.new_operation_id(), graph=self.start_state,
                  reason=self.start_reason, schema_version=self.start_version)
        return self.status()

    def status(self) -> dict:
        return {"state": self.start_state, "schemaVersion": self.start_version}

    # -- one answer --------------------------------------------------------------------------------------------------------

    def read(self, operation_id: str, query: str, passages: list[dict], index, request: dict, transcripts) -> GraphRead:
        """The load, the seeds, the candidates and the join, inside `GRAPH_DEADLINE`. `passages` are the search passages as sent
        (numbered 1..N, each with `_model`); `index` gives the notes and units. Returns the sendable candidates and the seeds;
        when the read ends here (a fault, or no seed) it logs `GRAPH_READ` itself and `done` is true, else `finish` logs it."""
        started = time.monotonic()
        end = started + GRAPH_DEADLINE
        outcome = GraphOutcome()
        read = GraphRead(outcome, operation_id=operation_id)
        try:
            if self.directory is None:
                raise GraphFault("not_configured")
            if not self.path.is_file():
                raise GraphFault("absent")
            normal = load_normalizer(self.normalizer_path)
            if index is None or not hasattr(index, "note_units"):
                raise GraphFault("unreadable", "no_index")
            loaded = load(self.path, end)
            outcome.schema_version = loaded.schema_version
            run = _Run(self, loaded, normal, query, passages, index, request, transcripts, end, outcome)
            run.read()
            read.run, read.candidates, read.seeds = run, run.sendable, run.seeds
            read.done = run.ended
        except GraphFault as fault:
            self.fault(outcome, fault.state, fault.reason)
        except Exception as error:     # a defect of this module must not stop an answer
            self.fault(outcome, "unreadable", "unexpected")
            log.event(10, "graph", "GRAPH_FAILED", operation_id=operation_id, error_class=type(error).__name__)
        read.graph_ms = int((time.monotonic() - started) * 1000)
        if read.done:
            self.log(read)
        return read

    def finish(self, read: GraphRead, selected: list, stats: dict | None = None) -> GraphOutcome:
        """The facts the answer selected (candidates this read gave, by assertion key, in the order returned, at most 12) become
        the graph passages and the block, within the caps; logs `GRAPH_READ`. Not inside the graph's deadline."""
        outcome = read.outcome
        if read.done:
            return outcome
        started = time.monotonic()
        stats = stats or {}
        try:
            read.run.end = started + GRAPH_DEADLINE
            read.run.finish(read.candidates, selected)
        except GraphFault as fault:
            self.fault(outcome, fault.state, fault.reason)
        except Exception as error:
            self.fault(outcome, "unreadable", "unexpected")
            log.event(10, "graph", "GRAPH_FAILED", operation_id=read.operation_id, error_class=type(error).__name__)
        read.graph_ms += int((time.monotonic() - started) * 1000)
        outcome.selected_by = stats.get("by", "-")
        outcome.select_cost = stats.get("cost")
        outcome.counters["facts_scored"] = stats.get("scored", 0)
        outcome.counters["facts_below_score"] = stats.get("below", 0)
        outcome.counters["facts_rerank_withheld"] = stats.get("withheld", 0)
        outcome.counters["select_ms"] = stats.get("ms", 0)
        read.done = True
        trace.graph_selection(read.operation_id, read.candidates, selected, outcome.facts)
        self.log(read)
        return outcome

    @staticmethod
    def fault(outcome: GraphOutcome, state: str, reason: str) -> None:
        outcome.state, outcome.reason = state, reason
        outcome.review = []
        outcome.facts, outcome.passages, outcome.lines, outcome.objects = [], [], [], {}

    @staticmethod
    def log(read: GraphRead) -> None:
        outcome = read.outcome
        outcome.counters["graph_ms"] = read.graph_ms
        cost = outcome.select_cost
        log.event(9, "graph", "GRAPH_READ", operation_id=read.operation_id, graph=outcome.state, reason=outcome.reason,
                  schema_version=outcome.schema_version, owner_seed=outcome.owner_seed, **outcome.counters,
                  facts_selected_by=outcome.selected_by, select_cost="-" if cost is None else format_cost(cost))


format_cost = format_number


# -- the selection (SPEC-106, Part 3 and 4) ---------------------------------------------------------------------------------


def cap_owner(chosen: list[Candidate], seeds: Seeds) -> list[Candidate]:
    """SPEC-326 B6: the owner seed gives at most `OWNER_FACTS_MAX` facts when another seed gave one. A fact belongs to the first
    seed in seed order that touches it."""
    owner = seeds.owner
    if owner is None:
        return chosen
    order = seeds.order

    def of_owner(candidate: Candidate) -> bool:
        return next((lake for lake in order if lake in candidate.seeds), None) == owner

    if not any(not of_owner(candidate) for candidate in chosen):
        return chosen
    kept, count = [], 0
    for candidate in chosen:
        if of_owner(candidate):
            count += 1
            if count > OWNER_FACTS_MAX:
                continue
        kept.append(candidate)
    return kept


def select_by_code(candidates: list[Candidate], seeds: Seeds) -> list[Candidate]:
    """Round robin over the seeds in seed order, each turn that seed's next candidate, until `MAX_FACTS`; the owner's queue is
    served last and gives at most `OWNER_FACTS_MAX` facts when another seed gave one (SPEC-326 B6). A candidate belongs to the
    first seed that touches it."""
    order = seeds.order
    queues: dict[str, list[Candidate]] = {lake: [] for lake in order}
    rest: list[Candidate] = []
    for candidate in candidates:
        first = next((lake for lake in order if lake in candidate.seeds), None)
        (queues[first] if first is not None else rest).append(candidate)
    if seeds.owner is not None and seeds.owner in queues and (rest or any(queue for lake, queue in queues.items() if lake != seeds.owner)):
        queues[seeds.owner] = queues[seeds.owner][:OWNER_FACTS_MAX]
    lists = [queue for lake, queue in queues.items() if queue and lake != seeds.owner] + ([rest] if rest else [])
    if seeds.owner in queues and queues[seeds.owner]:
        lists.append(queues[seeds.owner])
    chosen: list[Candidate] = []
    position = 0
    while len(chosen) < MAX_FACTS and any(position < len(queue) for queue in lists):
        for queue in lists:
            if position < len(queue) and len(chosen) < MAX_FACTS:
                chosen.append(queue[position])
        position += 1
    return chosen


def select_facts(candidates: list[Candidate], query: str, seeds: Seeds, context) -> list[Candidate]:
    """The facts the answer sends: the candidates scored by search's rerank job (`context.reranker`) against the question, those
    at or above `FACT_SCORE_MIN` in score order (ties by rank), at most 12; the code's round robin when no rerank job runs or its
    call cannot be made or fails. What ran, and the counts, go into `context.selection`."""
    stats = context.selection
    stats.update(by="-", scored=0, below=0, withheld=0, ms=0, cost=None)
    if not candidates:
        return []
    reranker = context.reranker
    started = time.monotonic()

    def fallback(code: str) -> list[Candidate]:
        stats.update(by=code, ms=int((time.monotonic() - started) * 1000))
        return select_by_code(candidates, seeds)

    if reranker is None or reranker.job is None:
        return fallback("code_not_configured")
    left = context.left()
    if left < context.timing.model_min_left:
        return fallback("code_no_time")
    if reranker.precheck() is not None:
        trace.denied(context.operation_id, "rerank", "select", "held")
        return fallback("code_refused")
    # The rerank job gets each line as its own consent allows, not as the answer's does: that one can be wider. A part it may not have is left
    # out; a fact that cannot be said without one is not in the request, and only the code's selection may choose it.
    consent = reranker.job.job.consent
    lines = [(candidate, candidate.parts.line(consent)) for candidate in candidates]
    scorable = [(candidate, line) for candidate, line in lines if line is not None]
    stats["withheld"] = len(candidates) - len(scorable)
    if not scorable:
        return fallback("code_transcripts_held")
    row = context.reserve()
    if row is None:
        trace.denied(context.operation_id, "rerank", "select", "cap")
        return fallback("code_daily_cap")
    documents = [f'{line} — "{candidate.quote}"' for candidate, line in scorable[:RERANK_FACTS]]
    sent = [candidate for candidate, _line in scorable[:RERANK_FACTS]]
    deadline = min(context.timing.select_deadline, left - 1)
    local = reranker.job.job.locality == "local"
    try:
        with trace.caller(ledger_row=row):
            result = reranker.rerank(query, documents, context.operation_id, purpose="select", deadline=deadline)
    except Exception:
        # the request may have gone out: an unknown cost is never free (the per-answer cap for a cloud job, 0 for a local one)
        context.settle(row, 0.0 if local else context.spec.cap_answer)
        return fallback("code_error")
    outcome = result.outcome
    cost = context.price(outcome, local) if outcome is not None else 0.0
    context.settle(row, cost)
    stats["cost"] = cost
    if result.scores is None:
        if outcome is None or outcome.kind == "timeout":
            return fallback("code_timeout")
        return fallback("code_refused" if outcome.key_refused or outcome.kind == "unauthorized" else "code_error")
    scored = list(enumerate(result.scores))
    kept = sorted((pair for pair in scored if pair[1] >= FACT_SCORE_MIN), key=lambda pair: (-pair[1], pair[0]))[:MAX_FACTS]
    stats.update(by="rerank", scored=len(scored), below=sum(1 for _, score in scored if score < FACT_SCORE_MIN),
                 ms=int((time.monotonic() - started) * 1000))
    return cap_owner([sent[index] for index, _ in kept], seeds)


# -- the join, the seeds, the walk -------------------------------------------------------------------------------------------


_RANGE = re.compile(r"(\d+)-(\d+)")


class _Notes:
    """The index's notes and units as the join reads them, each once."""

    def __init__(self, index, request: dict) -> None:
        self.index = index
        self.allowed = index.allowed_contents(request.get("versions", "current"), request.get("filters", {}))
        self.epochs: dict[str, tuple | None] = {}
        self.units: dict[str, list] = {}
        self.forms: dict[tuple, str] = {}

    def note(self, content_id: str):
        if content_id not in self.epochs:
            row = self.index.note_rows([content_id]).get(content_id)
            self.epochs[content_id] = row
        return self.epochs[content_id]

    def ok(self, content_id: str) -> bool:
        return self.note(content_id) is not None and (self.allowed is None or content_id in self.allowed)

    def of(self, content_id: str) -> list:
        if content_id not in self.units:
            self.units[content_id] = self.index.note_units(content_id)
        return self.units[content_id]

    def form(self, content_id: str, row) -> str:
        key = (content_id, row["unit_id"])
        if key not in self.forms:
            self.forms[key] = check_form(row["text"])
        return self.forms[key]


@dataclass
class _Joined:
    code: str                    # joined | no_source | not_allowed | none
    row: object = None
    how: str = ""                # unit | quote
    stale: bool = False


class _Names:
    """The words of the store's names: of those that a recording gave (`heard`), and of those that another source gave (`opened`), with the
    notes that gave them. A name of both is in both."""

    def __init__(self, keys: Keys, heard: dict[tuple, frozenset], opened: dict[str, dict], tick) -> None:
        held: dict[tuple, list[tuple]] = {}
        for row, name in enumerate(heard):
            if row % TICK_ROWS == 0:
                tick()
            for word in dict.fromkeys(name):
                held.setdefault(word, []).append(name)
        self.keys, self.heard, self.opened, self.tick = keys, Words(keys, held), list(opened.items()), tick
        # the recordings of a word, and the names of several words, each under its rarest one
        self.sources = {word: frozenset().union(*(heard[name] for name in names)) for word, names in held.items()}
        self.under: dict[tuple, list[tuple]] = {}
        for name, digests in heard.items():
            if len(name) > 1:
                self.under.setdefault(min(name, key=lambda word: len(held[word])), []).append((name, digests))
        self.others: Words | None = None
        self.given: dict[tuple, set[int]] = {}

    def notes_with(self, words: tuple[tuple, ...]):
        """The notes that gave a name with all these words (None: no known note), each once."""
        if self.others is None:
            for row, (form, _notes) in enumerate(self.opened):
                if row % TICK_ROWS == 0:
                    self.tick()
                for word in self.keys.words(form):
                    self.given.setdefault(word, set()).add(row)
            self.others = Words(self.keys, self.given)
        with_each = [set().union(*(self.given[other] for _close, other in self.others.all(word))) for word in words]
        notes = (note for row in sorted(set.intersection(*with_each) if with_each else ()) for note in self.opened[row][1])
        seen = set()
        for note in notes:
            if note not in seen:
                seen.add(note)
                yield note


class _Run:
    def __init__(self, reader, loaded: Loaded, normal, query, passages, index, request, transcripts, end, outcome) -> None:
        from kos_search.answer import _model_text, cue_form, cue_pattern, cut_at, is_speech      # answer.py imports this module: bound late

        self.reader, self.loaded, self.normal = reader, loaded, normal
        self.query, self.passages, self.index, self.request = query, passages, index, request
        self.transcripts, self.end, self.out = as_consent(transcripts), end, outcome
        self.model_text, self.cut_at, self.is_speech = _model_text, cut_at, is_speech
        self.cue_form, self.cue_pattern = cue_form, cue_pattern
        self.notes = _Notes(index, request)
        self.joins: dict[str, _Joined] = {}
        self.search_units = {(p["contentId"], p["unitId"]): p for p in passages}
        self.counters = outcome.counters
        self.recorded: set[str] | None = None     # Lake IDs of the objects whose name may not go to the answer's job
        self.sources: dict[str, frozenset] | None = None     # the recordings an object's name is read from, when only recordings gave it
        self.called: dict[str, list[str]] | None = None      # the objects of each name
        self.open_notes: dict[str, set] = {}      # of the other objects, the notes that gave the name; None among them: a note not known
        self.known: tuple[dict, _Names] | None = None      # the forms of the store and where they are read from (`known_forms`)
        self.keys = Keys(normal, minimum=WORD_PREFIX_MIN, short_tail=PREFIX_SHORT_TAIL, long_tail_at_min=PREFIX_LONG_TAIL_AT_MIN,
                         long_tail=PREFIX_LONG_TAIL)
        self.forms: dict[str, str] = {}
        self.recording: set[str] | None = None    # the digests of the sources that are recordings
        self.texts: dict[str, Text] = {}          # the words of a note, by its content ID
        self.said: dict[str, Text] = {}           # the words of a passage or of a part, by its text
        self.vouched: dict[tuple, bool] = {}
        self.passage_lakes: dict[int, list[str]] = {}    # a search passage's objects before the cap of 12 (and before the name rule)
        self.by_passage: dict[int, list[str]] = {}
        self.sourced: dict[str, bool] = {}
        self.seeds = Seeds()
        self.sendable: list[Candidate] = []
        self.conflicts: dict[str, list[dict]] = {}
        self.unresolved_alternatives: dict[str, list[dict]] = {}     # SPEC-326 A1: an unresolved due date's values, no conflict
        self.ended = False

    def tick(self) -> None:
        if time.monotonic() > self.end:
            raise GraphFault("timed_out", "deadline")

    # -- the join (SPEC-105, "The join"; SPEC-106's needle forms) ---------------------------------------------------------

    def join(self, a: dict) -> _Joined:
        cached = self.joins.get(a["key"])
        if cached is None:
            cached = self.joins[a["key"]] = self._join(a)
        return cached

    @staticmethod
    def holds(needles: list[str], form: str) -> bool:
        return any(needle in form for needle in needles)

    def _join(self, a: dict) -> _Joined:
        if not a["unit"] or not a["byte_range"] or not a["quote"]:
            return _Joined("no_source")
        content_id = a["content_id"]
        if not self.notes.ok(content_id):
            return _Joined("not_allowed")
        note = self.notes.note(content_id)
        epoch = note["row"]["epoch"]
        stale = a["note_epoch"] != epoch
        units = self.notes.of(content_id)
        needles = needle_forms(a["quote"])
        ev = a.get("evidence")
        if ev:
            if not claim_evidence.version_matches(ev, note):
                return _Joined("none")
            for unit in units:
                if claim_evidence.inside(ev, unit) and self.holds(needles, self.notes.form(content_id, unit)):
                    return _Joined("joined", unit, "unit", False)
            return _Joined("none")
        span = _RANGE.fullmatch(a["byte_range"] or "")
        start, stop = (int(span[1]), int(span[2])) if span else (None, None)
        label, _, number = (a["unit"] or "").partition(":")
        candidates = []
        if number.isdigit():
            if label == "fragment":
                candidates = [u for u in units if (u["anchor"] or "").endswith(f"-f{int(number)}")]
            elif label == "segment":
                candidates = [u for u in units if u["segment_first"] is not None and u["segment_first"] <= int(number) <= u["segment_last"]]
        if start is not None:
            for unit in candidates:
                if unit["source_start"] is not None and unit["source_start"] <= start < unit["source_end"]:
                    inside = not stale and stop <= unit["source_end"]
                    if inside or self.holds(needles, self.notes.form(content_id, unit)):
                        return _Joined("joined", unit, "unit", stale)
                    break
        for unit in units:
            self.tick()
            if self.holds(needles, self.notes.form(content_id, unit)):
                return _Joined("joined", unit, "quote", stale)
        return _Joined("none")

    # -- names read from a recording (SPEC-105, Amendment 1 second part: "Names read from a recording") -------------------------

    @staticmethod
    def digest(content_id: str) -> str:
        return content_id.split(":", 1)[-1]

    def held(self, content_id: str, speech: bool = False) -> bool:
        """Whether what a source holds may not go to the answer's job: it is a recording (or the unit is speech) and the consent
        does not name its digest. One test for the passages, facts, values, dates, conflicts and review entries (SPEC-327 B5)."""
        if self.transcripts.everything:
            return False
        digest = self.digest(content_id)
        return (speech or digest in self.recordings()) and not self.transcripts.goes(digest)

    def recordings(self) -> set[str]:
        """The digests of the sources that are recordings: any run of the digest read `transcripts`, or the index holds the digest
        as a recording note (`reader = 'speech'` or `kind = 'media'`, whatever the trash and the filters). One query of `notes`."""
        if self.recording is None:
            found = set()
            for row, (source, material) in enumerate(self.loaded.runs.values()):
                if row % TICK_ROWS == 0:
                    self.tick()
                if source and material == "transcripts":
                    found.add(self.digest(source))
            self.tick()
            contents = self.index.recording_contents()
            self.tick()
            for row, content_id in enumerate(contents):
                if row % TICK_ROWS == 0:
                    self.tick()
                found.add(self.digest(content_id))
            self.recording = found
        return self.recording

    def recorded_names(self) -> set[str]:
        """The objects whose name is read only from recordings, none of which may go to the answer's job. Empty when all may go."""
        if self.recorded is None:
            self.recorded = set() if self.transcripts.everything else {
                lake for lake, digests in self.name_sources().items() if not any(map(self.transcripts.goes, digests))}
        return self.recorded

    def name_sources(self) -> dict[str, frozenset]:
        """The objects whose name is read only from recordings, with the digests of these, whatever the answer's job may receive: every
        row of the name (the object's `idx_keys` rows of the `norm_key` of a `name` row) has a run whose source's digest is a
        recording, by any run of that digest with `material = 'transcripts'` or by the index's own recordings. A row with no
        run, or a run `run_runs` does not list, is no recording source."""
        if self.sources is not None:
            return self.sources
        self.sources = {}
        loaded = self.loaded
        recording = self.recordings() if loaded.runs else ()
        if not recording:
            return self.sources
        names: dict[str, set[str]] = {}
        for row, (lake, _form, norm_key, _latin, form_kind, _run) in enumerate(loaded.keys):
            if row % TICK_ROWS == 0:
                self.tick()
            if form_kind == "name":
                names.setdefault(lake, set()).add(norm_key)
        rows: dict[str, list[str | None]] = {}
        for row, (lake, _form, norm_key, _latin, _kind, run) in enumerate(loaded.keys):
            if row % TICK_ROWS == 0:
                self.tick()
            if norm_key in names.get(lake, ()):
                known = loaded.runs.get(run) if run else None
                digest = self.digest(known[0]) if known and known[0] else None
                rows.setdefault(lake, []).append(digest if digest in recording else None)
                if digest not in recording:
                    self.open_notes.setdefault(lake, set()).add(known[0] if known and known[0] else None)
        self.sources = {lake: frozenset(digests) for lake, digests in rows.items() if None not in digests}
        return self.sources

    def known_forms(self) -> tuple[dict, "_Names"]:
        """Every form of the store in its check form, with the recordings it is read from, or None for one that another source gave too; and
        the words of the forms. A form that a recording and a document gave is among the heard ones as well: whether the document holds it is
        asked of its note (`open_name`), because the graph's model may have written it there from the names of the store."""
        if self.known is None:
            recording, sources, forms = self.recordings(), {}, {}
            opened: dict[str, dict] = {}              # form -> its notes, in the order of the store
            for row, (_lake, form, norm_key, _latin, _kind, run) in enumerate(self.loaded.keys):
                if row % TICK_ROWS == 0:
                    self.tick()
                source = self.loaded.runs.get(run) if run else None
                content = source[0] if source and source[0] else None
                digest = self.digest(content) if content else None
                closed = digest in recording
                sources.setdefault(norm_key, set()).add(digest if closed else None)
                forms.setdefault(check_form(one_line(form)), set()).add(norm_key)
                if not closed:
                    opened.setdefault(form, {})[content] = True
            origin, heard = {}, {}
            for row, (form, norm_keys) in enumerate(forms.items()):
                if row % TICK_ROWS == 0:
                    self.tick()
                digests = frozenset().union(*(sources[key] for key in norm_keys))
                origin[form] = None if None in digests else digests
                if (from_recordings := digests - {None}) and any(char.isalpha() for char in form):
                    words = tuple(self.keys.words(form))
                    heard[words] = heard.get(words, frozenset()) | from_recordings
            self.known = origin, _Names(self.keys, heard, opened, self.tick)
        return self.known

    def note_words(self, content_id: str) -> Text:
        """The words of a note, as the index holds it."""
        if content_id not in self.texts:
            self.texts[content_id] = Text(self.keys, "\n".join(unit["text"] for unit in self.notes.of(content_id)))
        return self.texts[content_id]

    def words_of(self, text: str) -> Text:
        if text not in self.said:
            self.said[text] = Text(self.keys, check_form(one_line(text)))
        return self.said[text]

    def open_name(self, words: tuple[tuple, ...]) -> bool:
        """Whether a name that a source other than a recording gave holds these words. The graph's model wrote that name too, with every name of the store
        before it, so it counts only when the note it is from holds the words; a name of no known note was not read from a recording. At most
        `NOTES_ASKED` notes are read; a word that only a further one holds stays withheld."""
        if words not in self.vouched:
            names = self.known_forms()[1]
            self.vouched[words] = any(note is None or self.note_words(note).names(words) for note in islice(names.notes_with(words), NOTES_ASKED))
        return self.vouched[words]

    def foreign(self, text: str, beside: str, notes) -> tuple:
        """What a text of these notes needs besides them: the recordings of every word in it that belongs to a name a recording gave, and
        that neither the passage, nor the notes, nor an open name holds; and of every such name of several words that stands in it whole. The
        graph's model writes a value or a task's name with the names of the whole store before it, so a document's own fact can hold one, in
        any case and shortened to a surname."""
        if not self.recordings():
            return ()
        names, said, found = self.known_forms()[1], self.words_of(text), []

        def open_(words: tuple[tuple, ...]) -> bool:
            return self.words_of(beside).names(words) or any(self.note_words(note).names(words) for note in notes) or self.open_name(words)

        for word in dict.fromkeys(said.order):
            heard = names.heard.best(word)
            if not heard:
                continue
            if any(char.isalpha() for char in word[0][1]) and not open_((word,)):
                found += [names.sources[other] for other in heard]
            for _close, other in names.heard.all(word):
                found += [digests for name, digests in names.under.get(other, ()) if said.names(name) and not open_(name)]
        return tuple(dict.fromkeys(found))

    def listed_name(self, name: str, passage_text: str, content_id: str) -> frozenset | None:
        """The recordings a name that a fact's evidence stores is read from, or None when it is open: the passage or the fact's own note holds
        it, or another source gave it to an object. An empty set: nothing of the store bears it (any more), so its origin is unknown."""
        if not self.recordings():
            return None
        words = tuple(self.words_of(name).order)
        if self.words_of(passage_text).names(words) or self.note_words(content_id).names(words):
            return None
        if self.called is None:
            self.called = {}
            for lake, obj in self.loaded.objects.items():
                self.called.setdefault(obj["name"], []).append(lake)
        found = [self.name_sources().get(lake) for lake in self.called.get(name, ())]
        if not found:
            return self.known_forms()[0].get(check_form(one_line(name)), frozenset())
        return None if None in found else frozenset().union(*found)

    # -- the parts of a fact's line (`fact_line.py`) --------------------------------------------------------------------------------

    def part(self, text: str, source: str, a: dict, passage_text: str, *, limit: int | None = None, lake: str | None = None,
             note: str | None = None, recording: bool = False, read: str | None = None) -> Part:
        """The one place where a text of the store becomes a part of the line of the fact `a`: what a consent must cover follows from where
        the text is read from. `lake` is the object of a name, `note` the other note of a `NOTE`, `read` what of the text is read from there
        when the code adds words of its own."""
        own = a["content_id"]
        if source == REGISTRY or source == FIXED and text in fact_line.VOCABULARY:
            needs = ()
        elif source in (OWN, NOTE):
            read_from = note if source == NOTE else own
            digest = self.digest(read_from)
            needs = (frozenset({digest}),) if recording or digest in self.recordings() else ()
            needs += self.foreign(text if read is None else read, passage_text, (read_from,))
        elif source == NAME:
            only = self.name_sources().get(lake)
            if only is not None:
                words = tuple(self.words_of(text).order)
                needs = () if self.words_of(passage_text).names(words) or self.note_words(own).names(words) else (only,)
            else:
                notes = self.open_notes.get(lake, {None})
                needs = () if None in notes else self.foreign(text, passage_text, {own, *notes})
        else:                      # NAMED, and a word that the vocabulary does not know
            only = self.listed_name(text, passage_text, own)
            needs = self.foreign(text, passage_text, (own,)) if only is None else (only,)
        return Part(text, source, needs, limit)

    def fact_line(self, fact: dict, dates: tuple, passage_text: str, recording: bool = False) -> FactLine:
        """The parts of a fact's line. Nothing else of the store may reach a line."""
        a, shown = fact["a"], fact["shown"]

        def part(text, source, **more) -> Part:
            return self.part(text, source, a, passage_text, **more)

        def end(lake: str) -> tuple[Part, Part]:
            obj = self.loaded.objects[lake]
            return part(obj["type"], REGISTRY), part(obj["name"], NAME, lake=lake)

        target = value = None
        if a["kind"] == "link":
            target = end(a["value"])
        elif shown[2]:
            value = end(shown[2])[1]
        else:
            value = part(shown[1], REGISTRY if shown[0] == "member" else OWN, recording=recording,
                         limit=VALUE_TEXT_CHARS if shown[0] == "text" else FACT_TEXT_CHARS)
        head, fields = (), []
        if "evidence" in a:
            ev, marks = a["evidence"], self.marks_of(a)
            head = part(ev["kind"], FIXED), part(ev["basis"], FIXED)
            if ev.get("modality"):
                fields.append(Field("modality", (part(ev["modality"], FIXED),)))
            fields.append(Field("marks", tuple(part(mark, FIXED) for mark in marks)))
            if ev.get("speaker"):
                fields.append(Field("speaker", (part(ev["speaker"], NAMED, limit=NAME_CHARS),)))
            if ev.get("asWritten"):
                fields.append(Field("as written", (part(ev["asWritten"], OWN, recording=recording, limit=40),)))
            qualifier = ev.get("yearQualifier")
            if qualifier and qualifier.get("basis"):
                fields.append(Field("year basis", (part(str(qualifier["basis"]), FIXED, limit=40),)))
            fields.append(Field("alternatives", tuple(part(alt["asWritten"], NOTE, note=alt["contentId"], limit=30)
                                                      for alt in self.alternatives_of(a, marks)), " / ", counted=True))
            if "identity_unresolved" in marks:
                named = [c if isinstance(c, str) else str(c.get("name", "")) for c in ev.get("candidates") or ()]
                fields.append(Field("candidates", tuple(part(name, NAMED, limit=30) for name in named if name), most=3))
        return FactLine(fact=(frozenset({self.digest(a["content_id"])}),) if recording else (), subject=end(a["subject"]),
                        relation=part(a["relation"], REGISTRY), target=target, value=value,
                        moment=part(self.moment(a, dates), OWN, recording=recording, read=" ".join(filter(None, dates))), current=fact["current"],
                        head=head, fields=tuple(fields), room=LINE_BYTES - len("[G12] ") - len(" | passage 99"), longest=NAME_CHARS)

    def name_goes(self, lake: str, passage_text: str) -> bool:
        """Whether an object's name may be shown beside this text: unless it is read only from a recording, or the text holds it."""
        if lake not in self.recorded_names():
            return True
        return self.occurs(self.loaded.objects[lake]["name"], passage_text)

    def occurs(self, value: str, passage_text: str) -> bool:
        """Whether `value` occurs as whole words in the text: `check_form(one_line(value))` is not empty and matches between
        non-word characters in `check_form(text)` ("Ana" is not in "analyst")."""
        if passage_text not in self.forms:
            self.forms[passage_text] = check_form(passage_text)
        needle = check_form(one_line(value))
        return bool(needle) and re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", self.forms[passage_text]) is not None

    def dates_of(self, a: dict, passage_text: str) -> tuple:
        """`(valid_from, valid_to)` as they may be sent: when transcripts may not go and the fact's own note is a recording, a date
        that does not occur as whole words in the passage's sent text is left out (`None`); the fact is kept. A second guard behind
        step 7 of the read, which withholds every fact of a recording while transcripts may not go (SPEC-105 Amendment 2)."""
        if not self.held(a["content_id"]):
            return a["valid_from"], a["valid_to"]
        return tuple(date if not date or self.occurs(date, passage_text) else None for date in (a["valid_from"], a["valid_to"]))

    def value_goes(self, fact: dict, passage_text: str) -> bool:
        """The value rule: a `text`, `date` or `number` value of a fact whose own note is a recording goes only when the whole value
        (`one_line` of the stored value, up to the 300-character cap of `value_of`) occurs as whole words in the passage's sent text: what the line cuts, and what
        `graph.facts` carries whole, is tested too. Everything else goes. A second guard behind step 7 of the read, which withholds
        every fact of a recording while transcripts may not go (SPEC-105 Amendment 2)."""
        shown = fact["shown"]
        if not shown or shown[0] not in ("text", "date", "number"):
            return True
        if not self.held(fact["a"]["content_id"]):
            return True
        return self.occurs(shown[1], passage_text)

    # -- the seeds (SPEC-106, Part 3) ------------------------------------------------------------------------------------------

    def find_seeds(self) -> Seeds:
        """The seeds of SPEC-326 B2, in this order, up to `MAX_SEEDS`: the objects the question names (B1: word keys, the prefix
        match, the best match, the aliases the store holds as forms), the objects of the answer's passages in rank order, and the
        owner, always last. No word list stands here: a question word is a word key, and a form word is counted or not by how many
        objects hold it."""
        normal, loaded, counters = self.normal, self.loaded, self.counters
        word_of, closeness = self.keys.of, self.keys.closeness
        question: list[tuple] = []
        for word in normal.normalise(self.query).split(" "):
            entry = word_of(word) if word else None
            if entry and (len(entry[0][1]) >= 2 or entry[0][1].isdigit()) and entry[0] not in [q[0] for q in question]:
                question.append(entry)
        rows: list[tuple[str, list[tuple]]] = []
        holders: dict[tuple, set[str]] = {}
        known_words: dict[tuple, tuple] = {}
        for position, (lake, form, *_rest) in enumerate(loaded.keys):
            if position % TICK_ROWS == 0:
                self.tick()
            words = [word_of(w) for w in normal.normalise(form).split(" ") if w]
            rows.append((lake, words))
            for word in words:
                holders.setdefault(word[0], set()).add(lake)
                known_words[word[0]] = word
        total = len(loaded.objects)

        def common(word: tuple) -> bool:
            """The store's own frequency rule (`textproc.COMMON_SHARE`, `COMMON_FLOOR`): more than 5% of the objects, and at least 5."""
            held = len(holders.get(word, ()))
            return held >= COMMON_FLOOR and held > total * COMMON_SHARE

        # the best match of each question word: an equal key beats any prefix match; among prefix matches the longest shared start
        winners: dict[tuple, set[tuple]] = {}
        for entry in question:
            best: tuple = (0, 0)
            found: set[tuple] = set()
            for count, other in enumerate(known_words.values()):
                if count % TICK_ROWS == 0:
                    self.tick()
                score = closeness(entry, other)
                if score is None:
                    continue
                if score > best:
                    best, found = score, {other[0]}
                elif score == best:
                    found.add(other[0])
            if found:
                winners[entry[0]] = found
        ambiguous = {word for word, keys in winners.items() if len({lake for key in keys for lake in holders[key]}) > 1}
        matching = {key: word for word, keys in winners.items() for key in keys}      # a form word -> the question word it answers
        in_passages = {lake for lakes in self.by_passage.values() for lake in lakes}
        found_rows: list[tuple[int, int, str, bool]] = []
        skipped_words: set[tuple] = set()
        seeded_words: set[tuple] = set()
        for position, (lake, words) in enumerate(rows):
            if position % TICK_ROWS == 0:
                self.tick()
            counted = [word for word in words if not common(word[0])]
            if not counted:
                continue
            hits = [word for word in counted if word[0] in matching]
            k = len(counted)
            if len(hits) < min(k, 2) or len(hits) / k < 0.6:
                continue
            seen = [word[0] for word in hits]
            if k == 1 and matching[seen[0]] in ambiguous and lake not in in_passages:
                skipped_words.add(matching[seen[0]])
                continue
            seeded_words.update(matching[v] for v in seen)
            found_rows.append((-k, position, lake, any(matching[v] != v for v in seen)))
        named: list[str] = []
        prefixed: set[str] = set()
        for _size, _position, lake, by_prefix in sorted(found_rows):
            if lake in loaded.trashed:
                continue
            if lake not in named:
                named.append(lake)
            if by_prefix:
                prefixed.add(lake)
        counters["seeds_ambiguous"] = len(skipped_words - seeded_words)      # one per question word that seeded nothing
        passage: list[str] = []
        for number in sorted(self.by_passage):
            for lake in self.by_passage[number]:
                if lake not in named and lake not in passage and lake not in loaded.trashed:
                    passage.append(lake)
        owner = next((lake for lake, obj in loaded.objects.items() if obj["owner"] and lake not in loaded.trashed), None)
        reserve = 1 if owner is not None and owner not in named and owner not in passage else 0
        named = named[:MAX_SEEDS]
        passage = passage[:max(0, MAX_SEEDS - len(named) - reserve)]
        seeds = Seeds(named=named, passage=passage)
        if owner is not None and owner not in named and owner not in passage:
            seeds.owner = owner
            self.out.owner_seed = True
        counters["seeds_named"] = len(named)
        counters["seeds_prefix"] = len(prefixed & set(named))
        counters["seeds_passage"] = len(passage)
        counters["seeds_owner"] = 1 if seeds.owner else 0
        return seeds

    def passage_objects(self) -> tuple[dict[int, list[str]], dict[str, bool]]:
        """For each search passage, the objects of the current assertions whose source joins to its unit (in the order of the
        assertions), and which assertions (current or not) are sourced in a search passage."""
        by_passage: dict[int, list[str]] = {p["n"]: [] for p in self.passages}
        self.passage_lakes = {p["n"]: [] for p in self.passages}
        sourced: dict[str, bool] = {}
        contents = {p["contentId"] for p in self.passages}
        for row, a in enumerate(self.loaded.assertions):
            if row % TICK_ROWS == 0:
                self.tick()
            if a["content_id"] not in contents or not a["unit"]:
                continue
            joined = self.join(a)
            if joined.code != "joined":
                continue
            passage = self.search_units.get((a["content_id"], joined.row["unit_id"]))
            if passage is None:
                continue
            sourced[a["key"]] = True
            if a["status"] != "current":
                continue
            for lake in (a["subject"], a["value"] if a["kind"] == "link" else None):
                if lake in self.loaded.objects and lake not in self.loaded.trashed and lake not in self.passage_lakes[passage["n"]]:
                    self.passage_lakes[passage["n"]].append(lake)
                    if len(by_passage[passage["n"]]) < OBJECTS_PER_PASSAGE:
                        by_passage[passage["n"]].append(lake)
        return by_passage, sourced

    # -- the candidates (one step from the seeds) ----------------------------------------------------------------------------

    def collect_review(self, passages):
        for item in self.loaded.review:
            self.tick()
            if len(self.out.review) >= MAX_FACTS:
                break
            ev = item["evidence"]
            cid = ev["contentId"]
            if not self.notes.ok(cid) or not claim_evidence.version_matches(ev, self.notes.note(cid)):
                continue
            for p in passages:
                if not claim_evidence.matches_passage(ev, p):
                    continue
                if self.held(cid, self.is_speech(p)):
                    continue
                if not self.holds(needle_forms(ev["quote"]), check_form(self.model_text(p))):
                    continue
                if any(u["unit_id"] == p["unitId"] and claim_evidence.inside(ev, u) for u in self.notes.of(cid)):
                    self.out.review.append({**item, "passage": p["n"]})
                    break

    def read(self) -> None:
        loaded, counters, out = self.loaded, self.counters, self.out
        counters["assertions"], counters["objects"] = len(loaded.assertions), len(loaded.objects)
        self.collect_review(self.passages)
        self.by_passage, self.sourced = self.passage_objects()
        self.conflicts = self.date_conflicts()
        self.seeds = self.find_seeds()
        order = self.seeds.order
        if not order:
            self.fill_objects([])
            out.state, out.reason, self.ended = "none_found", "no_seeds", True
            return
        objects, links_of, values_of = loaded.objects, {}, {}
        for row, a in enumerate(loaded.assertions):
            if row % TICK_ROWS == 0:
                self.tick()
            if a["kind"] == "link":
                if a["value_kind"] == "object" and a["relation"] not in NOT_HOPPED and a["subject"] in objects and a["value"] in objects:
                    links_of.setdefault(a["subject"], []).append(a)
                    if a["value"] != a["subject"]:
                        links_of.setdefault(a["value"], []).append(a)
            elif a["subject"] in objects:
                values_of.setdefault(a["subject"], []).append(a)

        def link_rank(a: dict) -> tuple:
            relation = a["relation"]
            position = LINK_ORDER.index(relation) if relation in LINK_ORDER else len(LINK_ORDER)
            return (a["key"] not in self.sourced, position, relation if position == len(LINK_ORDER) else "",
                    a["status"] != "current", -a["entry_order"])

        def value_rank(a: dict) -> tuple:
            relation = a["relation"]
            position = VALUE_ORDER.index(relation) if relation in VALUE_ORDER else len(VALUE_ORDER)
            return (position, relation if position == len(VALUE_ORDER) else "", a["status"] != "current", -a["entry_order"])

        taken: dict[str, dict] = {}
        terminal: dict[str, str] = {}
        visited = set(order)
        days: dict[tuple, bool] = {}            # whether every day the note gives for it is current: a day it moved away from may be the one meant
        for a in loaded.assertions:
            if a["value_kind"] == "date":
                key = (a["subject"], a["relation"], a["content_id"])
                days[key] = days.get(key, True) and a["status"] == "current" and not (a.get("evidence") or {}).get("moved_to")

        def holds_now(a: dict) -> bool:
            """Whether the fact is current. A writing that names no day, of unknown validity, beside the current day of its own note (`by Friday,
            4 December`) is: the store ranks it below the day, but nothing ended or replaced it."""
            beside = (self.unresolved_date(a) and not a["valid_from"] and not a["valid_to"]
                      and days.get((a["subject"], a["relation"], a["content_id"]), False))
            return (a["status"] == "current" or beside) and not (a.get("evidence") or {}).get("moved_to")

        def take(a: dict, shown) -> dict:
            touching = tuple(lake for lake in order if lake in (a["subject"], a["value"] if a["kind"] == "link" else None))
            fact = {"a": a, "shown": shown, "seeds": touching, "rank": len(taken),
                    "current": holds_now(a)}
            taken[a["key"]] = fact
            return fact

        for seed in order:
            self.tick()
            own = sorted(values_of.get(seed, []), key=value_rank)
            count = 0
            for a in own[:VALUES_PER_SEED]:
                shown = self.value_of(a)
                take(a, shown)
                if shown is None:
                    terminal[a["key"]] = "facts_kind_other"
                count += 1
            links = sorted((a for a in links_of.get(seed, []) if a["key"] not in taken), key=link_rank)
            for a in links[:CANDIDATES_PER_SEED - count]:
                other = a["value"] if a["subject"] == seed else a["subject"]
                take(a, None)
                if other in loaded.trashed:
                    terminal[a["key"]] = "facts_trashed"
                    continue
                visited.add(other)
        counters["objects_visited"] = len(visited)
        counters["depth"] = 1 if taken else 0
        self.filter(taken, terminal)

    # -- dates that disagree (SPEC-326 B5) -----------------------------------------------------------------------------------------

    @staticmethod
    def unresolved_date(a: dict) -> bool:
        """SPEC-326 A1: whether the value itself is a date that names no single day: a text marked `date_unresolved` whose words are the value.
        A role or a state of which a date was left out carries the mark too, but its value is no date."""
        ev = a.get("evidence") or {}
        return a["value_kind"] == "text" and "date_unresolved" in ev.get("marks", ()) and ev.get("asWritten") == a["value"]

    def date_conflicts(self) -> dict[str, list[dict]]:
        """For each date value of a subject and relation that differs from another of the same subject and relation, the list of
        every value with its note: `{value, asWritten, contentId}`. A value is replaced, and takes no part, only when its evidence
        holds `moved_to`; the status column is not read for it. Evidence-less (older) values take part by their value.

        SPEC-326 A1: a due date that names no single day (`unresolved_date`) takes part by components only. It
        conflicts with another value when the reading it stores holds a year, a month or a day that the other value's own (its resolved
        day, or its stored reading) does not. With no reading, or when every component it holds agrees, it is no conflict: the fact lists
        the group's values as `alternatives` under its mark (`self.unresolved_alternatives`) and picks none."""
        self.unresolved_alternatives = {}
        groups: dict[tuple, list[dict]] = {}
        for a in self.loaded.assertions:
            if a["kind"] != "value" or a["subject"] not in self.loaded.objects:
                continue
            if a["value_kind"] != "date" and not self.unresolved_date(a):
                continue
            if (a.get("evidence") or {}).get("moved_to") or not self.conflict_visible(a):
                continue
            groups.setdefault((a["subject"], a["relation"]), []).append(a)
        found: dict[str, list[dict]] = {}
        for group in groups.values():
            if len(group) < 2:
                continue
            alternatives, seen = [], set()
            for a in group:
                written = next((d["written"] for d in (a.get("evidence") or {}).get("dates", ()) if d.get("kind") == "value"),
                               (a.get("evidence") or {}).get("asWritten")) or a["value"]
                item = (a["value"], a["content_id"])
                if item not in seen:
                    seen.add(item)
                    alternatives.append({"value": a["value"], "asWritten": written, "contentId": a["content_id"]})
            involved = set()
            for i, x in enumerate(group):
                for y in group[i + 1:]:
                    if self.dates_differ(x, y):
                        involved.update((x["key"], y["key"]))
            for a in group:
                if a["key"] in involved:
                    found[a["key"]] = alternatives
                elif "date_unresolved" in (a.get("evidence") or {}).get("marks", ()):
                    self.unresolved_alternatives[a["key"]] = alternatives
        return found

    @staticmethod
    def components(a: dict) -> dict:
        """The year, month and day a date value holds: its resolved day, or an unresolved value's stored reading (null when it stores none)."""
        if a["value_kind"] == "date":
            parts = str(a["value"]).split("-")
            return dict(zip(("year", "month", "day"), (int(x) for x in parts))) if len(parts) == 3 and all(x.isdigit() for x in parts) else {}
        reading = (a.get("evidence") or {}).get("reading") or {}
        return {k: v for k, v in reading.items() if isinstance(v, int) and not isinstance(v, bool)}

    def dates_differ(self, x: dict, y: dict) -> bool:
        """Whether two date values of one subject and relation disagree: two resolved days by value; a pair with an unresolved value by a
        component that both hold."""
        if x["value_kind"] == "date" and y["value_kind"] == "date":
            return x["value"] != y["value"]
        left, right = self.components(x), self.components(y)
        return any(left[k] != right[k] for k in left if k in right)

    def conflict_visible(self, a: dict) -> bool:
        """A value takes part in a conflict only when a fact of it could be shown: the same source, allowed-note, transcript and trashed
        checks as the facts', and its note's epoch is the current one (an earlier epoch of a note is replaced, never a rival)."""
        if a["subject"] in self.loaded.trashed:
            return False
        joined = self.join(a)
        if joined.code != "joined" or joined.stale:
            return False
        row = joined.row
        if self.held(a["content_id"], self.is_speech(dict(family=row["family"], anchor=row["anchor"]))):
            return False
        return True

    def identity_covered(self, a: dict) -> bool:
        """Whether a review entry `identity_uncertain` of the answer's passages overlaps this fact's span and, when it names its object, names an end of this fact."""
        ev = a.get("evidence")
        if not ev:
            return False
        ends = {a.get("subject"), a.get("value") if a.get("value_kind") == "object" else None} - {None}
        return any(r["reason"] == "identity_uncertain" and r["evidence"]["contentId"] == ev["contentId"]
                   and r["evidence"]["unit"] == ev["unit"] and r["evidence"]["start"] < ev["end"] and ev["start"] < r["evidence"]["end"]
                   and (r["evidence"].get("objects") is None or ends & set(r["evidence"]["objects"]))     # an entry that names its object
                   for r in self.out.review)

    def marks_of(self, a: dict) -> list[str]:
        marks = list((a.get("evidence") or {}).get("marks", ()))
        if "identity_unresolved" not in marks and self.identity_covered(a):          # the review entry reaches the writer as a mark
            marks.append("identity_unresolved")
        if a["key"] in self.conflicts and "date_conflict" not in marks:
            marks.append("date_conflict")
        return marks

    # -- values ----------------------------------------------------------------------------------------------------------------

    def value_of(self, a: dict):
        """(valueKind, shown text, object Lake ID or None) of a value assertion, or None for a kind that is not shown."""
        kind, value = a["value_kind"], a["value"]
        if kind == "object":
            if value in self.loaded.members:
                key = self.loaded.members[value]
                return "member", key.split(".", 1)[-1], None
            if value in self.loaded.objects:
                return "object", self.loaded.objects[value]["name"], value
            return None
        if kind == "date" and "evidence" in a:
            value = next((d["written"] for d in a["evidence"]["dates"] if d["kind"] == "value"), value)
        if kind in ("date", "number", "text"):
            return kind, value[:FACT_TEXT_CHARS], None
        return None

    # -- from the taken assertions to the sendable candidates ------------------------------------------------------------------

    def filter(self, taken: dict[str, dict], terminal: dict[str, str]) -> None:
        counters = self.counters
        counters["facts_found"] = len(taken)
        seen: set[tuple] = set()
        for fact in taken.values():
            self.tick()
            a = fact["a"]
            reason = terminal.get(a["key"])
            if reason:
                counters[reason] += 1
                continue
            joined = self.join(a)
            if joined.code == "no_source":
                counters["facts_no_source"] += 1
                continue
            if joined.code == "not_allowed":
                counters["facts_not_allowed"] += 1
                continue
            if joined.code == "none":
                counters["join_none"] += 1
                continue
            counters["join_unit" if joined.how == "unit" else "join_quote"] += 1
            row = joined.row
            # a speech unit, or any unit of a recording (`recordings()`: the passages' rule, a note of kind `media`, and a note
            # the speech reader cut), holds a transcript: the Harness's `fragment` units of a described recording too
            if self.held(a["content_id"], self.is_speech(dict(family=row["family"], anchor=row["anchor"]))):
                counters["facts_withheld"] += 1
                continue
            identity = (a["subject"], a["relation"], a["value"], fact["current"])
            if identity in seen:
                counters["facts_duplicate"] += 1
                continue
            seen.add(identity)
            key = (a["content_id"], row["unit_id"])
            passage = self.search_units.get(key)
            if passage is not None:
                text = self.model_text(passage)
            else:
                full = row["text"]
                text = self.cut_at(full, full[:TEXT_CHARS], GRAPH_PASSAGE_BYTES)
            if passage and "evidence" in a and not claim_evidence.matches_passage(a["evidence"], passage):
                counters["facts_no_source"] += 1
                continue
            if not self.holds(needle_forms(a["quote"]), check_form(text)):
                counters["facts_beyond_text"] += 1
                continue
            dates = self.dates_of(a, text)
            if "evidence" in a and not any(d["kind"] != "value" and not d["inferred"] for d in a["evidence"]["dates"]):
                dates = (None, None)
            recording = (self.is_speech(dict(family=row["family"], anchor=row["anchor"]))
                         or self.digest(a["content_id"]) in self.recordings())
            parts = self.fact_line(fact, dates, text, recording)
            refused = parts.refused(self.transcripts)
            if refused or not self.value_goes(fact, text):
                counters["facts_name_withheld" if refused == "name" else "facts_withheld" if refused == "fact" else "facts_value_withheld"] += 1
                continue
            self.sendable.append(self.candidate(fact, key, passage, text, dates, joined.stale, len(self.sendable), parts))

    def candidate(self, fact: dict, key: tuple, passage, text: str, dates: tuple, stale: bool, rank: int,
                  parts: FactLine) -> Candidate:
        a, shown = fact["a"], fact["shown"]
        other = a["value"] if a["kind"] == "link" else (shown[2] if shown else None)
        return Candidate(
            key=a["key"], subject=self.ref(a["subject"]), relation=a["relation"], object=self.ref(other) if other else None,
            value=None if other or a["kind"] == "link" else shown[1],
            valueKind="object" if a["kind"] == "link" else shown[0], validFrom=dates[0], validTo=dates[1], timeKind=a["time_kind"],
            current=fact["current"], seeds=fact["seeds"], sourced=passage is not None, rank=rank,
            quote=unit_form(a["quote"])[:QUOTE_CHARS], line=parts.line(self.transcripts), parts=parts,
            private={"a": a, "shown": shown, "key": key, "passage": passage, "text": text, "dates": dates, "stale": stale})

    # -- the facts sent (after the selection) ------------------------------------------------------------------------------------

    def finish(self, candidates: list[Candidate], selected: list) -> None:
        counters, out = self.counters, self.out
        by_key = {candidate.key: candidate for candidate in candidates}
        chosen: list[Candidate] = []
        taken: set[str] = set()
        for item in selected:
            key = getattr(item, "key", None)
            candidate = by_key.get(key) if isinstance(key, str) else None
            if candidate is None or key in taken:
                continue
            if len(chosen) >= MAX_FACTS:
                break
            taken.add(key)
            chosen.append(candidate)
        counters["facts_not_selected"] = len(candidates) - len(chosen)
        graph_passages: dict[tuple, dict] = {}
        graph_bytes = 0
        sent: list[tuple[Candidate, dict]] = []
        for candidate in chosen:
            self.tick()
            private = candidate.private
            passage = private["passage"] or graph_passages.get(private["key"])
            if passage is None:
                size = len(private["text"].encode("utf-8"))
                if len(graph_passages) >= MAX_GRAPH_PASSAGES or graph_bytes + size > MAX_GRAPH_BYTES:
                    counters["facts_capped"] += 1
                    continue
                row = self.notes.of(private["a"]["content_id"])
                row = next((unit for unit in row if unit["unit_id"] == private["key"][1]), None)
                passage = self.make_passage(private["a"]["content_id"], row, private["text"],
                                            len(self.passages) + len(graph_passages) + 1) if row is not None else None
                if passage is None:
                    counters["facts_beyond_text"] += 1
                    continue
                graph_passages[private["key"]] = passage
                graph_bytes += size
            sent.append((candidate, passage))
        counters["facts_sent"] = len(sent)
        counters["facts_stale_epoch"] = sum(1 for candidate, _ in sent if candidate.private["stale"])
        counters["facts_moment_withheld"] = sum(1 for candidate, _ in sent
                                                if candidate.private["dates"] != (candidate.private["a"]["valid_from"],
                                                                                  candidate.private["a"]["valid_to"]))
        counters["facts_earlier_sent"] = sum(1 for candidate, _ in sent if not candidate.current)
        owner = self.seeds.owner
        counters["facts_owner"] = sum(1 for candidate, _ in sent
                                      if owner and next((lake for lake in self.seeds.order if lake in candidate.seeds), None) == owner)
        counters["facts_marked"] = sum(1 for candidate, _ in sent if self.marks_of(candidate.private["a"]))
        counters["graph_passages"] = len(graph_passages)
        counters["graph_passage_bytes"] = graph_bytes
        out.passages = list(graph_passages.values())
        for number, (candidate, passage) in enumerate(sent, 1):
            out.facts.append(self.public_fact(number, candidate, passage))
            out.lines.append(f"[G{number}] {candidate.line} | passage {passage['n']}")
            a = candidate.private["a"]
            if a["key"] in self.conflicts and a.get("evidence") and len(out.review) < MAX_FACTS:
                # the reader's conflict stays visible to the answer's date qualifier as a review entry (SPEC-325 consumes `review`)
                out.review.append({"reason": "date_conflict", "alternatives": [alt["asWritten"] for alt in self.conflicts[a["key"]]],
                                   "evidence": a["evidence"], "passage": passage["n"]})
        self.fill_objects(sent)
        out.state = "used" if sent else "none_found"
        if not chosen:
            out.reason = "none_selected"
        if not sent:
            out.objects = {}

    def fill_objects(self, sent: list) -> None:
        counters, out = self.counters, self.out
        lakes_of: dict[int, list[str]] = {n: list(self.passage_lakes.get(n, items)) for n, items in self.by_passage.items()}
        for passage in out.passages:
            lakes_of[passage["n"]] = []
        for candidate, passage in sent:
            if passage["origin"] == "graph":
                bucket = lakes_of[passage["n"]]
                for lake in (candidate.subject["objectId"], candidate.object["objectId"] if candidate.object else None):
                    if lake and lake in self.loaded.objects and lake not in bucket:
                        bucket.append(lake)
        by_number = {p["n"]: p for p in [*self.passages, *out.passages]}
        out.objects, withheld = {}, 0
        for n, lakes in lakes_of.items():
            text = self.model_text(by_number[n]) if lakes and n in by_number else ""
            kept = [lake for lake in lakes if self.name_goes(lake, text)]
            withheld += len(lakes) - len(kept)
            out.objects[n] = [self.ref(lake) for lake in kept[:OBJECTS_PER_PASSAGE]]
        counters["objects_name_withheld"] = withheld
        for passage in out.passages:
            passage["objects"] = out.objects.get(passage["n"], [])

    def ref(self, lake: str) -> dict:
        obj = self.loaded.objects[lake]
        return {"objectId": lake, "name": obj["name"], "type": obj["type"]}

    def make_passage(self, content_id: str, row, text: str, number: int):
        note = self.notes.note(content_id)
        if note is None:
            return None
        full = row["text"]
        passage = {"n": number, "cited": False, "contentId": content_id,
                   "note": {"contentId": note["row"]["note_content_id"], "epoch": note["row"]["epoch"]},
                   "unitId": row["unit_id"], "anchor": row["anchor"],
                   "range": {"offset": row["note_start"], "bytes": row["note_end"] - row["note_start"]},
                   "fileIds": list(note["file_ids"]), "kind": note["row"]["kind"] or "unknown", "topic": note["row"]["topic"]}
        if "semantic" in row.keys() and row["semantic"] is not None:
            fields = json.loads(row["semantic"])
            for key in ("locations", "sourceRange"):
                if key in fields:
                    passage[key] = fields[key]
        if row["page_first"] is not None:
            passage["page"] = {"first": row["page_first"], "last": row["page_last"]}
        if row["start_ms"] is not None:
            passage["time"] = {"startMs": row["start_ms"], "endMs": row["end_ms"]}
        if row["slide"] is not None:
            passage["slide"] = row["slide"]
        if row["sheet"] is not None:
            passage["sheet"] = {"number": row["sheet"], "name": row["sheet_name"] or f"Sheet {row['sheet']}"}
        passage.update(context=row["context"], text=full[:TEXT_CHARS], truncated=len(full) > TEXT_CHARS, _model=text, _stale=False,
                       sentWhole=text == full, sentBytes=len(text.encode("utf-8")), origin="graph", objects=[], author=None)
        return passage

    def public_fact(self, number: int, candidate: Candidate, passage: dict) -> dict:
        a = candidate.private["a"]
        shown = self.display_fields(a)
        # the answer's check gets these words beside the line (`answer._fact_line`), so they pass the line's own gate
        def goes(word) -> bool:
            return self.part(word, FIXED, a, candidate.private["text"]).goes(self.transcripts)

        shown.update({key: shown[key] if shown[key] and goes(shown[key]) else None for key in ("basis", "modality")},
                     marks=[mark for mark in shown["marks"] if goes(mark)])
        return {"n": number, "subject": candidate.subject, "relation": candidate.relation, "object": candidate.object,
                "value": candidate.value, "valueKind": candidate.valueKind, "validFrom": candidate.validFrom,
                "validTo": candidate.validTo, "timeKind": candidate.timeKind, "passage": passage["n"],
                "quote": unit_form(a["quote"]), "assertion": candidate.key,
                "verified": "evidence" in a, **({"evidence": a["evidence"]} if "evidence" in a else {}),
                "origin": "code" if a["origin"] == "code" else "model", "author": None, "current": candidate.current,
                **shown}

    def display_fields(self, a: dict) -> dict:
        """SPEC-326 B7: what a fact shows beside its text on HTTP and MCP; the same keys on every fact (null or empty when absent)."""
        ev = a.get("evidence") or {}
        marks = self.marks_of(a)
        return {"kind": ev.get("kind"), "basis": ev.get("basis"), "modality": ev.get("modality"), "speaker": ev.get("speaker"),
                "marks": marks, "asWritten": ev.get("asWritten"), "yearQualifier": ev.get("yearQualifier"),
                **({"alternatives": self.alternatives_of(a, marks)} if self.alternatives_of(a, marks) else {}),
                **({"reading": ev.get("reading")} if "date_unresolved" in marks else {}),
                **({"candidates": self.candidates_of(a, ev)} if "identity_unresolved" in marks and self.candidates_of(a, ev) else {})}

    def alternatives_of(self, a: dict, marks: list) -> list:
        """The values a date fact lists beside it: those of a conflict, else those of an unresolved due date (which picks none)."""
        if "date_conflict" in marks and a["key"] in self.conflicts:
            return self.conflicts[a["key"]]
        if "date_unresolved" in marks:
            return self.unresolved_alternatives.get(a["key"], [])
        return []

    def candidates_of(self, a: dict, ev: dict) -> list:
        """The names the identity doubt is about: the evidence's own, else the persons of the fact's ends and the other persons that bear
        the same normalised name."""
        if ev.get("candidates"):
            return list(ev["candidates"])
        names = []
        for lake in (a["subject"], a.get("value") if a.get("value_kind") == "object" else None):
            obj = self.loaded.objects.get(lake) if lake else None
            if obj and obj["type"] == "person":
                key = check_form(obj["name"]).casefold()
                names += [o["name"] for o in self.loaded.objects.values() if o["type"] == "person" and check_form(o["name"]).casefold() == key]
        return list(dict.fromkeys(names)) if len(set(names)) > 1 or len(names) > 1 else []

    @staticmethod
    def moment(a: dict, dates: tuple) -> str:
        """The time part: `moment`'s reading of the kind and the dates when they agree and no date was withheld, else `from D`,
        `until D`, `D1 to D2`, and `no dates` only when both are empty."""
        start, stop, kind = one_line(dates[0] or "") or None, one_line(dates[1] or "") or None, a["time_kind"]
        if dates == (a["valid_from"], a["valid_to"]):
            if kind == "holds_at" and start and (not stop or stop == start):
                return f"on {start}"
            if kind == "starts" and start:
                return f"from {start}"
            if kind == "ends" and stop:
                return f"until {stop}"
        if start and stop:
            return f"{start} to {stop}"
        if start:
            return f"from {start}"
        if stop:
            return f"until {stop}"
        return "no dates"
