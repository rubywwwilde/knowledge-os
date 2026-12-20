"""The second look by the model (SPEC-069 amendment 28, revision 2): a pick the merge guard refuses is not refused outright.

Step 11 decides the answer's items twice over the same index. Round 1 is revision 1's decision and only finds the *refused picks*
(`matching.decide(refusals=...)`); this module then asks the job's own model once per note run whether each found object and the known
object it picked are one individual, and checks that a "same" comes with a quote that code finds in this note (step 10's finder). Round 2
decides again with the confirmed picks (`matching.decide(confirmed=...)`). A request that fails, an answer that fails the check and a
"same" with no quote found all leave revision 1's outcome (the pick refused, a new object with a pair).

Cross-source person decisions also require independent identification in both passages. No log line holds a form, a quote, a name or a label.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from kos_graph import log
from kos_graph.extraction import egress as egress_mod, model as model_mod, persist, prompt as prompt_mod, quotes, scriptguard
from kos_graph.extraction.draft import MAX_QUOTE
from kos_graph.extraction.normalize import keys_of, spelling_variant

SECOND_LOOK_MAX_PAIRS = 20
MAX_PASSAGES = 2
STAGE = "second_look"
NONE_TEXT = "(none)"
NO_PASSAGE = "(no passage)"
VERSION_FLOOR = {2: (2, 5), 3: (3, 5)}      # the first version of each major part whose `model` picks passed the merge guard (revision 4: a hint form is no evidence)

# the reasons of an unconfirmed pair and the outcomes, as the draft keeps them
REASONS = ("identity_uncertain", "not_same", "no_quote", "quote_too_long", "quote_not_found", "not_answered", "answer_invalid", "call_failed", "no_answer")


def version_passes(version) -> bool:
    """Whether a draft of this extractor version holds `model` picks that the merge guard let pass: the dotted parts compared as numbers
    within the version's own major part (a `2.x` draft passes at `2.5` or later, a `3.x` draft at `3.5` or later)."""
    try:
        parts = tuple(int(p) for p in str(version).split("."))
    except ValueError:
        return False
    floor = VERSION_FLOOR.get(parts[0]) if parts else None
    return floor is not None and parts >= floor


def _decided_by_code(row) -> bool:
    if row["decision"] in ("new", "unsure"):
        return True
    if row["decision"] != "enriched":
        return False
    if row["layer"] in ("rule", "placeholder"):
        return True
    return row["layer"] == "model" and version_passes(row["extractor_version"])


def passages(store, object_id: str, own_content_id: str, judged: dict | None, counted: set | None = None) -> tuple:
    """`(texts shown, passages withheld)` for one known object: its draft items of other contents decided by code, in a complete draft,
    with a found quote of 1 to `MAX_QUOTE` characters, ordered by draft and item; those whose source the egress answer does not allow are
    withheld. The first is shown, then the last whose source differs from the first's, else the last whose text differs from the first's.
    `counted` (the note run's set of withheld rows, by draft and item) makes each withheld row count once however many pairs show its
    object (amendment 28, acceptance D1); with None every row counts."""
    own = own_content_id.split(":", 1)[-1]
    rows = store.q(
        "SELECT i.draft_id AS draft_id, i.item_id AS item_id, i.quote AS quote, i.decision AS decision, i.layer AS layer, d.source_content_id AS source, "
        "d.extractor_version AS extractor_version FROM draft_items i JOIN draft_drafts d ON d.draft_id = i.draft_id "
        "WHERE i.kind = 'object' AND i.object_id = ? AND i.quote_found = 1 AND d.status = 'complete' "
        "AND length(i.quote) BETWEEN 1 AND ? ORDER BY i.draft_id, i.item_id", (object_id, MAX_QUOTE))
    rows = [r for r in rows if str(r["source"]).split(":", 1)[-1] != own and _decided_by_code(r)]
    allowed = [r for r in rows if judged is None or bool(judged.get(str(r["source"]).split(":", 1)[-1]))]
    gone = [r for r in rows if not (judged is None or bool(judged.get(str(r["source"]).split(":", 1)[-1])))]
    if counted is None:
        withheld = len(gone)
    else:
        fresh = [(r["draft_id"], r["item_id"]) for r in gone if (r["draft_id"], r["item_id"]) not in counted]
        counted.update(fresh)
        withheld = len(fresh)
    if not allowed:
        return [], withheld
    first, shown = allowed[0], [allowed[0]]
    other = [r for r in allowed[1:] if r["source"] != first["source"]] or [r for r in allowed[1:] if r["quote"] != first["quote"]]
    if other and MAX_PASSAGES > 1:
        shown.append(other[-1])
    return [r["quote"] for r in shown], withheld


def _aliases(known) -> str:
    return "; ".join(known.aliases) if known.aliases else NONE_TEXT


def _render(pair_id: str, item: dict, label: str, known, texts: list) -> str:
    own = item.get("quote_at_range") or item.get("quote") or ""
    lines = [pair_id, f"found: {item['type']} | {item['name']} | aliases: {'; '.join(item.get('aliases') or []) or NONE_TEXT}",
             f"found in: {own}", f"known: {label} | {known.type_key} | {known.name} | aliases: {_aliases(known)}"]
    lines += [f"known from: {t}" for t in texts] or [f"known from: {NO_PASSAGE}"]
    return "\n".join(lines)


@dataclass
class Pair:
    id: str
    ident: str
    object_id: str
    item: dict
    outcome: str | None = None
    reason: str | None = None
    same: bool | None = None
    quote: str | None = None
    found: object = None             # quotes.Found of a "same" quote that was checked
    confirmed: bool = False
    cause: str | None = None         # `merge_unquoted`, `alias_hint` (revision 4), `name_ungrounded` (amendment 29) or `form_weak` (amendment 29, revision 2)


@dataclass
class Looked:
    """What the second look came to, before round 2."""
    pairs: list = field(default_factory=list)
    not_asked: dict = field(default_factory=dict)        # (item key, object ID) -> over_bound | not_shown
    causes: dict = field(default_factory=dict)           # (item key, object ID) -> cause, of round 1 (revision 4)
    refused_keys: set = field(default_factory=set)       # (item key, object ID) of round 1
    order: list = field(default_factory=list)            # the same, in answer order
    calls: list = field(default_factory=list)
    digest: str = ""
    text: str = ""
    cost: str = "-"
    passages_shown: int = 0
    passages_withheld: int = 0
    objects_without_passage: int = 0

    @property
    def confirmed(self) -> frozenset:
        return frozenset((p.ident, p.object_id) for p in self.pairs if p.confirmed)


def _source_of(params, run):
    """`(source, kind)` of the request: the live pass's, the real run's, an injected answer's, or `(None, "none")` (no answer, no request)."""
    if getattr(params, "live_source", None) is not None:
        return params.live_source, "live"
    if not getattr(params.source, "injected", False):
        return params.source, "real"
    text = getattr(params.source, "second_look_text", None)
    if text is None:
        return None, "none"
    return model_mod.InjectedAnswer(text, run), "injected"


def check_answer(text: str, pairs: list, read) -> str | None:
    """Applies one answer to the asked pairs: sets each pair's `same`, `quote`, `found`, `confirmed`, `outcome` and `reason`. Returns None, or
    `answer_invalid` when the whole answer is invalid (not JSON, not an object, no `pairs` list; every pair then has that reason)."""
    ids = {p.id: p for p in pairs}
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        body = None
    entries = body.get("pairs") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        for p in pairs:
            p.outcome, p.reason = "refused", "answer_invalid"
        return "answer_invalid"
    seen: dict = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"] in ids:
            seen.setdefault(entry["id"], []).append(entry)
    for p in pairs:
        given = seen.get(p.id, [])
        p.outcome = "refused"
        if not given:
            p.reason = "not_answered"
            continue
        entry = given[0]
        if len(given) > 1 or not isinstance(entry.get("same"), bool):
            p.reason = "answer_invalid"
            continue
        p.same = entry["same"]
        if not p.same:
            p.reason = "not_same"
            continue
        quote = entry.get("quote")
        if isinstance(quote, str):
            p.quote = quote
        if not isinstance(quote, str) or not quote.strip():
            p.reason = "no_quote"
        elif len(quote) > MAX_QUOTE:
            p.reason = "quote_too_long"
        else:
            p.found = quotes.find(read.eligible, read.fragments, quote)
            if not p.found.found:
                p.reason = "quote_not_found"
            else:
                p.confirmed, p.outcome, p.reason = True, None, None      # the outcome is given by round 2
    return None


def _minted_label(label_of: dict, minted: dict, object_id: str, labels: dict | None) -> str:
    """A label for the second look only, for a spelling variant's known person the candidate block did not show: `V1`, `V2`..., none of the
    run's labels, the same for one object. It is displayed in the pair and never read back: the answer is keyed by the pair ID, and the label
    is written nowhere as a match."""
    if object_id not in minted:
        taken = set(labels or {}) | set(minted.values())
        number = len(minted) + 1
        while f"V{number}" in taken:
            number += 1
        minted[object_id] = f"V{number}"
    return minted[object_id]


def look(params, *, run, read, content_id: str, refusals: list, items: dict, index, judged: dict | None, listed: bool,
         number: int, labels: dict | None = None, causes: dict | None = None) -> Looked:
    """The second look of one note run: the asked pairs (at most `SECOND_LOOK_MAX_PAIRS`, in answer order), the request when there is
    an answer or a live pass, and the answer's check. `refusals` is round 1's list of `(item key, known object ID)`; `items` maps an item
    key to its item; `judged` is the egress answer's `also` (None when no egress question was asked: every passage is allowed), `listed`
    says whether the scope is `listed` (the known object's name and aliases are then filtered as the candidate block's are). Raises
    `QuotaExhausted` or `ScheduledRouteRefused` to end the note run. Other failed calls make every pair `call_failed`.
    Revision 4: `labels` maps the run's labels to object IDs (the candidate block's, or a backfill's `known` block): a pair is shown under
    the label of the object asked about, and an object with none is `not_shown`, except a spelling variant's, shown under a label minted for this look; with None the item's `match` is the label. `causes` is
    round 1's `(item key, object ID) -> cause`."""
    store = params.store
    out = Looked(refused_keys=set(refusals), order=list(refusals), digest=prompt_mod.stage_digest(STAGE), causes=dict(causes or {}))
    label_of = {object_id: label for label, object_id in (labels or {}).items()}
    allowance = egress_mod.Allowance(store, content_id, judged or {}) if listed else None
    counted: set = set()
    minted: dict = {}
    blocks = []
    people = {}
    for n, (ident, object_id) in enumerate(refusals):
        item = items[ident]
        known = index.get(object_id)
        if known is not None and allowance is not None:
            known = allowance.known(known)
        if n >= SECOND_LOOK_MAX_PAIRS:
            out.not_asked[(ident, object_id)] = "over_bound"
            continue
        label = label_of.get(object_id) if labels is not None else item["match"]
        if label is None and known is not None and out.causes.get((ident, object_id)) == "spelling_variant":
            label = _minted_label(label_of, minted, object_id, labels)      # SPEC-103 B: asked whether or not the block offered the target
        if known is None or label is None:
            out.not_asked[(ident, object_id)] = "not_shown"
            continue
        texts, withheld = passages(store, object_id, content_id, judged, counted)
        out.passages_withheld += withheld
        out.passages_shown += len(texts)
        out.objects_without_passage += 0 if texts else 1
        pair = Pair(f"P{len(out.pairs) + 1}", ident, object_id, item, cause=out.causes.get((ident, object_id)))
        if (not known.owner and scriptguard.is_person(getattr(params, "registry", None), known.type_key)
                and index.made_by_content(object_id) != content_id):
            people[pair.id] = known, texts
        out.pairs.append(pair)
        blocks.append(_render(pair.id, item, label, known, texts))
    out.text = "\n\n".join(blocks)
    log.event(7, "second_look", "SECOND_LOOK_ASKED", run=run, pairs=len(out.pairs), not_asked=len(out.not_asked),
              passages_shown=out.passages_shown, passages_withheld=out.passages_withheld,
              objects_without_passage=out.objects_without_passage, hint_pairs=sum(1 for p in out.pairs if p.cause == "alias_hint"),
              weak_pairs=sum(1 for p in out.pairs if p.cause == "form_weak"),
              variant_pairs=sum(1 for p in out.pairs if p.cause == "spelling_variant"))
    if not out.pairs:
        return out
    stored = {"pairs": prompt_mod.stage_block(out.text)}
    with store.tx():
        persist.put_stage_blocks(store, run, STAGE, stored)
    source, kind = _source_of(params, run)
    if source is None:                                  # a checking run with no second-look answer and no live pass: no request
        for p in out.pairs:
            p.outcome, p.reason = "refused", "no_answer"
        return out
    rendered = prompt_mod.render_stage(STAGE, {**stored, "eligible_text": prompt_mod.stage_block(read.eligible.text)}, "")
    if hasattr(source, "eligible_sha256"):
        source.run, source.eligible_sha256 = run, read.eligible.sha256
    try:
        record = model_mod.ask_once(source, number, rendered, stage=STAGE, system_line=prompt_mod.SYSTEM_LINES[STAGE])
    except (model_mod.QuotaExhausted, model_mod.ScheduledRouteRefused):
        raise
    except model_mod.ModelUnavailable as error:        # a 403, a timeout after the transport's retries, an unreachable host
        out.calls = list(getattr(error, "calls", []))
        for p in out.pairs:
            p.outcome, p.reason = "refused", "call_failed"
        return out
    out.calls = record.sends()
    if record.finish == "length":              # amendment 31: a truncated answer is an invalid whole answer; not asked again
        record.rejection = "answer_truncated"
        for p in out.pairs:
            p.outcome, p.reason = "refused", "answer_invalid"
        return out
    check_answer(record.answer_text, out.pairs, read)
    # Apply before either consumer (ordinary extraction or backfill) can restore a pick.
    for pair in out.pairs:
        if pair.confirmed and pair.id in people:
            known, texts = people[pair.id]
            if not _identified(pair, known, texts, index, getattr(params, "registry", None)):
                pair.confirmed, pair.outcome, pair.reason = False, "refused", "identity_uncertain"
    return out


def _identified(pair, known, texts, index, registry):
    """A shared, distinctive full form must occur in the cited item and the
    known object's independently allowed evidence. Hints are never proof."""
    def words(s):
        return _collapse(quotes.plain(quotes.decoded_text(s))).casefold()

    # Also accept a longer quote explicitly identifying the item, when
    # the quote finder verifies containment at this occurrence.
    lo, hi = pair.found.byte_range
    start, end = pair.item["byte_range"]
    if not (start <= lo < hi <= end or lo <= start < end <= hi):
        return False
    for form in known.strong_forms():
        name = words(form)
        if len({w for w in name.split() if sum(c.isalpha() for c in w) > 1}) < 2:
            continue
        matches = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)").search
        given = words(pair.item["name"])
        passage = words(pair.found.text or pair.quote)
        # A nearby mention of the person in an unrelated sentence is
        # insufficient. Require either the full item name or an explicit
        # introduction of its short name or role next to the full form.
        introduced = re.search(r"(?<!\w)" + re.escape(name) + r"\s*[(—,:-]\s*" + re.escape(given) + r"(?!\w)", passage)
        if not any(matches(words(t)) for t in texts) or index.strong_hits(known.type_key, form) != [known.object_id]:
            continue
        if matches(passage) and (name == given or introduced):
            return True
        # Preserve the existing full-name spelling variant rule, requiring
        # the spelling in each passage and only one compatible identity.
        if (pair.cause == "spelling_variant" and registry and len(given.split()) >= 2
                and re.search(r"(?<!\w)" + re.escape(given) + r"(?!\w)", passage)):
            latin = keys_of(given)[1]
            hits = {person.object_id for person in index.persons(registry) if not person.owner
                    and any(spelling_variant(latin, keys_of(f)[1]) for f in person.forms)}
            return hits == {known.object_id}
    return False


def _collapse(text: str) -> str:
    return " ".join((text or "").split())


def inside_item_quote(quote: str, item_passage: str) -> bool:
    """Decided by text, not by occurrence: the "same" quote, each run of whitespace made one space and its ends trimmed, is a substring of
    the item's own passage treated the same way."""
    return _collapse(quote) in _collapse(item_passage)


def _record(pair, key, item, cause=None) -> dict:
    found = pair.found if pair is not None else None
    rec = {"pair": pair.id if pair is not None else None, "object_id": key[1], "same": pair.same if pair is not None else None,
           "quote": pair.quote if pair is not None else None, "quote_found": found.found if found is not None else None,
           "unit": found.unit if found is not None and found.found else None,
           "byte_range": list(found.byte_range) if found is not None and found.found and found.byte_range else None,
           "inside_item_quote": None, "cause": cause}
    if found is not None and found.found:
        rec["inside_item_quote"] = inside_item_quote(pair.quote, item.get("quote_at_range") or item.get("quote") or "")
    return rec


def finish(looked: Looked, items: dict, decisions: dict, refusals2: list, *, run) -> tuple:
    """After round 2: each asked or refused item keeps `second_look` (the pair, the answer, the outcome and its reason) and
    `SECOND_LOOK_DECIDED` is logged. Returns `(counts, stat)`: the note run's `second_look_asked`, `second_look_same` and
    `second_look_refused`, and the pass's record for `stages_json` (None when no pair was asked)."""
    round2: dict = {}
    for ident, object_id in refusals2:
        round2.setdefault(ident, object_id)
    pairs = {(p.ident, p.object_id): p for p in looked.pairs}
    keys = [*looked.order, *[k for k in refusals2 if k not in looked.refused_keys]]
    tally = {name: 0 for name in ("merged", "conflict", "unused", *REASONS)}
    for key in dict.fromkeys(keys):
        ident, object_id = key
        decision, pair = decisions.get(ident), pairs.get(key)
        judged_now = decision is not None and round2.get(ident) == object_id
        if pair is None:
            if not judged_now:
                continue                                   # a pick that round 2 no longer judges and nobody asked about
            outcome, reason = "not_asked", looked.not_asked.get(key, "not_in_round_one")
        elif not judged_now:
            outcome, reason = "unused", "not_judged"
        elif decision.restored == object_id:
            outcome, reason = ("merged" if decision.layer == "second_look" else "conflict"), None
        else:
            outcome, reason = "refused", pair.reason
        if pair is not None:
            tally[outcome if outcome in ("merged", "conflict", "unused") else reason] += 1
        item = items[ident]
        cause = looked.causes.get(key) or (decision.cause if decision is not None else None)
        item["second_look"] = {**_record(pair, key, item, cause), "outcome": outcome, "reason": reason}
    asked = len(looked.pairs)
    same = sum(1 for p in looked.pairs if p.confirmed)
    t = model_mod.totals(looked.calls)
    log.event(8, "second_look", "SECOND_LOOK_DECIDED", run=run, pairs=asked, same=same, merged=tally["merged"], conflict=tally["conflict"],
              not_same=tally["not_same"], no_quote=tally["no_quote"], quote_not_found=tally["quote_not_found"],
              not_answered=tally["not_answered"], answer_invalid=tally["answer_invalid"], call_failed=tally["call_failed"],
              cost=model_mod.cost_text(t["cost"], t["cost_unknown"], t["calls"]), quote_too_long=tally["quote_too_long"],
              no_answer=tally["no_answer"], unused=tally["unused"],
              positive=sum(p.same is True for p in looked.pairs), identity_uncertain=tally["identity_uncertain"])
    counts = {"second_look_asked": asked, "second_look_same": same, "second_look_refused": asked - same}
    stat = {**model_mod.pass_stat(looked.calls), "pairs": asked, "same": same} if asked else None
    return counts, stat
