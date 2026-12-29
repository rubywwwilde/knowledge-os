"""Candidates for the model and the matching policy after its answer (SPEC-069, steps 7 and 11; layers 1, 2 and 4 of DEC-322).

The candidate block shows known objects under short labels (`K-0001`...), never a Lake ID: at most 5 for a mention and 60
in all, the owner (`K-0000`) always, and a known Meeting whose resolved date is the day of the recorded meeting. The policy
decides, for each object item, whether it enriches a known object or makes a new one, and which pairs are marked unsure. A
merge never rewrites an ID and `same_as` is never written here.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from kos_graph.extraction.draft import M_REC, OWNER_LABEL, ikey
from kos_graph import retype as retype_mod
from kos_graph.extraction import givenname, mergeguard, nickname, quotes, scriptguard
from kos_graph.extraction.normalize import beside, keys_of, normalise, spelling_variant, stem_match, stems
from kos_graph.extraction.registry_view import RESERVED_OBJECT_TYPES

PER_MENTION = 5
VARIANT_CAUSE = "spelling_variant"       # SPEC-103 B: the cause of a second-look pair made by a spelling variant of a known person
IN_ALL = 60
# SPEC-074 step 11, the owner's guard: the closed list of first-person words that may name the owner.
FIRST_PERSON = frozenset("я меня мне мной мой моя моё мои мен маған мені менің i me my myself".split())


class OwnerGuard:
    """The owner's forms (name, aliases and recorded pronoun: the object's forms) and what may be taken for the owner (SPEC-074 step 11).

    A model pick of the owner's label is taken only for an item whose name or one of its aliases is one of the owner's forms by the
    normalised or the Latin key, or meets one by amendment 21's stem rule, or is a first-person word of `FIRST_PERSON`. The owner's
    forms are never another object's aliases: `is_owner_form` (normalised or Latin key, or a first-person word) decides which are removed."""

    def __init__(self, owner):
        self.owner = owner
        forms = owner.forms() if owner is not None else []
        keys = [keys_of(f) for f in forms]
        self.all_norms = {n for n, _ in keys if n}              # every form: `is_owner_form` (revision 4)
        self.all_latins = {latin for _, latin in keys if latin}
        strong = owner.strong_forms() if owner is not None else []   # the strong forms only: admission by name and through an alias
        strong_keys = [keys_of(f) for f in strong]
        self.norms = {n for n, _ in strong_keys if n}
        self.latins = {latin for _, latin in strong_keys if latin}
        self.stems = [stems(n) for n, _ in strong_keys if n]

    def is_owner_form(self, text: str) -> bool:
        """Any form of the owner, a hint form included (used only to keep his forms off other objects' aliases)."""
        n, latin = keys_of(text)
        return bool(n) and (n in FIRST_PERSON or n in self.all_norms or latin in self.all_latins)

    def meets(self, text: str) -> bool:
        """The first-person list, the strong forms' keys and the stems of the strong forms; never a hint form (revision 4)."""
        n, latin = keys_of(text)
        if n and (n in FIRST_PERSON or n in self.norms or latin in self.latins):
            return True
        mention = stems(normalise(text))
        return any(stem_match(mention, forms) for forms in self.stems)

    def is_alias_form(self, text: str) -> bool:
        """An owner form that is not a first-person word, by the keys or the stem rule (rule (b) of the guard)."""
        n, _ = keys_of(text)
        return bool(n) and n not in FIRST_PERSON and self.meets(text)

    def allows(self, item: dict, other_hits=()) -> bool:
        """(a) the name meets an owner form or is a first-person word; or (b) an alias that is an owner form and no first-person word,
        when the name has no rule hit on another known object (`other_hits`, counted over compatible types in a staged run). A
        first-person alias alone never admits the pick (SPEC-074 Amendment 3)."""
        if self.meets(item["name"]):
            return True
        return not other_hits and any(self.is_alias_form(a) for a in item.get("aliases", []))


def strip_owner_aliases(items: list, decisions: dict, index) -> int:
    """Removes from every object item not decided as the owner each alias that is a first-person word or one of the owner's forms;
    the removed ones are kept beside as `aliases_dropped`. Returns how many were removed."""
    owner = index.owner()
    if owner is None:
        return 0
    guard, dropped = OwnerGuard(owner), 0
    for item in items:
        if item["kind"] != "object" or "aliases" not in item:
            continue
        d = decisions.get(ikey(item))
        if d is not None and d.decision == "enriched" and d.object_id == owner.object_id:
            continue
        gone = [a for a in item["aliases"] if guard.is_owner_form(a)]
        if gone:
            item["aliases"] = [a for a in item["aliases"] if a not in gone]
            item["aliases_dropped"] = gone
            dropped += len(gone)
    return dropped


@dataclass
class CandidateBlock:
    labels: dict = field(default_factory=dict)      # label -> our object ID
    entries: list = field(default_factory=list)     # (label, Known)
    mentions: int = 0
    rule_hits: int = 0
    near: int = 0
    by_stem: int = 0
    text: str = ""

    @property
    def count(self) -> int:
        return len(self.entries)


def _line(label: str, known) -> str:
    aliases = f" | aliases: {'; '.join(known.aliases)}" if known.aliases else ""
    return f"{label} | {known.type_key} | {known.name}{aliases}"


def build_candidates(index, mentions: list, norm_text: str, meeting_day: str | None, sentences: list | tuple = (),
                     line=None, allowance=None) -> CandidateBlock:
    """`mentions`: (text, type key) of the header's names; `norm_text`: the normalised eligible text; `sentences`: the
    sentences of the eligible text (stem candidates, amendment 21). The block is the same for the same note and index: when
    the bounds overflow, the owner stays, then rule hits, the same-day meeting, then score, then creation order."""
    block = CandidateBlock()
    order = index.creation_order()
    forms = index.stem_forms()
    seen: dict = {}          # object id -> {"rule": bool, "near": bool, "stem": bool, "score": float, "s": int}

    def offer(object_id, origin, score=0.0, s=0):
        entry = seen.setdefault(object_id, {"rule": False, "near": False, "stem": False, "score": 0.0, "s": 0})
        entry[origin] = True
        if (score, s) > (entry["score"], entry["s"]):
            entry["score"], entry["s"] = score, s

    def rank(item):
        object_id, entry = item
        return (not entry["rule"], -entry["score"], -entry["s"], order.get(object_id, 0))

    def per_mention(found: dict):
        for object_id, entry in sorted(found.items(), key=rank)[:PER_MENTION]:
            for origin in ("rule", "near", "stem"):
                if entry[origin]:
                    offer(object_id, origin, entry["score"], entry["s"])

    block.mentions = len(mentions)
    for text, type_key in mentions:
        found: dict = {}

        def add(object_id, origin, score, s=0, found=found):
            entry = found.setdefault(object_id, {"rule": False, "near": False, "stem": False, "score": 0.0, "s": 0})
            entry[origin] = True
            entry["score"], entry["s"] = max((entry["score"], entry["s"]), (score, s))
        for hit in index.candidates(type_key, text):
            add(hit.object_id, "rule" if hit.rule else "near", 1.0 if hit.rule else hit.score)
        for object_id, score, s in index.by_stems(stems(normalise(text)), forms):
            add(object_id, "stem", score, s)
        per_mention(found)
    for sentence in sentences:
        found = {}
        for object_id, score, s in index.by_stems(stems(normalise(beside(sentence))), forms):
            entry = found.setdefault(object_id, {"rule": False, "near": False, "stem": True, "score": score, "s": s})
        per_mention(found)
    in_text = index.in_text(norm_text)
    for object_id in in_text:
        offer(object_id, "rule", 1.0)
    block.mentions += len(in_text)

    owner = index.owner()
    meetings = index.meetings_on(meeting_day)
    owner_id = owner.object_id if owner is not None else None
    # overflow order of the spec: rule hits, then the owner, then the same-day meeting, then score, then creation order;
    # the owner is always a candidate, so it is kept when the bound would cut it
    rules = sorted((o for o, e in seen.items() if e["rule"] and o != owner_id), key=lambda o: order.get(o, 0))
    ordered = list(rules)
    if owner_id is not None:
        ordered.append(owner_id)
    ordered += [m for m in meetings if m not in ordered]
    ordered += [o for o, _ in sorted(((o, e) for o, e in seen.items() if o not in ordered), key=rank)]
    head = ordered[:IN_ALL]
    if owner_id is not None and owner_id not in head:
        head = ordered[:IN_ALL - 1] + [owner_id]
    chosen = ([owner_id] if owner_id is not None else []) + [o for o in head if o != owner_id]
    numbered = 0
    for object_id in chosen:
        known = index.get(object_id)
        if known is None:
            continue
        if allowance is not None:                  # SPEC-069 amendment 27: only what came from an allowed source is shown
            known = allowance.known(known)
            if known is None:
                continue
        if owner is not None and object_id == owner.object_id:
            label = OWNER_LABEL
        else:
            numbered += 1
            label = f"K-{numbered:04d}"
        block.labels[label] = object_id
        block.entries.append((label, known))
        e = seen.get(object_id)
        if e and e["rule"]:
            block.rule_hits += 1
        elif e and e["stem"]:
            block.by_stem += 1
        elif e and e["near"]:
            block.near += 1
    render = line or _line
    block.text = "\n".join(render(label, known) for label, known in block.entries)
    return block


@dataclass
class Decision:
    item_id: str
    decision: str                 # enriched | new | unsure | recorded_meeting | reserved_type | quote_not_found
    layer: str = "none"           # rule | model | none
    object_id: str | None = None  # the known object enriched, or the id of the new object
    pairs: list = field(default_factory=list)   # known objects a new object is marked possibly the same as
    merge_refused: str | None = None            # amendment 28: the known object whose pick the merge guard refused and stays refused (not the owner guard's)
    restored: str | None = None                 # amendment 28, revision 2: the known object whose refused pick the second look confirmed
    cause: str | None = None                    # amendment 28, revision 4: `merge_unquoted` or `alias_hint`, for an item the guard asked about; amendment 29: or `name_ungrounded`; amendment 29, revision 2: or `form_weak`
    key_ungrounded: bool = False                # amendment 29: the name has a key of a known object's strong forms (a pick or a rule hit) but is not grounded in the note
    given_refused: str | None = None            # amendment 38: why a given-name pair the item was considered for was refused
    retyped_from: str | None = None             # SPEC-074 Amendment 6: the known object's type before a narrowing type took it
    retype_held: str | None = None              # SPEC-074 Amendment 6: `undone` when an undone retype keeps the object's type

    @property
    def unquoted(self) -> bool:
        """The merge guard's predicate refused the item's pick in this round, restored by the second look or not. A spelling variant of a
        known person (SPEC-103 B) is asked without any pick, so it is not a refused pick."""
        return (self.merge_refused is not None or self.restored is not None) and self.cause != VARIANT_CAUSE


@dataclass
class Overlay:
    """Objects this run made new so far: a second item of the answer for the same object finds it by rule."""
    objects: list = field(default_factory=list)   # (object_id, type_key, norm key, latin key)

    def hits(self, type_key: str, text: str) -> list:
        n, latin = keys_of(text)
        return [o for o, t, a, b in self.objects if t == type_key and (a == n or b == latin) and n]

    def add(self, object_id: str, type_key: str, name: str) -> None:
        n, latin = keys_of(name)
        self.objects.append((object_id, type_key, n, latin))


def _merge_judged(index, picked: str, item: dict, owner, guard, stored: list) -> bool:
    """Whether amendment 28's merge guard judges a model pick that step 11 would take: not the owner's pick admitted by name, and no
    rule hit on another known object (a hit on an object this run made does not count: `stored` holds the index's hits only)."""
    if owner is not None and picked == owner.object_id and guard.meets(item["name"]):
        return False
    if any(h != picked for h in stored):
        return False
    return index.get(picked) is not None


def _refusal_cause(item: dict, known, text: str | None = None, index=None, registry=None, content_id: str | None = None) -> str | None:
    """None when the guard's predicate lets a pick of `known` pass over its strong forms; else why it refuses: `alias_hint` when it would
    pass over all its forms (a hint form is the only evidence), `merge_unquoted` when it refuses over all of them too (revision 4).
    Amendment 29: `text`, the note's eligible text, makes exemption (a) need a name whose words are in it. Amendment 29, revision 2: only when
    it gives neither, and `index` is given, the weak test of the pick's evidence may give `form_weak`."""
    quote = quotes.check_texts(item)                   # amendment 39: the plain view of a marks quote too
    if not mergeguard.refuses(item["name"], quote, known.strong_forms(), text=text):
        if index is not None and _weak_pick(item, known, index, registry, text, content_id):
            return "form_weak"
        return None
    return "merge_unquoted" if mergeguard.refuses(item["name"], quote, known.forms(), text=text) else "alias_hint"


def full_name_in_item(forms, item):
    """An adjacent full name cannot identify a second, independent short mention."""
    if not item:
        return False
    passage = normalise(quotes.plain(quotes.decoded_text(item.get("quote_at_range") or item.get("quote") or "")))
    name = normalise(item["name"])
    for form in forms:
        full = normalise(form)
        if mergeguard.one_word(form) or name not in full.split() and name != full:
            continue
        rest, hits = re.subn(r"(?<!\w)" + re.escape(full) + r"(?!\w)", " ", passage)
        if hits and not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", rest):
            return True
    return False


def _weak_form(index, form: str, object_id: str, item_type: str, registry, content_id: str | None = None, item=None) -> bool:
    """Amendment 29, revision 2: a form is weak for an item of `item_type` when it has exactly one word and that word matches, by
    `mergeguard.shares_word`, a word of a stored form of another known object of a compatible type. Amendment 33: or when it is not anchored
    (`mergeguard.anchored` over the object's strong forms), the object being no object made by a run of the deciding run's source content
    `content_id` (reading B-1). An index with no `shares` runs no weak test."""
    shares = getattr(index, "shares", None)
    if shares is None or not mergeguard.one_word(form):
        return False
    if shares(form, object_id, item_type, registry):
        return True
    if content_id is not None and getattr(index, "made_by_content", lambda _o: None)(object_id) == content_id:
        return False
    known = index.get(object_id)
    return (known is not None and (not mergeguard.anchored(form, known.strong_forms())
            or content_id and scriptguard.is_person(registry, item_type)
            and not full_name_in_item(known.strong_forms(), item))
            and not (registry and scriptguard.is_person(registry, item_type)
                     and item and (item.get("explicit_nickname") == form or (
                         nickname.exact_use(item, form)
                         and getattr(index, "explicit_nickname", lambda *_: False)(object_id, form)))))


def _weak_pick(item: dict, known, index, registry, text: str | None, content_id: str | None = None) -> bool:
    """Amendment 29, revision 2: the pick passes the guard over the strong forms (the caller checked) and every form of its evidence is weak."""
    quote = quotes.check_texts(item)
    evidence = mergeguard.evidence(item["name"], quote, known.strong_forms(), text=text)
    if (evidence and content_id and scriptguard.is_person(registry, item["type"]) and mergeguard.one_word(item["name"])
            and not full_name_in_item(known.strong_forms(), item)):
        return _weak_form(index, item["name"], known.object_id, item["type"], registry, content_id, item)
    return bool(evidence) and all(_weak_form(index, f, known.object_id, item["type"], registry, content_id, item) for f in evidence)


def _weak_hit(item: dict, object_id: str, index, registry, content_id: str | None = None) -> bool:
    """Amendment 29, revision 2: a strong rule hit is weak when every strong form of the object whose key the item's name has is weak."""
    known = index.get(object_id)
    if known is None:
        return False
    keyed = [f for f in known.strong_forms() if mergeguard.has_key_of(item["name"], [f])]
    return all(_weak_form(index, f, object_id, item["type"], registry, content_id, item) for f in keyed)


def _pair_made(decisions: dict, target: str, refused: str) -> bool:
    """Whether an earlier item of the answer already made the pair between the object it made and the refused pick."""
    return any(d.object_id == target and refused in d.pairs for d in decisions.values())


def _compatible(registry, a: str, b: str) -> bool:
    return a == b or registry.is_a(a, b) or registry.is_a(b, a)


def _joins(index, registry, object_id: str, item_type: str) -> bool:
    """SPEC-074 Amendment 6, item 2: `Registry.match_compatible` for one known object (its ledger state; the owner and objects made by
    code are not retyped). A registry with no narrowing and a store with no ledger row decide as `compatible`."""
    if registry is None or not hasattr(index, "joins"):
        return False
    if not registry.narrowing and not index.retype_states():
        return False
    return index.joins(registry, object_id, item_type)


def _cut_matches(item, block, index, registry) -> list:
    """Known objects of a compatible type whose stems match the item's name and that the block did not offer (cut by the
    bounds), best first, at most five."""
    inside = set(block.labels.values())
    found = []
    for object_id, _, _ in index.by_stems(stems(normalise(item["name"])), exclude=inside):
        known = index.get(object_id)
        if known is not None and (registry is None or _compatible(registry, known.type_key, item["type"])
                                  or _joins(index, registry, object_id, item["type"])):      # SPEC-074 Amendment 6
            found.append(object_id)
        if len(found) >= PER_MENTION:
            break
    return found


def rule_hits(index, registry, type_key: str, name: str, compat: bool, which: str = "rule_hits") -> list:
    """The known objects with an equal normalised or Latin key on a name or an alias: of the item's type, and in a staged run
    (`compat`) of every type compatible with it (its ancestors and descendants; siblings stay apart), in creation order. `which` names
    the index's lookup: `rule_hits` (any row), `strong_hits` or `hint_hits` (revision 4)."""
    look = getattr(index, which)
    widen = registry is not None and hasattr(index, "retype_states") and (bool(registry.narrowing) or bool(index.retype_states()))
    if (not compat or registry is None) and not widen:
        return look(type_key, name)
    found: list = []
    for key in registry.object_types:
        if (registry.compatible(key, type_key) if compat else key == type_key):
            found += look(key, name)
        elif widen:                     # SPEC-074 Amendment 6: a narrowing pair, or an object the ledger makes joinable
            found += [o for o in look(key, name) if index.joins(registry, o, type_key)]
    order = index.creation_order()
    return sorted(dict.fromkeys(found), key=lambda o: order.get(o, 0))


def given_name_hits(item: dict, persons: list, *, text: str | None, answer_items: list) -> tuple:
    """SPEC-069 amendment 38: `(known persons a given-name pair reaches, refusal or None)` for a person object item. The one function
    `decide` (single, staged and Harness routes) and `inbox/fillpolicy` (the fill) use; see `givenname`."""
    return givenname.hits(item, persons, text=text, answer_items=answer_items)


def _person_items(items: list, registry) -> list:
    return [i for i in items if i["kind"] == "object" and not i.get("dropped") and scriptguard.is_person(registry, i.get("type") or "")]


def _variant_target(item: dict, persons: list, registry) -> str | None:
    """SPEC-103 B: the first known person (creation order, the owner excepted) one of whose strong forms' Latin keys is a spelling variant
    of the item's name's, for an item of type person or under it; else None."""
    if not persons or registry is None or not scriptguard.is_person(registry, item.get("type") or ""):
        return None
    latin = keys_of(item["name"])[1]
    if not latin:
        return None
    for person in persons:
        if person.owner:
            continue
        if any(spelling_variant(latin, keys_of(form)[1]) for form in person.forms):
            return person.object_id
    return None


def decide(items: list, block: CandidateBlock, index, *, has_meeting: bool, registry=None, compat: bool = False,
           confirmed=frozenset(), refusals: list | None = None, causes: dict | None = None, text: str | None = None,
           content_id: str | None = None) -> dict:
    """The decision of every `object` item, in answer order. A pick of another type is not accepted (`registry` decides what
    is the same type or an ancestor); `M-REC` only for an item of type `meeting`: any other pick is unsure. A `new` item whose
    stems match a known object the block did not offer is unsure (one `possibly_same_as`); one the block offered stays new.
    Two or more rule hits one of which is a placeholder of the same form enrich the placeholder (no further object).

    Amendment 28, revision 2: `confirmed` holds `(item key, known object ID)` pairs the second look answered "same" with a quote found; a
    pick the merge guard refuses and that is confirmed goes on as a pick the guard let pass. `refusals`, when given, is filled with
    `(item key, known object ID)` for each pick the guard's predicate refused (round 1 reads it). The index is never changed.

    Amendment 28, revision 4: the guard, the owner's guard and the rule layer rest on strong forms and strong hits only. A pick refused only
    because a hint form is the only evidence (shape 1), and an item with no pick taken whose one hit is hint-only (shape 2), are both listed
    in `refusals` (and their cause, `alias_hint` or `merge_unquoted`, in `causes`, keyed like the refusals) and confirmed by the same set.

    Amendment 29: `text` is the note's eligible text (None: revision 4's reading). For an item whose name is not grounded in it
    (`mergeguard.grounded`), exemption (a) does not hold and every rule hit on a known object counts as hint-only, except a hit on the owner
    whose name the owner's guard admits; a pick so refused is shape 1, an item with no pick and one such hit is shape 2, of cause
    `name_ungrounded`. A hit on an object this run made is unchanged.

    Amendment 33: `content_id` is the deciding run's source content; a one-word form not anchored in a fuller strong form of its object is weak,
    unless that run's content made the object (reading B-1)."""
    overlay = Overlay()
    decisions: dict[str, Decision] = {}
    owner = index.owner()
    guard = OwnerGuard(owner)
    guarded: list = []
    key_ungrounded: set = set()
    persons = index.persons(registry) if registry is not None and hasattr(index, "persons") else []
    person_items = _person_items(items, registry) if registry is not None else []
    given_refused: dict = {}
    given_hit: dict = {}
    for item in items:
        if item["kind"] != "object":
            continue
        ident, type_key = ikey(item), item["type"]
        if type_key in RESERVED_OBJECT_TYPES or item.get("reserved"):
            decisions[ident] = Decision(ident, "reserved_type")
            continue
        if not item.get("quote_found", True):
            decisions[ident] = Decision(ident, "quote_not_found")
            continue
        match = item["match"]
        stored = rule_hits(index, registry, type_key, item["name"], compat)
        strong_stored = rule_hits(index, registry, type_key, item["name"], compat, "strong_hits")
        ungrounded = text is not None and not mergeguard.grounded(item["name"], text)
        withdrawn: set = set()
        if ungrounded:      # amendment 29: no rule hit on a known object is strong for a name the note does not hold, the owner admitted by name apart
            kept_strong = [h for h in strong_stored if owner is not None and h == owner.object_id and guard.meets(item["name"])]
            withdrawn = set(strong_stored) - set(kept_strong)
            strong_stored = kept_strong
        if withdrawn:
            key_ungrounded.add(ident)
        weak_withdrawn = {h for h in strong_stored if not (owner is not None and h == owner.object_id and guard.meets(item["name"]))
                          and _weak_hit(item, h, index, registry, content_id)}      # amendment 29, revision 2: step 3, after grounding
        strong_stored = [h for h in strong_stored if h not in weak_withdrawn]
        gn_hits: list = []
        if persons and scriptguard.is_person(registry, type_key):     # amendment 38: a given-name pair is a strong rule hit
            gn_hits, why = given_name_hits(item, persons, text=text, answer_items=person_items)
            if why is not None:
                given_refused[ident] = why
            if gn_hits and content_id:
                # A given key is useful for finding a candidate, not
                # identifying someone across files by a first name.
                weak = {h for h in gn_hits if index.made_by_content(h) != content_id
                        and not full_name_in_item(index.get(h).strong_forms(), item)}
                stored = list(dict.fromkeys(stored + gn_hits))
                weak_withdrawn.update(weak)
                strong_stored = [h for h in strong_stored if h not in weak]
                gn_hits = [h for h in gn_hits if h not in weak]
            if gn_hits:
                given_hit[ident] = set(gn_hits)
                stored = list(dict.fromkeys(stored + gn_hits))
                strong_stored = list(dict.fromkeys(strong_stored + gn_hits))
        if item.get("explicit_nickname") and not stored and not ungrounded:
            targets = index.strong_hits(type_key, item["explicit_nickname"])
            if len(targets) == 1:
                stored = strong_stored = targets
        made_hits = overlay.hits(type_key, item["name"])
        hits = list(dict.fromkeys(stored + made_hits))
        hint_only = [h for h in stored if h not in strong_stored]
        if match == M_REC and type_key == "meeting":
            decisions[ident] = Decision(ident, "recorded_meeting")
            continue
        picked = block.labels.get(match) if match not in ("new", M_REC) else None
        if picked is not None and owner is not None and picked == owner.object_id \
                and not guard.allows(item, [h for h in hits if h != owner.object_id]):
            picked, match = None, "new"          # the owner's guard: decided as if its `match` were `new`
            guarded.append(ident)
        refused_pick = None
        if picked is not None and not (owner is not None and picked == owner.object_id and guard.meets(item["name"])):
            # amendment 25: a pick of a known Person whose name is in another script and does not pass the guard is not taken
            # (the owner is exempt only when the owner's guard admits the pick by name; one admitted through an alias is judged too)
            known_pick = index.get(picked)
            if known_pick is not None and scriptguard.pick_refused(registry, item["name"], known_pick.type_key, known_pick.name,
                                                                   known_pick.forms()):
                refused_pick, picked, match = picked, None, "new"
        # A later rendering of an unresolved local name keeps its own
        # identity. Do not restore the foreign object, repeat the pair
        # publication or promote this item's aliases on a retry.
        if content_id and weak_withdrawn and scriptguard.is_person(registry, type_key):
            local = [h for h in weak_withdrawn if index.made_by_content(h) == content_id]
            if len(local) == 1 and index.pair_targets(local[0]):
                decisions[ident] = Decision(ident, "enriched", "placeholder", local[0])
                continue
        placeholder = index.placeholder_of(item["name"], strong_stored)      # revision 4: among strong hits only
        if placeholder is not None and match != M_REC:
            group = set(strong_stored)
            if picked in group:
                decisions[ident] = Decision(ident, "enriched", "model", picked)
            elif picked is None:
                decisions[ident] = Decision(ident, "enriched", "placeholder", placeholder)
            else:
                pairs = [] if index.has_pair(placeholder, picked) else [picked]
                decisions[ident] = Decision(ident, "enriched", "placeholder", placeholder, pairs)
            continue
        if picked is not None and registry is not None:
            known = index.get(picked)
            if known is None or not (_compatible(registry, known.type_key, type_key) or _joins(index, registry, picked, type_key)):
                made = str(uuid.uuid7())
                overlay.add(made, type_key, item["name"])
                decisions[ident] = Decision(ident, "unsure", "none", made, list(dict.fromkeys([picked, *hits])))
                continue
        if match == M_REC:    # the recorded meeting picked for an object that is not a meeting
            made = str(uuid.uuid7())
            overlay.add(made, type_key, item["name"])
            decisions[ident] = Decision(ident, "unsure", "none", made, list(dict.fromkeys([M_REC, *hits])))
            continue
        merge_refused = restored = cause = None
        judged_pick = picked is not None and picked not in gn_hits and _merge_judged(index, picked, item, owner, guard, stored)
        if judged_pick and ungrounded and mergeguard.has_key_of(item["name"], index.get(picked).strong_forms()):
            key_ungrounded.add(ident)
        if judged_pick and (cause := _refusal_cause(item, index.get(picked), text, index, registry, content_id)) is not None:
            if refusals is not None:
                refusals.append((ident, picked))
            if causes is not None:
                causes[(ident, picked)] = cause
            if (ident, picked) in confirmed:       # amendment 28, revision 2: the second look found the item's quote and said "same"
                restored = picked
            else:
                merge_refused, picked, match = picked, None, "new"      # amendment 28: the quote names no form of the picked object
        if picked is not None:
            if all(h == picked for h in hits):
                decisions[ident] = Decision(ident, "enriched", "second_look" if restored else "model", picked, restored=restored,
                                            cause=cause)
                continue
            pairs = list(dict.fromkeys([picked, *hits]))
            made = str(uuid.uuid7())
            overlay.add(made, type_key, item["name"])
            decisions[ident] = Decision(ident, "unsure", "none", made, pairs, restored=restored, cause=cause)
            continue
        if len(hits) == 1 and (hits[0] in strong_stored or hits[0] in made_hits):     # revision 4: a rule hit enriches only when it is strong
            pairs = [merge_refused] if merge_refused is not None and not _pair_made(decisions, hits[0], merge_refused) else []
            decisions[ident] = Decision(ident, "enriched", "rule", hits[0], pairs, merge_refused, cause=cause)
            continue
        if len(hits) == 1 and hits[0] in hint_only:
            # revision 4, shape 2: no pick taken and the one hit is an object reached through hint forms alone: it is asked, not merged
            target = hits[0]
            shape = cause or ("name_ungrounded" if target in withdrawn else "form_weak" if target in weak_withdrawn else "alias_hint")     # a shape-1 pick keeps its cause (amendment 29)
            if refusals is not None and (ident, target) not in refusals:
                refusals.append((ident, target))
            if causes is not None:
                causes.setdefault((ident, target), shape)
            if (ident, target) in confirmed:
                decisions[ident] = Decision(ident, "enriched", "second_look", target, restored=target, cause=shape)
                continue
            made = str(uuid.uuid7())
            overlay.add(made, type_key, item["name"])
            pairs = list(dict.fromkeys([refused_pick, target] if refused_pick is not None else [target]))
            decisions[ident] = Decision(ident, "unsure", "none", made, pairs, target, cause=shape)
            continue
        if merge_refused is not None or refused_pick is not None or len(hits) >= 2:
            made = str(uuid.uuid7())
            overlay.add(made, type_key, item["name"])
            if merge_refused is not None:       # amendment 28: no rule hit makes a new object with one pair to the refused pick; two or more add a pair to each hit
                decisions[ident] = Decision(ident, "unsure", "none", made, list(dict.fromkeys([merge_refused, *hits])), merge_refused,
                                            cause=cause)
            elif refused_pick is not None:      # as if `new`: not one rule hit, so unsure, with a pair to the refused pick and to each hit
                decisions[ident] = Decision(ident, "unsure", "none", made, list(dict.fromkeys([refused_pick, *hits])))
            else:
                decisions[ident] = Decision(ident, "unsure", "none", made, hits)
            continue
        variant = _variant_target(item, persons, registry) if not hits else None
        if variant is not None:       # SPEC-103 B: asked, never merged by code; decided before `made` is minted, so a "same" leaves no dangling object in the overlay
            if refusals is not None and (ident, variant) not in refusals:
                refusals.append((ident, variant))
            if causes is not None:
                causes.setdefault((ident, variant), VARIANT_CAUSE)
            if (ident, variant) in confirmed:
                decisions[ident] = Decision(ident, "enriched", "second_look", variant, restored=variant, cause=VARIANT_CAUSE)
            else:
                made = str(uuid.uuid7())
                overlay.add(made, type_key, item["name"])
                decisions[ident] = Decision(ident, "unsure", "none", made, [variant], variant, cause=VARIANT_CAUSE)
            continue
        made = str(uuid.uuid7())
        overlay.add(made, type_key, item["name"])
        cut = _cut_matches(item, block, index, registry)
        if cut:
            decisions[ident] = Decision(ident, "unsure", "none", made, cut)
        else:
            decisions[ident] = Decision(ident, "new", "none", made)
    for ident in key_ungrounded:
        if ident in decisions:
            decisions[ident].key_ungrounded = True
    for ident, reached in given_hit.items():      # amendment 38: taken by the given-name rule (a pick of it included: no second look)
        d = decisions.get(ident)
        if d is not None and d.decision == "enriched" and d.object_id in reached and d.layer in ("rule", "model"):
            d.layer = "given_name"
    for ident, why in given_refused.items():
        if ident in decisions:
            decisions[ident].given_refused = why
    if registry is not None and hasattr(index, "retype_state"):     # SPEC-074 Amendment 6, item 3: `retyped`, or held by an undo
        owner_id = owner.object_id if owner is not None else None
        types = {ikey(i): i["type"] for i in items if i["kind"] == "object"}
        for ident, d in decisions.items():
            known = index.get(d.object_id) if d.decision == "enriched" and d.object_id else None
            if known is not None:
                retype_mod.settle(d, registry, types[ident], known.type_key, index.retype_state(d.object_id), d.object_id == owner_id)
    for ident in guarded:                         # no rule hit enriched it: a new object with a pair to the owner
        d = decisions[ident]
        if d.decision in ("new", "unsure"):
            decisions[ident] = Decision(ident, "unsure", "owner_guard", d.object_id,
                                        list(dict.fromkeys([owner.object_id, *d.pairs])), d.merge_refused, cause=d.cause,
                                        key_ungrounded=d.key_ungrounded, given_refused=d.given_refused)
    return decisions


def alias_plan(index, item, decision, taken: dict | None = None, registry=None, refused: list | None = None) -> tuple:
    """`(forms to add, forms refused)` for an object item (amendments 22 and 23): a form is added as an alias only when its
    normalised key and its Latin key belong to no other known object of any type and to no other object an earlier item of
    this run named (`taken`: key -> object ID, filled as the run goes). A form the object already has is no alias to add and
    is not counted as refused. For a new object the forms are its aliases (its name is its name), for an enriched one the
    name as written and the aliases. Amendment 25: for a Person (its subtypes included), a form in another script than the Person's name
    is added only when it passes `scriptguard`; a form that does not is appended to `refused` as `{form, reason}` and is neither added nor
    counted among the kept ones (the guard runs after the owner's forms were removed and before amendment 22's check)."""
    if (decision.layer == "placeholder" and scriptguard.is_person(registry, item["type"])
            and index.pair_targets(decision.object_id)):
        return [], list(item["aliases"])
    taken = taken if taken is not None else {}
    judged = None                    # (the Person's name, its forms) when the guard applies
    if decision.decision in ("enriched", "retyped"):
        forms, own = [item["name"], *item["aliases"]], decision.object_id
        known = index.get(own)
        if known is not None and not (known.owner and OwnerGuard(known).meets(item["name"])) \
                and (scriptguard.is_person(registry, known.type_key) or scriptguard.is_person(registry, item["type"])):
            judged = (known.name, known.forms())
    elif decision.decision in ("new", "unsure"):
        forms, own = list(item["aliases"]), decision.object_id
        _claim_keys(taken, item["name"], own)          # the new object's own name is held by it from now on
        if scriptguard.is_person(registry, item["type"]):
            judged = (item["name"], [item["name"]])
    else:
        return [], []
    allowed, kept = [], []
    for form in dict.fromkeys(forms):
        if decision.decision in ("enriched", "retyped") and (index.has_form(own, form) if decision.layer == "second_look"
                                                 else index.has_strong_form(own, form)):
            continue
        if decision.decision in ("new", "unsure") and normalise(form) == normalise(item["name"]):
            continue                                     # a new object's own name repeated among its aliases
        if judged is not None and not scriptguard.passes(form, *judged):
            if refused is not None:
                refused.append({"form": form, "reason": scriptguard.REASON})
            continue
        n, latin = keys_of(form)
        held = {taken.get(n), taken.get(latin)} - {None, own}
        if held or index.form_taken(form, exclude=own):
            kept.append(form)
        else:
            allowed.append(form)
            _claim_keys(taken, form, own)
    return allowed, kept


def _claim_keys(taken: dict, form: str, owner: str) -> None:
    n, latin = keys_of(form)
    for key in (n, latin):
        if key:
            taken.setdefault(key, owner)


def counts(decisions: dict, items: list, by_stem: int = 0, aliases_kept: int = 0, owner_aliases_dropped: int = 0,
           aliases_script_refused: int = 0, repeats: int = 0) -> dict:
    """`merges_unquoted` (amendment 28) is read from the decisions: each pick the merge guard's predicate refused counts once, restored by
    the second look or not (revision 2); `by_second_look` counts the items enriched with that layer."""
    values = list(decisions.values())
    return {"by_rule": sum(1 for d in values if d.decision == "enriched" and d.layer == "rule"),
            "by_model": sum(1 for d in values if d.decision == "enriched" and d.layer == "model"),
            "new": sum(1 for d in values if d.decision == "new"),
            "unsure": sum(1 for d in values if d.decision == "unsure"),
            "reserved": sum(1 for d in values if d.decision == "reserved_type"),
            "owner_guard": sum(1 for d in values if d.layer == "owner_guard"),
            "proposals": sum(1 for i in items if i["kind"] == "type_proposal"),
            "by_stem": by_stem, "aliases_kept": aliases_kept, "owner_aliases_dropped": owner_aliases_dropped,
            "aliases_script_refused": aliases_script_refused,
            "merges_unquoted": sum(1 for d in values if d.unquoted), "spelling_variants": sum(1 for d in values if d.cause == VARIANT_CAUSE),
            "merges_hint_only": sum(1 for d in values if d.unquoted and d.cause == "alias_hint"),
            "form_weak": sum(1 for d in values if d.unquoted and d.cause == "form_weak"), "by_second_look": sum(1 for d in values if d.layer == "second_look"),
            "by_placeholder": sum(1 for d in values if d.layer == "placeholder"),
            "repeats": repeats, "key_ungrounded": sum(1 for d in values if d.key_ungrounded),
            "by_given_name": sum(1 for d in values if d.decision in ("enriched", "retyped") and d.layer == "given_name"),
            "given_name_refused": sum(1 for d in values if d.given_refused is not None),
            "retyped": sum(1 for d in values if d.decision == "retyped")}
