"""The object index (SPEC-069, "The module"): known objects and their name keys, in the graph store.

Reached only through `ObjectIndex`: add an object or a name form, look up rule hits and near candidates for a mention. A
week-51 source of candidates by meaning is added behind `candidates()` and changes nothing else. The index holds our own
object IDs (UUIDv7); a Lake ID is filled once SPEC-070's entry has created the object.
"""

from __future__ import annotations

import bisect
import json
import sqlite3
import uuid
from dataclasses import dataclass, field

from kos_graph.extraction import mergeguard
from kos_graph.extraction.normalize import keys_of, normalise, similarity, spelling_variant, stem_match, stems

NEAR_THRESHOLD = 0.6


def hint_rows(store) -> frozenset:
    """The `rowid`s of the hint rows of `idx_keys` (SPEC-069 amendment 28, revision 4). A row is a hint row when its `form_kind` is
    `alias`, its `run` names a complete draft, and every object item of that draft into the row's object whose `alias_forms` holds a
    form with the row's `norm_key` is of layer `second_look` (at least one such item). Nothing is stored: the provenance is read
    from the run's draft. One query finds the candidate rows; each such draft's JSON is parsed once."""
    try:
        rows = store.q(
            "SELECT k.rowid AS rid, k.object_id AS object_id, k.norm_key AS norm_key, d.draft_id AS draft_id FROM idx_keys k "
            "JOIN draft_drafts d ON d.run = k.run AND d.status = 'complete' WHERE k.form_kind = 'alias' AND EXISTS "
            "(SELECT 1 FROM draft_items i WHERE i.draft_id = d.draft_id AND i.layer = 'second_look' AND i.object_id = k.object_id)")
    except sqlite3.OperationalError:                    # a store with no extraction tables holds no hint row
        return frozenset()
    if not rows:
        return frozenset()
    planned: dict = {}                                  # draft id -> {(object id, norm key): [layers of the items that planned it]}
    for draft_id in {r["draft_id"] for r in rows}:
        row = store.one("SELECT draft_json FROM draft_drafts WHERE draft_id=?", (draft_id,))
        by_key: dict = {}
        try:
            items = json.loads(row["draft_json"]).get("items", [])
        except (ValueError, AttributeError, TypeError):
            items = []
        for item in items:
            if not isinstance(item, dict) or item.get("kind") != "object" or not item.get("object_id"):
                continue
            for form in item.get("alias_forms") or []:
                key = keys_of(form)[0]
                if key:
                    by_key.setdefault((item["object_id"], key), []).append(item.get("layer"))
        planned[draft_id] = by_key
    hints = set()
    for r in rows:
        layers = planned[r["draft_id"]].get((r["object_id"], r["norm_key"]), [])
        if layers and all(layer == "second_look" for layer in layers):
            hints.add(r["rid"])
    return frozenset(hints)


class WordMap:
    """SPEC-069 amendment 29, revision 2: the words of the stored forms of the known objects, sorted, each with the objects and types that
    hold it. `matches(f)` finds the words `mergeguard.shares_word` matches to `f` with the exact word and two prefix ranges, so a lookup costs
    a few probes whatever the store's size. Shared by `ObjectIndex` and `MemIndex`."""

    def __init__(self):
        self.by_word: dict = {}              # word -> {object_id: type_key}
        self.sorted: list = []

    def add(self, word: str, object_id: str, type_key: str) -> None:
        held = self.by_word.get(word)
        if held is None:
            self.by_word[word] = held = {}
            bisect.insort(self.sorted, word)
        held[object_id] = type_key

    def add_form(self, norm_key: str, object_id: str, type_key: str) -> None:
        for word in (norm_key or "").split(" "):
            if word:
                self.add(word, object_id, type_key)

    def copy(self) -> "WordMap":
        other = WordMap()
        other.by_word = {w: dict(held) for w, held in self.by_word.items()}
        other.sorted = list(self.sorted)
        return other

    def matches(self, f: str, ending: int = mergeguard.MERGE_ENDING):
        """`(object_id, type_key)` of every object holding a word that `shares_word` matches to `f`."""
        words = [f]
        if f and ending > 0 and not mergeguard._has_digit(f):
            if len(f) >= mergeguard.MIN_KEPT:             # the words that begin with f (f is the shorter)
                i = bisect.bisect_right(self.sorted, f)
                while i < len(self.sorted) and self.sorted[i].startswith(f):
                    if len(self.sorted[i]) - len(f) <= ending:
                        words.append(self.sorted[i])
                    i += 1
            for n in range(max(mergeguard.MIN_KEPT, len(f) - ending), len(f)):       # the prefixes of f (the word is the shorter)
                words.append(f[:n])
        for word in words:
            if word in self.by_word and mergeguard.shares_word(f, word, ending):
                yield from self.by_word[word].items()


def shares_in(words: WordMap, form: str, object_id: str, item_type: str, registry, exclude=(), states=None, owner_id=None) -> bool:
    """Whether a known object other than `object_id`, of a type an item of `item_type` may join (`Registry.match_compatible` with the
    object's ledger state from `states`, SPEC-074 Amendment 6 item 2), holds a word that `shares_word` matches to the one-word `form`.
    With no registry only the same type counts. A form of no word or of several words shares nothing."""
    from kos_graph import retype
    parts = [w for w in normalise(form or "").split(" ") if w]
    if len(parts) != 1:
        return False
    for other, type_key in words.matches(parts[0]):
        if other == object_id or other in exclude:
            continue
        if type_key == item_type or (registry is not None and retype.may_join(registry, item_type, type_key,
                                                                              (states or {}).get(other), other == owner_id)):
            return True
    return False


def key_is_strong(rows, norm: str, latin: str) -> bool:
    """Whether a strong row has the key: `rows` is `(norm_key, latin_key, hint)` of one object's rows; a key is strong when a strong row
    has its normalised or its Latin key."""
    return any(not hint and ((norm and n == norm) or (latin and la == latin)) for n, la, hint in rows)


@dataclass
class Known:
    object_id: str
    ref: str
    type_key: str
    name: str
    lake_id: str | None
    owner: bool
    meeting_date: str | None
    aliases: list = field(default_factory=list)
    hints: list = field(default_factory=list)        # the listed aliases that are hint-only (revision 4)
    given_key: str | None = None                     # SPEC-069 amendment 38: a person's given name (normalised key), or None

    def forms(self) -> list:
        return [self.name, *self.aliases]

    def strong_forms(self) -> list:
        """The name and the aliases that are not hint-only: what code may rest a merge, an exemption or an owner's admission on."""
        return [self.name, *[a for a in self.aliases if a not in self.hints]]


@dataclass
class Hit:
    """A candidate for a mention: `rule` is a rule hit (an equal key), else a near candidate with its `score`."""
    object_id: str
    rule: bool
    score: float


class ObjectIndex:
    def __init__(self, store):
        self.store = store
        self.conn = store.conn
        self._hints: frozenset | None = None             # the hint rows, read once per note run (`read_hints`), else at first use
        self._words: WordMap | None = None               # amendment 29, revision 2: the words of every stored form, read once per note run
        self._retypes: dict | None = None                # SPEC-074 Amendment 6: the ledger's latest state per object, read once per note run

    # ---- hint rows (amendment 28, revision 4)
    def read_hints(self) -> tuple:
        """Reads the hint rows now. Returns `(forms, objects)`: the hint rows read, and the objects with at least one hint-only key. Rows
        that a note run adds later are not read until the next call."""
        self._hints = hint_rows(self.store)
        self._retypes = None
        self._words = None                               # revision 2 of amendment 29: read again, at first use, for this note run
        if not self._hints:
            return 0, 0
        objects = 0
        for object_id in {r[0] for r in self.conn.execute("SELECT object_id FROM idx_keys WHERE rowid IN (%s)" % ",".join(
                str(int(h)) for h in sorted(self._hints)))}:
            rows = self._rows(object_id)
            if any(hint and not key_is_strong(rows, n, la) for n, la, hint in rows):
                objects += 1
        return len(self._hints), objects

    def hints(self) -> frozenset:
        if self._hints is None:
            self._hints = hint_rows(self.store)
        return self._hints

    # ---- the weak-form test (amendment 29, revision 2)
    def word_map(self) -> WordMap:
        """The words of the normalised keys of every row of `idx_keys` (hint rows too), with the objects and their types: read once per note
        run (`read_hints` drops it), and again after a write. No table or column is added."""
        if self._words is None:
            words = WordMap()
            for object_id, type_key, norm_key in self.conn.execute(
                    "SELECT k.object_id, o.type_key, k.norm_key FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id"):
                words.add_form(norm_key, object_id, type_key)
            self._words = words
        return self._words

    def shares(self, form: str, object_id: str, item_type: str, registry=None) -> bool:
        """Whether a known object other than `object_id`, of a type compatible with `item_type` (the item's type, not the known object's), has
        a stored form with a word that matches the one-word `form` by `mergeguard.shares_word`. The objects a note run is making are not in the
        index, so they are not counted."""
        owner = self.owner() if registry is not None else None
        return shares_in(self.word_map(), form, object_id, item_type, registry, states=self.retype_states(),
                         owner_id=owner.object_id if owner else None)

    def original_items(self, object_id):
        row = self.conn.execute(
            "SELECT d.draft_json FROM idx_objects o JOIN draft_drafts d ON o.run=d.run "
            "WHERE o.object_id=? AND d.status='complete'", (object_id,)).fetchone()
        if row:
            for item in json.loads(row[0])["items"]:
                if item.get("object_id") == object_id and item.get("kind") == "object" and item.get("decision") == "new":
                    yield item

    def explicit_nickname(self, object_id, form):
        """Recheck the origin of this exact form, including when the nickname was indexed first."""
        rows = self.conn.execute(
            "SELECT DISTINCT d.draft_json FROM idx_keys k JOIN draft_drafts d ON k.run=d.run "
            "WHERE k.object_id=? AND k.form_kind='alias' AND d.status='complete'", (object_id,))
        for (raw,) in rows:
            for item in json.loads(raw)["items"]:
                if (item.get("object_id") == object_id and item.get("explicit_nickname") == form
                        and item.get("decision") in ("new", "enriched") and item.get("layer") != "second_look"
                        and (form in item.get("alias_forms", []) or item["name"] in item.get("alias_forms", []))):
                    return True
        return False

    def made_by_content(self, object_id: str) -> str | None:
        """Amendment 33, reading B-1: the source content of the run that made the object (`idx_objects.run`, `run_runs.source_content_id`),
        or None when no run is recorded. Read-only."""
        row = self.conn.execute("SELECT r.source_content_id FROM idx_objects o JOIN run_runs r ON r.run=o.run WHERE o.object_id=?",
                                (object_id,)).fetchone()
        return row[0] if row else None

    def _rows(self, object_id: str) -> list:
        hints = self.hints()
        return [(r[1], r[2], r[0] in hints) for r in
                self.conn.execute("SELECT rowid, norm_key, latin_key FROM idx_keys WHERE object_id=? ORDER BY rowid", (object_id,))]

    # ---- reading
    def _known(self, row: dict) -> Known:
        """Each alias is listed once, by its normalised key, in the form of its first row by `rowid`; a key that is also the name's is not
        listed (a second row of a key exists only after a backing, revision 4)."""
        hints = self.hints()
        rows = self.conn.execute("SELECT rowid, form_kind, form, norm_key, latin_key FROM idx_keys WHERE object_id=? ORDER BY rowid",
                                 (row["object_id"],)).fetchall()
        strong = [(r[3], r[4], False) for r in rows if r[0] not in hints]
        name_keys = {r[3] for r in rows if r[1] == "name"}
        listed, seen = [], set(name_keys)
        for r in rows:
            if r[1] == "alias" and r[3] not in seen:
                seen.add(r[3])
                listed.append(r)
        aliases = [r[2] for r in listed]
        hinted = [r[2] for r in listed if not key_is_strong(strong, r[3], r[4])]
        given = row["given_key"] if "given_key" in row.keys() else None
        return Known(row["object_id"], row["ref"], row["type_key"], row["name"], row["lake_id"], bool(row["owner"]),
                     row["meeting_date"], aliases, hinted, given)

    def get(self, object_id: str) -> Known | None:
        row = self.store.one("SELECT * FROM idx_objects WHERE object_id=?", (object_id,))
        return self._known(row) if row else None

    def by_ref(self, ref: str) -> Known | None:
        row = self.store.one("SELECT * FROM idx_objects WHERE ref=?", (ref,))
        return self._known(row) if row else None

    # ---- the retype ledger (SPEC-074 Amendment 6)
    def retype_states(self) -> dict:
        if self._retypes is None:
            from kos_graph import retype
            self._retypes = retype.states_by_object(self.store)
        return self._retypes

    def retype_state(self, object_id: str):
        return self.retype_states().get(object_id)

    def joins(self, registry, object_id: str, item_type: str) -> bool:
        """Whether an item of `item_type` may join the known object (`Registry.match_compatible`, item 2)."""
        from kos_graph import retype
        known = self.get(object_id)
        if known is None:
            return False
        return retype.may_join(registry, item_type, known.type_key, self.retype_state(object_id), known.owner)

    def owner(self) -> Known | None:
        row = self.store.one("SELECT * FROM idx_objects WHERE owner=1")
        return self._known(row) if row else None

    def all(self, type_key: str | None = None) -> list[Known]:
        rows = (self.store.q("SELECT * FROM idx_objects WHERE type_key=? ORDER BY rowid", (type_key,)) if type_key
                else self.store.q("SELECT * FROM idx_objects ORDER BY rowid"))
        return [self._known(r) for r in rows]

    def persons(self, registry) -> list:
        """SPEC-069 amendment 38: every known person (its subtypes included, the trashed too: the index keeps them) with its strong forms
        and its given name, for `matching.given_name_hits`."""
        from kos_graph.extraction import givenname, scriptguard
        return [givenname.Person(k.object_id, k.name, k.strong_forms(), k.given_key, k.owner)
                for k in self.all() if scriptguard.is_person(registry, k.type_key)]

    def set_given(self, object_id: str, given_key: str | None) -> str | None:
        """Amendment 38 (and the reader's round 4 of 2026-12-10): the given name is set from the item that creates or enriches the
        person while it is null; an item with another one sets it back to null for good (`given_differs`), so no pair is made from then
        on. Returns `set`, `differs` or None (nothing changed)."""
        if not given_key:
            return None
        row = self.conn.execute("SELECT given_key, given_differs FROM idx_objects WHERE object_id=?", (object_id,)).fetchone()
        if row is None or row[1]:
            return None
        if row[0] is None:
            self.conn.execute("UPDATE idx_objects SET given_key=? WHERE object_id=?", (given_key, object_id))
            return "set"
        from kos_graph.extraction.givenname import same_word
        if same_word(row[0], given_key):
            return None
        self.conn.execute("UPDATE idx_objects SET given_key=NULL, given_differs=1 WHERE object_id=?", (object_id,))
        return "differs"

    def without_lake_id(self) -> list[Known]:
        return [self._known(r) for r in self.store.q("SELECT * FROM idx_objects WHERE lake_id IS NULL ORDER BY rowid")]

    def has_form(self, object_id: str, text: str) -> bool:
        """Whether one of the object's forms has the same normalised key."""
        n = normalise(text)
        return self.conn.execute("SELECT 1 FROM idx_keys WHERE object_id=? AND norm_key=?", (object_id, n)).fetchone() is not None

    # ---- writing (the caller holds the store's transaction)
    def add_object(self, type_key: str, name: str, aliases=(), *, run: str | None, owner: bool = False,
                   ref: str | None = None, object_id: str | None = None, meeting_date: str | None = None,
                   lake_id: str | None = None) -> Known:
        object_id = object_id or str(uuid.uuid7())
        ref = ref or f"object:{object_id}"
        self.conn.execute("INSERT INTO idx_objects (object_id, ref, type_key, name, lake_id, run, owner, meeting_date) "
                          "VALUES (?,?,?,?,?,?,?,?)", (object_id, ref, type_key, name, lake_id, run, int(owner), meeting_date))
        self._add_form(object_id, "name", name, run)
        for alias in aliases:
            self.add_alias(object_id, alias, run)
        return self.get(object_id)

    def _add_form(self, object_id: str, kind: str, form: str, run) -> None:
        self._words = None
        n, latin = keys_of(form)
        self.conn.execute("INSERT INTO idx_keys (object_id, form_kind, form, norm_key, latin_key, run) VALUES (?,?,?,?,?,?)",
                          (object_id, kind, form, n, latin, run))

    def has_strong_form(self, object_id: str, text: str) -> bool:
        """Whether the object has the form's normalised key in a row and that key is strong (a strong row has its normalised or its Latin
        key). With no hint row this is `has_form`."""
        n, latin = keys_of(text)
        if not n or not self.has_form(object_id, text):
            return False
        return key_is_strong(self._rows(object_id), n, latin)

    def add_alias(self, object_id: str, form: str, run, hint: bool = False) -> bool:
        """Adds a name form as an alias. A form that a second look stored (`hint=True`) is skipped when its normalised key is already one of
        the object's. Any other is skipped only when the object has a strong row of its key, so it can back a hint form with a second
        row (revision 4). True when added."""
        if not normalise(form):
            return False
        if (self.has_form(object_id, form) if hint else self.has_strong_form(object_id, form)):
            return False
        self._add_form(object_id, "alias", form, run)
        return True

    def rename(self, object_id: str, name: str, run: str | None) -> None:
        """SPEC-103 C: sets the object's name and replaces its one `idx_keys` row of kind `name` by the new name's row (its keys); the word
        map is reset. The old form is dropped, not kept as an alias."""
        self._words = None
        n, latin = keys_of(name)
        self.conn.execute("UPDATE idx_objects SET name=? WHERE object_id=?", (name, object_id))
        self.conn.execute("DELETE FROM idx_keys WHERE object_id=? AND form_kind='name'", (object_id,))
        self.conn.execute("INSERT INTO idx_keys (object_id, form_kind, form, norm_key, latin_key, run) VALUES (?,?,?,?,?,?)",
                          (object_id, "name", name, n, latin, run))

    def drop_object(self, object_id: str) -> None:
        """Takes back an object this transaction added: no run, assertion or Lake object knows it yet."""
        self._words = None
        self.conn.execute("DELETE FROM idx_pairs WHERE object_a=? OR object_b=?", (object_id, object_id))
        self.conn.execute("DELETE FROM idx_keys WHERE object_id=?", (object_id,))
        self.conn.execute("DELETE FROM idx_objects WHERE object_id=? AND lake_id IS NULL", (object_id,))

    def set_lake_id(self, object_id: str, lake_id: str) -> None:
        self.conn.execute("UPDATE idx_objects SET lake_id=? WHERE object_id=?", (lake_id, object_id))

    def set_meeting_date(self, object_id: str, day: str | None) -> None:
        self.conn.execute("UPDATE idx_objects SET meeting_date=? WHERE object_id=?", (day, object_id))

    def add_pair(self, a: str, b: str, run: str, kind: str = "possibly_same") -> bool:
        cur = self.conn.execute("INSERT OR IGNORE INTO idx_pairs (object_a, object_b, kind, run) VALUES (?,?,?,?)", (a, b, kind, run))
        return cur.rowcount > 0

    def set_pair_claim(self, a: str, b: str, claim_lake_id: str) -> None:
        self.conn.execute("UPDATE idx_pairs SET claim_lake_id=? WHERE object_a=? AND object_b=? AND kind='possibly_same'",
                          (claim_lake_id, a, b))

    def pairs(self) -> list[dict]:
        return self.store.q("SELECT * FROM idx_pairs ORDER BY rowid")

    # ---- contents and renderings
    def content(self, content_id: str) -> dict | None:
        return self.store.one("SELECT * FROM idx_contents WHERE content_id=?", (content_id,))

    def put_content(self, content_id: str, type_key: str, *, lake_id: str | None = None, meeting_object_id: str | None = None) -> None:
        old = self.content(content_id)
        if old is None:
            self.conn.execute("INSERT INTO idx_contents (content_id, lake_id, type_key, meeting_object_id) VALUES (?,?,?,?)",
                              (content_id, lake_id, type_key, meeting_object_id))
            return
        self.conn.execute("UPDATE idx_contents SET lake_id=COALESCE(?, lake_id), type_key=?, "
                          "meeting_object_id=COALESCE(?, meeting_object_id) WHERE content_id=?",
                          (lake_id, type_key, meeting_object_id, content_id))

    def has_rendering(self, content_id: str, note_content_id: str, epoch: int) -> bool:
        return self.conn.execute("SELECT 1 FROM idx_renderings WHERE content_id=? AND note_content_id=? AND epoch=?",
                                 (content_id, note_content_id, epoch)).fetchone() is not None

    def add_rendering(self, content_id: str, note_content_id: str, epoch: int, run: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO idx_renderings VALUES (?,?,?,?)", (content_id, note_content_id, epoch, run))

    # ---- lookups
    def rule_hits(self, type_key: str, mention: str, exclude=()) -> list[str]:
        """Known objects of the same registry type with an equal normalised or Latin key on a name or an alias."""
        n, latin = keys_of(mention)
        if not n:
            return []
        rows = self.conn.execute(
            "SELECT DISTINCT o.object_id FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id "
            "WHERE o.type_key=? AND (k.norm_key=? OR k.latin_key=?) ORDER BY o.rowid", (type_key, n, latin)).fetchall()
        return [r[0] for r in rows if r[0] not in exclude]

    def _hit_split(self, type_key: str, mention: str) -> tuple:
        """`(strong, hint_only)`: the objects of the type whose rows match the mention's normalised or Latin key, in creation order; an
        object is strong when at least one matched row is strong, hint-only when every matched row is a hint row."""
        n, latin = keys_of(mention)
        if not n:
            return [], []
        hints = self.hints()
        rows = self.conn.execute(
            "SELECT o.object_id, k.rowid FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id "
            "WHERE o.type_key=? AND (k.norm_key=? OR k.latin_key=?) ORDER BY o.rowid, k.rowid", (type_key, n, latin)).fetchall()
        flags: dict = {}
        for object_id, rid in rows:
            flags[object_id] = flags.get(object_id, False) or rid not in hints
        return [o for o, strong in flags.items() if strong], [o for o, strong in flags.items() if not strong]

    def strong_hits(self, type_key: str, mention: str, exclude=()) -> list[str]:
        """The rule hits that reach an object through at least one strong row."""
        return [o for o in self._hit_split(type_key, mention)[0] if o not in exclude]

    def hint_hits(self, type_key: str, mention: str, exclude=()) -> list[str]:
        """The objects a mention reaches hint-only: every row it meets is a hint row."""
        return [o for o in self._hit_split(type_key, mention)[1] if o not in exclude]

    def near(self, type_key: str, mention: str, exclude=()) -> list[tuple[str, float]]:
        """Objects of the same type whose Latin key shares a word with the mention's or is at least 0.6 similar."""
        n, latin = keys_of(mention)
        if not latin:
            return []
        words = set(latin.split(" "))
        person = type_key == "person"
        best: dict[str, float] = {}
        order: list[str] = []
        rows = self.conn.execute("SELECT k.object_id, k.latin_key FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id "
                                 "WHERE o.type_key=? ORDER BY o.rowid, k.rowid", (type_key,)).fetchall()
        for object_id, other in rows:
            if object_id in exclude:
                continue
            score = similarity(latin, other)
            shared = bool(words & set(other.split(" ")))
            variant = person and spelling_variant(latin, other)         # SPEC-103 B: a spelling variant of a known person
            if shared or score >= NEAR_THRESHOLD or variant:
                score = max(score, 0.0)
                if object_id not in best:
                    order.append(object_id)
                best[object_id] = max(best.get(object_id, 0.0), score)
        return sorted(((o, best[o]) for o in order), key=lambda t: -t[1])

    def candidates(self, type_key: str, mention: str) -> list[Hit]:
        """Rule hits first, then near candidates by score. The one place a week-51 source of candidates is added."""
        hits = self.rule_hits(type_key, mention)
        found = [Hit(o, True, 1.0) for o in hits]
        found += [Hit(o, False, s) for o, s in self.near(type_key, mention, exclude=set(hits))]
        return found

    def in_text(self, norm_text: str) -> list[str]:
        """Known objects one of whose normalised keys occurs, as whole words, in the normalised text."""
        padded = f" {norm_text} "
        seen, found = set(), []
        for object_id, key in self.conn.execute("SELECT k.object_id, k.norm_key FROM idx_keys k "
                                                "JOIN idx_objects o ON o.object_id=k.object_id ORDER BY o.rowid, k.rowid"):
            if object_id not in seen and key and f" {key} " in padded:
                seen.add(object_id)
                found.append(object_id)
        return found

    def meetings_on(self, day: str | None) -> list[str]:
        if not day:
            return []
        return [r[0] for r in self.conn.execute("SELECT object_id FROM idx_objects WHERE type_key='meeting' AND meeting_date=? "
                                                 "ORDER BY rowid", (day,))]

    # ---- stems, placeholders (amendment 21)
    def creation_order(self) -> dict:
        return {r[0]: r[1] for r in self.conn.execute("SELECT object_id, rowid FROM idx_objects")}

    def stem_forms(self) -> list:
        """`[(object_id, stems of one name form)]` of every known object, in creation order; cached per call site."""
        rows = self.conn.execute("SELECT k.object_id, k.norm_key FROM idx_keys k JOIN idx_objects o ON o.object_id=k.object_id "
                                 "ORDER BY o.rowid, k.rowid").fetchall()
        return [(o, stems(n)) for o, n in rows if n]

    def by_stems(self, mention_stems, forms=None, exclude=()) -> list:
        """Known objects (any type) one of whose forms shares enough stems with the mention: `[(object_id, score, s)]`,
        the best form of each, best first (score `s / k`, then `s`, then creation order)."""
        if not mention_stems:
            return []
        best = {}
        for object_id, form_stems in (forms if forms is not None else self.stem_forms()):
            if object_id in exclude:
                continue
            found = stem_match(mention_stems, form_stems)
            if found:
                s, k = found
                key = (s / k, s)
                if object_id not in best or key > best[object_id][:2]:
                    best[object_id] = (*key, object_id)
        order = self.creation_order()
        return [(o, sc, s) for sc, s, o in sorted(best.values(), key=lambda t: (-t[0], -t[1], order[t[2]]))]

    def pair_targets(self, object_id: str) -> set:
        return {r[0] for r in self.conn.execute("SELECT object_b FROM idx_pairs WHERE object_a=? AND kind='possibly_same'",
                                                (object_id,))}

    def has_pair(self, a: str, b: str) -> bool:
        return self.conn.execute("SELECT 1 FROM idx_pairs WHERE kind='possibly_same' AND ((object_a=? AND object_b=?) OR "
                                 "(object_a=? AND object_b=?))", (a, b, b, a)).fetchone() is not None

    def placeholder_of(self, mention: str, hits: list) -> str | None:
        """Among two or more rule hits, a placeholder of the mention's own form whose pairs reach every other hit."""
        if len(hits) < 2:
            return None
        form = normalise(mention)
        for candidate in hits:
            known = self.get(candidate)
            targets = self.pair_targets(candidate)
            if known and targets and normalise(known.name) == form and set(hits) - {candidate} <= targets:
                return candidate
        return None

    def form_taken(self, form: str, exclude: str | None = None) -> bool:
        """Whether the form's normalised key or Latin key belongs to a known object other than `exclude` (of any type)."""
        n, latin = keys_of(form)
        if not n:
            return True
        return self.conn.execute("SELECT 1 FROM idx_keys WHERE (norm_key=? OR latin_key=?) AND object_id<>? LIMIT 1",
                                 (n, latin, exclude or "")).fetchone() is not None
