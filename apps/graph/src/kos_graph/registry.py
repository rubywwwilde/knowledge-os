"""The registry of object types and classes (`kos-graph.registry/1`), and its mapping onto a Lake."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from kos_graph import guard, log
from kos_graph.errors import RegistryRefused
from kos_graph.lake import LakeClient, LakeWriter
from kos_graph.errors import LakeRefused

FORMAT = "kos-graph.registry/1"
BASE_PATH = Path(__file__).resolve().parents[2] / "registry" / "base.toml"
KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MEMBER_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}\.[a-z][a-z0-9_]{0,63}$")
RESERVED = ("thing", "name", "aliases")
THING = "system:thing"
VALUE_KINDS = ("objects", "numbers", "dates", "texts")

# The properties of the type Assertion: key, Lake name, value kind, expected vocabulary (an object type key).
ASSERTION_PROPERTIES = [
    ("assertion.subject", "Subject", "objects", None),
    ("assertion.relation", "Relation", "objects", None),
    ("assertion.object", "Object", "objects", None),
    ("assertion.number", "Number", "numbers", None),
    ("assertion.date", "Date", "dates", None),
    ("assertion.text", "Text", "texts", None),
    ("assertion.valid_from", "Valid from", "dates", None),
    ("assertion.valid_to", "Valid to", "dates", None),
    ("assertion.time_kind", "Time kind", "objects", "time_kind"),
    ("assertion.precision", "Precision", "objects", "date_precision"),
    ("assertion.as_written", "Date as written", "texts", None),
    ("assertion.reference_date", "Reference date", "dates", None),
    ("assertion.reference_rule", "Reference rule", "objects", "reference_rule"),
    ("assertion.source", "Source", "texts", None),
    ("assertion.quote", "Quote", "texts", None),
    ("assertion.run", "Run", "texts", None),
    ("assertion.recorded_on", "Recorded on", "dates", None),
    ("assertion.key", "Assertion key", "texts", None),
    ("assertion.status", "Assertion status", "objects", "assertion_status"),
]
ALIASES_CLASS = "aliases"
CODE_OBJECT_TYPES = ("content", "meeting_recording", "assertion")           # made by code (SPEC-074 "Words")
CODE_LINKS = ("records", "mentioned_in", "same_as", "possibly_same_as")
STAGED_CODE_TYPES = ("system_work",)      # also made by code in staged runs and backfills (DEC-324): never shown, an item typed so is `reserved_type`

# The Lake's built-in types that the owner's decision of 2026-12-11 names (SPEC-101 Amendment (a)): each with its name as the app gives it, its
# Lake ID, and its forms (the notes are in Russian, Kazakh and English). A name meets a type by the normalised key or the proposal stem key of
# a form, never by the Latin key (`inbox/keys.py`, `builtin_of`). This list mirrors the Lake's `systemTypes`
# (`packages/lake/src/SystemObjects.ts`): a change of it is a change of that amendment. The registry's `system: true` types are value
# vocabularies, not these; `document` and the formats are left out on purpose.
BUILTIN_TYPES = (
    ("thing", "system:thing", ("Thing",)),
    ("file", "system:file", ("File", "Файл", "Файлдар")),
    ("folder", "system:folder", ("Folder", "Папка", "Папок", "Папкалар")),
    ("text", "system:text", ("Text", "Текст", "Мәтін")),
)
PASS_ROOT_SUBTYPES = {"work": ("project", "task", "meeting")}   # shown by the roots pass as roots of their own; in the Lake they stay under Work
ROOTS_NOTICE = 15


@dataclass
class ObjectType:
    key: str
    name: str
    parent: str
    aliases: list
    since: str
    system: bool


@dataclass
class Class:
    key: str
    name: str
    kind: str  # link | value
    subject_types: list
    object_types: list
    value_kind: str
    single_valued: bool
    since: str
    aliases: list


@dataclass
class Member:
    key: str
    type: str
    name: str
    since: str


@dataclass
class Registry:
    version: str = "0"
    files: int = 0
    object_types: dict = field(default_factory=dict)
    classes: dict = field(default_factory=dict)
    members: dict = field(default_factory=dict)
    # SPEC-074: what composition adds (a registry loaded from files alone has the defaults)
    files_version: str = ""
    releases: list = field(default_factory=list)      # [{number, version, files_version, applied_at, entries: [...]}]
    release_count: int = 0
    definitions: dict = field(default_factory=dict)   # key -> definition, from release entries
    file_set: list = field(default_factory=list)      # [{file_id, sha256}]
    shadowed: int = 0
    roots_over: bool = False
    # SPEC-074 Amendment 6: a root type -> the roots whose objects it may take (`narrows`), and where each narrowing came from
    narrowing: dict = field(default_factory=dict)
    narrow_origin: dict = field(default_factory=dict)

    def relation(self, key: str):
        """('link'|'value', Class), ('membership', ObjectType) or None."""
        if key in self.classes:
            return self.classes[key].kind, self.classes[key]
        if key in self.object_types:
            return "membership", self.object_types[key]
        return None

    def ancestors(self, type_key: str) -> list:
        chain, seen = [], set()
        while type_key in self.object_types and type_key not in seen:
            seen.add(type_key)
            chain.append(type_key)
            type_key = self.object_types[type_key].parent
        return chain

    def is_a(self, type_key: str, expected: str) -> bool:
        return expected in self.ancestors(type_key)

    def compatible(self, a: str, b: str) -> bool:
        """Equal, or one the other's ancestor (SPEC-069 amendment 2)."""
        return a == b or self.is_a(a, b) or self.is_a(b, a)

    def narrows(self, type_key: str) -> list:
        """SPEC-074 Amendment 6: the roots whose objects an item of `type_key` (or of a type under its root) may take; [] with none."""
        if not self.narrowing:
            return []
        root = self.root_of(type_key)
        return list(self.narrowing.get(root or type_key, []))

    def narrowing_pair(self, item_type: str, known_type: str) -> bool:
        """SPEC-104 B2: the known object's type is itself one the item's type narrows (and the two are not already compatible); a subtype
        of a narrowed root (a Task under Work) is never narrowed."""
        if not self.narrowing or self.compatible(item_type, known_type):
            return False
        return known_type in self.narrows(item_type)

    def match_compatible(self, item_type: str, known_type: str, ledger=None, retypable: bool = True) -> bool:
        """SPEC-074 Amendment 6, item 2: whether an item of `item_type` may join a known object of `known_type`. `ledger` is the object's
        latest row of `asrt_retypes` as `(from_type, to_type, undone)`, or None; `retypable` is False for the owner and objects made by
        code, for which a narrowing pair does not count. A registry with no narrowing and an object with no row decide as `compatible`."""
        if self.compatible(item_type, known_type):
            return True
        if retypable and self.narrowing_pair(item_type, known_type):
            return True
        if ledger is not None:
            from_type, to_type, undone = ledger
            if not undone and from_type in self.object_types and from_type == item_type:      # SPEC-104 B2: the former type itself
                return True
            if undone and to_type in self.object_types and self.compatible(to_type, item_type):
                return True
        return False

    def extractable(self, t) -> bool:
        return not t.system and t.key not in CODE_OBJECT_TYPES

    def staged_extractable(self, t) -> bool:
        """Extractable in a staged run or a backfill: also not `system_work`, which code makes (SPEC-074 Amendment 2)."""
        return self.extractable(t) and t.key not in STAGED_CODE_TYPES

    def roots(self) -> list:
        """The object types directly under `thing` that the model extracts, in registry order."""
        return [t for t in self.ordered_types() if t.parent == "thing" and self.extractable(t)]

    def subtypes(self, root: str) -> list:
        return [t for t in self.ordered_types() if t.parent == root and self.extractable(t)]

    def pass_roots(self) -> list:
        """The types the roots pass shows as types of their own (SPEC-074 "Words"): every root, and under Work its subtypes
        Project, Task and Meeting; in registry order."""
        keep = {k for r, subs in PASS_ROOT_SUBTYPES.items() for k in subs if self.object_types.get(k) is not None
                and self.object_types[k].parent == r}
        return [t for t in self.ordered_types() if self.staged_extractable(t) and (t.parent == "thing" or t.key in keep)]

    def hidden_subtypes(self, root: str) -> list:
        """The extractable subtypes under `root` that are not themselves pass roots (SPEC-074 "Words")."""
        shown = {t.key for t in self.pass_roots()}
        return [t for t in self.subtypes(root) if self.staged_extractable(t) and t.key not in shown]

    def pass_root_of(self, type_key: str) -> tuple | None:
        """`(pass root key, hint)` of an extractable type: a pass root is its own (no hint); a hidden subtype is its root's, with
        itself as the hint; None for a type made by code or a system type."""
        t = self.object_types.get(type_key)
        if t is None or not self.staged_extractable(t):
            return None
        if type_key in {r.key for r in self.pass_roots()}:
            return type_key, None
        root = self.root_of(type_key)
        return (root, type_key) if root else None

    def subtree(self, root: str) -> list:
        """The keys of the root and its subtypes."""
        return [root, *(t.key for t in self.subtypes(root))]

    def staged_subtree(self, root: str) -> list:
        """The subtree a staged run's passes see: no type made by code (`system_work`)."""
        return [root, *(t.key for t in self.subtypes(root) if self.staged_extractable(t))]

    def root_of(self, type_key: str) -> str | None:
        """The root an extractable type belongs to (itself when it is one); None for a made-by-code or system type."""
        t = self.object_types.get(type_key)
        if t is None or not self.extractable(t):
            return None
        return type_key if t.parent == "thing" else (t.parent if self.object_types[t.parent].parent == "thing" else None)

    def ordered_types(self) -> list:
        done, order = set(), []

        def visit(t):
            if t.key in done:
                return
            if t.parent != "thing":
                visit(self.object_types[t.parent])
            done.add(t.key)
            order.append(t)
        for t in self.object_types.values():
            visit(t)
        return order


def _version(text) -> tuple:
    try:
        return tuple(int(p) for p in text.split("."))
    except (ValueError, AttributeError):
        return ()


_ORIGIN: dict | None = None      # while a release's entry is applied: `{release, entry[, by_code]}` (SPEC-074 Amendment 2, N-2)


def _refuse(reason, key="-", **fields):
    """A key born in a release is named by its `release` and its decided `entry`, never by the key (the event holds no type key); for a
    widening code made, `entry` is the new root's entry that caused it and the event also carries `by_code=1`. A key of a file keeps `key`."""
    if _ORIGIN is not None and "release" not in fields:
        fields = {**_ORIGIN, **fields}
    if "release" in fields:
        key = "-"
        log.event(9, "registry", "REGISTRY_REFUSED", reason=reason, **fields)
    else:
        log.event(9, "registry", "REGISTRY_REFUSED", reason=reason, key=key, **fields)
    raise RegistryRefused(reason, key, **fields)


def _entry_id(item: dict, rel: dict) -> str:
    """The decided entry (`P-nnnn`) a release entry comes from; for a widening code made, the entry of the new root that caused it."""
    if item.get("entry_id"):
        return item["entry_id"]
    if item.get("decision") == "by_code":
        roots = set((item.get("entry") or {}).get("subject_types") or [])
        for other in rel["entries"]:
            if other["kind"] == "object_type" and other["key"] in roots and other.get("entry_id"):
                return other["entry_id"]
    return "-"


_FIELDS = {
    "object_type": ({"key", "name", "parent", "aliases", "since", "system"}, {"key", "name", "parent", "since"}),
    "link_class": ({"key", "name", "subject_types", "object_types", "single_valued", "since", "aliases"},
                   {"key", "name", "subject_types", "since"}),
    "value_class": ({"key", "name", "subject_types", "value_kind", "object_types", "single_valued", "since", "aliases"},
                    {"key", "name", "subject_types", "value_kind", "since"}),
    "member": ({"key", "type", "name", "since"}, {"key", "type", "name", "since"}),
}


def load(paths) -> Registry:
    """Read and check registry files; the first fault refuses the whole set, nothing is written anywhere."""
    paths = list(paths)
    reg = Registry(files=len(paths))
    raw = []
    top = ()
    for path in paths:
        try:
            with open(path, "rb") as fh:
                doc = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError):
            _refuse("bad_format")
        if doc.get("format") != FORMAT or not isinstance(doc.get("version"), str) or not _version(doc["version"]):
            _refuse("bad_format")
        unknown = set(doc) - {"format", "version", *_FIELDS}
        if unknown:
            _refuse("unknown_field", sorted(unknown)[0])
        v = _version(doc["version"])
        if v > top:
            top = v
            reg.version = doc["version"]
        for table, (allowed, required) in _FIELDS.items():
            entries = doc.get(table, [])
            if not isinstance(entries, list):
                _refuse("bad_format")
            for e in entries:
                if not isinstance(e, dict):
                    _refuse("bad_format")
                key = str(e.get("key", "-"))
                if set(e) - allowed:
                    _refuse("unknown_field", key)
                if required - set(e):
                    _refuse("bad_format", key)
                raw.append((table, e, doc["version"]))
    seen = set()
    for table, e, fileversion in raw:
        key = e["key"]
        pattern = MEMBER_KEY if table == "member" else KEY
        if not isinstance(key, str) or not pattern.match(key):
            _refuse("bad_key", str(key))
        if table != "member" and key in RESERVED:
            _refuse("reserved_key", key)
        ident = (table == "member", key)
        if ident in seen or (table != "member" and (False, key) in seen):
            _refuse("duplicate_key", key)
        seen.add(ident)
        if not isinstance(e["name"], str) or not e["name"].strip() or not isinstance(e["since"], str):
            _refuse("bad_format", key)
        if _version(e["since"]) > _version(fileversion) or not _version(e["since"]):
            _refuse("since_after_version", key)
    for table, e, _ in raw:
        key = e["key"]
        if table == "object_type":
            if not isinstance(e["parent"], str) or not isinstance(e.get("aliases", []), list) \
                    or not isinstance(e.get("system", False), bool):
                _refuse("bad_format", key)
            reg.object_types[key] = ObjectType(key, e["name"], e["parent"], list(e.get("aliases", [])), e["since"],
                                               e.get("system", False))
    for t in reg.object_types.values():
        if t.parent != "thing" and t.parent not in reg.object_types:
            _refuse("unknown_parent", t.key)
    for t in reg.object_types.values():
        chain, cur = set(), t.key
        while cur != "thing":
            if cur in chain:
                _refuse("cycle", t.key)
            chain.add(cur)
            cur = reg.object_types[cur].parent
    for table, e, _ in raw:
        key = e["key"]
        if table in ("link_class", "value_class"):
            for name in ("subject_types", "object_types"):
                value = e.get(name, [])
                if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                    _refuse("bad_format", key)
                if any(x not in reg.object_types for x in value):
                    _refuse("unknown_type", key)
            if not e["subject_types"]:
                _refuse("bad_format", key)
            if not isinstance(e.get("single_valued", False), bool) or not isinstance(e.get("aliases", []), list):
                _refuse("bad_format", key)
            kind = "objects" if table == "link_class" else e["value_kind"]
            if kind not in VALUE_KINDS:
                _refuse("bad_format", key)
            if kind != "objects" and e.get("object_types"):
                _refuse("object_types_not_objects", key)
            reg.classes[key] = Class(key, e["name"], "link" if table == "link_class" else "value", list(e["subject_types"]),
                                     list(e.get("object_types", [])), kind, e.get("single_valued", False), e["since"],
                                     list(e.get("aliases", [])))
        elif table == "member":
            if e["type"] not in reg.object_types:
                _refuse("unknown_type", key)
            reg.members[key] = Member(key, e["type"], e["name"], e["since"])
    # two classes of one name on one subject type (the built-in Aliases is on every non-system type)
    names: dict = {}
    for c in reg.classes.values():
        for st in c.subject_types:
            slot = (st, c.name.strip().casefold())
            if slot in names or c.name.strip().casefold() == "aliases" and not reg.object_types[st].system:
                _refuse("name_collision", c.key)
            names[slot] = c.key
    log.event(8, "registry", "REGISTRY_LOADED", files=reg.files, version=reg.version, object_types=len(reg.object_types),
              link_classes=sum(c.kind == "link" for c in reg.classes.values()),
              value_classes=sum(c.kind == "value" for c in reg.classes.values()), members=len(reg.members))
    return reg


def load_with_base(extra) -> Registry:
    return load([BASE_PATH, *extra])


# ---- SPEC-074: files, releases and their composition

def _sha256_file(path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def _file_number(file_id: str) -> int:
    try:
        return int(file_id.split("-", 1)[1])
    except (IndexError, ValueError):
        return 0


def _has_table(store, name: str) -> bool:
    return store.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def recorded_files(store) -> list:
    """The store's current recorded file set, in file ID order: `[{file_id, path, sha256}]` (empty below version 3)."""
    if not _has_table(store, "reg_files"):
        return []
    rows = store.q("SELECT file_id, path, sha256 FROM reg_files WHERE replaced_at IS NULL")
    return sorted(rows, key=lambda r: _file_number(r["file_id"]))


def stored_releases(store) -> list:
    """The applied releases with their entries, in release order (empty below version 3)."""
    if not _has_table(store, "reg_releases"):
        return []
    out = []
    for row in store.q("SELECT * FROM reg_releases ORDER BY release"):
        entries = []
        for e in store.q("SELECT * FROM reg_entries WHERE release=? ORDER BY ord", (row["release"],)):
            try:
                body = json.loads(e["entry_json"])
            except ValueError:
                body = None
            entries.append({"kind": e["kind"], "key": e["key"], "entry": body, "decision": e["decision"],
                            "entry_id": _decided_entry(store, e["decision"])})
        out.append({"number": row["release"], "version": row["version"], "files_version": row["files_version"],
                    "applied_at": row["applied_at"], "entries": entries})
    return out


def _decided_entry(store, decision) -> str | None:
    """The inbox entry a stored decision ID belongs to (`by_code` and an unknown decision have none)."""
    if not str(decision).isdigit() or not _has_table(store, "inbox_decisions"):
        return None
    row = store.one("SELECT entry_id FROM inbox_decisions WHERE decision_id=?", (int(decision),))
    return row["entry_id"] if row else None


@dataclass
class Composed:
    """A composed registry and the file set it was composed with; `pending` is a set to record by the command's first write."""
    registry: Registry
    files: list = field(default_factory=list)            # [{file_id, path, sha256}] the set composed with
    pending: bool = False                                # the set differs from the recorded one
    replaced: int = 0


def _resolve_files(store, option, none, writing) -> tuple:
    """`(files, pending)`: the recorded set (checked), or the one a writing command was given."""
    recorded = recorded_files(store)
    if none and option:
        from kos_graph.errors import UsageError
        raise UsageError("registry_options_conflict")
    if writing and (option or none):
        if none:
            return [], bool(recorded)
        given = []
        top = max((_file_number(r["file_id"]) for r in _all_file_rows(store)), default=0)
        for i, name in enumerate(option):
            path = str(Path(name).resolve())
            sha = _sha256_file(path)
            if sha is None:
                _refuse("bad_format")
            given.append({"file_id": f"F-{top + 1 + i}", "path": path, "sha256": sha})
        same = [(g["path"], g["sha256"]) for g in given] == [(r["path"], r["sha256"]) for r in recorded]
        return (recorded, False) if same else (given, True)
    if option:                      # a read-only command: the files given must be the recorded set
        given = [(str(Path(n).resolve()), _sha256_file(Path(n).resolve())) for n in option]
        have = [(r["path"], r["sha256"]) for r in recorded]
        if sorted(given) != sorted(have):
            same_paths = sorted(g[0] for g in given) == sorted(h[0] for h in have)
            if same_paths:
                for r in recorded:
                    if all(g[0] != r["path"] or g[1] != r["sha256"] for g in given):
                        _refuse("registry_files_differ", file=r["file_id"])
            _refuse("registry_files_differ")
    for r in recorded:
        sha = _sha256_file(r["path"])
        if sha is None:
            _refuse("registry_file_missing", file=r["file_id"])
        if sha != r["sha256"]:
            _refuse("registry_file_changed", file=r["file_id"])
    return recorded, False


def _all_file_rows(store) -> list:
    if not _has_table(store, "reg_files"):
        return []
    return store.q("SELECT file_id FROM reg_files")


def compose_for_store(store, option=(), none=False, *, writing: bool = False, extra_releases=()) -> Composed:
    """The registry of a store: the base file, the recorded file set (or the set a writing command was given, composed in
    memory first) and the applied releases (SPEC-074 "The registry in two levels"). Nothing is written here.
    `extra_releases` are releases composed in memory as if applied (the open release of `types preview` and `types apply`)."""
    files, pending = _resolve_files(store, list(option or []), bool(none), writing)
    reg = compose([BASE_PATH, *(f["path"] for f in files)], stored_releases(store) + list(extra_releases),
                  file_set=[{"file_id": f["file_id"], "sha256": f["sha256"]} for f in files])
    replaced = len(recorded_files(store)) if pending else 0
    return Composed(reg, files, pending, replaced)


def record_files(store, composed: Composed, run_id: str | None = None) -> None:
    """Record the set a writing command was given (the first write after the composition passed): the old set is kept with
    `replaced_at`. A set equal to the recorded one writes nothing."""
    if not composed.pending:
        return
    from kos_graph.store import now_iso
    at = now_iso()
    with store.tx():
        store.conn.execute("UPDATE reg_files SET replaced_at=? WHERE replaced_at IS NULL", (at,))
        for f in composed.files:
            store.conn.execute("INSERT INTO reg_files (file_id, path, sha256, recorded_at, run_id) VALUES (?,?,?,?,?)",
                               (f["file_id"], f["path"], f["sha256"], at, run_id))
    composed.pending = False
    log.event(8, "registry", "REGISTRY_FILES_RECORDED", files=[f["file_id"] for f in composed.files],
              sha256=[f["sha256"][:16] for f in composed.files], replaced=composed.replaced)


def _list(entry, name, key, required=False):
    value = entry.get(name, [])
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value) or (required and not value):
        _refuse("bad_format", key)
    return list(value)


def _norm(s: str) -> str:
    return s.strip().casefold()


def _names_of(entry) -> set:
    return {_norm(entry.name), *(_norm(a) for a in entry.aliases)}


def compose(paths, releases, *, file_set=()) -> Registry:
    """The files loaded as `load` loads them, then each release's entries in order; one version and the checks of "Refusals of a
    composed registry". `releases` is `[{number, version, files_version, applied_at, entries: [{kind, key, entry, decision}]}]`."""
    reg = load(paths)
    reg.files_version = reg.version
    reg.file_set = [dict(f) for f in file_set]
    reg.releases = releases
    reg.release_count = len(releases)
    global _ORIGIN
    held_by_release: set = set()
    born: dict = {}                              # a key a release made -> where (for the refusals after the loop)
    try:
        for rel in releases:
            version = rel["version"]
            for item in rel["entries"]:
                kind, key, e = item["kind"], item["key"], item["entry"]
                _ORIGIN = {"release": rel["number"], "entry": _entry_id(item, rel)}
                if item.get("decision") == "by_code":
                    _ORIGIN["by_code"] = 1
                if kind in ("object_type", "link_class") and key not in reg.object_types and key not in reg.classes:
                    born[key] = dict(_ORIGIN)
                if kind not in ("object_type", "link_class", "type_alias", "widen") or not isinstance(e, dict) \
                        or not isinstance(key, str) or not KEY.match(key):
                    _refuse("bad_format", str(key))
                if kind == "object_type":
                    _apply_object_type(reg, e, key, version, held_by_release)
                elif kind == "link_class":
                    _apply_link_class(reg, e, key, version, held_by_release)
                elif kind == "type_alias":
                    _apply_alias(reg, e, key)
                else:
                    _apply_widen(reg, e, key, item.get("decision") == "by_code")
    finally:
        _ORIGIN = None
    for t in reg.object_types.values():
        if not t.system and t.parent != "thing" and reg.object_types[t.parent].parent != "thing":
            _refuse("too_deep", t.key, **born.get(t.key, {}))
    names: dict = {}
    for c in reg.classes.values():              # the name rule of `load`, on the composed classes
        for st in c.subject_types:
            slot = (st, c.name.strip().casefold())
            if slot in names and names[slot] != c.key:
                _refuse("name_collision", c.key, **born.get(c.key, {}))
            names[slot] = c.key
    if releases:
        reg.version = f"{reg.files_version}.{len(releases)}"
    roots = [t for t in reg.object_types.values() if t.parent == "thing" and reg.extractable(t)]
    reg.roots_over = len(roots) > ROOTS_NOTICE
    fields = dict(files_version=reg.files_version, files=[f["file_id"] for f in reg.file_set], releases=len(releases),
                  version=reg.version, roots=len(roots), subtypes=sum(1 for t in reg.object_types.values()
                                                                       if reg.extractable(t) and t.parent != "thing"),
                  link_classes=sum(c.kind == "link" for c in reg.classes.values()), shadowed=reg.shadowed)
    if reg.roots_over:
        fields["roots_over"] = 1
    log.event(8, "registry", "REGISTRY_COMPOSED", **fields)
    return reg


def narrows_problem(reg, key: str, narrows) -> bool:
    """SPEC-074 Amendment 6, item 1: `narrows` must be a list of keys of roots the model extracts, not the entry's own key, a subtype or
    a type made by code."""
    if not isinstance(narrows, list) or not narrows:
        return True
    for k in narrows:
        t = reg.object_types.get(k) if isinstance(k, str) else None
        if t is None or k == key or t.parent != "thing" or not reg.staged_extractable(t):
            return True
    return False


def _define(reg, key, entry) -> None:
    definition = entry.get("definition")
    if isinstance(definition, str) and definition.strip():
        reg.definitions[key] = definition.strip()


def _apply_object_type(reg, e, key, version, held) -> None:
    name, parent = e.get("name"), e.get("parent")
    if not isinstance(name, str) or not name.strip() or not isinstance(parent, str):
        _refuse("bad_format", key)
    aliases = _list(e, "aliases", key)
    if key in reg.object_types and key not in held:
        held_type = reg.object_types[key]
        if held_type.parent != parent:
            _refuse("release_conflict", key)
        held_type.since = version          # the file's entry wins; the key keeps the release's `since`
        reg.shadowed += 1
        held.add(key)
        _define(reg, key, e)
        return
    if key in reg.classes or key in reg.object_types or key in reg.members:
        _refuse("release_conflict" if key in reg.classes and key not in held else "duplicate_key", key)
    if parent != "thing" and parent not in reg.object_types:
        _refuse("unknown_parent", key)
    reg.object_types[key] = ObjectType(key, name, parent, aliases, version, False)
    held.add(key)
    _define(reg, key, e)
    if "narrows" in e and e["narrows"] is not None:         # SPEC-074 Amendment 6
        if parent != "thing" or narrows_problem(reg, key, e["narrows"]):
            _refuse("narrows_invalid", key)
        reg.narrowing[key] = list(dict.fromkeys(e["narrows"]))
        reg.narrow_origin[key] = dict(_ORIGIN or {})


def _apply_link_class(reg, e, key, version, held) -> None:
    name = e.get("name")
    if not isinstance(name, str) or not name.strip():
        _refuse("bad_format", key)
    subject = _list(e, "subject_types", key, required=True)
    objects = _list(e, "object_types", key)
    if not isinstance(e.get("single_valued", False), bool):
        _refuse("bad_format", key)
    aliases = _list(e, "aliases", key)
    if key in reg.classes and key not in held:
        if reg.classes[key].kind != "link":
            _refuse("release_conflict", key)
        reg.classes[key].since = version
        reg.shadowed += 1
        held.add(key)
        _define(reg, key, e)
        return
    if key in reg.classes or key in reg.object_types:
        _refuse("release_conflict" if key in reg.object_types and key not in held else "duplicate_key", key)
    if any(x not in reg.object_types for x in [*subject, *objects]):
        _refuse("unknown_type", key)
    reg.classes[key] = Class(key, name, "link", subject, objects, "objects", bool(e.get("single_valued", False)), version, aliases)
    held.add(key)
    _define(reg, key, e)


def _apply_alias(reg, e, key) -> None:
    alias = e.get("alias")
    if not isinstance(alias, str) or not alias.strip():
        _refuse("bad_format", key)
    if key in reg.object_types:
        target, same_kind = reg.object_types[key], list(reg.object_types.values())
    elif key in reg.classes and reg.classes[key].kind == "link":
        target, same_kind = reg.classes[key], [c for c in reg.classes.values() if c.kind == "link"]
    else:
        _refuse("unknown_type", key)
    if any(other.key != key and _norm(alias) in _names_of(other) for other in same_kind):
        _refuse("alias_taken", key)
    if _norm(alias) not in _names_of(target):
        target.aliases.append(alias)


def _apply_widen(reg, e, key, by_code=False) -> None:
    cls = reg.classes.get(key)
    if cls is None or cls.kind != "link":
        _refuse("widen_unknown", key)
    subject = _list(e, "subject_types", key)
    objects = _list(e, "object_types", key)
    if any(x not in reg.object_types for x in [*subject, *objects]):
        _refuse("unknown_type", key)
    new_subject = [x for x in dict.fromkeys(subject) if x not in cls.subject_types]
    new_objects = [x for x in dict.fromkeys(objects) if x not in cls.object_types]
    if not new_subject and not new_objects:
        if by_code:        # a widening code added for a new root that a file now holds already: nothing to do
            return
        _refuse("widen_adds_nothing", key)
    cls.subject_types.extend(new_subject)
    cls.object_types.extend(new_objects)
    _define(reg, key, e)


# ---- mapping onto a Lake

def _norm(s: str) -> str:
    return s.strip().casefold()


class Ensure:
    def __init__(self, reg: Registry, client: LakeClient, writer: LakeWriter, store, marker: str):
        self.reg, self.client, self.writer, self.store, self.marker = reg, client, writer, store, marker
        self.ids = store.registry_ids(marker)
        self.counts = {"created": 0, "found": 0, "known": 0}
        self.separate = bool(guard.binding_mode(store))

    def _record(self, kind, key, lake_id, partner, mapped):
        self.store.put_registry_id(self.marker, kind, key, lake_id, partner, self.reg.version, mapped)
        self.ids[(kind, key)] = {"lake_id": lake_id, "partner_id": partner, "mapped": mapped}
        self.counts[mapped] += 1

    def _create(self, kind, key, tool, *args):
        # A new Lake ID is not recoverable by name when someone else can own the same label.
        with guard.creation(self.store, self.writer, tool, *args, kind="registry") as made:
            if kind in ("object_type", "member"):
                lake_id, partner = made["id"], None
            else:
                lake_id, partner = made["property"]["propertyId"], made["partnerPropertyId"]
            self._record(kind, key, lake_id, partner, "created")
        return made

    def _verify(self, kind, key):
        row = self.ids[(kind, key)]
        required = [row["lake_id"]]
        if self.separate:
            if row["mapped"] != "created":
                _refuse_missing(key)
            if kind not in ("object_type", "member"):
                required.append(row["partner_id"])
        for lake_id in required:
            if not lake_id:
                _refuse_missing(key)
            try:
                view = self.client.get_object(lake_id)
            except LakeRefused:
                _refuse_missing(key)
            if view["object"].get("trashed"):
                _refuse_missing(key)
        self.counts["known"] += 1

    def _known(self, kind, key):
        if (kind, key) not in self.ids:
            return False
        if not self.separate:
            self._verify(kind, key)
        return True

    def lake_id(self, kind, key) -> str:
        return self.ids[(kind, key)]["lake_id"]

    def type_id(self, key) -> str:
        return THING if key == "thing" else self.lake_id("object_type", key)

    def check(self) -> None:
        """The refusal that needs no Lake call: a registry below a version the Lake has seen."""
        lower = [r for r in self.ids.values() if _version(r.get("registry_version", "0")) > _version(self.reg.version)]
        if lower:
            _refuse("registry_older_than_lake")

    def run(self) -> dict:
        self.check()
        if self.separate:
            # A missing mapping must stop an extension before it creates anything, even when
            # the new file set omits a definition that an older release mapped.
            for kind, key in self.ids:
                self._verify(kind, key)
        types = [] if self.separate else None
        for t in self.reg.ordered_types():
            if self._known("object_type", t.key):
                continue
            if types is None:
                types = self.client.list_types()
            parent = self.type_id(t.parent)
            wanted = {_norm(t.name), *(_norm(a) for a in t.aliases)}
            hits = [x for x in types if x.get("supertypeId") == parent and _norm(x["name"]) in wanted]
            if len(hits) > 1:
                _refuse("ambiguous_type", t.key)
            if hits:
                self._record("object_type", t.key, hits[0]["id"], None, "found")
            else:
                made = self._create("object_type", t.key, "create_type", t.name, parent)
                if not self.separate:
                    types.append(made)
        for c in self.reg.classes.values():
            self._ensure_class(c.key, c.name, c.kind == "link", c.subject_types, c.value_kind, c.object_types, "link_class"
                               if c.kind == "link" else "value_class")
        self._ensure_class(ALIASES_CLASS, "Aliases", False,
                           [t.key for t in self.reg.ordered_types() if not t.system], "texts", [], "value_class")
        for m in self.reg.members.values():
            if self._known("member", m.key):
                continue
            tid = self.type_id(m.type)
            hits = [] if self.separate else [o for o in self.client.list_objects(tid) if o["name"] == m.name and not o.get("trashed")]
            if len(hits) == 1:
                self._record("member", m.key, hits[0]["id"], None, "found")
            else:
                self._create("member", m.key, "create_object", m.name, tid)
        for key, name, value_kind, vocab in ASSERTION_PROPERTIES:
            self._ensure_property("assertion_property", key, name, value_kind, self.type_id(vocab) if vocab else None,
                                  ["assertion"])
        log.event(8, "registry", "SCHEMA_ENSURED", **self.counts)
        return dict(self.counts)

    def _ensure_class(self, key, name, is_link, subject_types, value_kind, object_types, kind):
        expected = self.type_id(object_types[0]) if value_kind == "objects" and len(object_types) == 1 else None
        self._ensure_property(kind, key, name, value_kind, expected, subject_types)

    def _ensure_property(self, kind, key, name, value_kind, expected, subject_types):
        first = self.type_id(subject_types[0])
        if self._known(kind, key):
            pid = self.lake_id(kind, key)
        else:
            found = [] if self.separate else [p for p in self.client.get_properties(first) if _norm(p["name"]) == _norm(name)]
            if found:
                pid, partner = found[0]["propertyId"], None
                self._record(kind, key, pid, partner, "found")
            else:
                self._create(kind, key, "create_property", first, name, value_kind, expected)
                pid = self.lake_id(kind, key)
        for st in subject_types:
            tid = self.type_id(st)
            if not any(p["propertyId"] == pid for p in self.client.get_properties(tid)):
                self.writer.add_property(tid, pid, kind="registry")


def _refuse_missing(key):
    log.event(9, "registry", "REGISTRY_REFUSED", reason="registry_id_missing", key=key)
    raise RegistryRefused("registry_id_missing", key)


def precheck(reg: Registry, store) -> None:
    """Every refusal of `ensure` that the store alone can give, before a writing command records the file set it was given: a
    refused command leaves the recorded set as it was (SPEC-074 "The registry in two levels", item 7)."""
    Ensure(reg, None, None, store, store.marker).check()


def ensure(reg: Registry, client: LakeClient, writer: LakeWriter, store) -> dict:
    return Ensure(reg, client, writer, store, store.marker).run()
