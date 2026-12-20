"""SPEC-103 part A3: the host's task check. A Task is an assignment with a doer, and code checks what the prompt asks for.

One pure function, `check(items, *, ranges, registry, labels, index, eligible) -> Checked`, over the items of an answer whose quotes were
found. It decides three things, in this order, and marks nothing itself (`apply` does):

1. `doer_not_in_quote`: an `assigned_to` link to a person other than the owner whose own quote and whose Task's quote hold no form of that
   person, unless the note is a chat in which that person speaks and one of the two quotes lies in a turn.
2. `owner_task_from_assistant`: an `assigned_to` link to the owner from a new Task whose own quote and whose Task's quote both lie in the
   turns of an AI assistant (the assistant's advice is no promise of the owner).
3. `task_without_doer`: a new Task with no `assigned_to` link left, dropped with its links, values and dates.

A *turn* is what a chat line opens: `**Name:**` or `[2027-01-24 10:05] Name:`. A note has turns only when it holds a turn line of the owner and
one of another speaker, so a to-do list under bold product labels has none. Logs carry counts only, never a name or a quote.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

from kos_graph.extraction.draft import OWNER_LABEL, ikey
from kos_graph.extraction.tasknames import LINK, TASK, _word_keys

PERSON, PRODUCT = "person", "product"
WITHOUT_DOER, NOT_IN_QUOTE, FROM_ASSISTANT = "task_without_doer", "doer_not_in_quote", "owner_task_from_assistant"
REASONS = (WITHOUT_DOER, NOT_IN_QUOTE, FROM_ASSISTANT)
SPEAKER_WORDS = 4
TURN_LINE = re.compile(r"^(?:\*\*(?P<b>[^*:\n]{1,40}):\*\*|\[(?P<t>[^\]\n]{1,40})\][ \t]*(?P<p>[^:\n]{1,40}?):)", re.M)
OWNER, ASSISTANT, OTHER = "owner", "assistant", "other"


@dataclass
class Turns:
    """The turn lines of a note that has turns, in text order: `(byte position, speaker, role)`. Empty when the note has no turns."""
    lines: list = field(default_factory=list)

    def __post_init__(self):
        self._starts = [line[0] for line in self.lines]

    @property
    def has(self) -> bool:
        return bool(self.lines)

    def at(self, position: int):
        """`(speaker, role)` of the turn a byte position lies in, or None before the first turn line (or when the note has no turns)."""
        place = bisect_right(self._starts, position) - 1
        return None if place < 0 else (self.lines[place][1], self.lines[place][2])

    def speakers(self) -> list:
        return [line[1] for line in self.lines]


@dataclass
class Checked:
    drops: list = field(default_factory=list)      # [(item key, reason)], an item's `ikey`
    turns: int = 0                                 # the number of turn lines when the note has turns, else 0
    assistant_turns: int = 0                       # the number of those lines whose speaker is an assistant, else 0
    tasks: int = 0                                 # the Task items checked: found quote, not dropped before


def _is_a(registry, type_key, root: str) -> bool:
    if not isinstance(type_key, str):
        return False
    if type_key == root:
        return True
    return type_key in registry.object_types and registry.is_a(type_key, root)


def _meets(text: str, form: str) -> bool:
    return bool(_word_keys(text) & _word_keys(form))


def _speaker_meets(speaker: str, forms) -> bool:
    """Every word of the speaker meets a word of one form."""
    words = [w for w in speaker.split() if w]
    return bool(words) and any(all(_meets(w, form) for w in words) for form in forms)


def turns(eligible, owner_forms, products, persons=()) -> Turns:
    """The turn lines of the eligible text. A speaker is, in this order: the owner when it meets the owner's forms; else other when it meets the
    forms of one person (`persons`, a list of form lists, one per person); else an assistant when it meets the forms of one product (`products`,
    one list per product); else other. The note has turns only with an owner line and another speaker's."""
    found = []
    for segment in eligible.segments:
        for match in TURN_LINE.finditer(segment.text):
            bold = match.group("b") is not None
            speaker = (match.group("b") if bold else match.group("p")).strip()
            if not 1 <= len(speaker.split()) <= SPEAKER_WORDS:
                continue
            if not bold and not any(c.isdigit() for c in match.group("t")):
                continue
            at = segment.byte_lo + len(segment.text[:match.start()].encode("utf-8"))
            if _speaker_meets(speaker, owner_forms):
                role = OWNER
            elif any(_speaker_meets(speaker, forms) for forms in persons):
                role = OTHER                      # a speaker anything names a person is never an assistant (SPEC-103 A3)
            elif any(_speaker_meets(speaker, forms) for forms in products):
                role = ASSISTANT
            else:
                role = OTHER
            found.append((at, speaker, role))
    found.sort(key=lambda line: line[0])
    if any(r == OWNER for _, _, r in found) and any(r != OWNER for _, _, r in found):
        return Turns(found)
    return Turns()


def _ref(item: dict, name: str):
    return item.get(name + "_key", item.get(name))


def assistant_forms(live: list, registry, labels: dict, index, mentions=()) -> list:
    """The forms of every assistant a chat's speaker may be, one list per product: the answer's own Product items, the known products the answer
    names by a label, and every known Product (or subtype) of the index. The one place a further source of assistants joins."""
    products = [[i["name"], *i.get("aliases", [])] for i in live if i["kind"] == "object" and _is_a(registry, i.get("type"), PRODUCT)]
    named = {tok for i in live for name in ("match", "from", "to", "about") if isinstance(i.get(name), str) for tok in (i[name],)}
    for token in sorted(named):
        object_id = labels.get(token)
        known = index.get(object_id) if (object_id is not None and index is not None) else None
        if known is not None and _is_a(registry, known.type_key, PRODUCT):
            products.append(list(known.strong_forms()))
    if index is not None and hasattr(index, "all"):
        products += [list(k.strong_forms()) for k in index.all() if _is_a(registry, k.type_key, PRODUCT)]
    products += [[name] for name, type_key in mentions if _is_a(registry, type_key, PRODUCT)]      # the header's typed mention (format 2)
    return products


def person_forms(live: list, registry, labels: dict, index, mentions=(), owner_id=None) -> list:
    """The forms of every person a chat's speaker may be, one list per person, the owner left out: the answer's person items (name, aliases,
    given, and the known object's strong forms when the item's `match` is a label), the known persons the answer names by a label, every known
    person of the index, and the header's mentions typed person or under it."""
    persons = []
    for i in live:
        if i["kind"] != "object" or not _is_a(registry, i.get("type"), PERSON) or i.get("match") == OWNER_LABEL:
            continue
        known = index.get(labels.get(i.get("match"))) if index is not None and labels.get(i.get("match")) else None
        if known is not None and known.object_id == owner_id:
            continue
        forms = [i["name"], *i.get("aliases", [])]
        if i.get("given"):
            forms.append(i["given"])
        if known is not None:
            forms += list(known.strong_forms())
        persons.append(forms)
    named = {tok for i in live for name in ("match", "from", "to", "about") if isinstance(i.get(name), str) for tok in (i[name],)}
    for token in sorted(named):
        object_id = labels.get(token)
        known = index.get(object_id) if (object_id is not None and index is not None) else None
        if known is not None and known.object_id != owner_id and _is_a(registry, known.type_key, PERSON):
            persons.append(list(known.strong_forms()))
    if index is not None and hasattr(index, "all"):
        persons += [list(k.strong_forms()) for k in index.all() if k.object_id != owner_id and _is_a(registry, k.type_key, PERSON)]
    persons += [[name] for name, type_key in mentions if _is_a(registry, type_key, PERSON)]
    return persons


def check(items: list, *, ranges: dict, registry, labels: dict, index, eligible, mentions=()) -> Checked:
    """The three rules over the items not already dropped. `ranges` maps an item's `ikey` to the byte range of its found quote."""
    live = [i for i in items if not i.get("dropped")]
    objects = {}
    for item in live:
        if item["kind"] == "object":
            objects.setdefault(ikey(item), item)
            objects.setdefault(item["id"], item)
    owner = index.owner() if index is not None else None
    owner_id = owner.object_id if owner is not None else None
    owner_forms = list(owner.strong_forms()) if owner is not None else []

    def is_owner(token) -> bool:
        return token == OWNER_LABEL or (owner_id is not None and labels.get(token) == owner_id)

    def known_of(token):
        object_id = labels.get(token)
        return index.get(object_id) if (object_id is not None and index is not None) else None

    def item_is_owner(item) -> bool:
        return item["kind"] == "object" and is_owner(item.get("match"))

    products = assistant_forms(live, registry, labels, index, mentions)
    persons = person_forms(live, registry, labels, index, mentions, owner_id)
    chat = turns(eligible, owner_forms, products, persons)
    result = Checked(turns=len(chat.lines), assistant_turns=sum(1 for line in chat.lines if line[2] == ASSISTANT) if chat.has else 0)

    def is_task(item) -> bool:
        return item["kind"] == "object" and _is_a(registry, item.get("type"), TASK)

    tasks = [i for i in live if is_task(i) and ikey(i) in ranges]
    earlier = [i for i in items if i.get("dropped") in REASONS and is_task(i) and ikey(i) in ranges]    # the Harness pass's own check dropped them
    result.tasks = len(tasks) + len(earlier)
    links = [i for i in live if i["kind"] == "link" and i.get("type") == LINK and ikey(i) in ranges]
    dropped: dict = {}

    def task_of(link):
        item = objects.get(_ref(link, "from"))
        return item if item is not None and is_task(item) else None

    def lies_in(item, role=None) -> bool:
        place = ranges.get(ikey(item))
        turn = chat.at(place[0]) if (place is not None and chat.has) else None
        return turn is not None and (role is None or turn[1] == role)

    def named_turn(link, forms):
        # Let the later actor check evaluate a first-person statement
        # even when the extracted quote omitted the turn's speaker.
        from kos_graph.extraction import evidence, quotes

        lo, hi = ranges[ikey(link)]
        for seg in eligible.segments:
            if not seg.byte_lo <= lo <= hi <= seg.byte_lo + len(seg.text.encode()):
                continue
            prefix = seg.text.encode()[:lo-seg.byte_lo].decode().split("\n")[-1]
            turn = evidence.SPEAKER.match(quotes.decoded_text(prefix))
            return bool(turn and any(evidence._word(turn[1]) == evidence._word(f) for f in forms)
                        and evidence.FIRST.search(link.get("quote", "")))
        return False

    # rule 1: the doer is grounded
    for link in links:
        token = _ref(link, "to")
        target = objects.get(token)
        if target is not None:
            if item_is_owner(target) or not _is_a(registry, target.get("type"), PERSON):
                continue
            forms = [target["name"], *target.get("aliases", [])]
            if target.get("given"):
                forms.append(target["given"])
            known = known_of(target.get("match"))
            if known is not None:
                forms += list(known.strong_forms())
        elif is_owner(token):
            continue
        else:
            known = known_of(token)
            if known is None or known.owner or not _is_a(registry, known.type_key, PERSON):
                continue
            forms = list(known.strong_forms())
        task = task_of(link)
        quoted = [link, *([task] if task is not None else [])]
        if any(_meets(i.get("quote", ""), form) for i in quoted for form in forms):
            continue
        if chat.has and any(lies_in(i) for i in quoted) and any(_speaker_meets(s, forms) for s in chat.speakers()):
            continue
        if named_turn(link, forms):
            continue
        dropped[ikey(link)] = NOT_IN_QUOTE

    # rule 2: the owner's task from an assistant's turns
    for link in links:
        if ikey(link) in dropped or not chat.has:
            continue
        task = task_of(link)
        if task is None or task.get("match") != "new":
            continue
        token = _ref(link, "to")
        target = objects.get(token)
        if not (is_owner(token) or (target is not None and item_is_owner(target))):
            continue
        if lies_in(link, ASSISTANT) and lies_in(task, ASSISTANT):
            dropped[ikey(link)] = FROM_ASSISTANT

    # rule 3: no doer
    def proposed_can_be_doer(target) -> bool:
        """An instance of a proposed type (`type` None) is judged by the registry type its proposal sits under: person or organization or
        under one is a doer, any other registry type is not; a proposed root, an inbox entry or an unknown parent may be a team, so it is."""
        instance = target.get("instance") or {}
        proposal_id, proposal_key = instance.get("proposal"), instance.get("proposal_key")
        proposals = [i for i in items if i["kind"] == "type_proposal"]
        if proposal_key:          # staged: proposal IDs repeat across stages, the item key does not
            proposal = next((i for i in proposals if ikey(i) == proposal_key), None)
        else:
            proposal = next((i for i in proposals if i.get("id") == proposal_id), None) if proposal_id else None
        parent = proposal.get("parent") if proposal is not None else None
        if not isinstance(parent, str) or parent not in registry.object_types:
            return True
        return _is_a(registry, parent, PERSON) or _is_a(registry, parent, "organization")

    def can_be_doer(link) -> bool:
        """SPEC-103 A3 rule 3: the owner; an object (answer item or known object by label) of type person or organization or under one; a
        proposed type judged by its parent, or one the registry does not have (which may be a team). A product, a work, a content and the
        rest are not doers."""
        token = _ref(link, "to")
        if is_owner(token):
            return True
        target = objects.get(token)
        if target is not None:
            type_key = target.get("type")
            if item_is_owner(target):
                return True
            if not isinstance(type_key, str):
                return proposed_can_be_doer(target)
            if type_key not in registry.object_types:
                return True
        else:
            known = known_of(token)
            if known is None:
                return False
            type_key = known.type_key
        return _is_a(registry, type_key, PERSON) or _is_a(registry, type_key, "organization")

    doers = {ikey(l) for l in links if ikey(l) not in dropped and can_be_doer(l)}
    own_doer = {_ref(l, "from") for l in links if ikey(l) in doers}
    for task in tasks:
        key = ikey(task)
        if task.get("match") != "new" or key in own_doer:
            continue
        dropped[key] = WITHOUT_DOER
        attached = set()
        for item in live:
            if item["kind"] == "link" and key in (_ref(item, "from"), _ref(item, "to")):
                attached.add(ikey(item))
            elif item["kind"] == "value" and _ref(item, "about") == key:
                attached.add(ikey(item))
        for item in live:
            if ikey(item) in dropped:
                continue
            if item["kind"] in ("link", "value") and ikey(item) in attached:
                dropped[ikey(item)] = WITHOUT_DOER
            elif item["kind"] == "date" and (_ref(item, "about") in attached or _ref(item, "about") == key):
                dropped[ikey(item)] = WITHOUT_DOER
    result.drops = [(ikey(i), dropped[ikey(i)]) for i in live if ikey(i) in dropped]
    return result


def apply(items: list, checked: Checked) -> list:
    """Marks each dropped item `dropped: <reason>`; returns the items marked."""
    reasons = dict(checked.drops)
    marked = []
    for item in items:
        reason = reasons.get(ikey(item))
        if reason is not None and not item.get("dropped"):
            item["dropped"] = reason
            marked.append(item)
    return marked


def counts(items: list) -> dict:
    """The counts `TASKS_CHECKED` logs, from the items whose `dropped` is one of the three reasons (whoever marked them); a link, value or
    date that went with a Task is a dependent, counted apart."""
    out = {WITHOUT_DOER: 0, NOT_IN_QUOTE: 0, FROM_ASSISTANT: 0, "dependents_dropped": 0}
    for item in items:
        reason = item.get("dropped")
        if reason in REASONS:
            if reason == WITHOUT_DOER and item["kind"] != "object":
                out["dependents_dropped"] += 1
            else:
                out[reason] += 1
    return out


def log_checked(log, run: str, checked: Checked, items: list) -> dict:
    """`TASKS_CHECKED` once per note run; returns the counts (`tasks_dropped` is the number of Task items dropped, whatever the reason: a
    dropped link, value or date is no Task item)."""
    found = counts(items)
    log.event(7, "extract", "TASKS_CHECKED", run=run, tasks=checked.tasks, turns=checked.turns, assistant_turns=checked.assistant_turns, task_without_doer=found[WITHOUT_DOER],
              doer_not_in_quote=found[NOT_IN_QUOTE], owner_task_from_assistant=found[FROM_ASSISTANT],
              dependents_dropped=found["dependents_dropped"])
    return {"tasks_dropped": sum(1 for i in items if i["kind"] == "object" and i.get("dropped") in REASONS)}
