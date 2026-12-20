"""The evidence of a full extraction. The draft and write receipt are versioned by their own run.

Only a successful handoff can bind a span to the assertion key. An old key
may be seen again, but its first assertion and its old receipt never change.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from kos_graph import dates, log
from kos_graph.extraction import normalize, quotes, reference


# These maintain the graph itself. They cannot establish facts for an answer.
BOOKKEEPING = {"records", "mentioned_in", "possibly_same_as", "same_as"}
SPEAKER = re.compile(r"^\s*(?:\[[^\]\n]+\]\s*)?\**([\w’'-]+(?: [\w’'-]+){0,3}):\**\s*")
BOUNDARY = re.compile(
    r"[;!?\n]|(?<!\d)\.(?=\s|$)|,\s+(?:but|however|но|а|однако)\b"
    r"|\s+(?:and|и)\s+(?=(?-i:[A-ZА-ЯЁ])|(?:he|she|they|он|она|они)\b)", re.I)
REPORT = re.compile(r"\b(?:said|reported|told|says|wrote|reports|говорит|сказал[аи]?|сообщил[аи]?|пишет|передал[аи]?)\b", re.I)
PROPOSAL = re.compile(r"\b(?:suggest\w*|propos\w*|recommend\w*|consider\w*|предлаг\w*|предлож\w*|обсуд\w*|обсужд\w*)\b", re.I)
DECISION = re.compile(r"\b(?:decided|approved|agreed|accepted|resolved|решил[аи]?|принял[аи]?|утвердил[аи]?|согласил\w*)\b", re.I)
HYPOTHESIS = re.compile(r"\b(?:perhaps|maybe|might|may(?!\s+\d)(?<!\d may)|possibly|could|would|if|вероятно|может|если|возможно|предполож\w*)\b", re.I)
NEGATIVE = re.compile(r"\b(?:not|never|declin\w*|refus\w*|reject\w*|denied|не|отказ\w*|отклони\w*|отверг\w*)\b|n['’]t\b", re.I)
COLLECTIVE = re.compile(r"\b(?:we|our team|мы|наша команда|біз)\b", re.I)
FIRST = re.compile(r"\b(?:I|я|мен)\b", re.I)
REQUEST = re.compile(r"\b(?:asked|assigned to|instructed|поручил[аи]?|попросил[аи]?|назначил[аи]?)\s*$", re.I)


def _word(form):
    return " ".join(quotes.plain(quotes.decoded_text(form)).casefold().split())


def _phrase(text, form):
    # Include inflected forms of a grounded name. A short prefix alone does not identify a person.
    stem = re.escape(_word(form))
    if not stem:
        return None
    return re.search(r"(?<!\w)" + stem + r"(?:у|а|ом|е|ой|ы|и|ю)?(?!\w)", _word(text))


def _context(read, start, end):
    """Inspect the containing clause even when the model clipped a modal or a negation."""
    left = read.source[:start].decode().split("\n")[-1]
    right = read.source[end:].decode().split("\n")[0]
    line = quotes.decoded_text(left + read.source[start:end].decode() + right)
    turn = SPEAKER.match(line)
    if turn and (REPORT.search(turn[1]) or re.search(r"\b(?:participants?|attendees|участники|присутствовали)\b", turn[1], re.I)):
        turn = None
    speaker = turn[1] if turn else None
    before = quotes.decoded_text(left)
    pos = max((m.end() for m in BOUNDARY.finditer(before)), default=0)
    if turn:
        pos = max(turn.end(), pos)
    tail = BOUNDARY.search(line, len(line) - len(quotes.decoded_text(right)))
    # Keep question punctuation even when the extraction quote stops just before it.
    stop = tail.end() if tail and tail[0] == "?" else tail.start() if tail else len(line)
    clause = line[pos:stop].strip()
    quoted = bool(re.search(r'[«“"]', clause) and (REPORT.search(clause) or clause.startswith(('«', '“', '"'))))
    report = REPORT.search(clause)
    if report and speaker is None:
        who = clause[:report.start()].strip()
        if re.fullmatch(r"[\w’'-]+(?: [\w’'-]+){0,3}", who):
            speaker = who
    kind = ("quotation" if quoted else "report" if report else "proposal" if PROPOSAL.search(clause)
            else "decision" if DECISION.search(clause) else "statement")
    return speaker, clause, kind


def _date_evidence(claim, refs):
    day, rule = dates.choose_reference(dt.date.fromisoformat(refs.document_date) if refs.document_date else None,
                                       dt.date.fromisoformat(refs.meeting_date) if refs.meeting_date else None,
                                       refs.modified_at)
    mentions = [(v["as_written"], v["kind"]) for v in claim.get("time", [])]
    result = []
    if (claim.get("value") or {}).get("date"):
        mentions.append((claim["value"]["date"], "value"))
    for raw, kind in mentions:
        try:
            base = dates.value_reference(mentions[:-1], day) if kind == "value" else day
            span = dates.resolve(reference.strip_trailing(raw), base)
        except dates.DateError:
            continue
        inferred = not re.search(r"(?<!\d)\d{4}(?:\d{4})?(?!\d)", raw)
        result.append({"written": raw, "kind": kind, "resolved": span.lo.isoformat(), "through": span.hi.isoformat(),
                       "reference": base.isoformat() if base else None, "rule": rule if base == day else "time_mention",
                       "inferred": inferred, "uncertain": inferred})
    return result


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


# Compare the head action, not nearby nouns. A recipient can share every noun with a task's actor.
# Keep the graph's normal forms, with finite verb endings for the action position only.
_VERB_END = re.compile(r"(?<=\w{3})(?:ать|ить|ять|еть|ти|ют|ет|ит|ут|ат|ят|ешь|ишь|ем|им|ю|у|ам|аст|адут|ал[аи]?|ил[аи]?)$")
_AUXILIARY = re.compile(
    r"^(?:(?:will|shall|must|should|to|agreed to|accepted to|undertook to|promised to|is responsible for|"
    r"долж(?:ен|на|ны)|обязан[аы]?|буд(?:у|ет|ут)|согласил(?:ся|ась|ись)|обещал[аи]?|решил[аи]?|"
    r"бер[еу](?:т|м)? на себя|отвеча(?:ет|ю) за|ответственн(?:ый|ая|ые)? за|поручено)\s+)+")
_ACCEPTED = re.compile(r"^(?:accepted (?:the )?(?:task|assignment)|принял[аи]? (?:задачу|поручение))$")
_ASSIGNMENT = re.compile(r"(?:assigned to|assignee|responsible|ответственн(?:ый|ая)|исполнитель|поручено)[\s:—-]*$")


def _action_forms(verb):
    forms = {verb, normalize.stem_word(verb)}
    if re.fullmatch("[а-я]+", verb):
        root = _VERB_END.sub("", verb)
        # Consonant alternation in conjugated stems, including verbs with prefixes.
        forms.add(re.sub(r"шл$", "сл", root))
        forms.add(root)
        if root.endswith("иш"):
            forms.add(root[:-1] + "с")
        # First-person Russian inserts л after a labial (e.g. куплю).
        if root.endswith(("вл", "бл", "пл", "мл", "фл")):
            forms.add(root[:-1])
        if len(root) > 3 and root.endswith(("а", "я", "и")):
            forms.add(root[:-1])
    elif re.fullmatch("[a-z]+", verb):
        for suffix in ("s", "es", "ed", "ing"):
            if verb.endswith(suffix) and len(verb) > len(suffix) + 2:
                root = verb[:-len(suffix)]
                forms.add(root)
                if suffix in ("ing", "ed"):
                    forms.add(root + "e")
    return forms


def _arguments(words):
    # Keep the full argument phrase, including modifiers and quantities. A
    # shared noun, number or stem alone cannot identify the requested work.
    return [w for w in words if w not in {"a", "an", "the"}]


def _relative(word):
    try:
        dates.resolve(word, None)
    except dates.NoReference:
        return True
    except dates.DateError:
        pass
    return False


# A quantity can add detail to a bare plural object. If the task
# itself includes a quantity or modifier it must match in full.
_CARDINAL = re.compile(
    r"(?:[0-9]+|один|одна|одно|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|"
    r"одиннадцать|двенадцать|тринадцать|четырнадцать|пятнадцать|шестнадцать|семнадцать|"
    r"восемнадцать|девятнадцать|двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|"
    r"девяносто|сто|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)")


def _performs(task, phrase, indirect):
    body = _AUXILIARY.sub("", normalize.normalise(phrase))
    predicate = body.split()
    if predicate and _relative(predicate[0]):
        predicate = _AUXILIARY.sub("", " ".join(predicate[1:])).split()
    action = normalize.normalise(task).removeprefix("to ").split()
    if not predicate or not action:
        return False
    if not (_action_forms(action[0]) & _action_forms(predicate[0])):
        return (len(action[0]) > 3 and action[0].endswith("а") and predicate[0] == action[0][:-1] + "у"
                and action[1:] == predicate[1:len(action)])
    requested = _arguments(action[1:])
    given = _arguments(predicate[1:])
    if given[:len(requested)] == requested:
        return True
    # A relative time or an overt dative recipient can precede the object.
    if given and _relative(given[0]):
        given = given[1:]
    if given and given[0] in indirect:
        given = given[1:]
    if given[:len(requested)] == requested:
        return True
    if len(requested) != 1 or len(given) < 2 or not _CARDINAL.fullmatch(given[0]):
        return False
    noun = requested[0]
    if noun == given[1]:
        return True
    # Narrow plural / genitive alternation after a quantity.
    return (len(noun) > 3 and noun.endswith(("ы", "и"))
            and given[1] in {noun[:-1] + suffix for suffix in ("ов", "ев", "а", "я")})


def _personal_action(task, phrase, indirect):
    """A coordinated predicate can share a subject and modal. A new named
    subject or pronoun starts another clause in BOUNDARY. Do not inherit
    across a request, report, indirect speech or an embedded infinitive."""
    if _performs(task, phrase, indirect):
        return True
    first, *others = re.split(r"\s+(?:and|и)\s+", phrase)
    if not others or not re.match(r"^(?:(?:will|shall|must)\s+[a-z]+|[а-яё]{3,}(?:ет|ит|ют|ут|ат|ят|у|ю))\b", first):
        return False
    for part in others:
        if (REPORT.search(first) or re.search(r"[,;:]|\b(?:ask\w*|assign\w*|tell|instruct\w*|to|that|"
                                               r"прос\w*|попрос\w*|поруч\w*|назнач\w*|что|чтобы)\b", first)):
            return False
        if _performs(task, part, indirect):
            return True
        first = part
    return False


def _named_once(task, quote):
    # A bare acceptance or assignee field can refer back to a single named
    # task. Do not use it to pick among multiple actions in a long quote.
    action = normalize.normalise(task).removeprefix("to ").split()
    clauses = [part for part in BOUNDARY.split(quote) if part.strip()]
    if len(clauses) > 2 or len(action) < 2:
        return False
    requested = _arguments(action)
    tokens = _arguments(normalize.normalise(quote).split())
    return sum(tokens[i:i + len(requested)] == requested for i in range(len(tokens))) == 1


def _fronted_object(task, complement, verb):
    """Russian object–predicate–subject. Match the complete requested
    object before a finite predicate, allowing its project complement.
    The subject, when required, is checked separately by the caller."""
    if not re.fullmatch(r"[а-яё]{3,}(?:ет|ит|ёт|ют|ут|ат|ят|аст|ал[аи]?|ил[аи]?)", verb):
        return False
    obj = re.split(r"\s+(?:для|по|в|к|в рамках)\s+проект[аеуы]?\s+", complement, maxsplit=1)[0]
    action = normalize.normalise(task).removeprefix("to ").split()
    return (len(action) > 1 and action[1:] == normalize.normalise(obj).split()
            and _performs(task, verb + " " + obj, set()))


def _role(forms, speaker, clause, kind, task, quote):
    """Resolve an explicit assignee or bind the task action to a subject in the same clause."""
    text = _word(clause)
    indirect = {normalize.normalise(name) for name in re.findall(r"\b[А-ЯЁ][а-яё]+[уюе]\b", clause)}
    if (kind in ("proposal", "quotation") or PROPOSAL.search(text) or NEGATIVE.search(text)
            or HYPOTHESIS.search(text) or COLLECTIVE.search(text) or clause.endswith("?")):
        return None
    for form in forms:
        if FIRST.fullmatch(_word(form)):
            continue
        hit = _phrase(text, form)
        if hit:
            before = text[:hit.start()]
            left, right = before.strip(), text[hit.end():].strip()
            if REPORT.match(right) or re.search(r"\b(?:told|спросил[аи]?|сообщил[аи]?)\s*$", left):
                continue
            if ((_ASSIGNMENT.search(left) and not right.strip(".!?"))
                    or _ACCEPTED.fullmatch(normalize.normalise(right))) and _named_once(task, quote):
                return form
            if not right.strip(".!?") and hit[0] == _word(form):
                front, _, verb = re.split(r",|\b(?:и|или)\b", left)[-1].strip().rpartition(" ")
                if _fronted_object(task, front, verb):
                    return form
            if REQUEST.search(before) and _performs(task, right, indirect):
                return form
            if re.search(r"\b(?:to|for|from|by|от|для|с|к|у)\s*$", left):
                continue
            if _word(hit[0]) == _word(form) and _personal_action(task, right, indirect):
                return form
        if speaker and _word(speaker) == _word(form) and kind != "report":
            first = FIRST.match(text)
            if first and _personal_action(task, text[first.end():], indirect):
                return speaker
    return None


_PARTICIPATE = re.compile(
    r"^(?:(?:will|shall|am|is|was|has|буду|будет|будут)\s+)?"
    r"(?:participat(?:e[sd]?|ing)|attend(?:ed|s|ing)?|join(?:ed|s|ing)?|took part|takes? part|a participant|"
    r"участв(?:ую|ует|овал[аи]?|овать)|присутств(?:ую|ует|овал[аи]?|овать)|участни(?:к|ца)|"
    r"принима(?:ю|ет) участие|принял[аи]? участие|приму участие|примет участие|присоедин(?:юсь|ится|ился|илась))\b")
_ROSTER = re.compile(r"\b(?:participants?|attendees|участники|присутствовали|участвовали)\s*[:—-]\s*")
_PROJECT = re.compile(
    r"\b(?:for|of|under|within|in|belongs to|part of|для|по|в|к|в рамках|часть|относится к|входит в)\s+"
    r"(?:(?:the )?(?:project|проект[аеуы]?)\s+)?[«“\"]?$")


def _participation(person, target, speaker, clause):
    text = _word(clause)
    if (not person or not target or NEGATIVE.search(text) or PROPOSAL.search(text) or REPORT.search(text)
            or HYPOTHESIS.search(text) or COLLECTIVE.search(text) or text.endswith("?")):
        return None
    for form in person.strong_forms():
        name = _word(form)
        if FIRST.fullmatch(name):
            continue
        hit = _phrase(text, form)
        if hit and target.type_key == "work" and text.strip(".") == "by " + name:
            return form
        if hit and _ROSTER.search(text[:hit.start()]) and target.type_key == "meeting":
            return form
        if speaker and _word(speaker) == name and FIRST.match(text):
            hit = FIRST.match(text)
        elif not hit or hit[0] != name or re.search(r"\b(?:to|for|from|by|от|для|с|к|у)\s*$", text[:hit.start()]):
            continue
        predicate = text[hit.end():].strip(" —-")
        for title in target.strong_forms():
            if re.fullmatch(re.escape(_word(title)) + r"(?: жобасына| жиналысына| кездесуіне|ға|ге|қа|ке)"
                           r" қатыс(?:амын|ады|тым|ты|уда)[.!]?", predicate):
                return form
        verb = _PARTICIPATE.match(predicate)
        if not verb:
            continue
        rest = verb.string[verb.end():].strip()
        if not rest.strip(".!") and target.type_key == "meeting":
            return form
        for title in target.strong_forms():
            mention = _phrase(rest, title)
            if mention and re.fullmatch(
                    r"(?:(?:in|on|at|the|this|в|на|к|этом|этой|project|meeting|проект[еау]?|встреч[аеуи])\s+)*[«“\"]?",
                    rest[:mention.start()]):
                return form
    return None


def _membership(task, project, clause):
    """An explicit project complement and this task in the same clause."""
    text = _word(clause)
    if NEGATIVE.search(text) or HYPOTHESIS.search(text) or PROPOSAL.search(text) or REPORT.search(text) or text.endswith("?"):
        return False
    action = normalize.normalise(task.name).removeprefix("to ").split()
    for form in project.strong_forms():
        hit = _phrase(text, form)
        if not hit or not (prep := _PROJECT.search(text[:hit.start()])):
            continue
        # A complement belongs to the adjacent action. Do not cross a
        # coordinated list, a second object or a different project.
        left = text[:prep.start()].strip()
        if left:
            segment = re.split(r",|\b(?:and|и|or|или)\b", left)[-1].strip()
            predicate = text[hit.end():].lstrip('»”" ').partition(" ")[0]
            if _fronted_object(task.name, segment, predicate):
                return True
        else:
            segment = re.split(r",|\b(?:and|и|or|или)\b", text[hit.end():].lstrip('»”" ,:—-'))[0]
        if _named_once(task.name, segment):
            return True
        tokens = normalize.normalise(segment).split()
        if action and any(_action_forms(token) & _action_forms(action[0]) and _performs(
                task.name, " ".join(tokens[i:]), set()) for i, token in enumerate(tokens)):
            return True
    return False


def _clauses(clause):
    start = 0
    for separator in BOUNDARY.finditer(clause):
        stop = separator.end() if separator[0] == "?" else separator.start()
        if part := clause[start:stop].strip():
            yield part
        start = separator.end()
    if part := clause[start:].strip():
        yield part


def prepare(built, facts, draft, read, index):
    """Withhold ambiguous links before they enter the Lake. Keep their local evidence for review."""
    document = {"version": 1, "facts": [], "review": []}
    draft["claimEvidence"] = document
    pieces = [_word(seg.text) for seg in read.eligible.segments]
    objects, ambiguous, seen = {}, set(), set()

    def review(ev, reason, alternatives=(), *, original=None):
        if original is not None:
            # The stored review list deduplicates equal spans. Each original
            # claim still needs its own decision before compacting the batch.
            log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=original,
                      action="withheld", reason=reason, **{"from": ev["start"], "bytes": ev["end"] - ev["start"]})
        if ev is None or (ev["start"], ev["end"], reason, tuple(alternatives)) in seen:
            return
        if "kind" not in ev:
            speaker, clause, kind = _context(read, ev["start"], ev["end"])
            ev.update(kind=kind, speaker=speaker, actor=None, negated=bool(NEGATIVE.search(clause)),
                      dates=[], basis="hypothetical" if HYPOTHESIS.search(clause) else "explicit")
        seen.add((ev["start"], ev["end"], reason, tuple(alternatives)))
        document["review"].append({"reason": reason, "alternatives": list(alternatives), "evidence": ev})
        log.event(7, "evidence", "CLAIM_WITHHELD", run=draft["run"], reason=reason, **{"from": ev["start"], "bytes": ev["end"] - ev["start"]})

    for obj_id in set(draft["given"]["labels"].values()) | {i["object_id"] for i in draft["items"] if i.get("object_id")}:
        known = index.get(obj_id)
        if known:
            objects[known.lake_id or known.ref] = known
    owner = index.owner()
    if owner:
        objects[owner.lake_id or owner.ref] = owner
    for item in draft["items"]:
        if item["kind"] == "link" and item.get("dropped") and item.get("type") in ("assigned_to", "participant_of", "part_of"):
            review(_span(read, facts, item), "actor_uncertain", ("speaker", "other_actor"))
        if item["kind"] != "object" or not item.get("object_id"):
            continue
        if (item.get("decision") == "unsure" or item.get("pairs")
                or item.get("type") == "person" and index.pair_targets(item["object_id"])):
            known = index.get(item["object_id"])
            if known:
                ambiguous.add(known.lake_id or known.ref)
            review(_span(read, facts, item), "identity_uncertain", ("same_person", "different_people"))

    claims, positions, pending = [], {}, []
    deadlines = defaultdict(set)
    for n, claim in enumerate(built.batch["claims"]):
        if claim["relation"] == "due_date":
            deadlines[str(claim["subject"])].add(claim["value"]["date"])
    for n, claim in enumerate(built.batch["claims"]):
        relation = claim["relation"]
        if relation not in BOOKKEEPING:
            ev = _span(read, facts, claim)
            if not ev:
                log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=n,
                          action="withheld", reason="span_missing")
                log.event(7, "evidence", "CLAIM_WITHHELD", run=draft["run"], reason="span_missing", claim=n)
                continue
            speaker, clause, kind = _context(read, ev["start"], ev["end"])
            literal = _word(ev["wording"])
            subject, target = (part.get("lake_id") or part.get("ref") for part in (claim["subject"], claim.get("object", {})))
            temporal = _date_evidence(claim, facts.references)
            # Resolve each offered link independently. A different actor or
            # collective decision elsewhere in this quote cannot supply it.
            left, right = objects.get(subject), objects.get(target)
            assignment = relation == "assigned_to"
            participation = relation == "participant_of" and claim.get("rule") != "identity_party"
            membership = relation == "part_of" and left and left.type_key == "task" and right and right.type_key == "project"
            actor, identified = None, False
            if assignment or participation or membership:
                for part in _clauses(clause):
                    if part.startswith(("«", "“", '"')) or (REPORT.search(part) and re.search(r'[«“"]', part)):
                        continue
                    mode = ("report" if REPORT.search(part) else "proposal" if PROPOSAL.search(part)
                            else "decision" if DECISION.search(part) else "statement")
                    if assignment and left and right:
                        actor = _role(right.strong_forms(), speaker, part, mode, left.name, ev["wording"])
                    if participation:
                        actor = _participation(left, right, speaker, part)
                    if actor or membership and _membership(left, right, part):
                        clause, kind, identified = part, mode, True
                        break
            uncertain = bool(HYPOTHESIS.search(clause) or clause.endswith("?"))
            ev.update(kind=kind, speaker=speaker, actor=actor, negated=bool(NEGATIVE.search(clause)), dates=temporal,
                      basis="hypothetical" if uncertain else "derived" if any(d["inferred"] for d in temporal) else "explicit")
            if not literal or sum(p.count(literal) for p in pieces) != 1:
                review(ev, "span_ambiguous", ("first_occurrence", "another_occurrence"), original=n)
                continue
            if subject in ambiguous or target in ambiguous:
                review(ev, "identity_uncertain", ("same_person", "different_people"), original=n)
                continue
            if (assignment or participation) and not identified:
                review(ev, "actor_uncertain", ("participant", "other_role") if participation else ("task_actor", "another_role"), original=n)
                continue
            if uncertain or ((target or relation in ("role", "due_date", "date")) and (ev["negated"] or kind == "proposal")):
                review(ev, "relationship_uncertain", ("confirmed", "not_confirmed"), original=n)
                continue
            if membership and not identified:
                review(ev, "relationship_uncertain", ("part_of_project", "not_confirmed"), original=n)
                continue
            if relation == "due_date" and len(deadlines[str(claim["subject"])]) > 1:
                review(ev, "date_conflict", sorted(deadlines[str(claim["subject"])]), original=n)
                continue
            pending.append({"claim": len(claims), "relation": relation, "evidence": ev})
        log.event(7, "evidence", "GRAPH_CLAIM_DECISION", run=draft["run"], original_claim=n,
                  action="offered", claim=len(claims))
        positions[n] = len(claims)
        claims.append(claim)
    built.batch["claims"] = claims
    built.pair_claims = {positions[i]: pair for i, pair in built.pair_claims.items()}
    built.link_claims = {k: positions[i] for k, i in built.link_claims.items() if i in positions}
    built.stats.update(claims=len(claims), by_model=sum(c["origin"] == "model" for c in claims),
                       by_code=sum(c["origin"] == "code" for c in claims))
    document["facts"] = pending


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
        result["evidence"] = ev
        published.append(fact)
        log.event(7, "evidence", "CLAIM_BOUND", run=draft["run"], key=log.short(result["key"]), epoch=ev["epoch"],
                  claim=fact["claim"], **log.assertion_identity(result["key"]), file_id=log.holder(ev["fileId"]),
                  content_id=ev["contentId"], note_sha256=ev["noteContentId"], **{"from": ev["start"], "bytes": ev["end"] - ev["start"]},
                  kind=ev["kind"], mode=ev["basis"], outcome=result["outcome"])
    document["facts"] = published
