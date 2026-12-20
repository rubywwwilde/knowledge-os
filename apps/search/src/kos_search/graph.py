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
from pathlib import Path

from kos_search import claim_evidence, log, trace
from kos_search.cut import unit_form
from kos_search.jobs import format_number
from kos_search.normal import check_form
from kos_search.rank import TEXT_CHARS

GRAPH_DEADLINE = 1.5
MAX_ASSERTIONS = 200_000
NOT_HOPPED = frozenset({"same_as", "possibly_same_as", "mentioned_in", "records"})
MAX_FACTS = 12                  # SPEC-106: the block holds at most 12 facts
CANDIDATES_PER_SEED = 24
VALUES_PER_SEED = 6
RERANK_FACTS = 48               # the candidates the reranker scores
FACT_SCORE_MIN = 0.5
QUOTE_CHARS = 300
MAX_GRAPH_PASSAGES = 6
MAX_GRAPH_BYTES = 12_000
GRAPH_PASSAGE_BYTES = 6000
MAX_SEEDS = 8
TICK_ROWS = 256
OBJECTS_PER_PASSAGE = 12
LINE_BYTES = 300
NAME_CHARS = 80
VALUE_TEXT_CHARS = 80
FACT_TEXT_CHARS = 300
LINK_ORDER = ("assigned_to", "part_of", "member_of", "participant_of", "about")
VALUE_ORDER = ("state", "due_date", "role", "date")
FIRST_PERSON = frozenset(("i me my mine we our ours я меня мне мной мой моя моё мое мои моего моей моих моим моими моему мою "
                         "мы нас нам наш наша наше наши нашего нашей наших нашим нашими нашему нашу").split())
# The owner's relations a question's words ask for (SPEC-106, Part 3): (relations, English cues, Russian cues). A cue ending in `…`
# is a stem, any other a whole word; matched as the kind cues are (NFC, casefold, `ё` as `е`, word start).
OWNER_CUES = (
    (("assigned_to",), "task… assign… responsib… todo todos to-do to-dos", "задач… поруч… ответствен…"),
    (("member_of",), "team teams colleague… member… company companies organisation… organization… employer… staff department…",
     "команда команды команде команду командой коллег… сотрудн… компани… организаци… отдел отдела отделе отделу отделом"),
    (("participant_of",), "meeting… call calls event events attend…", "встреч… созвон… совещан… мероприят… участв… участник…"),
    (("member_of", "part_of", "participant_of"), "project…", "проект…"),
    (("role",), "role roles position… job jobs", "роль роли ролью должност…"),
)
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
COUNTERS = ("assertions", "objects", "seeds_named", "seeds_passage", "objects_visited", "depth", "facts_found", "facts_sent",
            "facts_no_source", "facts_not_allowed", "facts_trashed", "facts_kind_other", "facts_duplicate", "facts_beyond_text",
            "facts_capped", "facts_withheld", "facts_stale_epoch", "facts_name_withheld", "facts_value_withheld", "facts_moment_withheld", "objects_name_withheld", "join_unit", "join_quote", "join_none", "graph_passages",
            "graph_passage_bytes", "graph_ms", "facts_not_selected", "facts_earlier_sent", "facts_scored", "facts_below_score", "select_ms")


class GraphFault(Exception):
    """The graph cannot be used for this answer: a state of `STATES` and a reason code."""

    def __init__(self, state: str, reason: str = "-") -> None:
        super().__init__(state)
        self.state, self.reason = state, reason


_NORMALIZERS: dict[str, object] = {}


def load_normalizer(path: Path):
    """`normalise`, `latin_key`, `stem_word` and `STOP_WORDS` of the graph's `normalize.py`, loaded by its path once."""
    key = str(path)
    if key in _NORMALIZERS:
        return _NORMALIZERS[key]
    try:
        spec = importlib.util.spec_from_file_location("kos_search_graph_normalize", path)
        if spec is None or spec.loader is None:
            raise ImportError("normalizer_unloadable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not all(hasattr(module, name) for name in ("normalise", "latin_key", "stem_word", "STOP_WORDS")):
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
                                               "passages": 0},
                "objectsVisited": self.counters["objects_visited"], "facts": facts,
                **({"review": self.review} if self.review else {})}


def empty_graph(state: str) -> dict:
    return {"state": state, "seeds": {"named": 0, "owner": False, "passages": 0}, "objectsVisited": 0, "facts": []}


@dataclass
class Seeds:
    """The objects a question asks about: the named ones in order, the owner's (or None) and the owner's cued relations
    (None: every relation, the owner being named)."""
    named: list[str] = field(default_factory=list)
    owner: str | None = None
    relations: frozenset | None = None

    @property
    def order(self) -> list[str]:
        return [*self.named, *([self.owner] if self.owner and self.owner not in self.named else [])]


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
    line: str                         # the block's line without `[Gn]` and the passage part
    recording: bool = False           # its note is a recording (it is here only because transcripts may go to the answer)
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

    def read(self, operation_id: str, query: str, passages: list[dict], index, request: dict, transcripts: bool) -> GraphRead:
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


def select_by_code(candidates: list[Candidate], seeds: Seeds) -> list[Candidate]:
    """Round robin over the seeds in seed order, each turn that seed's next candidate, until 12. A candidate belongs to the first
    seed that touches it; one seed gives its first 12, two with 6 or more each give 6 and 6."""
    order = seeds.order
    queues: dict[str, list[Candidate]] = {lake: [] for lake in order}
    rest: list[Candidate] = []
    for candidate in candidates:
        first = next((lake for lake in order if lake in candidate.seeds), None)
        (queues[first] if first is not None else rest).append(candidate)
    chosen: list[Candidate] = []
    lists = [queue for queue in queues.values() if queue] + ([rest] if rest else [])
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
    stats.update(by="-", scored=0, below=0, ms=0, cost=None)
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
    # A recording's fact reaches the rerank job only when that job may receive transcripts; else it is left out of the request, and
    # only the code's selection may choose it (it is a candidate at all only because the answer's own provider may receive them).
    scorable = [candidate for candidate in candidates if reranker.job.job.transcripts or not candidate.recording]
    if not scorable:
        return fallback("code_transcripts_held")
    row = context.reserve()
    if row is None:
        trace.denied(context.operation_id, "rerank", "select", "cap")
        return fallback("code_daily_cap")
    sent = scorable[:RERANK_FACTS]
    documents = [f'{candidate.line} — "{candidate.quote}"' for candidate in sent]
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
    return [sent[index] for index, _ in kept]


# -- the join, the seeds, the walk -------------------------------------------------------------------------------------------


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def one_line(text: str) -> str:
    """A name or value as one line: line breaks and control characters become one space."""
    return _CONTROL.sub(" ", text).strip()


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


class _Run:
    def __init__(self, reader, loaded: Loaded, normal, query, passages, index, request, transcripts, end, outcome) -> None:
        from kos_search.answer import _model_text, cue_form, cue_pattern, cut_at, is_speech      # answer.py imports this module: bound late

        self.reader, self.loaded, self.normal = reader, loaded, normal
        self.query, self.passages, self.index, self.request = query, passages, index, request
        self.transcripts, self.end, self.out = transcripts, end, outcome
        self.model_text, self.cut_at, self.is_speech = _model_text, cut_at, is_speech
        self.cue_form, self.cue_pattern = cue_form, cue_pattern
        self.notes = _Notes(index, request)
        self.joins: dict[str, _Joined] = {}
        self.search_units = {(p["contentId"], p["unitId"]): p for p in passages}
        self.counters = outcome.counters
        self.recorded: set[str] | None = None     # Lake IDs of the objects whose name is read only from a recording
        self.forms: dict[str, str] = {}
        self.recording: set[str] | None = None    # the digests of the sources that are recordings
        self.passage_lakes: dict[int, list[str]] = {}    # a search passage's objects before the cap of 12 (and before the name rule)
        self.by_passage: dict[int, list[str]] = {}
        self.sourced: dict[str, bool] = {}
        self.seeds = Seeds()
        self.sendable: list[Candidate] = []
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
        """The objects whose name is read only from a recording, when transcripts may not go to the answer's provider: every
        row of the name (the object's `idx_keys` rows of the `norm_key` of a `name` row) has a run whose source's digest is a
        recording, by any run of that digest with `material = 'transcripts'` or by the index's own recordings. A row with no
        run, or a run `run_runs` does not list, is no recording source. Empty when transcripts may go."""
        if self.recorded is not None:
            return self.recorded
        self.recorded = set()
        loaded = self.loaded
        if self.transcripts or not loaded.runs:
            return self.recorded
        recording = self.recordings()
        names: dict[str, set[str]] = {}
        for row, (lake, _form, norm_key, _latin, form_kind, _run) in enumerate(loaded.keys):
            if row % TICK_ROWS == 0:
                self.tick()
            if form_kind == "name":
                names.setdefault(lake, set()).add(norm_key)
        rows: dict[str, list[bool]] = {}
        for row, (lake, _form, norm_key, _latin, _kind, run) in enumerate(loaded.keys):
            if row % TICK_ROWS == 0:
                self.tick()
            if norm_key in names.get(lake, ()):
                known = loaded.runs.get(run) if run else None
                rows.setdefault(lake, []).append(bool(known and known[0] and self.digest(known[0]) in recording))
        self.recorded = {lake for lake, flags in rows.items() if flags and all(flags)}
        return self.recorded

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
        if self.transcripts or self.digest(a["content_id"]) not in self.recordings():
            return a["valid_from"], a["valid_to"]
        return tuple(date if not date or self.occurs(date, passage_text) else None for date in (a["valid_from"], a["valid_to"]))

    def value_goes(self, fact: dict, passage_text: str) -> bool:
        """The value rule: a `text`, `date` or `number` value of a fact whose own note is a recording goes only when the whole value
        (`one_line` of the stored value, up to the 300-character cap of `value_of`) occurs as whole words in the passage's sent text: what the line cuts, and what
        `graph.facts` carries whole, is tested too. Everything else goes. A second guard behind step 7 of the read, which withholds
        every fact of a recording while transcripts may not go (SPEC-105 Amendment 2)."""
        shown = fact["shown"]
        if self.transcripts or not shown or shown[0] not in ("text", "date", "number"):
            return True
        if self.digest(fact["a"]["content_id"]) not in self.recordings():
            return True
        return self.occurs(shown[1], passage_text)

    # -- the seeds (SPEC-106, Part 3) ------------------------------------------------------------------------------------------

    def owner_relations(self) -> set[str]:
        """The owner's relations the question's words ask for (`OWNER_CUES`)."""
        form = self.cue_form(self.query)
        found: set[str] = set()
        for relations, english, russian in OWNER_CUES:
            if self.cue_pattern(f"{english} {russian}").search(form):
                found.update(relations)
        return found

    def find_seeds(self) -> Seeds:
        """The objects the question names (named forms, in the question's order), and the owner only when a first-person word and
        a cue of the owner's relations both stand, taking only those relations; at most 8, the owner after the named."""
        normal, loaded = self.normal, self.loaded
        words = normal.normalise(self.query).split(" ")
        question = {normal.latin_key(normal.stem_word(w)) for w in words if w}
        holders: dict[str, set[str]] = {}
        for row, (lake, _form, norm_key, *_rest) in enumerate(loaded.keys):
            if row % TICK_ROWS == 0:
                self.tick()
            holders.setdefault(norm_key, set()).add(lake)
        found: list[tuple[int, int, str]] = []
        for position, (lake, form, norm_key, *_rest) in enumerate(loaded.keys):
            if position % TICK_ROWS == 0:
                self.tick()
            form_words = [w for w in normal.normalise(form).split(" ") if w and w not in normal.STOP_WORDS]
            if not form_words:
                continue
            keyed = {normal.latin_key(normal.stem_word(w)) for w in form_words}
            if not keyed <= question:
                continue
            if len(form_words) == 1 and (sum(c.isalpha() for c in form_words[0]) < 4 or len(holders.get(norm_key, ())) != 1):
                continue
            found.append((-len(form_words), position, lake))
        named: list[str] = []
        for _size, _position, lake in sorted(found):
            if lake not in named and lake not in loaded.trashed:
                named.append(lake)
        named = named[:MAX_SEEDS]
        seeds = Seeds(named=named)
        if FIRST_PERSON & set(words):
            owner = next((lake for lake, obj in loaded.objects.items() if obj["owner"] and lake not in loaded.trashed), None)
            if owner is not None:
                cued = self.owner_relations()
                if owner in named:
                    self.out.owner_seed = True                       # named: all its relations
                elif cued and len(named) < MAX_SEEDS:
                    seeds.owner, seeds.relations = owner, frozenset(cued)
                    self.out.owner_seed = True
        self.counters["seeds_named"] = len(named)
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
                if not self.transcripts and (self.is_speech(p) or self.digest(cid) in self.recordings()):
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
        self.seeds = self.find_seeds()
        self.by_passage, self.sourced = self.passage_objects()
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

        def take(a: dict, shown) -> dict:
            touching = tuple(lake for lake in order if lake in (a["subject"], a["value"] if a["kind"] == "link" else None))
            fact = {"a": a, "shown": shown, "seeds": touching, "rank": len(taken), "current": a["status"] == "current"}
            taken[a["key"]] = fact
            return fact

        for seed in order:
            self.tick()
            owner_only = self.seeds.relations if seed == self.seeds.owner else None
            own = sorted((a for a in values_of.get(seed, []) if owner_only is None or a["relation"] in owner_only), key=value_rank)
            count = 0
            for a in own[:VALUES_PER_SEED]:
                shown = self.value_of(a)
                take(a, shown)
                if shown is None:
                    terminal[a["key"]] = "facts_kind_other"
                count += 1
            links = sorted((a for a in links_of.get(seed, []) if a["key"] not in taken
                            and (owner_only is None or a["relation"] in owner_only)), key=link_rank)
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
            if not self.transcripts and (self.is_speech(dict(family=row["family"], anchor=row["anchor"]))
                                         or self.digest(a["content_id"]) in self.recordings()):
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
            shown_lake = fact["shown"][2] if fact["shown"] else None
            if any(lake and not self.name_goes(lake, text) for lake in (a["subject"], a["value"] if a["kind"] == "link" else shown_lake)):
                counters["facts_name_withheld"] += 1
                continue
            if not self.value_goes(fact, text):
                counters["facts_value_withheld"] += 1
                continue
            dates = self.dates_of(a, text)
            if "evidence" in a and not any(d["kind"] != "value" and not d["inferred"] for d in a["evidence"]["dates"]):
                dates = (None, None)
            recording = (self.is_speech(dict(family=row["family"], anchor=row["anchor"]))
                         or self.digest(a["content_id"]) in self.recordings())
            self.sendable.append(self.candidate(fact, key, passage, text, dates, joined.stale, len(self.sendable), recording))

    def candidate(self, fact: dict, key: tuple, passage, text: str, dates: tuple, stale: bool, rank: int,
                  recording: bool = False) -> Candidate:
        a, shown = fact["a"], fact["shown"]
        other = a["value"] if a["kind"] == "link" else (shown[2] if shown else None)
        return Candidate(
            key=a["key"], subject=self.ref(a["subject"]), relation=a["relation"], object=self.ref(other) if other else None,
            value=None if other or a["kind"] == "link" else shown[1],
            valueKind="object" if a["kind"] == "link" else shown[0], validFrom=dates[0], validTo=dates[1], timeKind=a["time_kind"],
            current=fact["current"], seeds=fact["seeds"], sourced=passage is not None, rank=rank, recording=recording,
            quote=unit_form(a["quote"])[:QUOTE_CHARS], line=self.line(fact, dates),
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
        counters["graph_passages"] = len(graph_passages)
        counters["graph_passage_bytes"] = graph_bytes
        out.passages = list(graph_passages.values())
        for number, (candidate, passage) in enumerate(sent, 1):
            out.facts.append(self.public_fact(number, candidate, passage))
            out.lines.append(f"[G{number}] {candidate.line} | passage {passage['n']}")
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
        return {"n": number, "subject": candidate.subject, "relation": candidate.relation, "object": candidate.object,
                "value": candidate.value, "valueKind": candidate.valueKind, "validFrom": candidate.validFrom,
                "validTo": candidate.validTo, "timeKind": candidate.timeKind, "passage": passage["n"],
                "quote": unit_form(a["quote"]), "assertion": candidate.key,
                "verified": "evidence" in a, **({"evidence": a["evidence"]} if "evidence" in a else {}),
                "origin": "code" if a["origin"] == "code" else "model", "author": None, "current": candidate.current}

    def line(self, fact: dict, dates: tuple) -> str:
        """`task "x" — due date: D | from D | no longer current`: the block's line without `[Gn]` and the passage part; with them at
        most 300 bytes (room for `[G12] ` and ` | passage 99` is kept)."""
        a, shown = fact["a"], fact["shown"]
        room = LINE_BYTES - len("[G12] ") - len(" | passage 99")
        cut = NAME_CHARS
        while True:
            def name(lake: str) -> str:
                obj = self.loaded.objects[lake]
                return f'{obj["type"].replace("_", " ")} "{one_line(obj["name"])[:cut]}"'

            relation = a["relation"].replace("_", " ")
            if a["kind"] == "link":
                body = f"{name(a['subject'])} — {relation} → {name(a['value'])}"
            else:
                kind, text, other = shown
                body = f"{name(a['subject'])} — {relation}: " + (one_line(self.loaded.objects[other]["name"])[:cut] if other
                                                                  else one_line(text)[:VALUE_TEXT_CHARS if kind == "text" else FACT_TEXT_CHARS])
            line = f"{body} | {self.moment(a, dates)} | {'current' if fact['current'] else 'no longer current'}"
            if "evidence" in a:
                ev = a["evidence"]
                line = f'{ev["kind"]} ({ev["basis"]}) | {line}'
            if len(line.encode("utf-8")) <= room or cut <= 8:
                return line
            cut -= 8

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
