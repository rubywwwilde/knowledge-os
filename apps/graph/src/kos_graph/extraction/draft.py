"""The draft (`draft_version: 2`, SPEC-069): the answer's schema check with its refusal codes, the stored draft, the export.

The answer (the model's or an injected one) is one JSON object `{"items": [...]}`. The check refuses the whole answer with
one reason. Its checks run in the order the reasons are listed, each over the whole answer, so the first reason is the first
of the list that finds anything. Code stores the registry key of a type, class and member; what the answer wrote is kept
beside it (`type_as_given`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from kos_graph.extraction import givenname, scriptguard
from kos_graph.extraction.normalize import normalise
from kos_graph.extraction.registry_view import RESERVED_OBJECT_TYPES as CODE_OBJECT_TYPES
from kos_graph.inbox.keys import builtin_of, proposal_keys, same_keys
from kos_graph.registry import STAGED_CODE_TYPES

DRAFT_VERSION = 2
DRAFT_VERSION_STAGED = 3
MAX_ITEMS = 300
MAX_QUOTE = 400
M_REC = "M-REC"
OWNER_LABEL = "K-0000"
ID_FORM = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
LABEL_FORM = re.compile(r"^K-\d{4}$")
DATE_KINDS = ("starts", "ends", "holds_at")

REQUIRED = {
    "object": ("id", "kind", "type", "name", "aliases", "match", "quote"),
    "link": ("id", "kind", "type", "from", "to", "quote"),
    "value": ("id", "kind", "about", "class", "value", "quote"),
    "date": ("id", "kind", "about", "as_written", "date_kind", "quote"),
    "type_proposal": ("id", "kind", "parent", "name", "definition", "quote"),
}
# SPEC-326 B4/B5: the model's own reading of a link, value or date item, asked in the same extraction call. A field of the wrong shape is
# dropped, never a reason to refuse the answer (DEC-432: doubtful content is kept and marked, not deleted).
# SPEC-326 A2: `modality` is the stance (who holds the item, and how firmly), `aspect` whether the act lies ahead or is done. An old-style
# `planned` or `completed` in `modality` is read as that aspect with the stance `asserted`.
STANCES = ("asserted", "reported", "proposed", "decided", "hypothesis", "uncertain", "conditional", "negated")
ASPECTS = ("planned", "completed")
MODALITIES = (*STANCES, *ASPECTS)
STANCE_FIRST = ("negated", "conditional", "hypothesis", "uncertain", "reported", "proposed")      # these beat the aspect
EXTRAS = {"link": ("modality", "aspect", "speaker", "doer_text", "context_quote"),
          "value": ("modality", "aspect", "speaker", "reading", "change", "previous_as_written"),
          "date": ("modality", "aspect", "speaker", "reading", "change", "previous_as_written")}


def derived_modality(item: dict):
    """SPEC-326 A2: the one modality the evidence, the fact and the scorer read: the stance when it is negated, conditional, hypothesis,
    uncertain, reported or proposed; else the aspect when one is given; else the stance (decided or asserted). None for an item that
    has neither (a code claim, or a field the model gave with a value outside its set)."""
    stance, aspect = item.get("modality"), item.get("aspect")
    if stance in STANCE_FIRST:
        return stance
    return aspect or stance
OPTIONAL = {"object": ("candidate", "given"), "link": ("candidate", *EXTRAS["link"]), "value": EXTRAS["value"],
            "date": EXTRAS["date"]}     # `given`: SPEC-069 amendment 38


def clear_empty(item: dict, *names: str) -> None:
    """An optional field sent as null or blank says nothing: it is read as absent (SPEC-326 A3), never a reason to refuse the answer."""
    for name in names:
        value = item.get(name)
        if name in item and (value is None or isinstance(value, str) and not value.strip()):
            del item[name]


def clean_extras(item: dict) -> None:
    """Drops each SPEC-326 extra field whose value has the wrong shape; the item stays. An absent `modality` reads as `asserted` (A3); a
    value outside its set is dropped and not defaulted; an old-style `planned` or `completed` becomes the aspect (A2)."""
    absent = item.get("kind") in EXTRAS and item.get("modality", None) is None          # absent, or an explicit null: both read as the default
    for name in EXTRAS.get(item.get("kind"), ()):
        if name not in item:
            continue
        value = item[name]
        if name == "modality":
            ok = value in MODALITIES
        elif name == "aspect":
            ok = value in ASPECTS
        elif name == "change":
            ok = value == "moved"
        elif name == "reading":
            ok = (isinstance(value, dict) and set(value) <= {"year", "month", "day"}
                  and all(v is None or (isinstance(v, int) and not isinstance(v, bool)) for v in value.values()))
        else:
            ok = value is None or _is_text(value)
        if not ok or (value is None and name != "speaker"):
            del item[name]
        elif isinstance(value, str) and not value.strip():
            del item[name]
    if item.get("modality") in ASPECTS:
        item.setdefault("aspect", item["modality"])
        item["modality"] = "asserted"
    elif absent:
        item["modality"] = "asserted"
REASONS = ("not_json", "not_an_object", "items_missing", "unknown_kind", "field_missing", "field_unknown", "field_type",
           "id_invalid", "id_repeated", "unknown_type", "unknown_class", "unknown_member", "unknown_reference",
           "quote_too_long", "too_many_items", "answer_truncated")


GIVEN_MAX = 80          # SPEC-069 amendment 37: the refused value as sent, cut with no mark
ALLOWED_MAX = 40        # and the field's closed list as the pass's request shows it, cut to 40 values
DATE_KIND_NAMES = ("starts", "ends", "holds at")


def _given_text(value) -> str:
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(value)
    return text[:GIVEN_MAX]


class AnswerRejected(Exception):
    """A refused answer: the reason, the JSON path, and (SPEC-069 amendment 37) the value as sent and the field's closed list. The log
    carries only the reason; `given` and `allowed` go into the retry's message and the Harness remark."""

    def __init__(self, reason: str, where: str = "", given=None, allowed=()):
        super().__init__(reason)
        self.reason = reason
        self.where = where
        self.given = None if given is None else _given_text(given)
        self.allowed = tuple(str(a) for a in allowed)[:ALLOWED_MAX]


@dataclass
class Context:
    view: object                       # registry_view.ModelView
    labels: frozenset                  # the candidate labels of this run, `K-0000` included
    has_meeting: bool                  # the note records a meeting: `M-REC` exists


def ikey(item: dict) -> str:
    """An item's identity inside a draft: the stored ID of a staged run's item (SPEC-074), else its `id`."""
    return item.get("key", item["id"])


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def parse(answer) -> dict:
    """The answer as a dictionary; `not_json` or `not_an_object` otherwise."""
    if isinstance(answer, (bytes, bytearray)):
        try:
            answer = bytes(answer).decode("utf-8")
        except UnicodeDecodeError:
            raise AnswerRejected("not_json") from None
    if isinstance(answer, str):
        try:
            answer = json.loads(answer)
        except ValueError:
            raise AnswerRejected("not_json") from None
    if not isinstance(answer, dict):
        raise AnswerRejected("not_an_object")
    return answer


def validate(answer, ctx: Context) -> dict:
    """The checked answer with `type`, `class`, `parent` and member keys resolved, or raises `AnswerRejected(reason)`."""
    data = parse(answer)
    if "items" not in data:
        raise AnswerRejected("items_missing")
    items = data["items"]
    if not isinstance(items, list):
        raise AnswerRejected("field_type", "items")
    if set(data) - {"items"}:
        raise AnswerRejected("field_unknown", "answer")
    out = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise AnswerRejected("field_type", f"items[{i}]")
        out.append(dict(item))
    for i, item in enumerate(out):
        if item.get("kind") not in REQUIRED:
            raise AnswerRejected("unknown_kind", f"items[{i}]")
    for i, item in enumerate(out):
        for name in REQUIRED[item["kind"]]:
            if name not in item:
                raise AnswerRejected("field_missing", f"items[{i}].{name}")
    for i, item in enumerate(out):
        allowed = set(REQUIRED[item["kind"]]) | set(OPTIONAL.get(item["kind"], ()))
        extra = sorted(set(item) - allowed)
        if extra:
            raise AnswerRejected("field_unknown", f"items[{i}].{extra[0]}")
    for i, item in enumerate(out):
        _check_types(i, item)
    for i, item in enumerate(out):
        ident = item["id"]
        if not ID_FORM.match(ident) or ident.startswith(("K-", "M-")):
            raise AnswerRejected("id_invalid", f"items[{i}].id")
    seen = set()
    for i, item in enumerate(out):
        if item["id"] in seen:
            raise AnswerRejected("id_repeated", f"items[{i}].id")
        seen.add(item["id"])
    _resolve(out, ctx)
    _references(out, ctx)
    for i, item in enumerate(out):
        if len(item["quote"]) > MAX_QUOTE:
            raise AnswerRejected("quote_too_long", f"items[{i}].quote")
    if len(out) > MAX_ITEMS:
        raise AnswerRejected("too_many_items")
    return {"items": out}


def _check_types(i: int, item: dict) -> None:
    kind = item["kind"]
    for name in REQUIRED[kind]:
        if name == "aliases":
            if not isinstance(item[name], list) or not all(_is_text(a) for a in item[name]):
                raise AnswerRejected("field_type", f"items[{i}].{name}", item[name])
        elif not _is_text(item[name]):
            raise AnswerRejected("field_type", f"items[{i}].{name}", item[name])
    clear_empty(item, "given", "candidate")
    if "given" in item and not _is_text(item["given"]):
        raise AnswerRejected("field_type", f"items[{i}].given", item["given"])
    if "candidate" in item and not _is_text(item["candidate"]):
        raise AnswerRejected("field_type", f"items[{i}].candidate")
    clean_extras(item)
    if kind == "date":
        key = "_".join(item["date_kind"].casefold().replace("-", " ").split())
        if key not in DATE_KINDS:                 # the prompt writes "holds at"; code keeps the key `holds_at`
            raise AnswerRejected("field_type", f"items[{i}].date_kind", item["date_kind"], DATE_KIND_NAMES)
        if key != item["date_kind"]:
            item["date_kind_as_given"], item["date_kind"] = item["date_kind"], key


def _resolve(items: list, ctx: Context) -> None:
    view = ctx.view
    for i, item in enumerate(items):
        kind = item["kind"]
        if kind == "object":
            key = view.resolve_object_type(item["type"])
            if key is None:
                raise AnswerRejected("unknown_type", f"items[{i}].type")
            item["type_as_given"], item["type"] = item["type"], key
            givenname.check_given(item, scriptguard.is_person(view.registry, key))      # amendment 38
        elif kind == "link":
            key = view.resolve_link_type(item["type"])
            if key is None:
                raise AnswerRejected("unknown_type", f"items[{i}].type")
            item["type_as_given"], item["type"] = item["type"], key
        elif kind == "type_proposal":
            key = view.resolve_object_type(item["parent"])
            parent_kind = "object"
            if key is None:
                key, parent_kind = view.resolve_link_type(item["parent"]), "link"
            if key is None:
                raise AnswerRejected("unknown_type", f"items[{i}].parent")
            item["parent_as_given"], item["parent"], item["parent_kind"] = item["parent"], key, parent_kind
    for i, item in enumerate(items):
        if item["kind"] != "value":
            continue
        key = view.resolve_value_class(item["class"])
        if key is None:
            raise AnswerRejected("unknown_class", f"items[{i}].class", item["class"], class_names(view))
        item["class_as_given"], item["class"] = item["class"], key
    for i, item in enumerate(items):
        if item["kind"] != "value" or not view.members_of(item["class"]):
            continue
        member = view.resolve_member(item["class"], item["value"])
        if member is None:
            raise AnswerRejected("unknown_member", f"items[{i}].value", item["value"], member_names(view, item["class"]))
        item["member"] = member


def _references(items: list, ctx: Context) -> None:
    kinds = {item["id"]: item["kind"] for item in items}

    def given(ref: str) -> bool:
        return ref in ctx.labels or (ref == M_REC and ctx.has_meeting)

    def of(ref: str, allowed: tuple) -> bool:
        return kinds.get(ref) in allowed or given(ref)

    for i, item in enumerate(items):
        kind = item["kind"]
        bad = None
        if kind == "object":
            if not (item["match"] == "new" or given(item["match"])):
                bad = "match"
        elif kind == "link":
            for name in ("from", "to"):
                if not of(item[name], ("object",)):
                    bad = name
                    break
        elif kind == "value":
            if not of(item["about"], ("object",)):
                bad = "about"
        elif kind == "date":
            if not of(item["about"], ("object", "link", "value")):
                bad = "about"
        if bad is None and item.get("candidate") is not None and kinds.get(item["candidate"]) != "type_proposal":
            bad = "candidate"
        if bad:
            raise AnswerRejected("unknown_reference", f"items[{i}].{bad}")




# ---- SPEC-074: the schema check of one pass of a staged run ------------------------------------------------------------

C_NOTE = "C-NOTE"
ID_PREFIXES = ("K-", "M-", "C-")
STAGE_LEVELS = {"roots": "root", "subtypes": "subtype", "links": "link"}
STAGE_REQUIRED = {
    "roots": {"object": REQUIRED["object"], "type_proposal": ("id", "kind", "level", "name", "definition", "quote")},
    "subtypes": {"subtype": ("id", "kind", "object", "type"),
                 "type_proposal": ("id", "kind", "level", "parent", "name", "definition", "quote")},
    "links": {"link": REQUIRED["link"], "value": REQUIRED["value"], "date": REQUIRED["date"],
              "type_proposal": ("id", "kind", "level", "name", "definition", "quote")},
    "backfill": {"object": REQUIRED["object"], "link": REQUIRED["link"], "date": REQUIRED["date"]},
}
def stage_optional(stage: str, kind: str) -> tuple:
    """The optional fields of a pass's item: a roots pass's object may carry `given` (SPEC-069 amendment 38); the backfill makes no
    persons and its prompt does not ask it."""
    if stage == "roots" and kind == "object":
        return ("given",)
    return EXTRAS.get(kind, ()) if stage in ("links", "backfill") else ()


STAGE_REASONS = REASONS + ("level_invalid", "parent_invalid", "subtype_repeated")
WHOLE_ANSWER_WHERE = ("answer", "items", "")      # a refusal about the answer itself reads `$` in the retry hint (SPEC-074 step 9)


@dataclass
class StageContext:
    """What one pass's schema check needs. `labels` are the labels listed to the pass (candidates, the roots items of the links
    pass, `C-NOTE`); `objects` are the object ids a subtypes pass lists, in listing order."""
    stage: str
    view: object                               # registry_view.ModelView
    labels: frozenset
    has_meeting: bool
    root: str | None = None                    # a subtypes pass: the root's key
    objects: tuple = ()
    forms: dict = field(default_factory=dict)  # inbox.read.form_index of the pass's level
    merged: list = field(default_factory=list)  # inbox.read.merged_type_forms: `(keys, registry key, inverse)` of entries merged into a registry type
    names: dict = field(default_factory=dict)   # normalised name -> [label of each distinct listed object with it] (`name_index`)


def name_index(rows) -> dict:
    """`{normalised name: [label of each distinct object with that name]}` from `(label, name, same_as label or None)` rows of the
    objects a pass lists. Objects are counted after `same as` is resolved: a roots item shown `| same as <label>` and that label are
    one object, and a name that reaches it resolves to the item's own label (SPEC-074 step 9, References by name)."""
    preferred: dict = {}
    for label, _name, same in rows:
        if same:
            preferred.setdefault(same, label)
    for label, _name, same in rows:
        if not same:
            preferred.setdefault(label, label)
    out: dict = {}
    for label, name, same in rows:
        n = normalise(name or "")
        if not n:
            continue
        found = out.setdefault(n, [])
        if preferred[same or label] not in found:
            found.append(preferred[same or label])
    return out


def _existing_type(ctx: StageContext, proposal: dict) -> str | None:
    """The registry type (an object type, a link class) whose name or an alias has one of the proposal's keys."""
    reg = ctx.view.registry
    keys = proposal_keys(proposal["name"])
    level = proposal["level"]
    if level == "link":
        pool = ctx.view.link_types()
    elif level == "subtype":
        pool = [reg.object_types[k] for k in reg.staged_subtree(ctx.root)]
    else:
        pool = ctx.view.object_types()
    for t in pool:
        if any(same_keys(keys, proposal_keys(form)) for form in (t.name, *t.aliases)):
            return t.key
    allowed = {t.key for t in pool}
    for form_keys, key, inverse in ctx.merged:    # a form of an entry merged into a registry type
        if key in allowed and same_keys(keys, form_keys):
            if inverse:                           # merged with `--inverse` (SPEC-074 Amendment 4): the link's endpoints are swapped
                proposal["inverse"] = True
            return key
    return None


def validate_stage(answer, ctx: StageContext) -> dict:
    """The checked answer of one pass with every type, class, parent and member resolved, or raises `AnswerRejected(reason)`.
    A `type_proposal` whose keys equal a registry type's name or alias gets `existing` (that type's key)."""
    data = parse(answer)
    if "items" not in data:
        raise AnswerRejected("items_missing")
    items = data["items"]
    if not isinstance(items, list):
        raise AnswerRejected("field_type", "items")
    if set(data) - {"items"}:
        raise AnswerRejected("field_unknown", "answer")
    kinds = STAGE_REQUIRED[ctx.stage]
    out = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise AnswerRejected("field_type", f"items[{i}]")
        out.append(dict(item))
    for i, item in enumerate(out):
        if item.get("kind") not in kinds:
            raise AnswerRejected("unknown_kind", f"items[{i}]", item.get("kind"), tuple(kinds))
    for i, item in enumerate(out):
        for name in kinds[item["kind"]]:
            if name not in item:
                raise AnswerRejected("field_missing", f"items[{i}].{name}")
    for i, item in enumerate(out):
        extra = sorted(set(item) - set(kinds[item["kind"]]) - set(stage_optional(ctx.stage, item["kind"])))
        if extra:
            raise AnswerRejected("field_unknown", f"items[{i}].{extra[0]}")
    for i, item in enumerate(out):
        _check_stage_types(i, item, kinds)
    for i, item in enumerate(out):
        if item["kind"] == "type_proposal":
            if item["level"] != STAGE_LEVELS[ctx.stage]:
                raise AnswerRejected("level_invalid", f"items[{i}].level", item["level"], (STAGE_LEVELS[ctx.stage],))
            if ctx.stage == "subtypes":
                parent = ctx.view.registry.object_types.get(ctx.root)
                if parent is None or _fold_key(item["parent"]) not in {_fold_key(ctx.root), _fold_key(parent.name),
                                                                       *(_fold_key(a) for a in parent.aliases)}:
                    raise AnswerRejected("parent_invalid", f"items[{i}].parent")
                item["parent_as_given"], item["parent"] = item["parent"], ctx.root
    listed = set(ctx.labels) | set(ctx.objects)
    for i, item in enumerate(out):
        ident = item["id"]
        if not ID_FORM.match(ident) or ident.startswith(ID_PREFIXES):
            raise AnswerRejected("id_invalid", f"items[{i}].id")
    seen = set()
    for i, item in enumerate(out):
        if item["id"] in seen or item["id"] in listed:
            raise AnswerRejected("id_repeated", f"items[{i}].id")
        seen.add(item["id"])
    proposals = {item["id"]: item for item in out if item["kind"] == "type_proposal"}
    for proposal in proposals.values():
        built = builtin_of(proposal["name"]) if proposal["level"] in ("root", "subtype") else None
        if built is not None:       # SPEC-101 Amendment (a), A5: before the registry's types and the merged entries' forms
            proposal["builtin"], proposal["existing"] = built, None
        else:
            proposal["existing"] = _existing_type(ctx, proposal)
    _resolve_stage(out, ctx, proposals)
    _references_stage(out, ctx)
    _subtype_counts(out, ctx)
    for i, item in enumerate(out):
        if len(item.get("quote", "")) > MAX_QUOTE:
            raise AnswerRejected("quote_too_long", f"items[{i}].quote")
    if len(out) > MAX_ITEMS:
        raise AnswerRejected("too_many_items")
    return {"items": out}


def _fold_key(text: str) -> str:
    return " ".join(str(text).casefold().split())


def _check_stage_types(i: int, item: dict, kinds: dict) -> None:
    for name in kinds[item["kind"]]:
        if name == "aliases":
            if not isinstance(item[name], list) or not all(_is_text(a) for a in item[name]):
                raise AnswerRejected("field_type", f"items[{i}].{name}", item[name])
        elif not _is_text(item[name]):
            raise AnswerRejected("field_type", f"items[{i}].{name}", item[name])
    clear_empty(item, "given")
    if "given" in item and not _is_text(item["given"]):
        raise AnswerRejected("field_type", f"items[{i}].given", item["given"])
    clean_extras(item)
    if item["kind"] == "date":
        key = "_".join(item["date_kind"].casefold().replace("-", " ").split())
        if key not in DATE_KINDS:
            raise AnswerRejected("field_type", f"items[{i}].date_kind", item["date_kind"], DATE_KIND_NAMES)
        if key != item["date_kind"]:
            item["date_kind_as_given"], item["date_kind"] = item["date_kind"], key


def _typed_by(ctx: StageContext, text: str, proposals: dict, pool_match) -> tuple:
    """How a `type` text names a type: `("type", key)`, `("proposal", proposal item)`, `("entry", entry ID)` or None, after the
    registry's own types (`pool_match`)."""
    key = pool_match(text)
    if key is not None:
        return "type", key
    if text in proposals and not proposals[text].get("builtin"):       # a proposal that got `builtin` counts as not resolved
        return "proposal", proposals[text]
    found = ctx.forms.get(normalise(text))
    if found is not None:
        return found
    return None


TYPE_FORM = re.compile(r"^\s*(.+?)\s*\(\s*(.+?)\s*\)\s*$")     # `<X> (<Y>)`: the model may write a type so from habit (SPEC-074 Amendment 2)


def _builtin_text(text: str, proposals: dict) -> str | None:
    """The built-in type a whole `type` text names: it meets one, or it is the `id` of a proposal that got `builtin` (A5, checked last)."""
    if text in proposals and proposals[text].get("builtin"):
        return proposals[text]["builtin"]
    return builtin_of(text)


def _named_proposal(text: str, proposals: dict, level: str) -> dict | None:
    """SPEC-104 C11: the one proposal of the answer, of `level` and not built-in, whose name has the keys of a `type` text under the
    inbox's key rules; None when none or, nothing being guessed, when two or more do (C11.2). It runs after every other resolution,
    the built-in check included, so a text that names a built-in type never attaches to a proposal (reading note N-86)."""
    keys = proposal_keys(text)
    found = [p for p in proposals.values()
             if p["level"] == level and not p.get("builtin") and same_keys(keys, proposal_keys(p["name"]))]
    return found[0] if len(found) == 1 else None


def _drop(item: dict, reason: str) -> None:
    """An item left out of the answer's taking, kept in the draft with its reason (SPEC-074 step 9); it is listed to no later pass."""
    item["dropped"] = reason


def _resolve_stage(items: list, ctx: StageContext, proposals: dict) -> None:
    view, reg = ctx.view, ctx.view.registry
    for i, item in enumerate(items):
        kind = item["kind"]
        where = f"items[{i}].type"
        try:
            if ctx.stage in ("roots", "backfill") and kind == "object":
                _resolve_root_type(item, ctx, proposals, where)
                givenname.check_given(item, item.get("type") is not None and scriptguard.is_person(reg, item["type"]))     # amendment 38
            elif ctx.stage == "subtypes" and kind == "subtype":
                subtree = reg.staged_subtree(ctx.root)
                item["type_as_given"] = item["type"]
                by = None
                for text in _type_texts(item["type"]):
                    by = _typed_by(ctx, text, proposals, lambda t: ModelViewMatch.pick(view, subtree, t))
                    if by is not None:
                        break
                if by is None:                      # SPEC-101 Amendment (a), A5: the built-in check comes last, on the whole text
                    built = _builtin_text(item["type"], proposals)
                    if built is not None:
                        item["builtin"] = built
                        _drop(item, "builtin")
                        continue
                if by is None:                      # SPEC-104 C11: the name of the answer's own subtype proposal, after the built-in check
                    named = _named_proposal(item["type"], proposals, "subtype")
                    by = ("proposal", named) if named is not None else None
                if by is None:
                    raise AnswerRejected("unknown_type", where)
                _apply_subtype(item, by, ctx, where)
            elif ctx.stage in ("links", "backfill") and kind == "link":
                by = _typed_by(ctx, item["type"], proposals, view.resolve_link_type)
                if by is None:                      # SPEC-104 C11: the name of the answer's own link proposal
                    named = _named_proposal(item["type"], proposals, "link")
                    by = ("proposal", named) if named is not None else None
                if by is None:
                    raise AnswerRejected("unknown_type", where)
                item["type_as_given"] = item["type"]
                _apply_link_type(item, by, ctx, where)
        except AnswerRejected as rejected:
            if rejected.reason != "unknown_type":
                raise
            _drop(item, "unknown_type")             # one item, not the answer (Amendment 2)
            # SPEC-069 amendment 37: the Harness remark names the values the field takes; the route takes the list off the item
            item["dropped_allowed"] = list(type_names(ctx, "link" if kind == "link" else "object")[:ALLOWED_MAX])
    for i, item in enumerate(items):
        if item["kind"] != "value":
            continue
        key = view.resolve_value_class(item["class"])
        if key is None:
            raise AnswerRejected("unknown_class", f"items[{i}].class", item["class"], class_names(view))
        item["class_as_given"], item["class"] = item["class"], key
    for i, item in enumerate(items):
        if item["kind"] != "value" or not view.members_of(item["class"]):
            continue
        member = view.resolve_member(item["class"], item["value"])
        if member is None:
            raise AnswerRejected("unknown_member", f"items[{i}].value", item["value"], member_names(view, item["class"]))
        item["member"] = member


def class_names(view) -> tuple:
    """The value classes a pass's request shows (SPEC-069 amendment 37's `allowed`)."""
    return tuple(c.name for c in view.value_classes())


def member_names(view, class_key: str) -> tuple:
    return tuple(m.name for m in view.members_of(class_key))


def type_names(ctx: "StageContext", kind: str) -> tuple:
    """The types a pass's request shows for an item's `type`: a roots or backfill pass's object types are its pass roots (a staged pass
    hides subtypes), a subtypes pass's the root's subtree, a link's the link types."""
    reg = ctx.view.registry
    if kind == "link":
        return tuple(c.name for c in ctx.view.link_types())
    if ctx.stage == "subtypes":
        return tuple(reg.object_types[k].name for k in reg.staged_subtree(ctx.root))
    return tuple(t.name for t in reg.pass_roots())


def _type_texts(text: str) -> list:
    """The texts a `type` may name, in order: `<Y>` then `<X>` of the form `<X> (<Y>)`, else the text itself."""
    found = TYPE_FORM.match(text)
    return [found.group(2), found.group(1)] if found else [text]


class ModelViewMatch:
    @staticmethod
    def pick(view, keys: list, text: str):
        return view._match([view.registry.object_types[k] for k in keys], text)


def _resolve_root_type(item: dict, ctx: StageContext, proposals: dict, where: str) -> None:
    """An object's `type`, in the order of SPEC-074 "8R": a pass root by key, name or alias; a hidden subtype (its pass root, with the
    subtype as a hint); `<X> (<Y>)` as `<Y>` else `<X>`; a type made by code; the `id` of a proposal of this answer; a form of an open
    entry of level `root`. Anything else is `unknown_type` for the item only."""
    text = item["type"]
    item["type_as_given"] = text
    if _resolve_pass_root(item, ctx, text):
        return
    found = TYPE_FORM.match(text)
    if found:
        for part in (found.group(2), found.group(1)):
            if _resolve_pass_root(item, ctx, part) or _resolve_other(item, ctx, proposals, part):
                return
    if _resolve_other(item, ctx, proposals, text):
        return
    built = _builtin_text(text, proposals)         # SPEC-101 Amendment (a), A5: last, on the whole text only
    if built is not None:
        item["type"], item["root"], item["reserved"], item["builtin"] = None, None, True, built
        if text in proposals:
            item["via_proposal"] = proposals[text]["id"]
        return
    named = _named_proposal(text, proposals, "root")     # SPEC-104 C11: the name of the answer's own root proposal, after the built-in check
    if named is not None:
        _as_proposal(item, named, reg=ctx.view.registry)
        return
    raise AnswerRejected("unknown_type", where)


def _resolve_pass_root(item: dict, ctx: StageContext, text: str) -> bool:
    view, reg = ctx.view, ctx.view.registry
    root = view._match(reg.pass_roots(), text)
    if root is not None:
        item["type"], item["root"] = root, root
        return True
    for r in reg.roots():                       # a hidden subtype by key, name or alias: its pass root, with the subtype as a hint
        sub = view._match(reg.hidden_subtypes(r.key), text)
        if sub is not None:
            item["type"], item["root"], item["hint"] = r.key, r.key, sub
            return True
    return False


def _resolve_other(item: dict, ctx: StageContext, proposals: dict, text: str) -> bool:
    view, reg = ctx.view, ctx.view.registry
    code = view.resolve_object_type(text)
    if code is not None and (code in CODE_OBJECT_TYPES or code in STAGED_CODE_TYPES):
        item["type"], item["root"], item["reserved"] = code, None, True
        return True
    if text in proposals:
        proposal = proposals[text]
        if proposal.get("builtin"):             # counts as not resolved here: the built-in check comes last
            return False
        _as_proposal(item, proposal, reg)
        return True
    found = ctx.forms.get(normalise(text))
    if found is not None and found[0] == "entry":
        item["type"], item["root"] = None, None
        item["instance"] = {"level": "root", "entry": found[1]}
        return True
    if found is not None:                       # merged into a registry type
        _as_registry_type(item, found[1], reg)
        return True
    return False


def _as_proposal(item: dict, proposal: dict, reg) -> None:
    """An object typed by a root proposal of its answer: typed so when the proposal resolved to a registry type, else its instance."""
    if proposal["existing"] is not None:
        _as_registry_type(item, proposal["existing"], reg)
        item["via_proposal"] = proposal["id"]
    else:
        item["type"], item["root"] = None, None
        item["instance"] = {"level": "root", "proposal": proposal["id"]}


def _as_registry_type(item: dict, key: str, reg) -> None:
    found = reg.pass_root_of(key)
    if found is None:                           # a type made by code
        item["type"], item["root"], item["reserved"] = key, None, True
    elif found[1] is None:
        item["type"], item["root"] = key, key
    else:
        item["type"], item["root"], item["hint"] = found[0], found[0], key


def _apply_subtype(item: dict, by: tuple, ctx: StageContext, where: str) -> None:
    kind, found = by
    if kind == "type":
        if found not in ctx.view.registry.staged_subtree(ctx.root):     # also a form merged into a type outside this root
            raise AnswerRejected("unknown_type", where)
        item["type"] = found
    elif kind == "proposal":
        if found["existing"] is not None:
            item["type"], item["via_proposal"] = found["existing"], found["id"]
        else:
            item["type"] = None
            item["instance"] = {"level": "subtype", "proposal": found["id"]}
    else:
        item["type"] = None
        item["instance"] = {"level": "subtype", "entry": found}


def _swap(item: dict) -> None:
    """A link typed by a form of an entry merged with `--inverse` (SPEC-074 Amendment 4): the registry class, the endpoints swapped, so
    the range check sees the link in the class's direction."""
    item["from"], item["to"] = item["to"], item["from"]
    item["inverse"] = True


def _apply_link_type(item: dict, by: tuple, ctx: StageContext, where: str) -> None:
    kind, found = by
    if kind in ("type", "itype"):
        if found not in ctx.view.registry.classes:
            raise AnswerRejected("unknown_type", where)
        item["type"] = found
        if kind == "itype":
            _swap(item)
    elif kind == "proposal":
        if found["existing"] is not None:
            item["type"], item["via_proposal"] = found["existing"], found["id"]
            if found.get("inverse"):
                _swap(item)
        else:
            item["type"] = None
            item["instance"] = {"level": "link", "proposal": found["id"]}
    else:
        item["type"] = None
        item["instance"] = {"level": "link", "entry": found}


def _references_stage(items: list, ctx: StageContext) -> None:
    """References of a pass's items (SPEC-074 step 9). A reference that is not a listed label nor an `id` of the answer but whose
    normalised form is the normalised name of exactly one listed object resolves to that object's label (`ref_by: name`, the value
    kept as given in `<field>_as_given`); one still unknown, or naming two or more objects, drops that item only (`unknown_reference`),
    and with it every `date` about it. An object's `match` that is no label is still refused."""
    kinds = {item["id"]: item["kind"] for item in items}

    def given(ref: str) -> bool:
        return ref in ctx.labels or (ref == M_REC and ctx.has_meeting)

    def of(ref: str, allowed: tuple) -> bool:
        return kinds.get(ref) in allowed or given(ref)

    def resolve(item: dict, name: str, ok) -> bool:
        if ok(item[name]):
            return True
        found = ctx.names.get(normalise(str(item[name])))
        if found is not None and len(found) == 1:
            item[name + "_as_given"], item[name], item["ref_by"] = item[name], found[0], "name"
            return True
        return False

    for i, item in enumerate(items):
        if item.get("dropped"):
            continue
        kind = item["kind"]
        if kind == "object":
            if not (item["match"] == "new" or given(item["match"])):
                raise AnswerRejected("unknown_reference", f"items[{i}].match")
        elif kind == "subtype":
            if not resolve(item, "object", lambda ref: ref in ctx.objects):
                _drop(item, "unknown_reference")
        elif kind == "link":
            endpoints = ("object",) if ctx.stage == "backfill" else ()
            if not all(resolve(item, name, lambda ref: of(ref, endpoints)) for name in ("from", "to")):
                _drop(item, "unknown_reference")
        elif kind == "value":
            if not resolve(item, "about", lambda ref: of(ref, ())):
                _drop(item, "unknown_reference")
    for item in items:                          # a date is about a link, a value or a label; one about a dropped item is dropped too
        if item["kind"] != "date" or item.get("dropped"):
            continue
        target = next((x for x in items if x["id"] == item["about"] and x["kind"] in ("link", "value")), None)
        if target is not None:
            if target.get("dropped"):
                _drop(item, target["dropped"])
        elif not resolve(item, "about", given):
            _drop(item, "unknown_reference")


def _subtype_counts(items: list, ctx: StageContext) -> None:
    """A second `subtype` item for one object is dropped (`subtype_repeated`); an object left without one keeps its pass root's type
    (decided by the caller: no refusal)."""
    if ctx.stage != "subtypes":
        return
    seen: set = set()
    for item in items:
        if item["kind"] != "subtype" or item.get("dropped"):
            continue
        if item["object"] in seen:
            _drop(item, "subtype_repeated")
        seen.add(item["object"])


def build_draft(*, run: str, extractor_version: str, registry_version: str, prompt_digest: str, content_id: str,
                note_content_id: str, epoch: int, eligible_sha256: str, reference: dict, labels: dict,
                recorded_meeting: dict | None, items: list, failures: list) -> dict:
    return {"draft_version": DRAFT_VERSION, "run": run, "extractor_version": extractor_version,
            "registry_version": registry_version, "prompt_digest": prompt_digest,
            "source": {"content_id": content_id, "note_content_id": note_content_id, "epoch": epoch,
                       "eligible_sha256": eligible_sha256},
            "reference": reference, "given": {"labels": dict(labels), "recorded_meeting": recorded_meeting},
            "items": items, "failures": failures}


def build_draft_staged(*, run: str, extractor_version: str, registry_version: str, registry_release: int, prompt_digest: str,
                       prompt_digests: dict, content_id: str, note_content_id: str, epoch: int, eligible_sha256: str,
                       reference: dict, labels: dict, recorded_meeting: dict | None, items: list, failures: list,
                       proposals: list, mode: str = "staged") -> dict:
    """The draft of a staged run (`draft_version: 3`, SPEC-074): SPEC-069's draft with the mode, the registry's release, each
    pass's prompt digest, `given.c_note`, the proposals (one row each: stored ID, entry, outcome, resolved type) and failures
    naming the pass; items carry their stored `key` and `stage`."""
    return {"draft_version": DRAFT_VERSION_STAGED, "mode": mode, "run": run, "extractor_version": extractor_version,
            "registry_version": registry_version, "registry_release": registry_release, "prompt_digest": prompt_digest,
            "prompt_digests": dict(prompt_digests),
            "source": {"content_id": content_id, "note_content_id": note_content_id, "epoch": epoch,
                       "eligible_sha256": eligible_sha256},
            "reference": reference, "given": {"labels": dict(labels), "recorded_meeting": recorded_meeting, "c_note": True},
            "proposals": proposals, "items": items, "failures": failures}


def canonical(draft: dict) -> str:
    return json.dumps(draft, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def export_v1(draft: dict, *, object_names: dict | None = None, link_names: dict | None = None, owner_id: str | None = None) -> dict:
    """The draft in the measurement's `draft_version: 1` shape: `value` items, `M-REC` references and objects whose quote was not found (never written) left out, candidate
    labels and our object IDs given as known IDs (the owner as `K-0000`), each object item with the ID it `resolved_to` and
    `merged_by`, types by the registry's names (`object_names`, `link_names`: key to name) and `holds at` for `holds_at`."""
    labels = dict(draft["given"]["labels"])

    def known(ref):
        found = labels.get(ref, ref)
        return OWNER_LABEL if owner_id and found == owner_id else found

    staged = draft.get("draft_version") == DRAFT_VERSION_STAGED
    keep, dropped = [], set()
    for item in draft["items"]:
        kind = item["kind"]
        refs = [item.get(n) for n in ("match", "from", "to", "about")]
        if kind == "value" or M_REC in refs or (kind == "object" and item.get("decision") in ("quote_not_found", "candidate")):
            dropped.add(ikey(item))
            continue
        if staged and (item.get("dropped") or kind in ("subtype", "type_proposal")
                       or (kind == "object" and (item.get("instance") or {}).get("level") == "root")
                       or (kind == "link" and item.get("range", "ok") != "ok")):
            dropped.add(ikey(item))        # a staged draft's export leaves these out, and the dates about what it left out
            continue
        keep.append(item)

    def ref(item, name):
        return item.get(name + "_key", item[name])
    out = []
    for item in keep:
        if item["kind"] == "date" and ref(item, "about") in dropped:
            continue
        if item["kind"] == "link" and (ref(item, "from") in dropped or ref(item, "to") in dropped):
            continue
        entry = {k: v for k, v in item.items() if k in ("id", "kind", "type", "name", "aliases", "match", "quote", "from",
                                                        "to", "about", "as_written", "date_kind", "parent", "definition",
                                                        "candidate", "quote_found", "unit", "byte_range", "modality", "aspect", "speaker", "doer_text", "context_quote",
                                                        "change", "previous_as_written", "reading")}
        for name in ("match", "from", "to", "about"):
            if name in entry:
                entry[name] = known(entry[name])
        if item["kind"] == "object":
            if item.get("object_id"):
                entry["object_id"] = item["object_id"]
                entry["resolved_to"] = known(item["object_id"])
            else:
                entry["resolved_to"] = entry["id"]
            entry["merged_by"] = "repeat" if item.get("decision") == "repeat" else (item.get("layer") if item.get("decision") in ("enriched", "retyped") else None)
            if object_names and entry["type"] in object_names:
                entry["type"] = object_names[entry["type"]]
        elif item["kind"] == "link" and link_names and entry["type"] in link_names:
            entry["type"] = link_names[entry["type"]]
        if item["kind"] == "date":
            entry["date_kind"] = entry["date_kind"].replace("_", " ")
        out.append(entry)
    return {"draft_version": 1, "run": draft["run"], "source": draft["source"], "items": out}
