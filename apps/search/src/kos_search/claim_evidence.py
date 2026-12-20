"""Optional per-run evidence. Join a completed write by key and ordinal, never by matching later text."""

import json
import re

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


def _date_anchor(text, date):
    # Moving the date phrase does not move the event it belongs to.
    # Retain every remaining token, including the subject and any amount.
    phrase = r"(?<!\w)(?:(?:on or before|by|on|before|until|до|к|по|на)\s+)?" + re.escape(date) + r"(?!\w)"
    stripped, count = re.subn(phrase, " ", text)
    return re.findall(r"\w+", stripped) if count == 1 else []


def _explicit_date(text, date, sources):
    anchor = _date_anchor(text, date)
    for source in sources:
        if _literal(text, [source]):
            return True
        for clause in re.split(r"[;!?\n]|(?<!\d)\.(?:\s|$)|,?\s+(?:and|but|и|а|но)\s+", source):
            if anchor and anchor == _date_anchor(clause, date):
                return True
    return False


def supported_citations(text, listed, cites, evidence, forms):
    """Structural checks before the existing meaning check. Check each statement independently."""
    for n in listed:
        if n in evidence and evidence[n]["passage"] not in cites:
            return False
    for item in evidence.values():
        if item["passage"] not in cites:
            continue
        for date in item["evidence"].get("dates", []):
            if not date["inferred"]:
                continue
            # Metadata cannot supply the year. An independently written
            # statement in another span of a cited passage can.
            pattern = r"(?<!\w)" + re.escape(check_form(date["written"])) + r"[,\s]+\d{4}\b"
            for match in re.finditer(pattern, check_form(text)):
                if not _explicit_date(check_form(text), match[0], (forms[c][0] for c in cites)):
                    return False
    return True


def qualify_dates(statements, graph):
    """Keep the action and the model check ledger. Mark the unresolved deadline on the statement itself."""
    for statement in statements:
        text = check_form(statement["text"])
        alternatives, passages = [], []
        for review in graph.review:
            if review["reason"] != "date_conflict" or review["passage"] not in statement["cites"]:
                continue
            if not any(_contains(text, check_form(date)) for date in review["alternatives"]):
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
                      date_basis=next((d["rule"] for d in ev.get("dates", ())), "-"))
