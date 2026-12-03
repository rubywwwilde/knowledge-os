"""The five kinds of fact of SPEC-020: record shape, grounding, offering, identity rows and selection.

Everything here is route-independent. A route supplies the finder that matches a quote to its source
(`find`) and the evidence records; the writers of text, speech and PDF render the rows this module chooses.
"""

import json
import unicodedata
from collections import Counter

from .compact_index import encode_record
from .literal import collapse, holds
from .section_evidence import text_fault

KINDS = ("identity", "event", "quantity", "requirement", "target")
IDENTITY = ("title", "author", "date", "period", "party")
VALUE_FIELDS = ("title", "author", "date", "period", "party", "role", "force", "target", "value", "amount")
# Visible and index order of the value fields of the content kinds, then of identity.
FACT_FIELDS = ("force", "target", "value", "amount", "date", "author", "period", "party", "role")
REQUIRED = {"event": ("date",), "quantity": ("amount",), "requirement": ("force",), "target": ("target",)}
OPTIONAL = {"requirement": ("date",), "target": ("value",)}
MAX_FACTS = 16
FACT_BUDGET = 12_000  # characters of offered fact entries per synthesis request, beside the records' 60,000
CHAPTER_FACTS = 8
IDENTITY_CAPS = {"title": 1, "date": 1, "period": 1, "author": 8, "party": 12}
GROUP_ORDER = ("title", "author", "date", "period", "party")


def label(field):
    return field.title()


CONTENT_KINDS = ("requirement", "quantity", "event", "target")
# The order in which the five lists of a discovery answer become facts (SPEC-020): it sets the stable ordinals,
# the offering round-robin, the aliases and the order of the identity facts.
READ_ORDER = ("identity", *CONTENT_KINDS)
MAX_IDENTITY = 6
IDENTITY_QUOTE = 320  # an identity record's quote may hold a party's whole defining passage; other quotes stay 160
# The fields of one record per list, in the order the answer writes them; `quote` and `statement` are not values.
LIST_FIELDS = {
    "identity": ("field", "value", "role", "quote"),
    "requirement": ("statement", "quote", "force", "date"),
    "quantity": ("statement", "quote", "amount"),
    "event": ("statement", "quote", "date"),
    "target": ("statement", "quote", "target", "value"),
}
_PLAIN_VALUES = ("value", "role", "force", "target", "amount", "date")


def _string(low, high):
    return {"type": "string", "minLength": low, "maxLength": high}


def _record_schema(kind):
    properties = {}
    for name in LIST_FIELDS[kind]:
        if name == "field":
            properties[name] = {"type": "string", "enum": list(IDENTITY)}
        elif name == "statement":
            properties[name] = _string(0, 80)
        elif name == "quote":
            properties[name] = _string(1, IDENTITY_QUOTE if kind == "identity" else 160)
        else:
            properties[name] = _string(0, 120)
    return {"type": "object", "required": list(properties), "properties": properties,
            "additionalProperties": False}


def _list_limit(kind):
    return MAX_IDENTITY if kind == "identity" else MAX_FACTS


FACTS_SCHEMA = {
    "type": "object", "required": list(READ_ORDER), "additionalProperties": False,
    "properties": {kind: {"type": "array", "maxItems": _list_limit(kind), "items": _record_schema(kind)}
                   for kind in READ_ORDER},
}

FACTS_PROMPT = """
Besides the fragments, return `facts`: an object of five lists, `identity`, `requirement`, `quantity`, `event` and
`target`. Each list holds records of its own kind only, of what the source itself states; a record carries only its
kind's fields, and an optional value is an empty string when absent. Spend the bound stated below on coverage
first: one fact of each content kind the window states, in the order requirement, quantity, event, target; then the
rest in the same order. The bound counts the four content lists together. The identity list is outside it and holds
at most 6 records, only those this window states: the title, the document's date or period, the parties with their
roles, then authors. Every record has exactly one exact quote that contains every value of
the record: at most 160 characters, and for an identity record at most 320, so that a party's defining passage (its
name, registration and address, then its role) fits one quote. A value is copied exactly from the quote, in the source's own characters, and is at most 120 characters.
Nothing is computed, compared, totalled, converted or resolved; a relative date stays as written. A statement is one
short sentence in the source language of at most 80 characters, and says what its quote says. Beyond the quote it
may add only what the same fragment or section states: the referent of a word in the quote (a pronoun or a short
reference such as "she", "this", "the firm", "that case"); the rest of the quoted sentence (its subject, object,
condition or qualifier); and what the headings above the quote name, a table's row and column headings (a unit that
only the column heading states, too) and the heading of the section that holds the quote. It adds no other claim, no
voice the source does not give, and nothing worked out.
Whose statement: a fact is what the document states in its own voice. A statement made in another voice (a reader's
comment, a quoted person, one side's estimate, offer or proposal) is a fact only with that voice named in the
statement, as the source names it; otherwise leave it out. In the record of a meeting, call, interview or
correspondence, what a participant states as the document's business is the document's own voice: a clause read out, a
rule stated, a decision recorded. Name the speaker only for one participant's own view, estimate, offer or proposal.
identity records are {field, value, role, quote} and have no statement. field is exactly one of title (the document's
own title), author (an author of this document, not of a work it cites, and only where the source names authorship),
date (the date of the whole document: when it is dated, made, signed, issued or published, as written; never the date
heading of an entry, message, update or comment), period (the period the document states it covers; never one worked
out from first and last entries) or party (a side of the document itself: a contract party, a correspondent, a
participant, a signer, sender or keeper of the minutes). A signer or minute-keeper is a party, never the author. role
is allowed only beside party; give it whenever the source states one, as written, in this order of preference: (1) the
side the source assigns to the party (such as the Supplier or the Client); otherwise (2) the organisation it acts for
or its function, as written beside it; and only when the source states neither for that party, (3) its address,
postal or e-mail. A party's name is never an address, no organisation is worked out from an e-mail domain, and a role
is never a header label such as From, To or Cc.
requirement records are {statement, quote, force, date}: what something or someone must, shall, should, may or must
not do. force is a modal or deontic expression as written, negation included (must, shall, may, need to, is required
to, is prohibited from, and their equivalents in any language). date is the requirement's own time limit as written,
or empty. A requirement is not an outcome, and a dated obligation is never an event. Not a requirement: an imperative
step of a procedure, an exercise or a how-to, a site, cookie or privacy notice, a request, promise or intention
someone voices in conversation, a "Required" or "Optional" marker (in a table column or as a label before a name) which
is not a force, or a present-tense description; a delay inside a procedure is not a time limit. A rule stated or read
out in a meeting or call is a requirement like any other. Contract defined terms and the steps of a procedure are no
facts.
quantity records are {statement, quote, amount}: a stated amount with its unit or currency as written (money, counts,
durations, rates, limits, measurements, percentages). In a table, the cell's value. Never a sum, difference, average,
conversion, ratio or trend the source does not state.
event records are {statement, quote, date}: something that happened or is to happen, with its date or time as
written, including what happened on the dated heading of a diary entry, message or update. Never the document's own
date, a requirement's time limit or an accepted action's due date.
target records are {statement, quote, target, value}: a place a reader would go to (a section, clause, table, figure,
exercise, endpoint, parameter, link, URL or other document), with value only when the source states what is there
(a parameter's default is its value); otherwise empty.
When the source revises a value, give the value in force at the end and quote the revising passage."""


def fact_bound(characters):
    """How many facts one discovery answer may hold: `min(16, 6 + floor(C / 1000))`, C the source characters of
    the window, or of the part when SPEC-017 splits it."""
    return min(MAX_FACTS, 6 + characters // 1000)


def bound_note(characters):
    return (f"\nReturn at most {fact_bound(characters)} facts in the four content lists together, and at most "
            f"{MAX_IDENTITY} identity records, for this window.")


CHOOSE_PROMPT = (" Each row may offer facts, each with an id, a kind and values and no quotes. In every chapter's "
                 "`facts`, choose by id at most 8 of the offered facts a reader of that topic would look for: dates of "
                 "consequential events, amounts and limits, every requirement with its force, and the targets and "
                 "values a reader would look up. Choose only facts of the fragments the chapter cites, and never "
                 "choose the same fact for two chapters. Do not choose a fact whose value another offered fact "
                 "revises (a correction, a later price, a later agreement); choose the revising one, judging the "
                 "revision by the facts' content and the records they come from, not by the order of offering. "
                 "Facts are copied as offered: never reword, combine or "
                 "compute them. Use an empty array when none applies. In chapter titles and summaries and in overview statements, "
                 "state no ranking, comparison, trend, range or total the source does not state, even when the "
                 "records or the offered facts make one easy to work out; state an assumption, condition, offer or "
                 "proposal as such, never as a duty or a decision; and name the person or source a claim belongs to, "
                 "as the source names them.")


def collapse_facts(facts):
    """Collapse every run of whitespace (the literal rule's set, LF and tab included) in the statements and values
    of the facts of an answer, before any rule checks them. Quotes and the identity `field` are left as written."""
    if type(facts) is dict:
        for rows in facts.values():
            if type(rows) is not list:
                continue
            for row in rows:
                if type(row) is not dict:
                    continue
                for name in ("statement", *_PLAIN_VALUES):
                    if type(row.get(name)) is str:
                        row[name] = collapse(row[name])
    return facts


def _controlled(text):
    return any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in text)


def shape_fault(facts, limit=MAX_FACTS):
    """(field, rule) of the first rule the `facts` object of an answer breaks, or None. `limit` is the bound B of
    the four content lists together. A control character left in a statement or value is no fault of the answer:
    `ground` drops that fact; an empty required value is dropped there too (`fact_fields`)."""
    if type(facts) is not dict:
        return "facts", "type"
    if facts.keys() != set(READ_ORDER):
        return "facts", "keys"
    for kind in READ_ORDER:
        if type(facts[kind]) is not list:
            return f"{kind}_list", "type"
        if len(facts[kind]) > _list_limit(kind):
            return f"{kind}_list", "count"
    if sum(len(facts[kind]) for kind in CONTENT_KINDS) > min(limit, MAX_FACTS):
        return "facts", "count"
    for kind in READ_ORDER:
        for row in facts[kind]:
            if type(row) is not dict:
                return f"{kind}_list", "type"
            if row.keys() != set(LIST_FIELDS[kind]):
                return f"{kind}_list", "keys"
            for name in LIST_FIELDS[kind]:
                text = row[name]
                if name == "field":
                    if type(text) is not str:
                        return name, "type"
                    if text not in IDENTITY:
                        return name, "enum"
                elif name == "quote":
                    if rule := text_fault(text, IDENTITY_QUOTE if kind == "identity" else 160, quote=True):
                        return name, rule
                elif type(text) is not str:
                    return name, "type"
                elif name == "statement" and kind != "identity":
                    if (rule := text_fault(text, 80)) and rule != "control":
                        return name, rule
                elif text and ((rule := text_fault(text, 120)) and rule != "control"):
                    return name, rule
    return None


def read_lists(facts):
    """The facts of a shape-checked answer as rows, read in the order identity, requirement, quantity, event,
    target, each list in answer order (a missing `facts` key reads as five empty lists). A row is the earlier single
    record: `{kind, statement, quote, <value field>: [{"value"}] or []}`."""
    rows = []
    for kind in READ_ORDER:
        for source in (facts or {}).get(kind, ()):
            row = {"kind": kind, "statement": source.get("statement", ""), "quote": source["quote"],
                   **{name: [] for name in VALUE_FIELDS}}
            if kind == "identity":
                row[source["field"]] = [{"value": source["value"]}] if source["value"] else []
                if source["role"]:
                    row["role"] = [{"value": source["role"]}]
            else:
                for name in LIST_FIELDS[kind][2:]:
                    if source[name]:
                        row[name] = [{"value": source[name]}]
            rows.append(row)
    return rows


def _kind_fault(kind, present):
    """(field, rule) when the filled value fields are not exactly those the kind needs, else None. The per-kind
    lists make a field of another kind impossible; what is left is an empty required value, or an identity `role`
    beside a field other than `party`."""
    if kind == "identity":
        main = present & set(IDENTITY)
        if len(main) != 1:
            return "kind", "fields"
        if present - main - ({"role"} if "party" in main else set()):
            return "kind", "fields"
        return None
    allowed = set(REQUIRED[kind]) | set(OPTIONAL.get(kind, ()))
    if not set(REQUIRED[kind]) <= present or present - allowed:
        return "kind", "fields"
    return None


def ground(rows, find, rejected):
    """Ground the facts of one answer against their source.

    `find(quote)` returns `(owner, evidence)` for the one match of a quote, else None; `owner` names the
    fragment or section that holds it and `evidence` is the record the route publishes. `rejected(check)`
    counts a dropped fact. Returns facts in the stored form, without IDs, in answer order:
    `{"kind", "statement", "evidence": [the one record], "owner", <field>: {"value", "evidence"}}`.
    """
    kept = []
    for row in rows:
        if _kind_fault(row["kind"], {name for name in VALUE_FIELDS if row[name]}):
            # Fields that are not exactly the kind's: this one fact is dropped, the answer stays valid.
            rejected("fact_fields")
            continue
        if _controlled(row["statement"]) or any(_controlled(row[name][0]["value"]) for name in VALUE_FIELDS
                                                 if row[name]):
            rejected("fact_value")
            continue
        match = find(row["quote"])
        if match is None:
            rejected("fact_without_evidence")
            continue
        owner, records = match[0], [match[1]]
        fact = {"kind": row["kind"], "statement": collapse(row["statement"]), "evidence": records, "owner": owner}
        valid = True
        for field in VALUE_FIELDS:
            if not row[field]:
                continue
            value = row[field][0]["value"]
            record = next((item for item in records if holds(value, item["quote"])), None)
            if record is None:
                required = row["kind"] == "identity" and field in IDENTITY or field in REQUIRED.get(row["kind"], ())
                rejected("fact_value")
                if required:
                    valid = False
                    break
                continue
            fact[field] = {"value": value, "evidence": [record]}
        if valid:
            kept.append(fact)
    return kept


def number(facts, ordinals):
    """Give each fact its stable `<owner>.k<ordinal>` ID in answer order and drop the `owner` key."""
    result = []
    for fact in facts:
        owner = fact["owner"]
        ordinals[owner] += 1
        record = {"id": f"{owner}.k{ordinals[owner]}"}
        record.update({key: value for key, value in fact.items() if key != "owner"})
        if record["kind"] == "identity" and not record["statement"]:
            del record["statement"]
        result.append(_ordered(record))
    return result


def _ordered(fact):
    head = {key: fact[key] for key in ("id", "kind", "statement", "evidence") if key in fact}
    for field in FACT_FIELDS + ("title",):
        if field in fact:
            head[field] = fact[field]
    return head


def owner_of(identifier):
    return identifier.rsplit(".k", 1)[0]


def entry(fact):
    """What a request offers of a content fact: kind, statement and values, no quotes."""
    return {"kind": fact["kind"], "statement": fact["statement"],
            **{field: fact[field]["value"] for field in FACT_FIELDS if field in fact}}


def _line(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def round_robin(sids, order):
    """The stable IDs in the order they are offered: the first fact of each fragment in source order, then the
    second of each, and so on."""
    queues = {}
    for sid in sids:
        queues.setdefault(owner_of(sid), []).append(sid)
    ordered = sorted(queues, key=lambda owner: order.get(owner, len(order)))
    picked = []
    depth = 0
    while any(depth < len(queues[owner]) for owner in ordered):
        for owner in ordered:
            if depth < len(queues[owner]):
                picked.append(queues[owner][depth])
        depth += 1
    return picked


def offer(lines, fact_sets, budget, order):
    """Add fact entries to the request rows within `budget` characters.

    `lines` are JSON object lines, `fact_sets[i]` maps stable IDs to entries offered with row i; the entries add at most
    `budget` characters (a budget of their own, beside the records' 60,000). Entries are
    taken round-robin over fragments in source order (the first fact of each fragment, then the second),
    stopping at the first that does not fit. Aliases `x1, x2, ...` follow the order of appearance. Returns
    `(lines, aliases, offered)` with `aliases` mapping an alias to its stable ID.
    """
    rows = {}
    for index, facts in enumerate(fact_sets):
        for sid, item in facts.items():
            rows[sid] = (index, item)
    picked = round_robin(list(rows), order)
    chosen = []
    base = len("\n".join(lines))
    for sid in picked:
        trial = _render(lines, rows, [*chosen, sid])[0]
        if len("\n".join(trial)) - base > budget:
            break
        chosen.append(sid)
    rendered, aliases = _render(lines, rows, chosen)
    return rendered, aliases, len(chosen)


def _render(lines, rows, chosen):
    wanted = sorted(chosen, key=lambda sid: (rows[sid][0], picked_key(sid)))
    aliases = {}
    per_row = {}
    for position, sid in enumerate(wanted, 1):
        alias = f"x{position}"
        aliases[alias] = sid
        per_row.setdefault(rows[sid][0], []).append({"id": alias, **rows[sid][1]})
    result = []
    for index, line in enumerate(lines):
        if index in per_row:
            line = line[:-1] + ',"facts":' + _line(per_row[index]) + "}"
        result.append(line)
    return result, aliases


def picked_key(sid):
    owner, _, ordinal = sid.rpartition(".k")
    return owner, int(ordinal)


# --- identity rows ---------------------------------------------------------------------------------------

def key_of(value):
    """The credits' own equality key: NFC, then casefold, then collapse."""
    return collapse(unicodedata.normalize("NFC", value).casefold())


def position(row):
    spans = [(item["start_byte"], item["end_byte"]) for items in row["evidence"].values() for item in items]
    return min(spans)


def fact_row(fact):
    """A row of the stored fact: ordered visible values and the evidence of each field."""
    values = {field: fact[field]["value"] for field in (*("title",), *FACT_FIELDS) if field in fact}
    evidence = {field: list(fact[field]["evidence"]) for field in values}
    if fact["kind"] != "identity":
        evidence = {"statement": list(fact["evidence"]), **evidence}
    row = {"id": fact.get("id"), "kind": fact["kind"], "values": values, "evidence": evidence,
           "source": "fact"}
    if fact["kind"] != "identity":
        row["statement"] = fact["statement"]
    return row


def credit_rows(credits):
    """Rows for every credit with native evidence, in title, authors, date order."""
    rows = []
    for role, items in (("title", [credits.get("title")]), ("author", credits.get("authors", [])),
                        ("date", [credits.get("date")])):
        for item in filter(None, items):
            if item["evidence"].get("source") == "native":
                rows.append({"id": None, "kind": "identity", "values": {role: item["value"]},
                             "evidence": {role: [item["evidence"]]}, "source": "credit"})
    return rows


def identity_rows(credits, facts, counts, withheld=()):
    """The identity rows of a note, in order title, authors, date, period, parties (SPEC-020).

    `credits` is `document_credits` output, `facts` the identity facts that survived review, `withheld` the
    credit roles whose values conflicted. Counts `identity_conflict` and `identity_dropped`.
    """
    rows = {group: credit_rows_for(credits, group) for group in GROUP_ORDER}
    pool = {group: [] for group in GROUP_ORDER}
    for fact in facts:
        row = fact_row(fact)
        pool[next(field for field in IDENTITY if field in row["values"])].append(row)
    for group in pool:
        # "First" is the identity row order: smallest position, then the tie-break bytes (SPEC-020).
        pool[group].sort(key=lambda row: (position(row), tie_key(row)))
    for role in ("title", "date"):
        credit = credits.get(role)
        if credit:
            for row in pool[role]:
                if key_of(row["values"][role]) != key_of(credit["value"]):
                    counts["identity_conflict"] += 1
            continue
        if role in withheld:
            counts["identity_dropped"] += len(pool[role])
            continue
        if pool[role]:
            # The first fact of the role fills the gap; later facts of the role, whatever their key, are dropped.
            rows[role].append(pool[role][0])
            counts["identity_dropped"] += len(pool[role]) - 1
    taken = {key_of(row["values"]["author"]) for row in rows["author"]}
    for row in pool["author"]:
        key = key_of(row["values"]["author"])
        if key not in taken:
            taken.add(key)
            rows["author"].append(row)
    for group in ("period", "party"):
        taken = set()
        for row in pool[group]:
            key = key_of(row["values"][group])
            if key not in taken:
                taken.add(key)
                rows[group].append(row)
    result = []
    for group in GROUP_ORDER:
        group_rows = sorted(rows[group], key=lambda row: (position(row), tie_key(row)))
        fact_sourced = 0
        for row in group_rows:
            if row["source"] == "fact":
                fact_sourced += 1
                if fact_sourced > IDENTITY_CAPS[group]:
                    counts["identity_dropped"] += 1
                    continue
            result.append(row)
    return result


def credit_rows_for(credits, group):
    return [row for row in credit_rows(credits) if group in row["values"]]


# --- content selection -----------------------------------------------------------------------------------

def tie_key(row):
    """The bytes that break a tie of source position (PDF, and the provisional order on text and speech):
    `encode_record([K, values, ranges])`, the visible values decoded once in index field order (`statement` first
    when present) and the `[start_byte, end_byte]` lists of each field's evidence."""
    values = {**({"statement": row["statement"]} if "statement" in row else {}), **row["values"]}
    ranges = {field: [[item["start_byte"], item["end_byte"]] for item in items]
              for field, items in row["evidence"].items()}
    return encode_record([row["kind"], values, ranges])


def identical(row):
    return (row["kind"], tuple(row["values"].items()),
            tuple(tuple((item["start_byte"], item["end_byte"]) for item in items)
                  for items in row["evidence"].values()))


def choose(topics, cap, counts):
    """Order, de-duplicate and cap the content facts of Contents rows.

    `topics` lists, per Contents row in order, its candidate rows. De-duplication keeps the first of identical
    rows, the total cap keeps facts round-robin (the first fact of each row, then the second). Returns the
    rows per topic in source order, and counts `facts_duplicate` and `facts_trimmed`.
    """
    seen = set()
    ordered = []
    for rows in topics:
        kept = []
        for row in sorted(rows, key=lambda item: (position(item), tie_key(item))):
            if identical(row) in seen:
                counts["facts_duplicate"] += 1
                continue
            seen.add(identical(row))
            kept.append(row)
        ordered.append(kept)
    total = sum(len(rows) for rows in ordered)
    if total > cap:
        keep = set()
        depth = 0
        while len(keep) < cap:
            for index, rows in enumerate(ordered):
                if depth < len(rows) and len(keep) < cap:
                    keep.add((index, depth))
            depth += 1
        counts["facts_trimmed"] += total - cap
        ordered = [[row for depth, row in enumerate(rows) if (index, depth) in keep]
                   for index, rows in enumerate(ordered)]
    return ordered


def cap_for(eligible_bytes):
    return min(48, 4 + eligible_bytes // 500)


def discovery_counts(facts):
    """`facts_<kind>` for each of the five kinds, from the facts kept in one discovery window."""
    counted = Counter(fact["kind"] for fact in facts)
    return {f"facts_{kind}": counted[kind] for kind in READ_ORDER}


def kind_counts(rows):
    counted = Counter(row["kind"] for row in rows)
    return {f"facts_{kind}": counted[kind] for kind in KINDS[1:]}


def required_fields(fact):
    """The value fields a fact cannot lose: its kind's required ones, or the one main identity value."""
    if fact["kind"] == "identity":
        return tuple(field for field in IDENTITY if field in fact)
    return REQUIRED[fact["kind"]]


# --- rows of a note --------------------------------------------------------------------------------------

def plan_rows(chapters, fragments, credits, eligible_bytes, counts):
    """Choose the identity rows and the nested rows of each Contents row (SPEC-020), before any evidence
    is registered. `chapters` are the guide's chapters in Contents order; their `facts` are stable IDs."""
    store = {fact["id"]: fact for entry in fragments.values() for fact in entry.get("facts", ())}
    identity = identity_rows(credits, [fact for fact in store.values() if fact["kind"] == "identity"], counts,
                             credits.get("withheld", ()))
    topics = [[fact_row(store[sid]) for sid in chapter.get("facts", ()) if sid in store] for chapter in chapters]
    return identity, choose(topics, cap_for(eligible_bytes), counts)


def register(rows, index):
    """Bind the evidence of each published row to spans of `index` (text or speech)."""
    for row in rows:
        row["support"] = {field: index.links(evidence) for field, evidence in row["evidence"].items()}


def bindings(row, ids):
    return {field: sorted({ids[ref] for ref in refs}) for field, refs in row["support"].items()}


def final_key(row, ids):
    """The order key of a row of text or speech: its smallest span ID, then the bytes of
    `encode_record([K, values, bindings])` (the guide record without its row ID, values decoded once)."""
    bound = bindings(row, ids)
    values = {**({"statement": row["statement"]} if "statement" in row else {}), **row["values"]}
    return (min(i for found in bound.values() for i in found), encode_record([row["kind"], values, bound]))


_ESCAPES = str.maketrans({char: f"\\u{ord(char):04x}" for char in "-<>&"})


def sequence(identity, nested, ids):
    """The Contents rows of the facts in visible order, numbered `k1, k2, ...`: the identity rows first
    (title, authors, date, period, parties; each group by smallest span ID), then, per Contents row, its nested
    rows by final key. Returns `(identity rows, nested rows per topic)` with `row["id"]` set."""
    def smallest(row):
        return min(i for found in bindings(row, ids).values() for i in found)

    grouped = []
    for group in GROUP_ORDER:
        grouped.extend(sorted((row for row in identity if group in row["values"]),
                              key=lambda row: final_key(row, ids)))
    nested = [sorted(rows, key=lambda row: final_key(row, ids)) for rows in nested]
    ordinal = 0
    for row in [*grouped, *(row for rows in nested for row in rows)]:
        ordinal += 1
        row["id"] = f"k{ordinal}"
    return grouped, nested


def published_event(trace, route, counts, identity, nested, cap, fragments=None):
    """One `HEADER_FACTS_PUBLISHED` event per description: counts and codes only."""
    rows = [row for topic in nested for row in topic]
    discovered = counts.get("discovered", sum(len(entry.get("facts", ())) for entry in (fragments or {}).values()))
    if trace:
        trace(9, "HEADER_FACTS_PUBLISHED", route=route, facts_discovered=discovered,
              facts_chosen=counts.get("chosen", 0),
              facts_dropped=counts.get("dropped", 0) + counts.get("facts_duplicate", 0),
              facts_trimmed=counts.get("facts_trimmed", 0), facts_cap=cap, facts=len(rows),
              **kind_counts(rows), identity_rows=len(identity),
              identity_conflict=counts.get("identity_conflict", 0),
              identity_dropped=counts.get("identity_dropped", 0))


def finish_pdf(toc, credits, withheld, counts, trace):
    """Choose the facts a PDF note shows and keep only those in `section_toc` (SPEC-020, PDF).

    A section keeps its shown facts in source order; identity rows are returned for the Contents list.
    """
    store = {fact["id"]: fact for entry in toc.values() for fact in entry.get("facts", ())}
    identity = identity_rows(credits, [fact for fact in store.values() if fact["kind"] == "identity"], counts,
                             withheld)
    topics = [[fact_row(fact) for fact in entry.get("facts", ()) if fact["kind"] != "identity"]
              for entry in toc.values()]
    counts["chosen"] = sum(map(len, topics))
    cap = cap_for(sum(entry["eligible_bytes"] for entry in toc.values()))
    nested = choose(topics, cap, counts)
    keep = {row["id"] for rows in nested for row in rows} | {row["id"] for row in identity
                                                              if row["source"] == "fact"}
    for entry in toc.values():
        kept = [fact for fact in entry.get("facts", ()) if fact["id"] in keep]
        kept.sort(key=lambda fact: (position(fact_row(fact)), tie_key(fact_row(fact))))
        if kept:
            entry["facts"] = kept
        else:
            entry.pop("facts", None)
    published_event(trace, "pdf", counts, identity, nested, cap)
    return identity


def pdf_records(toc, identity):
    """The top-level `facts` of a PDF note of fact version 2 (SPEC-073), and the sections' `facts` removed.

    Identity rows first, in the order `identity_rows` returned them, then each section's other facts in its
    kept order. A record keeps its fact version 1 body, gets `id` `k1, k2, ...`, `source`, `topic` (the key of
    the section that holds it, for a fact) and `anchors`: every section whose byte range holds a byte of the
    record's evidence."""
    from .header_items import anchor_key

    sections = [(key, entry["start_byte"], entry["end_byte"]) for key, entry in toc.items()]

    def anchors(record):
        spans = []
        for name, value in record.items():
            if name == "evidence":
                spans.extend((item["start_byte"], item["end_byte"]) for item in value)
            elif isinstance(value, dict) and "evidence" in value:
                evidence = value["evidence"]
                spans.extend((item["start_byte"], item["end_byte"])
                             for item in (evidence if isinstance(evidence, list) else [evidence]))
        return sorted({key for lo, hi in spans for key, start, end in sections if start < hi and lo < end},
                      key=anchor_key)

    stored = {fact["id"]: (key, fact) for key, entry in toc.items() for fact in entry.get("facts", ())}
    records = []
    for row in identity:
        if row["source"] == "credit":
            (field, value), = row["values"].items()
            record = {"kind": "identity", "source": "credit",
                      field: {"value": value, "evidence": row["evidence"][field][0]}}
        else:
            key, fact = stored[row["id"]]
            record = {"kind": fact["kind"], "source": "fact", "topic": key,
                      **{name: item for name, item in fact.items() if name not in ("id", "kind")}}
        records.append(record)
    for key, entry in toc.items():
        for fact in entry.get("facts", ()):
            if fact["kind"] != "identity":
                records.append({"kind": fact["kind"], "source": "fact", "topic": key,
                                **{name: item for name, item in fact.items() if name not in ("id", "kind")}})
    result = [{"id": f"k{number}", **record, "anchors": anchors(record)} for number, record in enumerate(records, 1)]
    for entry in toc.values():
        entry.pop("facts", None)
    return result
