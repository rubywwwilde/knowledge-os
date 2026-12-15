"""An in-memory copy of the object index for the fill's policy (SPEC-074 "Filling from the draft").

The preview simulates every fill against such a copy to which each simulated fill's new objects are added; the apply decides its
fills on the same structure, so the counts of the one are the counts of the other by construction. Candidates are objects of a
compatible type (equal, or one the other's ancestor).
"""

from __future__ import annotations

from kos_graph.extraction.index import WordMap, hint_rows, shares_in
from kos_graph.extraction.normalize import keys_of, normalise, similarity, stem_match, stems

NEAR = 0.6
MAX_PAIRS = 3


class MemIndex:
    """Each form is `(form, norm key, latin key, stems, hint)`: one form per normalised key, strong when any of its rows is strong
    (SPEC-069 amendment 28, revision 4: `hint` is True for a form every row of whose key is a hint row; the forms the policy adds are strong)."""

    def __init__(self, store, registry):
        self.registry = registry
        self.objs: dict = {}          # object_id -> {type, name, lake_id, forms: [(form, norm, latin, stems, hint)], order}
        made = {r["run"]: r["source_content_id"] for r in store.q("SELECT run, source_content_id FROM run_runs")}
        given = "given_key" if any(c["name"] == "given_key" for c in store.q("PRAGMA table_info(idx_objects)")) else "NULL AS given_key"
        for row in store.q(f"SELECT object_id, type_key, name, lake_id, run, {given} FROM idx_objects ORDER BY rowid"):
            self.objs[row["object_id"]] = {"type": row["type_key"], "name": row["name"], "lake_id": row["lake_id"], "forms": [],
                                           "order": len(self.objs), "content": made.get(row["run"]),     # amendment 33, reading B-1: the content whose run made it
                                           "given": row["given_key"]}                                    # SPEC-069 amendment 38
        hints = hint_rows(store)
        self.hint_forms = len(hints)
        for k in store.q("SELECT rowid AS rid, object_id, form, norm_key, latin_key FROM idx_keys ORDER BY rowid"):
            if k["object_id"] not in self.objs:
                continue
            forms, hint = self.objs[k["object_id"]]["forms"], k["rid"] in hints
            same = [i for i, f in enumerate(forms) if f[1] == k["norm_key"]]
            if same:                                   # a second row of a key (a backing): the key is strong when any row is
                i = same[0]
                if forms[i][4] and not hint:
                    forms[i] = (*forms[i][:4], False)
                continue
            forms.append((k["form"], k["norm_key"], k["latin_key"], stems(k["norm_key"]), hint))
        self.words = WordMap()                    # amendment 29, revision 2: the words of every stored form, hint forms too
        for oid, obj in self.objs.items():
            for f in obj["forms"]:
                self.words.add_form(f[1], oid, obj["type"])
        self.hint_objects = sum(1 for oid in self.objs if self.hint_only_forms(oid))
        self.baseline = set(self.objs)
        owner = store.one("SELECT object_id FROM idx_objects WHERE owner=1")
        self.owner_id = owner["object_id"] if owner else None      # amendment 29: grounding withdraws no rule hit on the owner
        from kos_graph import retype
        has_ledger = any(r["name"] == "asrt_retypes" for r in store.q("SELECT name FROM sqlite_master WHERE type='table'"))
        self.retypes = retype.states_by_object(store) if has_ledger else {}        # SPEC-074 Amendment 6
        self.retyped_before: dict = {}      # SPEC-104 B9: object_id -> the `retypes` entry it had before the decision that retyped it (None: none)

    def fork(self) -> "MemIndex":
        """A copy that shares the registry and holds its own objects and forms: what is added to it never reaches this one (round 1 of
        SPEC-069 amendment 28, revision 2, leaves the command's index as it found it)."""
        other = MemIndex.__new__(MemIndex)
        other.registry = self.registry
        other.objs = {oid: {**obj, "forms": list(obj["forms"])} for oid, obj in self.objs.items()}
        other.baseline = set(self.baseline)
        other.hint_forms, other.hint_objects = self.hint_forms, self.hint_objects
        other.owner_id = self.owner_id
        other.retypes = self.retypes
        other.retyped_before = dict(self.retyped_before)
        other.words = self.words.copy()
        return other

    def adopt(self, other: "MemIndex") -> None:
        """Takes over the objects of a fork (round 1's decisions stand when nothing was refused)."""
        self.objs = other.objs
        self.words = other.words
        self.retypes = other.retypes
        self.retyped_before = other.retyped_before

    # ---- writing
    def add_object(self, type_key: str, name: str, object_id: str, aliases=()) -> None:
        n, latin = keys_of(name)
        self.objs[object_id] = {"type": type_key, "name": name, "lake_id": None, "forms": [(name, n, latin, stems(n), False)],
                                "order": len(self.objs), "content": None}
        self.words.add_form(n, object_id, type_key)
        for alias in aliases:
            self.add_alias(object_id, alias)

    def retype(self, object_id: str, type_key: str, state) -> None:
        """SPEC-074 Amendment 6, as `fillpolicy.decide` makes it: the object takes `type_key` and the ledger entry `state`; what it had before is
        kept for `put_back` (SPEC-104 B9)."""
        self.retyped_before[object_id] = self.retypes.get(object_id)
        self.retypes = {**self.retypes, object_id: state}
        self.objs[object_id]["type"] = type_key

    def put_back(self, object_id: str, type_key: str) -> None:
        """SPEC-104 B9: a held Publication item is put back as if its decision had been `held`: the object is of `type_key` (a new object's
        holding type, a held retype's type before it), its forms are keyed by it, and a retype's entry is what it was before this note."""
        obj = self.objs[object_id]
        obj["type"] = type_key
        for form in obj["forms"]:
            self.words.add_form(form[1], object_id, type_key)
        if object_id in self.retyped_before:
            before = self.retyped_before.pop(object_id)
            rest = {k: v for k, v in self.retypes.items() if k != object_id}
            self.retypes = rest if before is None else {**rest, object_id: before}

    def add_alias(self, object_id: str, form: str) -> bool:
        n, latin = keys_of(form)
        obj = self.objs[object_id]
        if not n or any(f[1] == n for f in obj["forms"]):
            return False
        obj["forms"].append((form, n, latin, stems(n), False))
        self.words.add_form(n, object_id, obj["type"])
        return True

    def shares(self, form: str, object_id: str, item_type: str, registry=None, exclude=()) -> bool:
        """Amendment 29, revision 2, as `ObjectIndex.shares`: whether a known object other than `object_id`, of a type compatible with `item_type`
        (with no registry, the same type), holds a word that `mergeguard.shares_word` matches to the one-word `form`, a hint form's included.
        `exclude` holds the objects the running fill made (the overlay), which are not counted."""
        return shares_in(self.words, form, object_id, item_type, registry, exclude, states=self.retypes, owner_id=self.owner_id)

    # ---- hint forms
    def _effective_hint(self, forms: list, f) -> bool:
        """A form is a hint when it is flagged and no strong form of the object has its normalised or Latin key."""
        return f[4] and not any(not g[4] and (g[1] == f[1] or (f[2] and g[2] == f[2])) for g in forms)

    def hint_only_forms(self, object_id: str) -> list:
        forms = self.objs[object_id]["forms"]
        return [f[0] for f in forms if self._effective_hint(forms, f)]

    def strong_forms(self, object_id: str) -> list:
        """The object's name and the forms that are not hint-only."""
        obj = self.objs[object_id]
        return [f[0] for f in obj["forms"] if not self._effective_hint(obj["forms"], f)]

    # ---- reading
    def persons(self, registry=None) -> list:
        """SPEC-069 amendment 38: the known persons with their strong forms and given names, as `ObjectIndex.persons`."""
        from kos_graph.extraction import givenname, scriptguard
        reg = registry or self.registry
        return [givenname.Person(oid, obj["name"], self.strong_forms(oid), obj.get("given"), oid == self.owner_id)
                for oid, obj in self.objs.items() if scriptguard.is_person(reg, obj["type"])]

    def compat(self, a: str, b: str) -> bool:
        return self.registry.compatible(a, b)

    def joins(self, object_id: str, item_type: str) -> bool:
        """SPEC-074 Amendment 6: `Registry.match_compatible` of the item's type and this object (its ledger state, owner or not)."""
        from kos_graph import retype
        obj = self.objs.get(object_id)
        if obj is None:
            return False
        if not self.registry.narrowing and not self.retypes:
            return self.compat(obj["type"], item_type)
        return retype.may_join(self.registry, item_type, obj["type"], self.retypes.get(object_id), object_id == self.owner_id)

    def type_of(self, object_id: str) -> str | None:
        obj = self.objs.get(object_id)
        return obj["type"] if obj else None

    def _pool(self, type_key: str, exclude=()):
        for object_id, obj in self.objs.items():
            if object_id not in exclude and self.joins(object_id, type_key):
                yield object_id, obj

    def rule_hits(self, type_key: str, text: str) -> list:
        n, latin = keys_of(text)
        if not n:
            return []
        return [oid for oid, obj in self._pool(type_key) if any(f[1] == n or f[2] == latin for f in obj["forms"])]

    def strong_hits(self, type_key: str, text: str) -> list:
        """The objects a mention reaches through at least one strong form (revision 4)."""
        n, latin = keys_of(text)
        if not n:
            return []
        return [oid for oid, obj in self._pool(type_key) if any((f[1] == n or f[2] == latin) and not f[4] for f in obj["forms"])]

    def hint_hits(self, type_key: str, text: str) -> list:
        """The objects a mention reaches hint-only: every form it meets is a hint form (revision 4)."""
        n, latin = keys_of(text)
        if not n:
            return []
        return [oid for oid, obj in self._pool(type_key)
                if any(f[1] == n or f[2] == latin for f in obj["forms"])
                and all(f[4] for f in obj["forms"] if f[1] == n or f[2] == latin)]

    def stem_matches(self, type_key: str, text: str, exclude=()) -> list:
        mention = stems(normalise(text))
        if not mention:
            return []
        best = {}
        for oid, obj in self._pool(type_key, exclude):
            for f in obj["forms"]:
                found = stem_match(mention, f[3])
                if found:
                    s, k = found
                    key = (s / k, s)
                    if oid not in best or key > best[oid][:2]:
                        best[oid] = (*key, oid)
        return [oid for _, _, oid in sorted(((a, b, o) for a, b, o in best.values()),
                                            key=lambda t: (-t[0], -t[1], self.objs[t[2]]["order"]))]

    def near(self, type_key: str, text: str, exclude=()) -> list:
        """Objects of a compatible type with a form whose Latin key is at least 0.6 similar (no shared-word rule), best first."""
        n, latin = keys_of(text)
        if not latin:
            return []
        best = {}
        for oid, obj in self._pool(type_key, exclude):
            for f in obj["forms"]:
                score = similarity(latin, f[2])
                if score >= NEAR and score > best.get(oid, 0.0):
                    best[oid] = score
        return [o for o, _ in sorted(best.items(), key=lambda t: (-t[1], self.objs[t[0]]["order"]))]

    def form_taken(self, form: str, exclude: str | None = None) -> bool:
        n, latin = keys_of(form)
        if not n:
            return True
        return any(oid != exclude and any(f[1] == n or f[2] == latin for f in obj["forms"]) for oid, obj in self.objs.items())

    def has_form(self, object_id: str, text: str) -> bool:
        n = normalise(text)
        return any(f[1] == n for f in self.objs[object_id]["forms"])
