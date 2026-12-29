"""The matching policy of a fill and of a backfill (SPEC-074 "Filling from the draft", "The targeted backfill"): SPEC-069 step 11 with
candidates of a compatible type, on a `MemIndex`.

A fill has no model layer: exactly one rule hit enriches; two or more make a new object with a `possibly_same_as` to each; none and
a stem match, or none and near candidates (trigram similarity at least 0.6), make a new object with a pair to each of at most 3;
else a new object. A backfill also honours the model's pick among the shown labels. An enriched object gains no alias; a new
object gains the aliases no other object holds.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass, field

from kos_graph import retype
from kos_graph.extraction import matching, mergeguard, quotes, scriptguard
from kos_graph.extraction.draft import ikey
from kos_graph.extraction.matching import Decision, OwnerGuard
from kos_graph.extraction.normalize import alias_in_note, beside, keys_of, normalise
from kos_graph.inbox.memindex import MAX_PAIRS, MemIndex


@dataclass
class Outcome:
    decisions: dict = field(default_factory=dict)       # item key -> Decision
    alias_forms: dict = field(default_factory=dict)     # item key -> forms added to a new object
    kept: dict = field(default_factory=dict)            # item key -> forms refused
    refused: dict = field(default_factory=dict)         # item key -> [{form, reason}] refused by the cross-script guard (amendment 25)
    aliases_script_refused: int = 0
    new: int = 0
    unsure: int = 0
    enriched: int = 0
    aliases_not_added: int = 0
    aliases_kept: int = 0
    owner_guard: int = 0
    merges_unquoted: int = 0                            # amendment 28: picks the merge guard's predicate refused, restored or not; since revision 4 also shape-2 items (a fill's: only those)
    merges_hint_only: int = 0                           # amendment 28, revision 4: the items of cause `alias_hint`, a part of `merges_unquoted`
    form_weak: int = 0                                  # amendment 29, revision 2: the items of cause `form_weak`, a part of `merges_unquoted`
    by_second_look: int = 0                             # amendment 28, revision 2: items enriched with the layer `second_look`
    refusals: list = field(default_factory=list)        # (item key, known object ID) of each pick the predicate refused, in answer order
    causes: dict = field(default_factory=dict)          # (item key, known object ID) -> `merge_unquoted`, `alias_hint` (revision 4), `name_ungrounded` (amendment 29) or `form_weak` (amendment 29, revision 2)
    key_ungrounded: int = 0                             # amendment 29: items whose name has a key of a known object's strong forms but is not grounded in the note
    by_given_name: int = 0                              # SPEC-069 amendment 38: items enriched by a given-name pair
    given_name_refused: int = 0                         # and items whose given-name pair was refused
    retyped: int = 0                                    # SPEC-074 Amendment 6: items that retyped a known object of a narrowed type


def decide(items: list, mem: MemIndex, *, labels: dict | None = None, shown: frozenset = frozenset(), model: bool = False,
           reuse: dict | None = None, owner=None, confirmed=frozenset(), text: str | None = None,
           content_id: str | None = None) -> Outcome:
    """Decide every `object` item in order; new objects are added to `mem` (the next item finds them by rule). `labels` maps the
    labels a model may pick to object IDs; `shown` are the objects it was shown (not offered again as stem or near candidates).
    `reuse` maps an item key to an earlier, stopped fill's item (decision, object ID, pairs, alias forms), taken as it was.
    Amendment 28, revision 2: `confirmed` holds `(item key, known object ID)` pairs the second look answered "same" with a quote found;
    a pick the predicate refuses and that is confirmed goes on as a pick the guard let pass. Round 1 of the two rounds runs on a
    `mem.fork()`, so that this function's additions to `mem` leave the command's index as it was.
    Amendment 29: `text` is the note's eligible text (None: revision 4's reading); a name not grounded in it is exempt by no key and merged by
    no rule hit (a hit on the owner apart): such a pick, or such a hit, is refused as a hint-only hit is, of cause `name_ungrounded`.
    Amendment 33: `content_id` is the deciding run's source content; a one-word form not anchored in a fuller strong form of its object is weak,
    unless that content made the object (reading B-1)."""
    out = Outcome()
    labels = labels or {}
    reuse = reuse or {}
    guard = OwnerGuard(owner)
    made_ids: set = set()                            # the objects this run made new (amendment 28: no label names them)
    fresh = []
    person_items = [i for i in items if i["kind"] == "object" and scriptguard.is_person(mem.registry, i.get("type") or "")]
    for item in items:
        if item["kind"] != "object":
            continue
        ident, type_key = ikey(item), item["type"]
        if not item.get("quote_found", True):
            out.decisions[ident] = Decision(ident, "quote_not_found")
            continue
        earlier = reuse.get(item.get("from_item"))
        if earlier is not None and (earlier.get("object_id") in mem.objs):
            out.decisions[ident] = Decision(ident, earlier["decision"], earlier.get("layer") or "none", earlier["object_id"],
                                            list(earlier.get("pairs") or []))
            out.alias_forms[ident] = list(earlier.get("alias_forms") or [])
            _count(out, earlier["decision"])
            continue
        hits = mem.rule_hits(type_key, item["name"])
        strong_hits = set(mem.strong_hits(type_key, item["name"]))
        ungrounded = text is not None and not mergeguard.grounded(item["name"], text)
        withdrawn: set = set()
        if ungrounded:                               # amendment 29: neither the owner's hit nor a hit on an object this run made is withdrawn
            withdrawn = {h for h in strong_hits if h != getattr(mem, "owner_id", None) and h not in made_ids}
            strong_hits -= withdrawn
        counted_ungrounded = bool(withdrawn)
        weak_withdrawn = {h for h in strong_hits if h not in made_ids and not (owner is not None and h == owner.object_id and guard.meets(item["name"]))
                          and _weak_hit(item, h, type_key, mem, made_ids, content_id)}      # amendment 29, revision 2: step 3, after grounding; the owner's hit admitted by name and an overlay hit stay
        strong_hits -= weak_withdrawn
        for narrow in item.get("narrow_hit") or ():       # SPEC-074 Amendment 6: D3's hit on a narrowed object (its bare form included,
            if narrow in mem.objs:                       # D5) is a strong rule hit, after grounding and the weak-form step
                if narrow not in hits:
                    hits.append(narrow)
                strong_hits.add(narrow)
        gn_hits, gn_refused = [], None
        if scriptguard.is_person(mem.registry, type_key) and hasattr(mem, "persons"):     # amendment 38: a strong rule hit
            gn_hits, gn_refused = matching.given_name_hits(item, mem.persons(), text=text, answer_items=person_items)
            hits = list(dict.fromkeys([*hits, *gn_hits]))
            if content_id:
                weak = {h for h in gn_hits if mem.objs[h].get("content") != content_id
                        and not matching.full_name_in_item(mem.strong_forms(h), item)}
                weak_withdrawn.update(weak)
                strong_hits -= weak
                gn_hits = [h for h in gn_hits if h not in weak]
            strong_hits |= set(gn_hits)
        match = item.get("match", "new") if model else "new"
        picked = labels.get(match) if match != "new" else None
        guarded = picked is not None and owner is not None and picked == owner.object_id \
            and not guard.allows(item, [h for h in hits if h != owner.object_id])
        if guarded:                                  # the owner's guard (SPEC-074 step 11): decided as if its `match` were `new`
            picked = None
        refused_pick = None
        if picked is not None and not (owner is not None and picked == owner.object_id and guard.meets(item["name"])):
            obj = mem.objs.get(picked)               # amendment 25: a pick of a Person in another script that fails the guard is not taken
            if obj is not None and scriptguard.pick_refused(mem.registry, item["name"], obj["type"], obj["name"],
                                                            [f[0] for f in obj["forms"]]):
                refused_pick, picked = picked, None
        merge_refused = restored = cause = None
        if picked is not None and ungrounded and _pick_has_key(item, picked, mem):
            counted_ungrounded = True
        if picked is not None and picked not in gn_hits \
                and (cause := _merge_refused(item, picked, type_key, hits, made_ids, mem, owner, guard, text, content_id)) is not None:
            out.refusals.append((ident, picked))
            out.causes[(ident, picked)] = cause
            if (ident, picked) in confirmed:            # amendment 28, revision 2: the second look found the item's quote and said "same"
                restored = picked
            else:
                merge_refused, picked = picked, None    # amendment 28: the quote names no form of the picked object
        shape2 = hits[0] if picked is None and len(hits) == 1 and hits[0] not in strong_hits else None
        counted = False
        if shape2 is not None:
            # revision 4, shape 2: no pick taken and the one hit is an object reached through hint forms alone: asked (a fill's pair is
            # refused at once), never merged by the rule; listed once when shape 1 already listed the same pair
            kind = cause or ("name_ungrounded" if shape2 in withdrawn else "form_weak" if shape2 in weak_withdrawn else "alias_hint")     # a shape-1 pick keeps its cause
            if (ident, shape2) not in out.refusals:
                out.refusals.append((ident, shape2))
            out.causes.setdefault((ident, shape2), kind)
            if (ident, shape2) in confirmed:
                decision = Decision(ident, "enriched", "second_look", shape2, restored=shape2, cause=kind)
                out.by_second_look += 1
            else:
                decision = Decision(ident, "unsure", "none", str(uuid.uuid7()),
                                    list(dict.fromkeys([refused_pick, shape2] if refused_pick is not None else [shape2])), shape2,
                                    cause=kind)
            out.merges_unquoted += 1
            out.merges_hint_only += kind == "alias_hint"
            out.form_weak += kind == "form_weak"
            counted = True
        else:
            decision = _one(item, ident, type_key, hits, picked, mem, shown, merge_refused or refused_pick)
        if restored is not None:
            decision.restored = restored
            decision.cause = cause
            out.merges_unquoted += 1
            out.merges_hint_only += cause == "alias_hint"
            out.form_weak += cause == "form_weak"
            if decision.layer == "model":
                decision.layer = "second_look"
                out.by_second_look += 1
        if merge_refused is not None and not counted:
            decision.merge_refused = merge_refused
            decision.cause = cause
            out.merges_unquoted += 1
            out.merges_hint_only += cause == "alias_hint"
            out.form_weak += cause == "form_weak"
            if decision.decision == "enriched" and not any(d.object_id == decision.object_id and merge_refused in d.pairs
                                                           for d in out.decisions.values()):
                decision.pairs = [merge_refused]        # the object this run made, unless an earlier item already made the pair
        if guarded and decision.decision in ("new", "unsure"):
            decision = Decision(ident, "unsure", "owner_guard", decision.object_id,
                                list(dict.fromkeys([owner.object_id, *decision.pairs])), decision.merge_refused, cause=decision.cause)
            out.owner_guard += 1
        if counted_ungrounded:
            decision.key_ungrounded = True
            out.key_ungrounded += 1
        if decision.decision == "enriched" and decision.object_id in gn_hits and decision.layer in ("rule", "model"):
            decision.layer = "given_name"
            out.by_given_name += 1
        if gn_refused is not None:
            decision.given_refused = gn_refused
            out.given_name_refused += 1
        if decision.decision == "enriched" and decision.object_id in mem.objs:      # SPEC-074 Amendment 6: `retyped`, or held by an undo
            known = mem.objs[decision.object_id]
            decision = retype.settle(decision, mem.registry, type_key, known["type"], mem.retypes.get(decision.object_id),
                                     decision.object_id == mem.owner_id)
            if decision.decision == "retyped":
                mem.retype(decision.object_id, type_key, (known["type"], type_key, False))
        if decision.decision in ("enriched", "retyped") and decision.object_id in mem.objs:
            pass
        else:
            made = decision.object_id
            mem.add_object(type_key, item["name"], made)
            made_ids.add(made)
        out.decisions[ident] = decision
        fresh.append(item)
        _count(out, decision.decision)
    taken: dict = {}
    folded = unicodedata.normalize("NFC", beside(text)).casefold() if text is not None else None
    for item in fresh:
        ident, d = ikey(item), out.decisions[ikey(item)]
        if d.decision in ("new", "unsure"):
            refused: list = []
            allowed, kept = _alias_plan(mem, item, d, taken, refused, folded)
            out.alias_forms[ident], out.kept[ident] = allowed, kept
            out.aliases_kept += len(kept)
            _note_refused(out, ident, refused)
            for form in allowed:
                mem.add_alias(d.object_id, form)
        elif d.decision in ("enriched", "retyped"):
            out.alias_forms[ident] = []
            refused = _refused_forms(mem, item, d.object_id)
            _note_refused(out, ident, refused)
            shut = {f["form"] for f in refused}
            joined = []
            if d.layer == "given_name" and item["name"] not in shut and normalise(item["name"]) \
                    and not mem.has_form(d.object_id, item["name"]):
                joined = [item["name"]]                   # SPEC-069 amendment 38: the joined form becomes K's alias, the fill's too (R5-1 S-6)
                out.alias_forms[ident] = joined
                mem.add_alias(d.object_id, item["name"])
            out.aliases_not_added += sum(1 for form in dict.fromkeys([item["name"], *item.get("aliases", [])])
                                         if normalise(form) and form not in shut and form not in joined
                                         and not mem.has_form(d.object_id, form))
    return out


def _pick_has_key(item, picked: str, mem: MemIndex) -> bool:
    """Whether the item's name has a key of the picked object's strong forms (amendment 29's `key_ungrounded`)."""
    return picked in mem.objs and mergeguard.has_key_of(item["name"], mem.strong_forms(picked))


def _merge_refused(item, picked: str, type_key: str, hits: list, made_ids: set, mem: MemIndex, owner, guard,
                   text: str | None = None, content_id: str | None = None) -> str | None:
    """Amendment 28 for a backfill's pick that would be taken: the owner's pick admitted by name, a pick of another type and a pick
    that a rule hit on another known object contradicts are not judged; a hit on an object this run made does not count. Returns None when
    the pick passes, else the cause (revision 4): the predicate runs over the object's strong forms; `alias_hint` when it would pass over
    all its forms, `merge_unquoted` otherwise."""
    obj = mem.objs.get(picked)
    if obj is None or not mem.joins(picked, type_key):
        return None
    if owner is not None and picked == owner.object_id and guard.meets(item["name"]):
        return None
    if any(h != picked and h not in made_ids for h in hits):
        return None
    quote = quotes.check_texts(item)                   # amendment 39
    if not mergeguard.refuses(item["name"], quote, mem.strong_forms(picked), text=text):
        evidence = mergeguard.evidence(item["name"], quote, mem.strong_forms(picked), text=text)     # amendment 29, revision 2
        if (evidence and content_id and scriptguard.is_person(mem.registry, type_key) and mergeguard.one_word(item["name"])
                and obj.get("content") != content_id and not matching.full_name_in_item(mem.strong_forms(picked), item)):
            return "form_weak"
        if evidence and all(_weak_form(f, picked, type_key, mem, made_ids, content_id) for f in evidence):
            return "form_weak"
        return None
    return "merge_unquoted" if mergeguard.refuses(item["name"], quote, [f[0] for f in obj["forms"]], text=text) else "alias_hint"


def _weak_form(form: str, object_id: str, item_type: str, mem: MemIndex, made_ids, content_id: str | None = None) -> bool:
    """Amendment 29, revision 2: one word, and that word matches a word of a stored form of another known object of a compatible type (the
    objects this run made are not counted). Amendment 33: or the form is not anchored in a fuller strong form of its object, the object being no
    object made by a run of `content_id` (reading B-1)."""
    shares = getattr(mem, "shares", None)
    if shares is None or not mergeguard.one_word(form):
        return False
    if shares(form, object_id, item_type, mem.registry, made_ids):
        return True
    obj = mem.objs.get(object_id)
    if obj is None:
        return False
    if content_id is not None and obj.get("content") == content_id:
        return False
    return (bool(content_id and scriptguard.is_person(mem.registry, item_type))
            or not mergeguard.anchored(form, mem.strong_forms(object_id)))


def _weak_hit(item, object_id: str, type_key: str, mem: MemIndex, made_ids, content_id: str | None = None) -> bool:
    """A strong rule hit is weak when every strong form of the object whose key the item's name has is weak."""
    keyed = [f for f in mem.strong_forms(object_id) if mergeguard.has_key_of(item["name"], [f])]
    return all(_weak_form(f, object_id, type_key, mem, made_ids, content_id) for f in keyed)


def _count(out: Outcome, decision: str) -> None:
    if decision in ("new", "unsure", "enriched", "retyped"):
        setattr(out, decision, getattr(out, decision) + 1)


def _note_refused(out: Outcome, ident: str, refused: list) -> None:
    if refused:
        out.refused[ident] = refused
        out.aliases_script_refused += len(refused)


def _judge(mem: MemIndex, type_key: str, object_id: str):
    """`(name, forms)` of the Person the guard judges forms against when the object is one (subtypes included), else None."""
    obj = mem.objs.get(object_id)
    if obj is None or not scriptguard.is_person(mem.registry, type_key):
        return None
    return obj["name"], [f[0] for f in obj["forms"]]


def _refused_forms(mem: MemIndex, item, object_id: str) -> list:
    """The forms of an item that enriches an existing object which the cross-script guard refuses (none is added to such an object, but
    the draft keeps the refused ones, as a staged run does)."""
    obj = mem.objs.get(object_id)
    judged = _judge(mem, item["type"], object_id) or (_judge(mem, obj["type"], object_id) if obj else None)
    if judged is None:
        return []
    return [{"form": f, "reason": scriptguard.REASON} for f in dict.fromkeys([item["name"], *item.get("aliases", [])])
            if normalise(f) and not mem.has_form(object_id, f) and not scriptguard.passes(f, *judged)]


def _one(item, ident, type_key, hits, picked, mem: MemIndex, shown, refused_pick=None) -> Decision:
    def made(pairs):
        return Decision(ident, "unsure", "none", str(uuid.uuid7()), list(dict.fromkeys(pairs)))
    if picked is not None:
        known_type = mem.type_of(picked)
        if known_type is None or not mem.joins(picked, type_key):
            return made([picked, *hits])
        if all(h == picked for h in hits):
            return Decision(ident, "enriched", "model", picked)
        return made([picked, *hits])
    if len(hits) == 1:
        return Decision(ident, "enriched", "rule", hits[0])
    if refused_pick is not None:           # as if `new`: not one rule hit, so unsure, with a pair to the refused pick and to each hit
        return made([refused_pick, *hits])
    if len(hits) >= 2:
        return made(hits)
    cut = mem.stem_matches(type_key, item["name"], exclude=shown)[:MAX_PAIRS]
    if not cut:
        cut = mem.near(type_key, item["name"], exclude=shown)[:MAX_PAIRS]
    if cut:
        return made(cut)
    return Decision(ident, "new", "none", str(uuid.uuid7()))


def _claim_keys(taken: dict, form: str, owner: str) -> None:
    for key in keys_of(form):
        if key:
            taken.setdefault(key, owner)


def _alias_plan(mem: MemIndex, item, decision, taken: dict, refused: list | None = None, folded: str | None = None) -> tuple:
    """`folded` is the note's folded text when it is known: a form the note does not write is not added (SPEC-326 B1), as in a note run."""
    own = decision.object_id
    _claim_keys(taken, item["name"], own)
    allowed, kept = [], []
    person = scriptguard.is_person(mem.registry, item["type"])
    for form in dict.fromkeys(item.get("aliases", [])):
        if normalise(form) == normalise(item["name"]):
            continue
        if folded is not None and not alias_in_note(form, folded):
            continue
        if person and not scriptguard.passes(form, item["name"], [item["name"]]):
            if refused is not None:
                refused.append({"form": form, "reason": scriptguard.REASON})
            continue
        n, latin = keys_of(form)
        held = {taken.get(n), taken.get(latin)} - {None, own}
        if held or mem.form_taken(form, exclude=own):
            kept.append(form)
        else:
            allowed.append(form)
            _claim_keys(taken, form, own)
    return allowed, kept
