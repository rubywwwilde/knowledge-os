"""The evidence of a full extraction. The draft and write receipt are versioned by their own run.

Only a successful handoff can bind a span to the assertion key. An old key may be seen again, but its first assertion and its old
receipt never change.

SPEC-326 (DEC-432): the model judges meaning and language, in the same extraction call (`modality`, `speaker`, `doer_text`, `reading`,
`change`). Code checks only what holds in any language: the span exists, the ends of a link are named in it (B1's word keys), the
digits match, the doer is named. A link that fails a check is kept and marked, with a review entry; nothing is withheld by a word
list. This file holds no word of any language.
"""

from __future__ import annotations

import re
from collections import defaultdict

from kos_graph import dates, log
from kos_graph.extraction import linklook as linklook_mod
from kos_graph.extraction import normalize, quotes, reference, taskcheck
from kos_graph.extraction.draft import derived_modality, ikey

# These maintain the graph itself. They cannot establish facts for an answer.
BOOKKEEPING = {"records", "mentioned_in", "possibly_same_as", "same_as"}
DOER_LINKS = {"assigned_to": "to", "participant_of": "from", "member_of": "from"}     # the end that is the doer
TASK_TYPE = "task"
CLOSED = {"state.done", "state.cancelled"}       # a Task of this state is no plan any more: its deadline is not one by default (A2)
_DIGITS = re.compile(r"\d+")

# `modality` to the evidence's `kind` and `basis` (A4's three-way split keeps working; SPEC-326 "Field mapping")
KIND_OF = {"reported": "report", "proposed": "proposal", "decided": "decision"}
ASSUMED = {"uncertain", "conditional", "hypothesis"}


def _word(form):
    return " ".join(quotes.plain(quotes.decoded_text(form)).casefold().split())


def _runs(text) -> set:
    return {int(run) for run in _DIGITS.findall(text or "")}


def _date_evidence(claim, refs, marks):
    """The dates of a claim as written, read by the model's fitting reading first and by the closed grammar else; a year the author
    did not write is `inferred`, with its reference rule (SPEC-326 B5): the document's own date or the meeting's, never the file's."""
    day, rule = refs.own_day()
    mentions = [(v["as_written"], v["kind"], v.get("reading")) for v in claim.get("time", [])]
    result = []
    if (claim.get("value") or {}).get("date") and not claim.get("unresolved"):     # A1: an unresolved due date names no day, year or month
        mentions.append((claim["value"]["date"], "value", claim.get("reading")))
    for raw, kind, reading in mentions:
        try:
            base = dates.value_reference([m for m in mentions[:-1]], day) if kind == "value" else day
            span = dates.resolve(reference.strip_trailing(raw), base, reading)
        except dates.DateError:
            continue
        inferred = span.precision != dates.YEAR and not dates.year_stated(raw, span.lo.year)
        entry = {"written": raw, "kind": kind, "resolved": span.lo.isoformat(), "through": span.hi.isoformat(),
                 "reference": base.isoformat() if base else None, "rule": rule if base == day else "time_mention",
                 "inferred": inferred, "uncertain": inferred}
        if inferred:
            entry["year"] = span.lo.year
        result.append(entry)
    inferred = [d for d in result if d["inferred"]]
    if inferred:
        marks.append("year_inferred")
    return result, inferred


def _one_word(form) -> str | None:
    """The word key of a form of one word, else None."""
    words = list(dict.fromkeys(normalize.word_keys(form)))
    return words[0] if len(words) == 1 else None


def _given(known) -> str | None:
    return normalize.word_key(known.given_key) if known.given_key else None


def shared_givens(persons) -> set:
    """The given names (word keys) that two or more persons hold: a one-word form equal to one is no strong form of either (B1)."""
    count = defaultdict(int)
    for person in persons:
        key = _given(person)
        if key:
            count[key] += 1
    return {key for key, n in count.items() if n >= 2}


def strong(known, shared) -> list:
    """The strong forms of a person without a one-word alias that is a shared given name."""
    return [form for form in known.strong_forms() if _one_word(form) not in shared or form == known.name and len(known.name.split()) > 1]


def mention_candidates(mention, doer, persons, doubtful=False) -> list:
    """The persons the words naming a doer cannot tell apart, or `[]`: the mention is one word that is the given name of two or more
    persons (one of them the doer), or the doer's own name which another person also bears. Position of the keys only; no language rule."""
    word = _one_word(mention or "")
    if word:
        hits = [p for p in persons if _given(p) == word]
        if len(hits) >= 2 and doubtful:          # the note's own decision left the person unsure; a decided one is not marked again
            return [p.name for p in hits]
    own = normalize.normalise(doer.name)
    twins = [p for p in persons if p.object_id != doer.object_id and normalize.normalise(p.name) == own]
    if twins and (not mention or normalize.names_form(mention, doer.name)):
        return list(dict.fromkeys([doer.name, *(p.name for p in twins)]))
    return []


def _span(read, facts, item):
    br = item.get("byte_range")
    if not br or not item.get("unit"):
        return None
    lo, hi = br
    fragment = quotes.fragment_of(read.fragments, lo)
    if not fragment or hi > fragment["end"] or hi <= lo:
        return None
    raw = read.source[lo:hi].decode()
    if raw != (item.get("quote_at_range") or item.get("quote")):
        return None
    speech = item["unit"].startswith("segment:")
    loc = {"anchor": fragment.get("anchor"), "start": fragment["start"], "end": fragment["end"]}
    if speech:
        loc.update(startMs=fragment["start_ms"], endMs=fragment["end_ms"])
    return {"contentId": facts.content_id, "noteContentId": facts.note_content_id, "epoch": facts.note_epoch,
            "fileId": facts.file, "unit": item["unit"], "location": loc, "byteSpace": "transcript" if speech else "body",
            "start": lo, "end": hi, "quote": raw, "wording": quotes.decoded_text(raw)}


def stated_ends(built, facts, read) -> set:
    """The objects, by Lake ID or `ref`, that at least one fact of the batch is about: a claim a person can see with its quote, which its own
    `mentioned_in` and the graph's bookkeeping are not."""
    found = set()
    for claim in built.batch["claims"]:
        if claim["relation"] not in BOOKKEEPING and _span(read, facts, claim):
            found.update(part.get("lake_id") or part.get("ref") for part in (claim["subject"], claim.get("object") or {}))
    return found


def _kind_basis(modality, speaker, own_words, inferred_year, stance=None):
    """`kind` comes from the stance (a decided assignment stays a decision, SPEC-326 A2); `basis` from the derived modality."""
    stance = stance or modality
    kind = KIND_OF.get(stance, "statement")
    if stance == "reported" and own_words:
        kind = "quotation"
    basis = "hypothetical" if modality in ASSUMED else "derived" if inferred_year else "explicit"
    return kind, basis


def _segment_text(read, start):
    """The eligible text of the segment a byte position lies in (the quote's unit), or an empty string."""
    for segment in read.eligible.segments:
        if segment.byte_lo <= start < segment.byte_lo + len(segment.text.encode("utf-8")):
            return segment.text
    return ""


def prepare(built, facts, draft, read, index, looker=None):
    """Keep every link the model gave and mark what a language-independent check doubts; withhold only a span that is missing.
    Writes `draft["claimEvidence"]`; moves are written into the evidence of both claims before the hand-off."""
    document = {"version": 1, "facts": [], "review": []}
    draft["claimEvidence"] = document
    objects, ambiguous, candidates, seen = {}, set(), defaultdict(list), set()
    item_of = {}                                           # object key -> its draft object item

    def review(ev, reason, alternatives=(), *, link=None):
        """One review entry per link and reason (`link` is the claim's ordinal), or per span and reason for an item's own span."""
        mark = ("link", link, reason) if link is not None else (ev["start"], ev["end"], reason, tuple(alternatives)) if ev else None
        if ev is None or mark in seen:
            return
        if "kind" not in ev:
            ev.update(kind="statement", basis="explicit", modality=None, speaker=None, actor=None, negated=False, dates=[], marks=[])
        seen.add(mark)
        document["review"].append({"reason": reason, "alternatives": list(alternatives), "evidence": ev})
        log.event(7, "evidence", "CLAIM_WITHHELD" if reason == "span_missing" else "CLAIM_REVIEW", run=draft["run"], reason=reason,
                  **{"from": ev["start"], "bytes": ev["end"] - ev["start"]})

    for obj_id in set(draft["given"]["labels"].values()) | {i["object_id"] for i in draft["items"] if i.get("object_id")}:
        known = index.get(obj_id)
        if known:
            objects[known.lake_id or known.ref] = known
    owner = index.owner()
    if owner:
        objects[owner.lake_id or owner.ref] = owner
    for item in draft["items"]:
        if item["kind"] != "object" or not item.get("object_id"):
            continue
        known = index.get(item["object_id"])
        if known:
            item_of[known.lake_id or known.ref] = item
        if item.get("decision") == "unsure" or item.get("pairs"):         # this note's own doubt; an older pair marks no link by itself
            if known:
                key = known.lake_id or known.ref
                ambiguous.add(key)
                for other in item.get("pairs") or []:
                    other_known = index.get(other)
                    if other_known is not None and other_known.name not in candidates[key]:
                        candidates[key].append(other_known.name)
            span = _span(read, facts, item)
            if span:
                if known:
                    span["objects"] = [x for x in (known.lake_id, known.ref) if x]       # the reader marks only a link that has this end
                review(span, "identity_uncertain", ("same_person", "different_people"))
    by_item = {ikey(i): i for i in draft["items"]}
    speaker_forms = {i["id"]: [i["name"], *i.get("aliases", [])] for i in draft["items"] if i["kind"] == "object" and i.get("name")}
    for label, object_id in draft["given"]["labels"].items():
        known = index.get(object_id)
        if known is not None:
            speaker_forms.setdefault(label, list(known.strong_forms()))
    people = [(key, k) for key, k in objects.items() if k.type_key == "person" and (key in item_of or k.owner)]      # this note's people
    store_people = index.all("person")
    shared = shared_givens(store_people)
    owner_forms = list(owner.strong_forms()) if owner else []
    chat = taskcheck.owner_turns(read.eligible, owner_forms, [list(k.strong_forms()) for _, k in people])
    meeting_key = None
    if facts.meeting_object_id:
        meeting = index.get(facts.meeting_object_id)
        meeting_key = (meeting.lake_id or meeting.ref) if meeting else None

    closed = [c["subject"] for c in built.batch["claims"] if (c.get("object") or {}).get("member") in CLOSED]
    claims, positions, pending = [], {}, []
    spans_seen: dict = {}      # (start, end) -> how many earlier claims of this batch used the same quote
    for n, claim in enumerate(built.batch["claims"]):
        relation = claim["relation"]
        if relation not in BOOKKEEPING:
            ev = _span(read, facts, claim)
            if not ev:
                log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=n,
                          action="withheld", reason="span_missing")
                log.event(7, "evidence", "CLAIM_WITHHELD", run=draft["run"], reason="span_missing", claim=n)
                continue
            item = built.sources.get(n) or {}
            # A2: a deadline lies ahead unless the model says it is done, or says so of the Task
            if relation == "due_date" and not item.get("aspect") and claim["subject"] not in closed:
                item = {**item, "aspect": "planned"}
            modality, speaker = derived_modality(item), item.get("speaker")
            subject, target = (part.get("lake_id") or part.get("ref") for part in (claim["subject"], claim.get("object", {})))
            left, right = objects.get(subject), objects.get(target)
            marks, actor, wording = [], None, ev["wording"]
            # the context span (B3): an exact earlier span of the same note, never later than the quote; else dropped and recorded
            context_text, context_dropped = "", False
            if item.get("context_quote"):
                found = quotes.find(read.eligible, read.fragments, item["context_quote"])
                if found.found and found.byte_range and found.byte_range[1] <= ev["start"]:
                    context_text = found.text
                else:
                    context_dropped = True
            texts = [wording, context_text]
            task_end = {key for key, known in ((subject, left), (target, right)) if known is not None and known.type_key == TASK_TYPE}
            doer_side = DOER_LINKS.get(relation) if claim.get("rule") != "identity_party" and claim.get("origin") == "model" else None
            doer_key = None if doer_side is None else (target if doer_side == "to" else subject)
            # 1. the doer is named (replaces taskcheck's old rule 1; it keeps the link)
            doer = objects.get(doer_key) if doer_key else None
            same_people = []                                  # the persons the mention cannot tell apart (identity, not a swap)
            if doer is not None and item:
                same_people = mention_candidates(item.get("doer_text"), doer, store_people, doer_key in ambiguous)
            if doer is not None and item and not same_people:
                other_key = subject if doer_key == target else target
                other = objects.get(other_key)
                task_item = item_of.get(other_key) if other_key in task_end else None
                own_quote = (task_item or {}).get("quote_at_range") or (task_item or {}).get("quote") or ""
                if not taskcheck.doer_named(
                        start=ev["start"], texts=[wording, own_quote], doer_text=item.get("doer_text"),
                        doer_forms=[*strong(doer, shared), *(a for a in (item_of.get(doer_key) or {}).get("aliases", ())
                                             if _one_word(a) not in shared)],        # and the aliases the model gave this note
                        other_forms=strong(other, shared) if other is not None else [],
                        other_people=[strong(k, shared) for key, k in people if key != doer_key], chat=chat, is_owner=doer.owner,
                        owner_forms=owner_forms):
                    marks.append("doer_not_named")
                else:
                    actor = doer.name
            if any((item_of.get(key) or {}).get("doer_not_named") for key in task_end):      # rule 3 of the task check kept a Task without a doer
                marks.append("doer_not_named")
            # 2. the ends: a non-task end is named in the quote or the context span; a task end's own quote overlaps the link's
            for key, known in ((subject, left), (target, right)):
                if known is None or key == doer_key or known.owner or key == meeting_key:
                    continue
                if key in task_end:
                    task_item = item_of.get(key)
                    span = (task_item or {}).get("byte_range")
                    if span and (span[1] <= ev["start"] or span[0] >= ev["end"]) and "end_not_named" not in marks:
                        marks.append("end_not_named")
                elif not any(normalize.names_any(text, known.strong_forms()) for text in texts if text) and "end_not_named" not in marks:
                    marks.append("end_not_named")
            # 3. every digit run of the task's name or the value occurs in the quote
            digits = set()
            if left is not None and subject in task_end:
                digits |= _runs(left.name)
            if right is not None and target in task_end:
                digits |= _runs(right.name)
            if claim.get("value") and "text" in claim["value"]:
                digits |= _runs(claim["value"]["text"])
            if digits:
                available = _runs(wording) | _runs(context_text)
                for key in task_end:
                    task_item = item_of.get(key)
                    available |= _runs((task_item or {}).get("quote_at_range") or (task_item or {}).get("quote"))
                if not digits <= available:
                    marks.append("number_unmatched")
            # 4. the speaker is named in the quote's unit
            if speaker:
                turn = chat.at(ev["start"]) if chat.has else None
                where = turn[0] if turn else _segment_text(read, ev["start"])          # the quote's own turn, else its unit
                forms = speaker_forms.get(speaker) or [speaker]                    # an item id or a label stands for the object's forms
                if not normalize.names_any(f"{where} {wording}", forms):
                    speaker = None
                    marks.append("speaker_unconfirmed")
                elif speaker in speaker_forms:
                    speaker = (speaker_forms[speaker] or [None])[0]
                    if speaker is None:                                              # a labelled object with no strong form names nobody
                        marks.append("speaker_unconfirmed")
            # 5. an end that is an unsure identity
            unresolved = [key for key in (subject, target) if key in ambiguous]
            doubt = built.doubts.get(n) or same_people   # a label or a mention that several same-name objects share
            if unresolved or doubt:
                marks.append("identity_unresolved")
            temporal, inferred = _date_evidence(claim, facts.references, marks)
            left_out = built.left_out.get(n) or []            # B5: a date of this fact that its row does not hold: no day to count it from
            if claim.get("unresolved") or left_out:           # A1: a due date that names no single day is shown as written, and marked
                marks.append("date_unresolved")
            turn = chat.at(ev["start"]) if chat.has else None
            own_words = bool(speaker and turn and normalize.names_form(turn[0], speaker))
            kind, basis = _kind_basis(modality, speaker, own_words, bool(inferred), item.get("modality"))
            ev.update(kind=kind, speaker=speaker, actor=actor, negated=modality == "negated", dates=temporal, basis=basis,
                      modality=modality, marks=list(marks))
            if item.get("modality"):                          # A2: the stance and the aspect the derived modality came from
                ev["stance"] = item["modality"]
            if item.get("aspect"):
                ev["aspect"] = item["aspect"]
            if temporal:
                ev["asWritten"] = " | ".join(d["written"] for d in temporal)
            elif claim.get("unresolved"):
                ev["asWritten"] = claim["value"]["date"]
                ev["reading"] = claim.get("reading")          # null unless it fits and the text holds a digit run
            more = [*left_out, *(built.written_again.get(n) or [])]             # what the row leaves out stays to be seen, in its words
            if more:
                ev["asWritten"] = " | ".join([*([ev["asWritten"]] if ev.get("asWritten") else []), *more])
            if inferred:
                first = inferred[0]
                ev["inferred"] = True
                ev["yearQualifier"] = {"written": first["written"], "year": first["year"], "basis": first["rule"]}
            named = list(dict.fromkeys([*(candidates.get(unresolved[0], []) if unresolved else []), *(doubt or [])]))
            if named:
                ev["candidates"] = named
            for reason in marks:
                review_reason = "identity_uncertain" if reason == "identity_unresolved" else reason
                alternatives = ("same_person", "different_people") if reason == "identity_unresolved" else ()
                if reason in ("doer_not_named", "end_not_named", "number_unmatched", "identity_unresolved"):
                    review(ev, review_reason, alternatives, link=n)
            action = "kept_marked" if marks else "offered"
            repeated = spans_seen.get((ev["start"], ev["end"]), 0)
            spans_seen[(ev["start"], ev["end"])] = repeated + 1
            log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=n, action=action, quotes_repeated=repeated,
                      reason="-", marks=",".join(marks) if marks else "-", modality=modality or "-",
                      relation=relation, context_dropped=context_dropped, claim=len(claims))
            pending.append({"claim": len(claims), "relation": relation, "evidence": ev})
        else:
            log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=n, action="offered", claim=len(claims),
                      reason="-", marks="-", modality="-", relation=relation, context_dropped=False, quotes_repeated=0)
        positions[n] = len(claims)
        claims.append(claim)
    built.batch["claims"] = claims
    built.pair_claims = {positions[i]: pair for i, pair in built.pair_claims.items()}
    built.link_claims = {k: positions[i] for k, i in built.link_claims.items() if i in positions}
    built.sources = {positions[i]: item for i, item in built.sources.items() if i in positions}
    built.doubts = {positions[i]: names for i, names in built.doubts.items() if i in positions}
    built.left_out = {positions[i]: words for i, words in built.left_out.items() if i in positions}
    built.written_again = {positions[i]: words for i, words in built.written_again.items() if i in positions}
    built.stats.update(claims=len(claims), by_model=sum(c["origin"] == "model" for c in claims),
                       by_code=sum(c["origin"] == "code" for c in claims))
    document["facts"] = pending
    if looker is not None:
        _link_look(looker, pending, built, objects, draft, review)


def _link_look(looker, pending, built, objects, draft, review) -> None:
    """The optional look (`linklook`): a `no` or `unclear` marks the link and adds a review entry; nothing is removed."""
    rows = []
    for fact in pending:
        claim = built.batch["claims"][fact["claim"]] if fact["claim"] < len(built.batch["claims"]) else None
        if not claim or claim.get("origin") != "model" or "object" not in claim:
            continue
        left = objects.get(claim["subject"].get("lake_id") or claim["subject"].get("ref"))
        right = objects.get(claim["object"].get("lake_id") or claim["object"].get("ref"))
        if left is not None and right is not None:
            rows.append({"id": f"L{len(rows) + 1}", "claim": fact, "relation": fact["relation"], "left": left.name, "right": right.name,
                         "quote": fact["evidence"]["wording"]})
    answers = linklook_mod.look(looker, rows, run=draft["run"])
    for row in rows:
        if answers.get(row["id"]) in ("no", "unclear"):
            ev = row["claim"]["evidence"]
            if linklook_mod.MARK not in ev["marks"]:
                ev["marks"].append(linklook_mod.MARK)
            review(ev, linklook_mod.MARK)


def bind(store, draft, answers):
    """Join by claim ordinal only within this batch, never by a later quote search."""
    document = draft.get("claimEvidence")
    if not document:
        return
    published = []
    for fact in document["facts"]:
        result = answers[fact["claim"]]
        if not result.get("key") or result["outcome"] == "refused":
            log.event(7, "evidence", "CLAIM_WITHHELD", run=draft["run"], reason="publication_refused", claim=fact["claim"])
            continue
        ev = fact["evidence"]
        # The assertion key is stable across some rewrites. Its creating run, version and span are not.
        original = store.one("""SELECT a.file, a.content_id, a.note_epoch, a.unit, a.byte_range, a.quote, r.note_content_id
                                FROM asrt_assertions a LEFT JOIN run_runs r ON r.run=a.run WHERE a.key=?""", (result["key"],))
        fields = ("file", "content_id", "note_epoch", "unit", "byte_range", "quote", "note_content_id")
        actual = tuple(original[k] for k in fields) if original else None
        if actual != (ev["fileId"], ev["contentId"], ev["epoch"], ev["unit"], f'{ev["start"]}-{ev["end"]}',
                      ev["quote"], ev["noteContentId"]):
            document["review"].append({"reason": "different_publication", "alternatives": ["earlier_span", "new_span"],
                                       "evidence": ev})
            log.event(7, "evidence", "CLAIM_WITHHELD", run=draft["run"], reason="different_publication", claim=fact["claim"])
            continue
        fact["key"] = result["key"]
        for moved in ("moved_to", "moved_from"):      # set by `enter` only for claims whose rows `corrections.apply` rewrote
            if result.get(moved):
                ev[moved] = result[moved]
        result["evidence"] = ev
        published.append(fact)
        log.event(7, "evidence", "CLAIM_BOUND", run=draft["run"], key=log.short(result["key"]), epoch=ev["epoch"],
                  claim=fact["claim"], **log.assertion_identity(result["key"]), file_id=log.holder(ev["fileId"]),
                  content_id=ev["contentId"], note_sha256=ev["noteContentId"], **{"from": ev["start"], "bytes": ev["end"] - ev["start"]},
                  kind=ev["kind"], mode=ev["basis"], outcome=result["outcome"])
    document["facts"] = published
