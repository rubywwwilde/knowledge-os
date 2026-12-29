"""SPEC-103 part A3: the host's task check. A Task is an assignment with a doer, and code checks what the prompt asks for.

One pure function, `check(items, *, ranges, registry, labels, index, eligible) -> Checked`, over the items of an answer whose quotes were
found. It decides two things, in this order, and marks nothing itself (`apply` does). A third check, the doer check (`doer_named`, SPEC-326 B4),
no longer drops a link: `evidence.prepare` keeps a link whose doer is not named and marks it `doer_not_named`.

2. `owner_task_from_assistant`: an `assigned_to` link to the owner from a new Task whose own quote and whose Task's quote both lie in the
   turns of an AI assistant (the assistant's advice is no promise of the owner).
3. `task_without_doer`: a new Task with no `assigned_to` link left to anyone who can be a doer. The Task is kept with its links, values and
   dates and marked `doer_not_named` (SPEC-326 B4), and so is each fact of it; only an `assigned_to` link to what cannot be a doer goes. A
   Task whose quote lies in an AI assistant's turn is dropped with all that hangs on it: advice is nobody's task until a person takes it on.

A *turn* is what a chat line opens: `**Name:**` or `[2027-01-24 10:05] Name:`. A note has turns only when it holds a turn line of the owner and
one of another speaker, so a to-do list under bold product labels has none. Logs carry counts only, never a name or a quote.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass, field

from kos_graph.extraction.draft import OWNER_LABEL, ikey
from kos_graph.extraction import normalize
from kos_graph.extraction.tasknames import LINK, TASK, _word_keys

PERSON, PRODUCT = "person", "product"
WITHOUT_DOER, FROM_ASSISTANT = "task_without_doer", "owner_task_from_assistant"
REASONS = (WITHOUT_DOER, FROM_ASSISTANT)
SPEAKER_WORDS = 4
TURN_LINE = re.compile(r"^(?:\*\*(?P<b>[^*:\n]{1,40}):\*\*|\[(?P<t>[^\]\n]{1,40})\][ \t]*(?P<p>[^:\n]{1,40}?):)", re.M)
PLAIN_TURN = re.compile(r"^(?P<p>[^:\n*\[]{1,40}?):[ \t]+\S", re.M)       # `Name: text`, a turn only when the name is a known person's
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
    unnamed: list = field(default_factory=list)    # the keys of the Tasks kept without a doer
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


def turns(eligible, owner_forms, products, persons=(), meets=None, *, plain=(), need_owner=True) -> Turns:
    """The turn lines of the eligible text. A speaker is, in this order: the owner when it meets the owner's forms; else other when it meets the
    forms of one person (`persons`, a list of form lists, one per person); else an assistant when it meets the forms of one product (`products`,
    one list per product); else other. The note has turns only with an owner line and another speaker's."""
    meets = meets or _speaker_meets
    found = []
    for segment in eligible.segments:
        taken = set()
        for match in TURN_LINE.finditer(segment.text):
            taken.add(match.start())
        for match in (PLAIN_TURN.finditer(segment.text) if plain else ()):
            speaker = match.group("p").strip()
            if match.start() in taken or not 1 <= len(speaker.split()) <= SPEAKER_WORDS:
                continue
            if meets(speaker, owner_forms) or any(meets(speaker, forms) for forms in plain):
                at = segment.byte_lo + len(segment.text[:match.start()].encode("utf-8"))
                found.append((at, speaker, OWNER if meets(speaker, owner_forms) else OTHER))
        for match in TURN_LINE.finditer(segment.text):
            bold = match.group("b") is not None
            speaker = (match.group("b") if bold else match.group("p")).strip()
            if not 1 <= len(speaker.split()) <= SPEAKER_WORDS:
                continue
            if not bold and not any(c.isdigit() for c in match.group("t")):
                continue
            at = segment.byte_lo + len(segment.text[:match.start()].encode("utf-8"))
            if meets(speaker, owner_forms):
                role = OWNER
            elif any(meets(speaker, forms) for forms in persons):
                role = OTHER                      # a speaker anything names a person is never an assistant (SPEC-103 A3)
            elif any(meets(speaker, forms) for forms in products):
                role = ASSISTANT
            else:
                role = OTHER
            found.append((at, speaker, role))
    found.sort(key=lambda line: line[0])
    if need_owner:
        if any(r == OWNER for _, _, r in found) and any(r != OWNER for _, _, r in found):
            return Turns(found)
        return Turns()
    return Turns(found) if len({s.casefold() for _, s, _ in found}) >= 2 else Turns()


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
        advice = lies_in(task, ASSISTANT)
        if advice:
            dropped[key] = WITHOUT_DOER
        else:
            result.unnamed.append(key)
        attached = set()
        for item in live:
            if item["kind"] == "link" and (key in (_ref(item, "from"), _ref(item, "to")) if advice
                                           else item.get("type") == LINK and _ref(item, "from") == key):
                attached.add(ikey(item))
            elif advice and item["kind"] == "value" and _ref(item, "about") == key:
                attached.add(ikey(item))
        for item in live:
            if ikey(item) in dropped:
                continue
            if item["kind"] in ("link", "value") and ikey(item) in attached:
                dropped[ikey(item)] = WITHOUT_DOER
            elif item["kind"] == "date" and (_ref(item, "about") in attached or advice and _ref(item, "about") == key):
                dropped[ikey(item)] = WITHOUT_DOER
    result.drops = [(ikey(i), dropped[ikey(i)]) for i in live if ikey(i) in dropped]
    return result


def apply(items: list, checked: Checked) -> list:
    """Marks each dropped item `dropped: <reason>`, and each Task kept without a doer `doer_not_named`; returns the items dropped."""
    reasons, unnamed = dict(checked.drops), set(checked.unnamed)
    marked = []
    for item in items:
        if ikey(item) in unnamed and not item.get("dropped"):
            item["doer_not_named"] = True
        reason = reasons.get(ikey(item))
        if reason is not None and not item.get("dropped"):
            item["dropped"] = reason
            marked.append(item)
    return marked


def counts(items: list) -> dict:
    """The counts `TASKS_CHECKED` logs, from the items whose `dropped` is one of the three reasons (whoever marked them); a link, value or
    date that went with a Task is a dependent, counted apart."""
    out = {WITHOUT_DOER: 0, FROM_ASSISTANT: 0, "dependents_dropped": 0}
    for item in items:
        reason = item.get("dropped")
        if reason in REASONS:
            if reason == WITHOUT_DOER and item["kind"] != "object":
                out["dependents_dropped"] += 1
            else:
                out[reason] += 1
    return out


def tasks_dropped(items: list) -> int:
    """The number of Task items left in the draft only, whatever the reason and the step: a dropped link, value or date is no Task item."""
    return sum(1 for i in items if i["kind"] == "object" and i.get("dropped") in REASONS)


def log_checked(log, run: str, checked: Checked, items: list) -> None:
    """`TASKS_CHECKED` once per note run."""
    found = counts(items)
    log.event(7, "extract", "TASKS_CHECKED", run=run, tasks=checked.tasks, turns=checked.turns, assistant_turns=checked.assistant_turns, task_without_doer=found[WITHOUT_DOER],
              owner_task_from_assistant=found[FROM_ASSISTANT], doer_not_named=len(checked.unnamed),
              dependents_dropped=found["dependents_dropped"])


# ---- the doer check (SPEC-326 B4), replacing rule 1


def _inside(needle: str, text: str) -> bool:
    fold = lambda t: " ".join(unicodedata.normalize("NFC", t or "").casefold().split())
    return bool(fold(needle)) and fold(needle) in fold(normalize.beside(text or ""))


def owner_turns(eligible, owner_forms, persons=()) -> Turns:
    """The turn lines of the note: the owner's by his forms (B1), every other speaker as other. A line `Name: text` without markup
    counts when the name is the owner's or one of `persons`' (a list of form lists). The note has turns when two different speakers
    have a line, the owner's or not."""
    return turns(eligible, owner_forms, [], [], meets=normalize.names_any, plain=list(persons), need_owner=False)


def doer_named(*, start: int, texts, doer_text, doer_forms, other_forms, other_people, chat: Turns, is_owner: bool, owner_forms) -> bool:
    """Whether the doer of an `assigned_to`, `participant_of` or `member_of` link is named, by one of these: (a) `doer_text` lies inside
    the link's or its Task's quote (`texts`), names the doer (B1, or an alias), and names neither the other end (`other_forms`) nor
    another person of the note (`other_people`, a list of form lists); (b) the quote (at byte `start`) lies in a chat turn whose speaker
    names the doer; (c) the doer is the owner and `doer_text` is null or names his forms, or the quote lies in his turn, or the note
    has no turns. A `doer_text` that names another person of the note and not the doer is never named (checked first)."""
    if doer_text and not normalize.names_any(doer_text, doer_forms) and (
            normalize.names_any(doer_text, other_forms) or any(normalize.names_any(doer_text, forms) for forms in other_people)):
        return False        # the model's own words name someone else: a swap, in any language, whatever turn the quote lies in
    if doer_text and any(_inside(doer_text, text) for text in texts if text):
        if (normalize.names_any(doer_text, doer_forms) and not normalize.names_any(doer_text, other_forms)
                and not any(normalize.names_any(doer_text, forms) for forms in other_people)):
            return True
    turn = chat.at(start) if chat.has else None
    if turn is not None and normalize.names_any(turn[0], doer_forms):
        return True
    if is_owner:
        if doer_text and normalize.names_any(doer_text, owner_forms):
            return True
        if not doer_text and (turn is None or turn[1] == OWNER):        # no `doer_text`: not against another person's turn (deviation, see IMPLEMENTATION.md)
            return True
        if turn is not None and turn[1] == OWNER:
            return True
        if not chat.has:
            return True
    return False
