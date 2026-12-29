"""The claim batch of a run, built by code from the stored draft (SPEC-069, step 13; SPEC-070's `kos-graph.claims/1`).

The module decides which objects are new and which are known and creates none: only SPEC-070's entry calls `create_object`.
The batch declares the objects (new ones and those whose Lake ID is still empty, with a stable `ref`; known ones that gain
aliases by `lake_id`) and the claims, one table row each: a link item, a value item, a date item, the `mentioned_in` of each
written object, the recorded meeting with its `records`, `date` and `participant_of`, and each unsure pair.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import datetime as dt
import re

from kos_graph import dates as dates_mod, log, retype
from kos_graph.extraction import normalize, quotes, reference as reference_mod
from kos_graph.extraction.draft import C_NOTE, M_REC, OWNER_LABEL, derived_modality, ikey
from kos_graph.extraction.registry_view import RESERVED_LINK_TYPES

FORMAT = "kos-graph.claims/1"
WRITTEN = ("enriched", "new", "unsure", "recorded_meeting", "retyped")       # SPEC-074 Amendment 6: `retyped` as `enriched`
MAX_NAME = 1000


@dataclass
class NoteFacts:
    file: str
    content_id: str
    note_epoch: int
    note_content_id: str
    references: object          # reference.References
    seeds: object               # note.Seeds
    records_meeting: bool
    meeting_object_id: str | None = None   # our object ID of the recorded meeting (known or new), when the note records one
    file_name: str | None = None           # the file's name as the app shows it, when the run read one (SPEC-069 amendment 35)
    file_mentions: list = field(default_factory=list)   # SPEC-103 E: `[(Lake ID of a file, (unit, byte range, text))]`, from `lake_file_mentions`


@dataclass
class Built:
    batch: dict
    stats: dict = field(default_factory=dict)
    alias_adds: list = field(default_factory=list)   # (object_id, [forms], hint) of known objects with a Lake ID: recorded after the hand-off
    pair_claims: dict = field(default_factory=dict)  # claim index -> (our object ID of the new object, of the candidate)
    aliases_added: int = 0
    link_claims: dict = field(default_factory=dict)  # link item key -> claim index (a fill covers a link class by what was recorded)
    sources: dict = field(default_factory=dict)      # claim index -> the draft item the claim came from (SPEC-326: its modality, speaker, doer_text...)
    doubts: dict = field(default_factory=dict)       # claim index -> names of the same-name objects a link end by label may mean (SPEC-326)
    left_out: dict = field(default_factory=dict)     # claim index -> the dates as written that the note gives this fact and its row does not hold
    written_again: dict = field(default_factory=dict)       # claim index -> the other writings of its due date, shown to be the same day


def _change(item):
    """The stated move of a date or due-date item: `{previous_as_written, modality}` when the model says `moved`, else None."""
    if item.get("change") == "moved" and item.get("previous_as_written"):
        return {"previous_as_written": item["previous_as_written"], "modality": item.get("modality") or "asserted"}
    return None


def _fitting(as_written: str, reading):
    """The model's reading of a date when it fits the date as written (every digit run of the text is one of its components), else None."""
    return reading if reading is not None and dates_mod.reading_fits(as_written, reading) else None


def _day_of(as_written: str, ref, reading=None) -> dt.date | None:
    """The single day SPEC-070's grammar, or a fitting reading, resolves the date as written to against the reference date, or None."""
    try:
        span = dates_mod.resolve(reference_mod.strip_trailing(as_written), ref, _fitting(as_written, reading))
    except dates_mod.DateError:
        return None
    return span.lo if span.lo == span.hi else None


def _unresolved(as_written: str, ref, reading=None) -> bool:
    """SPEC-326 A1: whether a due date as written names no single calendar day: the grammar (or a fitting reading) raises `DateUnresolved`
    or gives a month or a year. A date that needs a reference and has none is the same case: it is kept and marked, never dropped (DEC-432)."""
    try:
        span = dates_mod.resolve(reference_mod.strip_trailing(as_written), ref, None if ref is None else _fitting(as_written, reading))
    except dates_mod.DateError:
        return True
    return span.lo != span.hi


def _unresolved_reading(as_written: str, reading):
    """The reading stored beside a date that names no single day: the model's fitting reading, and only when the text holds a digit run, so
    a word alone read as a month is never stored; else the day and month of a date that lacks only its year. Two such dates are compared by it."""
    if not dates_mod.has_digit(as_written):
        return None
    return _fitting(as_written, reading) or reference_mod.day_and_month(as_written)


def _side_by_side(one: str, other: str, texts) -> bool:
    """Whether two writings stand together in one of the texts, with only spaces, commas or brackets between them on one line: `Friday,
    16.05`, `Fri., 16 May`, `16 May (Friday)`. A full stop that is part of neither, a line break, an arrow, a slash or a dash may part two
    different dates."""
    return any(re.search(r"(?<!\w)" + re.escape(a) + r"[ \t\u00a0\u202f,()\[\]]+" + re.escape(b) + r"(?!\w)", text)
               for a, b in ((one, other), (other, one)) for text in texts)


def _is_the_day(as_written: str, reading, day) -> bool | None:
    """Whether a date that names no day by itself is `day`: True when it is shown to be (it writes the same day and month), False when it is
    shown not to be (a part or a number it writes is another), None when its words show neither: a weekday, `the 16th`, `tomorrow`, a month."""
    fitting, digits = _fitting(as_written, reading) or {}, dates_mod.digit_runs(as_written)
    shown = [getattr(day, part) == fitting[part] for part in ("year", "month", "day") if fitting.get(part) is not None]
    shown.append(digits <= {day.year, day.year % 100, day.month, day.day})
    same = bool(fitting.get("month") and fitting.get("day"))
    try:
        span = dates_mod.resolve(as_written, day)
    except dates_mod.DateError:
        pass
    else:
        if digits or span.lo != span.hi:              # a relative word counts from a day that is not known here: it shows nothing
            shown.append(span.lo <= day <= span.hi)
            same = same or span.lo == span.hi
    return False if not all(shown) else True if same else None


def _written_twice(rows: list, ref_day) -> tuple:
    """`(same, beside)` for the due dates of an answer, `[(item, Task, date as written)]`. **Two writings of a deadline become one only when
    they are shown to be the same day; that they stand together and nothing speaks against it is not enough.**

    Looked at are two writings of one Task that stand side by side, of one modality and one aspect, with no move stated, of which one names a
    day and the other does not. `same` is `{key: key of the one kept}`: the other writes that day and month too (`16 May (16.05.2031)`), so it
    is one deadline and both writings stay on the stored fact. `beside` holds the keys of those that code can neither take for that day nor
    tell from it (`Friday, 16.05`): no rule here knows the weekdays of every language, and Friday may be a deadline of its own, so both are
    stored, and the writing with no day is marked and does not contradict the day. A date shown to be another one is left alone."""
    def stance(item):
        return item.get("modality") or "asserted", item.get("aspect") or "planned"
    days = [_day_of(text, ref_day, item.get("reading")) for item, _, text in rows]
    same, beside = {}, set()
    for (item, subject, text), own in zip(rows, days):
        if own is not None or item.get("change"):
            continue
        near = [(other, _is_the_day(text, item.get("reading"), day)) for (other, other_subject, other_text), day in zip(rows, days)
                if day is not None and subject == other_subject and not other.get("change") and stance(item) == stance(other)
                and _side_by_side(text, other_text, [*quotes.check_texts(item), *quotes.check_texts(other)])]
        kept = next((other for other, shown in near if shown), None)
        if kept is not None:
            same[ikey(item)] = ikey(kept)
        elif near and all(shown is None for _, shown in near):
            beside.add(ikey(item))
    return same, beside


def _resolvable(as_written: str, ref, reading=None) -> bool:
    try:
        dates_mod.resolve(as_written, ref, _fitting(as_written, reading))
    except dates_mod.DateError:
        return False
    return True


HASH_MEETING = re.compile(r"^Meeting [0-9a-f]{12}$")        # the name a recorded meeting had before SPEC-103 C: never a name again


def hash_meeting_name(content_id: str) -> str:
    """The name an old run gave the note's recorded meeting: `Meeting` and the first 12 characters of the content ID's hash."""
    return f"Meeting {content_id.split(':', 1)[-1][:12]}"


def _file_stem(file_name) -> str:
    """The file's name without its last extension (a name that is only an extension, or has none, is kept whole)."""
    if not isinstance(file_name, str):
        return ""
    name = file_name.strip()
    dot = name.rfind(".")
    return (name[:dot] if dot > 0 else name).strip()


def meeting_name(seeds, content_id: str, file_name: str | None = None) -> str:
    """SPEC-103 C: the title; else the file's name without its last extension, then one space and the document date as written when there
    is one; else `Meeting <date>`; else `Untitled meeting`. Never the content ID (`content_id` stays in the signature for the callers)."""
    if seeds.title and seeds.title.value.strip():
        return seeds.title.value.strip()[:MAX_NAME]
    date = seeds.date.value.strip() if seeds.date and seeds.date.value.strip() else ""
    stem = _file_stem(file_name)
    if stem:
        return (f"{stem} {date}" if date else stem)[:MAX_NAME]
    if date:
        return f"Meeting {date}"[:MAX_NAME]
    return "Untitled meeting"


LAKE_FILES_MAX = 20           # SPEC-103 E: the most Lake files one note links to
_FORM_MIN = 4


def _file_forms(name: str) -> list:
    """The forms of a Lake file's name that may be found in a text: the whole name and the name without its last extension, each of at least
    4 characters that holds `-`, `_`, `.` or a digit (so "plan" and "Договор аренды" are never forms; "plan.txt" is)."""
    forms = [name.strip()]
    dot = forms[0].rfind(".")
    if dot > 0:
        forms.append(forms[0][:dot])
    return [f for f in dict.fromkeys(forms) if len(f) >= _FORM_MIN and (any(c in f for c in "-_.") or any(c.isdigit() for c in f))]


def lake_file_mentions(eligible, fragments: list, lake_files, own_file: str | None) -> tuple:
    """SPEC-103 E: `(mentions, listed, cut)`, `listed` being the number of files given. `lake_files` is `[(Lake ID, name)]`; the note's own file is left out. A form occurs when its
    case-folded text is found in the eligible text with no letter, digit, `_` or `-` right before or after it. The files whose forms occur,
    in the order of their first occurrence, at most `LAKE_FILES_MAX`, each give `(Lake ID, (unit, byte range, the note's own text there))`
    at the first occurrence; `cut` counts those over the bound."""
    found = []
    candidates = [(lake_id, name) for lake_id, name in lake_files if lake_id != own_file and isinstance(name, str) and name.strip()]
    for order, (lake_id, name) in enumerate(candidates):
        best = None
        for form in _file_forms(name):
            pattern = re.compile(r"(?<![\w-])" + re.escape(form) + r"(?![\w-])", re.IGNORECASE)
            for n, segment in enumerate(eligible.segments):
                hit = pattern.search(segment.text)
                if hit and (best is None or (n, hit.start()) < best[:2]):
                    best = (n, hit.start(), hit.end(), segment)
                if hit:
                    break
        if best is not None:
            found.append((best[0], best[1], order, lake_id, best))
    found.sort(key=lambda t: t[:3])
    mentions = []
    for _, _, _, lake_id, (_, start, end, segment) in found[:LAKE_FILES_MAX]:
        lo = segment.byte_lo + len(segment.text[:start].encode("utf-8"))
        hi = segment.byte_lo + len(segment.text[:end].encode("utf-8"))
        fragment = quotes.fragment_of(fragments, lo)
        unit = (fragment.get("unit") or f"fragment:{fragment['id']}") if fragment else None
        mentions.append((lake_id, (unit, (lo, hi), segment.text[start:end])))
    return mentions, len(list(lake_files)), max(0, len(found) - LAKE_FILES_MAX)


def content_name(facts: NoteFacts) -> str:
    """The name of the content's object (SPEC-069 amendment 35): the file's name as the app shows it, else the note's title, else the
    content ID."""
    title = facts.seeds.title.value if facts.seeds is not None and getattr(facts.seeds, "title", None) else None
    for name in (facts.file_name, title):
        if isinstance(name, str) and name.strip():
            return name.strip()[:MAX_NAME]
    return facts.content_id


def _sub(known) -> dict:
    return {"lake_id": known.lake_id} if known.lake_id else {"ref": known.ref}


def _clean(forms) -> list:
    return [f for f in dict.fromkeys(forms) if isinstance(f, str) and 1 <= len(f.strip()) <= MAX_NAME]


def _claim(origin, subject, relation, *, obj=None, value=None, time=None, passage=None, rule=None, reading=None, change=None,
           unresolved=False, undated=False) -> dict:
    claim = {"origin": origin, "subject": subject, "relation": relation}
    if unresolved:
        claim["unresolved"] = True
        if undated and not time:
            claim["undated"] = True
    if reading:
        claim["reading"] = reading
    if change:
        claim["change"] = change
    if obj is not None:
        claim["object"] = obj
    if value is not None:
        claim["value"] = value
    if time:
        claim["time"] = time
    unit, byte_range, quote = passage if passage else (None, None, None)
    claim["unit"] = unit
    if byte_range is not None:
        claim["byte_range"] = [byte_range[0], byte_range[1]]
    claim["quote"] = quote
    if rule:
        claim["rule"] = rule
    return claim


def _item_passage(item) -> tuple:
    return (item.get("unit"), item.get("byte_range"), item.get("quote_at_range") or item["quote"])


def _row_passage(row) -> tuple | None:
    if row is None or row.passage is None:
        return None
    return (row.passage.unit, row.passage.byte_range, row.passage.quote)


def _ref(item: dict, name: str):
    """What an item's `from`, `to`, `about` names: the stored ID a staged run resolved it to (`<name>_key`), else as given."""
    return item.get(name + "_key", item[name])


def build(facts: NoteFacts, draft: dict, index, view, *, complete: bool = True, header: bool = True, stated_only: bool = False) -> Built:
    """`header=False` (a fill or backfill batch, SPEC-074) leaves out what a full run alone says of a recorded meeting: `records`,
    its date and `participant_of`. `stated_only=True` stops after the claims of the link, value and date items: no batch to hand over, only
    the answer to what the note states of each object."""
    items = [i for i in draft["items"] if not i.get("dropped")]       # an item dropped by the schema check or the backfill is no claim
    by_id = {ikey(item): item for item in items}
    labels = draft["given"]["labels"]
    stats = {"objects": 0, "claims": 0, "by_model": 0, "by_code": 0, "dates_kept": 0, "parties_unresolved": 0,
             "links_dropped": 0, "links_self": 0}
    has_meeting = facts.records_meeting
    meeting = index.get(facts.meeting_object_id) if (has_meeting and facts.meeting_object_id) else None
    content_row = index.content(facts.content_id)
    content_sub = ({"lake_id": content_row["lake_id"]} if content_row and content_row["lake_id"]
                   else {"ref": f"content:{facts.content_id}"})

    # ---- who each token stands for
    def sub_of_object(object_id):
        known = index.get(object_id)
        return _sub(known) if known else None

    def kept(item):
        """A repeat stands for its kept item (amendment 29)."""
        return by_id.get(item["repeat_of"]) if item is not None and item.get("decision") == "repeat" else item

    doubt: list = []                 # the same-name objects the last `endpoint` calls could not tell apart

    def labelled(token):
        """A known object named by its label. The answer's own object item of the same name has decided who it is (enriched, new or
        unsure), and a link end follows that decision; a label whose name several known objects share, with no such item, stays
        doubtful: the link goes to the labelled object and `doubt` names the others."""
        known = index.get(labels[token])
        if known is None:
            return None
        key = normalize.normalise(known.name)
        twins = [k for k in index.all(known.type_key) if normalize.normalise(k.name) == key and k.object_id != known.object_id]
        for item in items:
            if (item["kind"] == "object" and item.get("object_id") and item.get("decision") in WRITTEN
                    and item.get("type") == known.type_key and normalize.normalise(item["name"]) == key):
                if item.get("decision") == "unsure":
                    doubt.extend(dict.fromkeys([item["name"], *(k.name for k in twins)]))
                return sub_of_object(item["object_id"])
        if twins:
            doubt.extend(dict.fromkeys([known.name, *(k.name for k in twins)]))
        return sub_of_object(labels[token])

    def endpoint(token):
        if token == M_REC:
            return _sub(meeting) if meeting else None
        if token == C_NOTE:
            return content_sub
        if token in labels:
            return labelled(token)
        item = kept(by_id.get(token))
        if item and item["kind"] == "object" and item.get("decision") in WRITTEN:
            if item["decision"] == "recorded_meeting":
                return _sub(meeting) if meeting else None
            return sub_of_object(item["object_id"])
        return None

    claims: list = []
    link_claims: dict = {}
    sources: dict = {}
    doubts: dict = {}
    left: dict = {}
    writings: dict = {}
    ref_day, _ = facts.references.own_day()          # a date without a year is never read against the file's own date

    def add(claim):
        claims.append(claim)
        stats["claims"] += 1
        stats["by_model" if claim["origin"] == "model" else "by_code"] += 1

    # ---- dates about links and values
    about: dict[str, list] = {}
    for item in items:
        if item["kind"] == "date":
            about.setdefault(_ref(item, "about"), []).append(item)
    used_dates: set = set()

    def task_of(item):
        """Whether an item is about an object of this answer that is a Task and is written."""
        target = kept(by_id.get(_ref(item, "about")))
        return target is not None and target["kind"] == "object" and target.get("decision") in WRITTEN and target.get("type") == "task"

    def deadline(item):
        """`(item, Task, date as written)` of an item that is stored as a due date and has no date of its own about it, else None. A closing
        stop stays on the words (`Fr., 16.05.`): they have to be found beside each other as the note writes them."""
        given = item.get("value") if item["kind"] == "value" and item["class"] == "due_date" else item["as_written"] if (
            item["kind"] == "date" and item["date_kind"] == "ends" and derived_modality(item) != "completed" and task_of(item)) else None
        if given is None or not item.get("quote_found") or not item.get("byte_range") or about.get(ikey(item)) or not any(given in t for t in quotes.check_texts(item)):
            return None
        subject = endpoint(_ref(item, "about"))
        return None if subject is None else (item, subject, given.strip())

    def left_out(item):
        """The dates about an item that its quote holds and its claim does not: no day to count from, or words that name none."""
        return [d["as_written"] for d in about.get(ikey(item), []) if d.get("quote_found") and ikey(d) not in used_dates
                and any(d["as_written"] in t for t in quotes.check_texts(item))]

    def time_for(item_id, texts):
        mentions = about.get(item_id, [])          # amendment 39: `texts` are `quotes.check_texts` of the item (its plain view for a marks quote)
        usable = [d for d in mentions if d.get("quote_found") and any(d["as_written"] in t for t in texts)
                  and _resolvable(d["as_written"], ref_day, d.get("reading"))]      # a date neither the grammar nor a reading can read stays in the draft
        kinds = [d["date_kind"] for d in usable]
        valid = (kinds.count("starts") <= 1 and kinds.count("ends") <= 1 and len(usable) <= 2
                 and not ("holds_at" in kinds and len(usable) > 1))
        if not valid or not usable:
            return None
        for d in usable:
            used_dates.add(ikey(d))
        return [{"as_written": d["as_written"], "kind": d["date_kind"],
                 **({"reading": d["reading"]} if _fitting(d["as_written"], d.get("reading")) else {})} for d in usable]

    twice, beside = _written_twice([row for row in map(deadline, items) if row is not None], ref_day)
    again: dict[str, list] = {}
    for item in items:
        if ikey(item) in twice:                   # one deadline: the fact holds this writing too, and the draft says which item it went to
            item["same_date_as"] = twice[ikey(item)]
            again.setdefault(twice[ikey(item)], []).append(item["value"] if item["kind"] == "value" else item["as_written"])
    items = [i for i in items if ikey(i) not in twice]

    # ---- link and value items
    for item in items:
        if item["kind"] == "link":
            if (not item.get("quote_found") or item["type"] in RESERVED_LINK_TYPES or item["type"] == "same_as"
                    or item.get("reserved") or item.get("range", "ok") != "ok"):
                continue
            doubt.clear()
            a, b = endpoint(_ref(item, "from")), endpoint(_ref(item, "to"))
            if a is None or b is None:
                stats["links_dropped"] += 1
                continue
            if a == b:                    # amendment 29: both ends resolve to one object (a repeat's link): no claim, kept in the draft
                stats["links_self"] += 1
                continue
            add(_claim("model", a, item["type"], obj=b, time=time_for(ikey(item), quotes.check_texts(item)), passage=_item_passage(item)))
            link_claims[ikey(item)] = len(claims) - 1
            sources[len(claims) - 1] = item
            left[len(claims) - 1] = left_out(item)
            if doubt:
                doubts[len(claims) - 1] = list(doubt)
        elif item["kind"] == "value":
            if not item.get("quote_found"):
                continue
            subject = endpoint(_ref(item, "about"))
            if subject is None:
                stats["links_dropped"] += 1
                continue
            cls = item["class"]
            if cls == "due_date" and not any(item["value"] in t for t in quotes.check_texts(item)):
                stats["dates_kept"] += 1              # a span the quote does not hold: kept in the draft only (`span_missing`)
                continue
            time = time_for(ikey(item), quotes.check_texts(item))
            no_day = False
            if cls == "due_date":
                base = dates_mod.value_reference([(t["as_written"], t["kind"], t.get("reading")) for t in time or ()], ref_day)
                no_day = not _day_of(item["value"], base, item.get("reading"))      # A1: kept, as written, and marked
            if item.get("member"):
                kwargs = {"obj": {"member": item["member"]}}
            elif cls == "due_date":
                kwargs = {"value": {"date": item["value"]}, "change": _change(item),
                          "reading": _unresolved_reading(item["value"], item.get("reading")) if no_day
                          else _fitting(item["value"], item.get("reading")), "unresolved": no_day, "undated": ikey(item) in beside}
            else:
                kwargs = {"value": {"text": item["value"]}}
            add(_claim("model", subject, cls, time=time, passage=_item_passage(item), **kwargs))
            sources[len(claims) - 1] = item
            if cls == "due_date":                 # a date about it says when it was said, not when it is due
                writings[len(claims) - 1] = again.get(ikey(item), [])
            else:
                left[len(claims) - 1] = left_out(item)

    # ---- date items about a meeting
    for item in items:
        if item["kind"] != "date" or ikey(item) in used_dates or not item.get("quote_found"):
            continue
        target = kept(by_id.get(_ref(item, "about")))
        task_day = task_of(item) and item["date_kind"] == "ends" and derived_modality(item) != "completed" \
            and any(item["as_written"] in t for t in quotes.check_texts(item))
        no_day = bool(task_day) and not _day_of(item["as_written"], ref_day, item.get("reading")) \
            and _unresolved(item["as_written"], ref_day, item.get("reading"))
        if task_day and (no_day or _day_of(item["as_written"], ref_day, item.get("reading"))):
            # a date item about a Task is the Task's due date (the model gave the date, not the value item)
            subject = endpoint(_ref(item, "about"))
            if subject is not None:
                add(_claim("model", subject, "due_date", value={"date": item["as_written"]}, passage=_item_passage(item),
                           reading=(_unresolved_reading(item["as_written"], item.get("reading")) if no_day
                                    else _fitting(item["as_written"], item.get("reading"))),
                           change=_change(item), unresolved=no_day, undated=ikey(item) in beside))
                sources[len(claims) - 1] = item
                writings[len(claims) - 1] = again.get(ikey(item), [])
                used_dates.add(ikey(item))
                continue
        is_meeting = _ref(item, "about") == M_REC or (target is not None and target["kind"] == "object"
                                                and target.get("decision") in WRITTEN and target["type"] == "meeting")
        if is_meeting and item["date_kind"] == "holds_at" and any(item["as_written"] in t for t in quotes.check_texts(item)):
            no_day = not _day_of(item["as_written"], ref_day, item.get("reading"))
            subject = endpoint(_ref(item, "about"))
            if subject is not None and (not no_day or reference_mod.needs_reference(item["as_written"], item.get("reading"))):
                add(_claim("model", subject, "date", value={"date": item["as_written"]}, passage=_item_passage(item),
                           reading=(_unresolved_reading if no_day else _fitting)(item["as_written"], item.get("reading")),
                           change=_change(item), unresolved=no_day))       # no year, no day to count from: kept as written and marked
                sources[len(claims) - 1] = item
                used_dates.add(ikey(item))
    stats["dates_kept"] += sum(1 for i in items if i["kind"] == "date" and ikey(i) not in used_dates)

    if stated_only:
        return Built({"claims": claims}, stats, link_claims=link_claims, sources=sources)

    # ---- the content and the recorded meeting
    declarations = []
    for known in index.without_lake_id():
        declarations.append({"ref": known.ref, "type": known.type_key, "name": known.name[:MAX_NAME],
                             "aliases": _clean(known.aliases)})
    content_type = "meeting_recording" if has_meeting else "content"
    # SPEC-103 C: a fill or a backfill (`header=False`) names a content it makes by its file when the Lake knows it, else by its ID (the next
    # full run then gives it its file's name); it never renames
    source_name = content_name(facts) if (header or facts.file_name) else facts.content_id
    id_alias = [facts.content_id] if source_name != facts.content_id else []      # the content ID stays findable as an alias
    if not (content_row and content_row["lake_id"]):
        declarations.append({"ref": f"content:{facts.content_id}", "type": content_type, "name": source_name, "aliases": id_alias})
    elif header and id_alias:
        # a content named by its ID before amendment 35 takes the name on its note's next full run; a name it has otherwise stays
        declarations.append({"lake_id": content_row["lake_id"], "name": source_name, "rename_from": facts.content_id,
                             "aliases": id_alias})
    if (header and meeting is not None and meeting.lake_id and meeting.ref == f"meeting:{facts.content_id}"
            and not HASH_MEETING.match(meeting.name)):
        # SPEC-103 C: the Lake follows the index on every full run, while the Lake name is still the hash form (`enter._rename`)
        declarations.append({"lake_id": meeting.lake_id, "name": meeting.name[:MAX_NAME], "rename_from": hash_meeting_name(facts.content_id)})
    mention_target = _sub(meeting) if meeting else content_sub
    meeting_object = meeting.object_id if meeting else None
    written = [i for i in items if i["kind"] == "object" and i.get("decision") in WRITTEN and i.get("quote_found")]
    seen_subjects = set()
    for item in written:
        if item["decision"] == "recorded_meeting" or not view.mentioned_in_applies(item["type"]):
            continue
        subject = endpoint(ikey(item))
        if subject is None or subject == mention_target or item["object_id"] == meeting_object:
            continue
        if item["type"] == "product" or getattr(view, "registry", None) and view.registry.is_a(item["type"], "product"):
            product = index.get(item["object_id"])
            # Validate each offered source before de-duplication. A fresh
            # alias from this very proposal is not an independent witness.
            forms = product.strong_forms() if product.lake_id else [product.name]
            text = " ".join(quotes.plain(quotes.decoded_text(normalize.beside(_item_passage(item)[2]))).casefold().split())
            if not any(re.search(r"(?<![\w-])" + re.escape(" ".join(form.casefold().split())) + r"(?![\w-])", text)
                       for form in forms if form.strip()):
                log.event(7, "evidence", "CLAIM_WITHHELD", run=draft.get("run"), reason="product_not_named",
                          **{"from": (item.get("byte_range") or [0])[0]})
                continue
        marker = tuple(sorted(subject.items()))
        if marker in seen_subjects:
            continue
        seen_subjects.add(marker)
        add(_claim("code", subject, "mentioned_in", obj=mention_target, passage=_item_passage(item), rule="mentioned_in"))

    if header:        # SPEC-103 E: a mention of a Lake file's name links the file to the mention target; nothing else of the file is written
        for lake_id, passage in facts.file_mentions:
            add(_claim("code", {"lake_id": lake_id}, "mentioned_in", obj=mention_target, passage=passage, rule="file_name_in_text"))

    if header and has_meeting and meeting is not None:
        add(_claim("code", content_sub, "records", obj=_sub(meeting), rule="records_from_doc_type"))
        date_row = facts.seeds.date
        value = reference_mod.strip_trailing(date_row.value) if date_row else ""
        passage = _row_passage(date_row)
        if value and passage and value in passage[2]:
            no_day = not _day_of(value, ref_day)
            if not no_day or reference_mod.needs_reference(value):
                add(_claim("code", _sub(meeting), "date", value={"date": value}, passage=passage, rule="identity_date",
                           reading=_unresolved_reading(value, None) if no_day else None, unresolved=no_day))
        done_people = set()
        for party in facts.seeds.parties:
            person = _party_person(party.value, written, index)
            if person is None:
                stats["parties_unresolved"] += 1
                continue
            if person.object_id in done_people:
                continue
            done_people.add(person.object_id)
            add(_claim("code", _sub(person), "participant_of", obj=_sub(meeting), passage=_row_passage(party),
                       rule="identity_party"))

    # ---- unsure pairs
    pair_claims = {}
    for item in items:
        if item["kind"] == "object" and item.get("decision") in ("unsure", "enriched", "retyped") and item.get("pairs"):
            new = index.get(item["object_id"])
            for target_id in item.get("pairs", []):
                target = index.get(target_id)
                if new and target:
                    add(_claim("code", _sub(new), "possibly_same_as", obj=_sub(target), rule="match_unsure"))
                    pair_claims[len(claims) - 1] = (new.object_id, target.object_id)

    # ---- SPEC-074 Amendment 6: a retyped item declares the new type and claims its membership; an item enriched on an object a run of
    # the same file retyped (a row not undone) claims the same membership, so the next run of the note makes the same assertion again
    retypes: dict = {}
    claimed_members: set = set()
    same_file = _retyped_by_file(index, facts)
    for item in items:
        if item["kind"] != "object" or not item.get("quote_found", True):
            continue
        known = index.get(item["object_id"]) if item.get("decision") in ("retyped", "enriched") and item.get("object_id") else None
        if known is None or not known.lake_id:
            continue
        if item["decision"] == "retyped":
            retypes.setdefault(known.lake_id, (item["type"], item.get("retyped_from") or known.type_key))
            member = item["type"]
        elif item.get("retype_held") is None and known.lake_id in same_file:
            member = same_file[known.lake_id]
        else:
            continue
        if (known.lake_id, member) in claimed_members:
            continue
        claimed_members.add((known.lake_id, member))
        add(_claim("model", {"lake_id": known.lake_id}, member, passage=_item_passage(item)))

    # ---- known objects that gain aliases
    alias_adds, lake_aliases = [], {}
    for item in items:
        if item["kind"] != "object" or item.get("decision") not in ("enriched", "retyped"):
            continue
        known = index.get(item["object_id"])
        if known is None:
            continue
        planned = item.get("alias_forms", [item["name"], *item["aliases"]])
        hint = item.get("layer") == "second_look"

        def fresh(forms):
            # a form is new to the object when no other form of the same list already has its key
            unique, keys = [], set()
            for form in _clean(f for f in forms):
                k = normalize.normalise(form)
                if k and k not in keys:
                    keys.add(k)
                    unique.append(form)
            return unique
        # the Lake declares a form no row of the object holds (the entry compares exact strings, so a backed form in another spelling
        # never becomes a second Lake value); the index adds a form unless the object has a strong row of its key (revision 4)
        unique = fresh(f for f in planned if not index.has_form(known.object_id, f))
        to_index = fresh(f for f in planned if not (index.has_form(known.object_id, f) if hint
                                                       else index.has_strong_form(known.object_id, f)))
        if known.lake_id:
            if unique:
                lake_aliases.setdefault(known.lake_id, []).extend(unique)
            if to_index:
                alias_adds.append((known.object_id, to_index, hint))
    for lake_id, forms in lake_aliases.items():
        declaration = {"lake_id": lake_id, "aliases": _clean(forms)}
        if lake_id in retypes:
            declaration.update(type=retypes[lake_id][0], retype_from=retypes[lake_id][1])
        declarations.append(declaration)
    for lake_id, (new, old) in retypes.items():
        if lake_id not in lake_aliases:
            declarations.append({"lake_id": lake_id, "type": new, "retype_from": old, "aliases": []})

    stats["objects"] = sum(1 for d in declarations if "ref" in d)
    batch = {"format": FORMAT,
             "source": {"file": facts.file, "content_id": facts.content_id, "note_epoch": facts.note_epoch,
                        "note_content_id": facts.note_content_id, "reference": facts.references.as_batch(), "complete": complete},
             "objects": declarations, "claims": claims}
    return Built(batch, stats, alias_adds, pair_claims, sum(len(f) for f in lake_aliases.values()), link_claims, sources, doubts,
                 left_out=left, written_again=writings)


def _retyped_by_file(index, facts) -> dict:
    """`{lake_id: to_type}` of the objects a run of this file retyped, by a ledger row not undone (SPEC-074 Amendment 6, item 6); an object whose
    latest row is an owner row (SPEC-122) is not among them."""
    store = getattr(index, "store", None)
    if store is None or not store.one("SELECT name FROM sqlite_master WHERE type='table' AND name='asrt_retypes'"):
        return {}
    out = {}
    for r in store.q("SELECT r.lake_id, r.to_type, r.undone_at FROM asrt_retypes r WHERE r.content_id=? OR r.content_id IN "
                     "(SELECT content_id FROM asrt_batches WHERE file=?) ORDER BY r.retype_id", (facts.content_id, facts.file)):
        if r["undone_at"]:
            out.pop(r["lake_id"], None)
        else:
            out[r["lake_id"]] = r["to_type"]
    latest = retype.latest_rows(store)
    return {lake_id: to for lake_id, to in out.items() if not retype.is_owner_row(latest.get(lake_id))}      # SPEC-122: the owner's row ends it


def _party_person(value: str, written: list, index):
    n, latin = normalize.keys_of(value)
    for item in written:
        if item["type"] != "person" or item["decision"] == "recorded_meeting":
            continue
        in_, il = normalize.keys_of(item["name"])
        if in_ and (in_ == n or il == latin):
            return index.get(item["object_id"])
    hits = index.strong_hits("person", value)        # revision 4: a party named only through a hint form is unresolved
    return index.get(hits[0]) if len(hits) == 1 else None


# ---- SPEC-104 B9: a planned work is not made a Publication

PUBLICATION = "publication"
AUTHORED_BY = "authored_by"                        # B9.1: with a `cites` of a supported publication, this to someone but the owner, the note or the recording supports a Publication; `published_by` alone does
PUBLISHED_BY = "published_by"
CITES = "cites"                                    # a link of this class to or from another publication supports it
SUPPORTING = (AUTHORED_BY, PUBLISHED_BY, CITES)    # the classes that can support a Publication; no other link changes the judgement
HELD = "unsupported"


@dataclass
class Held:
    item: dict
    kind: str          # `retype` or `new`
    type: str          # the type the object keeps (a retype) or is made with (a new one)
    links: int = 0     # the links of the item taken out because their class does not admit that type


def hold_publications(items: list, index, registry, mem=None, labels: dict | None = None) -> tuple:
    """SPEC-104 B9: judges every Publication item of a run that would retype a known object or make a new one, once the match's decisions and
    the links are final and before anything of the items is stored; changes the held ones in place and returns `(held, counts)`.

    An item is *supported* (B9.1, the middle rule) when the same run writes, with the item at one end and neither the owner, `C-NOTE` nor
    `M-REC` at the other, (a) a `published_by`, or (b) an `authored_by` to a person or organization **and** a `cites` to or from
    another publication (an object already of that type before the run, or an item of the run that is itself supported, through (a) or (b); found by
    repeating until nothing changes, the author required of every item in branch (b), every round). An unsupported item is held: a retype becomes
    `enriched` with `retype_held: unsupported` and the object keeps its type; a new object is made of the first root Publication narrows,
    with `type_held: unsupported`. Each held item also records `held_type` (the type it asked for) and `held_as` (the type the hold gave), which
    B11 reads. A link of a held item whose class does not admit that type is taken out (`dropped: publication_held`).
    `mem` (a `MemIndex`, which the fill and the backfill decide on) is given the type back; the note run decides on the store's index,
    which nothing has written, and passes none. `labels` maps a known object's label to its ID. The rule applies only when the registry's
    `publication` narrows a root."""
    none = {"publications_held": 0, "links_held": 0}
    roots = registry.narrows(PUBLICATION) if registry is not None and PUBLICATION in registry.object_types else []
    if not roots:
        return [], none
    labels = labels or {}
    objects = [i for i in items if i["kind"] == "object" and not i.get("dropped")]
    by_key = {}
    for item in objects:
        by_key[ikey(item)] = item
        by_key.setdefault(item.get("id"), item)
    candidates = [i for i in objects if i.get("type") == PUBLICATION and i.get("decision") in ("retyped", "new", "unsure")]
    if not candidates:
        return [], none
    chosen = {id(i) for i in candidates}
    by_object: dict = {}
    for item in objects:
        if item.get("object_id") and item.get("decision") in ("enriched", "retyped", "new", "unsure"):
            if item["object_id"] not in by_object or id(item) in chosen:
                by_object[item["object_id"]] = item
    owner_id = getattr(mem, "owner_id", None) if mem is not None else None
    if owner_id is None and hasattr(index, "owner"):
        owner = index.owner()
        owner_id = owner.object_id if owner is not None else None

    def type_of(object_id):
        if mem is not None and object_id in mem.objs:
            return mem.objs[object_id]["type"]
        known = index.get(object_id) if hasattr(index, "get") else None
        return known.type_key if known is not None else None

    def end(token):
        """`("none",)` for the owner, the note and the recording (they support nothing), `("item", item)`, `("known", object ID)` or None."""
        if token in (OWNER_LABEL, C_NOTE, M_REC):
            return ("none",)
        item = by_key.get(token)
        if item is not None:
            if item.get("decision") == "repeat":
                item = by_key.get(item.get("repeat_of"), item)
            if item.get("object_id") and item["object_id"] == owner_id:
                return ("none",)
            return ("item", item)
        if token in labels:
            object_id = labels[token]
            if object_id == owner_id:
                return ("none",)
            return ("item", by_object[object_id]) if object_id in by_object else ("known", object_id)
        return None

    from kos_graph.widening import _admits

    def kept_type_of(side):
        """The type an end is judged by when it is an item the owner's undo or the owner's own type change holds (`retype_held: undone` or `owner`):
        `keep_links` judges its links by it."""
        if side is not None and side[0] == "item" and side[1].get("retype_held") in ("undone", "owner") and side[1].get("object_id"):
            return type_of(side[1]["object_id"])
        return None

    def type_at(side):
        """The type an end has once the run's retypes are in: a chosen candidate is a Publication; an item, its type; a known object, its type."""
        if side is None or side[0] == "none":
            return None
        if side[0] == "known":
            return type_of(side[1])
        return PUBLICATION if id(side[1]) in chosen else side[1].get("type")

    links, relabeled = [], []
    for link in items:
        if link["kind"] != "link" or link.get("dropped") or link.get("instance") or link.get("reserved") or not link.get("quote_found", True):
            continue
        if link.get("range", "ok") not in ("ok", "out_of_range"):
            continue
        tokens = (link.get("from_key", link["from"]), link.get("to_key", link["to"]))
        a, b = end(tokens[0]), end(tokens[1])
        cls = registry.classes.get(link["type"])
        by_label = [token not in by_key and token in labels and side is not None and side[0] == "item" and id(side[1]) in chosen
                    for token, side in zip(tokens, (a, b))]
        if link.get("range", "ok") == "out_of_range":
            # SPEC-104 B9.1: a link that names a known book by its label was judged by the label's type before the run's retype; it counts
            # when it is in range with the candidate's type at that end and the other end as it is (and is written then, see below)
            if cls is None or not any(by_label) or a is None or b is None or a[0] == "none" or b[0] == "none":
                continue
            if not (_admits(registry, cls, "domain", type_at(a) or "") and _admits(registry, cls, "range", type_at(b) or "")):
                continue
            relabeled.append((link, a, b))
        elif cls is not None:
            # the undone retype's kept type: `keep_links`, which runs after this, would take such a link out of range (SPEC-104 B9 F10)
            if any(kept is not None and not _admits(registry, cls, side, kept)
                   for side, kept in (("domain", kept_type_of(a)), ("range", kept_type_of(b)))):
                continue
        links.append((link, a, b))

    def existing(side):
        """Whether an end is an object already of type Publication before the run."""
        if side is None or side[0] == "none":
            return False
        if side[0] == "known":
            return type_of(side[1]) == PUBLICATION
        item = side[1]
        return id(item) not in chosen and item.get("decision") == "enriched" and type_of(item.get("object_id")) == PUBLICATION

    authored: set = set()                    # SPEC-104 B9.1 (the middle rule): the item has an `authored_by` to someone but the owner, the note, the recording
    supported: set = set()                   # ... and a `cites` to or from a supported publication (b); or a `published_by` alone (a)
    for link, a, b in links:
        for mine, other in ((a, b), (b, a)):
            if mine is None or mine[0] != "item" or id(mine[1]) not in chosen or other is None or other[0] == "none":
                continue
            if link["type"] == AUTHORED_BY and mine is a:
                authored.add(id(mine[1]))
            elif link["type"] == PUBLISHED_BY:
                supported.add(id(mine[1]))
    for link, a, b in links:
        for mine, other in ((a, b), (b, a)):
            if mine is None or mine[0] != "item" or id(mine[1]) not in chosen or other is None or other[0] == "none":
                continue
            if id(mine[1]) in authored and link["type"] == CITES and existing(other):
                supported.add(id(mine[1]))
    for _ in candidates:
        grown = False
        for link, a, b in links:
            if link["type"] != CITES:
                continue
            for mine, other in ((a, b), (b, a)):
                if (mine is not None and mine[0] == "item" and other is not None and other[0] == "item" and id(mine[1]) in chosen
                        and id(mine[1]) in authored and id(mine[1]) not in supported and id(other[1]) in supported):
                    supported.add(id(mine[1]))
                    grown = True
        if not grown:
            break

    held = []
    for item in candidates:
        if id(item) in supported:
            continue
        if item["decision"] == "retyped":
            kept_type = item.pop("retyped_from", None) or roots[0]
            item["decision"], item["retype_held"] = "enriched", HELD
            item["held_type"], item["held_as"] = item["type"], kept_type      # SPEC-104 B11.1: the type asked for, and the type the hold gave
            held.append(Held(item, "retype", kept_type))
        else:
            kept_type = roots[0]
            item["held_type"], item["held_as"] = item["type"], kept_type
            item["type"], item["type_held"] = kept_type, HELD
            held.append(Held(item, "new", kept_type))
        if mem is not None and item.get("object_id") in mem.objs:
            mem.put_back(item["object_id"], kept_type)
    if held:
        by_held = {id(h.item): h for h in held}
        for link, a, b in links:
            cls = registry.classes.get(link["type"])
            if cls is None or any(link is other for other, *_ in relabeled):       # a link out of range stays as the range check judged it
                continue
            for side, found in (("domain", a), ("range", b)):
                h = by_held.get(id(found[1])) if found is not None and found[0] == "item" else None
                if h is not None and not _admits(registry, cls, side, h.type):
                    link["dropped"] = "publication_held"
                    h.links += 1
                    break
    held_ids = {id(h.item) for h in held}
    for link, a, b in relabeled:                    # judged against the candidate's type above: in range once the object is a Publication
        if link.get("dropped") is None and not any(side[0] == "item" and id(side[1]) in held_ids for side in (a, b)):
            link["range"] = "ok"
    return held, {"publications_held": len(held), "links_held": sum(h.links for h in held)}


def log_held(run: str, stage: str, held: list) -> None:
    """SPEC-104 B9.5: one `PUBLICATION_HELD` per held item; counts and codes only."""
    for h in held:
        log.event(7, stage, "PUBLICATION_HELD", run=run, kind=h.kind, type=h.type, reason="publication_unsupported", links_held=h.links)
