"""Optional per-run evidence. Join a completed write by key and ordinal, never by matching later text."""

import json
import re
import unicodedata

from kos_search.normal import check_form


def _valid(ev, cid, nid, epoch, file):
    unit = ev["unit"]
    loc = ev["location"]
    return (ev["contentId"] == cid and ev["noteContentId"] == nid and ev["epoch"] == epoch and ev["fileId"] == file
            and loc["start"] <= ev["start"] < ev["end"] <= loc["end"]
            and ev["end"] - ev["start"] == len(ev["quote"].encode("utf-8"))
            and isinstance(ev["wording"], str) and ev["wording"].strip()
            and ((unit.startswith("segment:") and ev["byteSpace"] == "transcript")
                 or (unit.startswith("fragment:") and ev["byteSpace"] == "body")))


def load(db, assertions):
    optional = {"run_runs": ("result", "epoch", "note_content_id"), "draft_drafts": ("run", "draft_json", "status"),
                "run_writes": ("run", "write_id", "batch_json", "answers_json")}
    for table, fields in optional.items():
        if not set(fields) <= {row[1] for row in db.execute(f"PRAGMA table_info({table})")}:
            return []
    by_key = {a["key"]: a for a in assertions}
    review, seen = [], set()
    # Only the latest completed publication of the source can supply fresh evidence or open questions.
    rows = db.execute("""
        SELECT r.source_content_id, r.note_content_id, r.epoch, d.draft_json, w.batch_json, w.answers_json
        FROM run_writes w JOIN run_runs r ON r.run=w.run JOIN draft_drafts d ON d.run=r.run
        WHERE r.result='done' AND d.status='complete' ORDER BY w.write_id DESC""")
    for cid, nid, epoch, raw, payload, answers in rows:
        if cid in seen:
            continue
        seen.add(cid)
        try:
            document = json.loads(raw).get("claimEvidence", {})
            if document.get("version") != 1:
                continue
            batch, receipts = json.loads(payload), json.loads(answers)
            source = batch["source"]
            file = source["file"]
            if (source["content_id"], source["note_content_id"], source["note_epoch"]) != (cid, nid, epoch):
                continue
            for item in document["review"]:
                if _valid(item["evidence"], cid, nid, epoch, file):
                    review.append(item)
            for item in document["facts"]:
                pos, key, ev = item["claim"], item["key"], item["evidence"]
                claim, receipt, a = batch["claims"][pos], receipts[pos], by_key.get(key)
                if not a or not _valid(ev, cid, nid, epoch, file):
                    continue
                if (receipt["key"] == key and receipt["claim"] == pos and receipt["outcome"] != "refused"
                        and receipt.get("evidence") == ev and a["content_id"] == cid and a["note_epoch"] == epoch
                        and claim["relation"] == item["relation"] == a["relation"]
                        and claim["unit"] == ev["unit"] == a["unit"] and claim["quote"] == ev["quote"] == a["quote"]
                        and claim["byte_range"] == [ev["start"], ev["end"]]
                        and a["byte_range"] == f'{ev["start"]}-{ev["end"]}'):
                    a["evidence"] = ev
        except (IndexError, KeyError, ValueError, TypeError, AttributeError):
            continue
    # A legacy link outside the extraction ledger may still be a hint. Never fall back to quote search
    # on a versioned publication whose proof has gone missing, changed or failed validation.
    assertions[:] = [a for a in assertions if a["content_id"] not in seen or "evidence" in a
                     or a["relation"] in {"records", "mentioned_in", "possibly_same_as", "same_as"}]
    return review


def version_matches(ev, note):
    return (ev["fileId"] in note["file_ids"] and ev["noteContentId"] == note["row"]["note_content_id"]
            and ev["epoch"] == note["row"]["epoch"])


def inside(ev, unit):
    if unit["source_start"] is None or not unit["source_start"] <= ev["start"] < ev["end"] <= unit["source_end"]:
        return False
    label, _, n = ev["unit"].partition(":")
    if not n.isdigit():
        return False
    if label == "fragment":
        anchor = unit["anchor"] or ""
        return anchor == ev["location"]["anchor"] or anchor.endswith(f"-f{int(n)}")
    return unit["segment_first"] is not None and unit["segment_first"] <= int(n) <= unit["segment_last"]


def matches_passage(ev, passage):
    return (not passage.get("_stale") and passage.get("contentId") == ev["contentId"]
            and ev["fileId"] in passage.get("fileIds", ())
            and passage.get("note") == {"contentId": ev["noteContentId"], "epoch": ev["epoch"]})


def _contains(text, phrase):
    return bool(phrase) and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def _literal(text, sources):
    # An independent explicit date must belong to the stated subject. The
    # date alone, even in the very next sentence, cannot support that join.
    phrase = check_form(text).strip(' .!?"')
    return any(_contains(source, phrase) for source in sources)


NUMBER = re.compile(r"\d{1,3}(?:[ ,.\u00a0\u202f'\u2019]\d{3})+(?!\d)|\d+")


def _digits(run):
    return "".join(str(unicodedata.digit(c)) for c in run if c.isdigit())


def digit_runs(text):
    """The digit runs of a text, in order: a grouping of thousands is one run (separators removed), every other run
    is its digits alone. Language-independent: digits only, never a number word."""
    return [_digits(m[0]) for m in NUMBER.finditer(text)]


def plain_runs(text):
    """Every maximal digit run of a text, grouping not joined (`10:30` is 10 and 30)."""
    return [_digits(m[0]) for m in re.finditer(r"\d+", text)]


def _source_runs(sources):
    have, own = set(), set()
    for source in sources:
        runs = digit_runs(source)
        own.update(runs)
        have.update(runs)
        have.update(plain_runs(source))
    return have, own


def statement_runs(text, sources):
    """The digit runs of a statement as B1.4 reads them against its cited `sources`: a grouping found only by its groups counts as
    those groups, any other run stays joined (SPEC-325 B4, "Joined numbers")."""
    have, own = _source_runs(sources)
    out = []
    for found in NUMBER.finditer(text):
        run = _digits(found[0])
        parts = plain_runs(found[0])
        out.extend(parts if run not in have and len(parts) > 1 and all(part in own for part in parts) else [run])
    return out


def number_missing(text, sources, skip=frozenset()):
    """True when a digit run of `text` is not found in `sources` (SPEC-325 B1.4). `sources` are the cited passages' texts and contexts,
    each read on its own: digits never join across them. A run is found when its joined digits are a run of a source, joined or
    plain, or, for a grouping ("1 200", "May 5 300"), when each of its groups is a number of its own in a source, not a group
    inside a longer grouping. A leading zero counts. A run in `skip` (the year shown with its qualifier) is not looked for."""
    have, own = _source_runs(sources)
    for found in NUMBER.finditer(text):
        run = _digits(found[0])
        if run in have or run in skip:
            continue
        parts = plain_runs(found[0])
        if len(parts) > 1 and all(part in own for part in parts):
            continue
        return True
    return False


_ALL_DIGIT_DATE = re.compile(r"(?<!\d)(\d+)([./-])(\d+)\2(\d+)(?!\d)")


def year_day_pairs(line):
    """The `(year, day)` pairs a line puts side by side, by digits and position only (SPEC-330, point 2). A year is a four-digit run
    from 1900 to 2099, a day a run of one or two digits from 1 to 31. They stand beside each other when no digit run and at most one
    word lie between them, on either side; in an all-digit date (three runs joined by the same `.`, `/` or `-`) the year stands beside
    both other runs. No month word, no language rule."""
    def year(run):
        return len(run) == 4 and 1900 <= int(run) <= 2099

    def day(run):
        return len(run) <= 2 and 1 <= int(run) <= 31

    runs = [(m.start(), m.end(), _digits(m[0])) for m in re.finditer(r"\d+", line)]
    pairs = set()
    for before, after in zip(runs, runs[1:]):
        if len(re.findall(r"[^\W\d_]+", line[before[1]:after[0]])) > 1:
            continue
        for first, second in ((before[2], after[2]), (after[2], before[2])):
            if year(first) and day(second):
                pairs.add((int(first), int(second)))
    for found in _ALL_DIGIT_DATE.finditer(line):
        parts = [_digits(found[i]) for i in (1, 3, 4)]
        for at, run in enumerate(parts):
            if year(run):
                pairs.update((int(run), int(other)) for to, other in enumerate(parts) if to != at and day(other))
    return pairs


def years_apart(text, lines, skip=frozenset()):
    """How many `(year, day)` pairs of the statement `text` no line of `lines` (the cited passages' text lines and context lines, each
    in check form) puts side by side. A year in `skip` (the year shown with its qualifier) is not looked at (SPEC-330, point 2)."""
    have = set()
    for line in lines:
        have |= year_day_pairs(line)
    return sum(1 for pair in year_day_pairs(text) if str(pair[0]) not in skip and pair not in have)


def _year_with_date(line, written, year):
    """True when `line` writes `year` as part of the date `written`: the digit run next to a place where the date stands, on
    either side, with no other digit run and at most one word between them. A year that belongs to another date on the line does
    not count. Position only: no month word and no language rule."""
    runs = [(m.start(), m.end(), _digits(m[0])) for m in re.finditer(r"\d+", line)]
    for found in re.finditer(re.escape(written), line):
        after = next((r for r in runs if r[0] >= found.end()), None)
        before = next((r for r in reversed(runs) if r[1] <= found.start()), None)
        for run, gap in ((after, line[found.end():after[0]] if after else ""), (before, line[before[1]:found.start()] if before else "")):
            if run and run[2] == year and len(re.findall(r"[^\W\d_]+", gap)) <= 1:
                return True
    return False


def year_qualifiers(text, cites, evidence, forms, lines=None):
    """The inferred years a statement holds (B4): for each date of a cited fact that is `inferred`, the four-digit year the
    evidence resolved it to (else the four digits that follow the written date in the statement), when the statement holds
    those digits and no cited passage holds them on the line of the written date. Each is `{written, year, basis}`; the
    statement is never removed for it. `lines` maps a passage number to its lines, each in check form, as the passage wrote them:
    `forms` is flattened to one line, so a year anywhere in the passage would count as written on the date's line."""
    runs = set(statement_runs(text, [part for c in cites for part in forms[c]]))
    seen, out = set(), []
    for item in evidence.values():
        if item["passage"] not in cites:
            continue
        for date in item["evidence"].get("dates", []):
            if not date.get("inferred") or not isinstance(date.get("written"), str):
                continue
            written = check_form(date["written"]).strip()
            if not written:
                continue
            year = date.get("year") or (date.get("resolved") or "")[:4]
            year = str(year) if re.fullmatch(r"\d{4}", str(year)) else None
            if year is None:
                match = re.search(r"(?<!\w)" + re.escape(written) + r"[,\s]+(\d{4})(?!\d)", check_form(text))
                year = match[1] if match else None
            elif year not in runs or not set(digit_runs(written)) <= runs:
                year = None
            if year is None or (written, year) in seen:
                continue
            explicit = any(_year_with_date(line, written, year) for c in cites for line in (lines[c] if lines else forms[c][0].splitlines()))
            if not explicit:
                seen.add((written, year))
                out.append({"written": date["written"], "year": int(year), "basis": date.get("rule") or "-"})
    return out


def _applies(runs, date):
    """An alternative applies to a statement when all its digit runs occur among the statement's; one with no digit run applies to
    nothing (B4)."""
    own = set(digit_runs(check_form(date)))
    return bool(own) and own <= runs


def qualify_dates(statements, graph, sources=None):
    """Keep the action and the model check ledger. Mark the unresolved deadline on the statement itself. `sources` maps a passage
    number to the forms (text, context) it was read from, for the statement's digit runs (B4, "Joined numbers")."""
    for statement in statements:
        text = check_form(statement["text"])
        runs = set(statement_runs(text, [part for c in statement["cites"] for part in (sources or {}).get(c, [])]))
        alternatives, passages = [], []
        for review in graph.review:
            if review["reason"] != "date_conflict" or review["passage"] not in statement["cites"]:
                continue
            if not any(_applies(runs, date) for date in review["alternatives"]):
                continue
            # Two statements can cite the same passage and mention the same
            # day. A distinct, literal fact about a different event stands.
            ev = review["evidence"]
            independent = [check_form(f["evidence"]["wording"]) for f in graph.facts
                           if f.get("verified") and f["passage"] in statement["cites"]
                           and (not statement["facts"] or f["n"] in statement["facts"])
                           and (f["passage"] != review["passage"] or f["evidence"]["end"] <= ev["start"]
                                or f["evidence"]["start"] >= ev["end"])]
            if _literal(text, independent) and not _literal(text, [check_form(ev["wording"])]):
                continue
            alternatives.extend(review["alternatives"])
            passages.append(review["passage"])
        if alternatives:
            statement["check"] = "unresolved"
            statement["qualifier"] = {"reason": "date_conflict", "alternatives": list(dict.fromkeys(alternatives)),
                                      "passages": sorted(set(passages))}


def calculations(statements, texts):
    """Expose an independently reproducible sum of two quantities with the same unit.

    No operand search outside the cited passages. If a result is itself
    written, or the operands are ambiguous, never invent a derivation.
    """
    quantity = re.compile(r"(?<![\w.,+\-])([0-9]{1,12})\s+([^\W\d_]+)\b")
    output = []
    for statement in statements:
        sources = [(n, m[1], m[2].casefold()) for n in statement["cites"] for m in quantity.finditer(texts[n])]
        for m in quantity.finditer(statement["text"]):
            operands = [(n, value) for n, value, unit in sources if unit == m[2].casefold()]
            if len(operands) != 2 or m[1] in {value for _, value in operands}:
                continue
            if sum(int(value) for _, value in operands) == int(m[1]):
                output.append({"statement": statement["id"], "operation": "+", "result": m[0],
                               "operands": [{"passage": n, "value": value} for n, value in operands]})
    return output


def trace(operation, graph, statements):
    from hashlib import sha256

    from kos_search import log

    for item in [*graph.facts, *graph.review]:
        ev = item.get("evidence")
        if not ev:
            continue
        fact = item.get("n", 0)
        disposition = "review" if not fact else "current" if item["current"] else "superseded"
        related = [n for n, s in enumerate(statements, 1) if item["passage"] in s["cites"] and (not fact or fact in s["facts"])]
        for n in related or [0]:
            unresolved = (n and item.get("reason") == "date_conflict"
                          and item["passage"] in statements[n - 1].get("qualifier", {}).get("passages", []))
            log.event(7, "answer", "CLAIM_EVIDENCE", operation_id=operation, statement_n=n, passage_n=item["passage"],
                      fact_n=fact, digest=sha256(item["assertion"].encode()).hexdigest() if fact else "-",
                      note_sha256=ev["noteContentId"], epoch=ev["epoch"], reason=item.get("reason", "-"),
                      evidence_kind=ev.get("kind", "-"), basis=ev.get("basis", "-"), disposition="unresolved" if unresolved else disposition,
                      date_basis=next((d["rule"] for d in ev.get("dates", ())), "-"),
                      qualifier=bool(n and statements[n - 1].get("qualifier")),
                      year_qualifier=bool(n and statements[n - 1].get("yearQualifier")))
