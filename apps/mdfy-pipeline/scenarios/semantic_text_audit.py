"""Check fictional source and contribution coverage in each real transport call."""

from hashlib import sha256
import json
import os
import re
from pathlib import Path
import subprocess

from semantic_text_fixtures import CASES


def contiguous(rows):
    assert rows and all(row["first"] <= row["last"] for row in rows)
    return all(left["last"] + 1 == right["first"] for left, right in zip(rows, rows[1:]))


def quote_refs(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "evidence":
                yield from child if isinstance(child, list) else [child]
            else:
                yield from quote_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from quote_refs(child)


def outcome_quotes(original, candidate, quotes_by_ref):
    refs = [ref for ref in original["evidence"] if ref in quotes_by_ref]
    fragments = {ref.rsplit(":", 1)[0] for ref in refs}
    for field in ("attribution", "actor", "due", "condition", "scope"):
        if field in candidate:
            refs.extend(ref for ref in original[field]["evidence"]
                        if ref in quotes_by_ref and ref.rsplit(":", 1)[0] in fragments)
    return list(dict.fromkeys(quotes_by_ref[ref] for ref in refs))


def verify_editorial(rows, current):
    """Check each compact candidate against the provider answer for its own range."""
    categories = {"chapters": "c", "overview": "s", "outcomes": "o"}
    counters = dict.fromkeys(categories, 0)
    counters.update(agreement_quotes=0, action_quotes=0, concept_support=0)
    quote_characters = 0
    fields = {
        "chapters": {"title", "summary", "concepts", "concept_support"},
        "overview": {"statement"},
        "outcomes": {"kind", "statement", "modality", "certainty", "attribution", "actor", "due", "condition", "scope", "source_quotes"},
    }
    for row in rows:
        assert set(row) == {"first", "last", *categories}
        bounds = (row["first"], row["last"])
        answer = current["contributions"][bounds]
        known = [quotes for first, last, quotes in current["groups"] if (first, last) == bounds]
        assert known
        for key, prefix in categories.items():
            originals = answer["chapters"] if key == "chapters" else answer["synthesis"][key]
            for candidate in row[key]:
                counters[key] += 1
                assert candidate["id"] == f"{prefix}{counters[key]}"
                assert set(candidate) - {"id"} <= fields[key]
                assert "statement" in candidate or key == "chapters" and {"title", "summary"} <= candidate.keys()
                def matches(original):
                    for field, value in candidate.items():
                        if field in ("id", "source_quotes", "concept_support"):
                            continue
                        source = original.get(field)
                        if field == "concepts":
                            if not value or not all(label in {" ".join(item["label"].split()) for item in source}
                                                    for label in value):
                                return False
                            continue
                        if isinstance(source, dict):
                            source = source["value"]
                        if not isinstance(value, str) or not isinstance(source, str) or value != " ".join(source.split()):
                            return False
                    return True
                matches_prior = [original for original in originals if matches(original)]
                assert matches_prior, (key, candidate["id"])
                if "source_quotes" in candidate:
                    assert key == "outcomes" and candidate["kind"] in {"agreement", "action"}
                    assert candidate["source_quotes"]
                    assert any(candidate["source_quotes"] == outcome_quotes(original, candidate, prior_quotes)
                               for original in matches_prior for prior_quotes in known)
                    counters[candidate["kind"] + "_quotes"] += len(candidate["source_quotes"])
                    quote_characters += len(json.dumps({"source_quotes": candidate["source_quotes"]},
                                                       ensure_ascii=False, separators=(",", ":"))) - 1
                if "concept_support" in candidate:
                    assert key == "chapters" and candidate["concept_support"]
                    for record in candidate["concept_support"]:
                        assert set(record) == {"id", "quote"} and re.fullmatch(r"e[1-9][0-9]*", record["id"])
                        assert any(record["quote"] in {prior_quotes.get(ref) for ref in original["evidence"]}
                                   for original in matches_prior for prior_quotes in known)
                    counters["concept_support"] += len(candidate["concept_support"])
    assert quote_characters <= 12_000
    return counters


def verify_editorial_choices(rows, answer):
    candidates = {entry["id"]: entry for row in rows for kind in ("chapters", "overview", "outcomes")
                  for entry in row[kind]}
    used_chapters = set()
    for chapter in answer["chapters"]:
        ids = chapter["candidates"]
        assert ids and len(set(ids)) == len(ids) and not used_chapters.intersection(ids)
        selected = [candidates[identifier] for identifier in ids if identifier.startswith("c")]
        assert len(selected) == len(ids)
        support = {item["id"] for candidate in selected for item in candidate.get("concept_support", [])}
        labels = {label for candidate in selected for label in candidate.get("concepts", [])}
        assert set(chapter.get("concepts", [])) <= labels
        for concept in chapter.get("grounded_concepts", []):
            assert concept["evidence"] and set(concept["evidence"]) <= support
        used_chapters.update(ids)
    for statement in answer["synthesis"]["overview"]:
        for identifier in statement["candidates"]:
            candidate = candidates[identifier]
            assert identifier.startswith("s") or candidate["kind"] == "agreement" and candidate["source_quotes"]
    outcome_ids = answer["synthesis"]["outcomes"]
    assert len(set(outcome_ids)) == len(outcome_ids)
    for identifier in outcome_ids:
        assert identifier.startswith("o")
        candidate = candidates[identifier]
        if candidate["kind"] in {"agreement", "action"}:
            assert candidate["source_quotes"]
    return len(outcome_ids)


def verify_native_review_rows(rows, current, *, agreement_check):
    known = current.setdefault("review_rows", {})
    offsets = current.setdefault("review_fragment_offsets", {})
    ordinals = []
    for row in rows:
        assert set(row) == {"id", "fragment", "text"}
        assert re.fullmatch(r"r[1-9][0-9]*", row["id"])
        assert re.fullmatch(r"f[1-9][0-9]*", row["fragment"])
        ordinal = int(row["id"][1:])
        local_fragment = int(row["fragment"][1:])
        ordinals.append(ordinal)
        if agreement_check or ordinal in known:
            assert known.get(ordinal) == row
            continue
        assert ordinal == len(known) + 1
        physical = current["initial"][local_fragment - 1]
        start = offsets.get(local_fragment, 0)
        assert row["text"] and physical.startswith(row["text"], start)
        offsets[local_fragment] = start + len(row["text"])
        known[ordinal] = row
    assert ordinals
    if agreement_check:
        assert ordinals == sorted(set(ordinals))
    else:
        assert ordinals == list(range(ordinals[0], ordinals[-1] + 1))
    return "".join(row["text"] for row in known.values())


def install():
    receipt = os.environ.get("MDFY_SEMANTIC_RECEIPT")
    if not receipt:
        return
    receipt = Path(receipt)
    cap = os.environ.get("MDFY_SEMANTIC_GROUP_RECORDS")
    if cap is not None:
        from memory_os import text_synthesis

        size = int(cap)
        def limit_fan_in(standard_groups):
            def small_groups(records):
                for group in standard_groups(records):
                    for start in range(0, len(group), size):
                        yield group[start:start + size]
            return small_groups

        text_synthesis._groups = limit_fan_in(text_synthesis._groups)
        text_synthesis._initial_groups = limit_fan_in(text_synthesis._initial_groups)
    originals = {case.name: case.body for case in CASES}
    local_markers = [case.front for case in CASES if case.front]
    replies = os.environ.get("MDFY_SEMANTIC_REPLIES")
    reusable = {}
    for phase, suffix in (("discovery", "DISCOVERY"), ("synthesis", "INTERMEDIATE")):
        reuse = os.environ.get("MDFY_SEMANTIC_REUSE_" + suffix)
        if not reuse:
            continue
        retained = Path(reuse)
        for name, summary in json.loads((retained / "audit.json").read_text()).items():
            assert name in originals
            for index, fingerprint in enumerate(summary[phase + "_payload_sha256"], 1):
                path = retained / "fictional-replies" / f"{name}.{phase}.{index:03}.json"
                if path.is_file():
                    reusable[(name, phase, fingerprint)] = path.read_text()
    ordinary_run = subprocess.run
    counts = {}
    state = {}
    latest = None


    def save_counts():
        temporary = receipt.with_suffix(".tmp")
        temporary.write_text(json.dumps(counts))
        temporary.replace(receipt)

    def dispatch(name, summary, phase, payload, argv, args, kwargs):
        key = phase + "_attempts"
        summary[key] = summary.get(key, 0) + 1
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        fingerprint = sha256(encoded).hexdigest()
        summary.setdefault(phase + "_payload_sha256", []).append(fingerprint)
        properties = payload["response_format"]["json_schema"]["schema"]["properties"]
        retained = reusable.get((name, phase, fingerprint)) if "doc_type" not in properties else None
        dispatch_key = phase + ("_replays" if retained is not None else "_real_dispatches")
        summary[dispatch_key] = summary.get(dispatch_key, 0) + 1
        save_counts()
        try:
            if retained is None:
                result = ordinary_run(argv, *args, **kwargs)
            else:
                result = subprocess.CompletedProcess(argv, 0, json.dumps({"content": retained}).encode())
        except (OSError, subprocess.SubprocessError) as error:
            summary.setdefault("transport_exits", []).append({
                "phase": phase,
                "error": type(error).__name__,
                "exit": getattr(error, "returncode", None),
                "errno": getattr(error, "errno", None),
            })
            save_counts()
            raise
        envelope = json.loads(result.stdout)
        if replies and "content" in envelope:
            path = Path(replies) / f"{name}.{phase}.{summary[key]:03}.json"
            path.write_text(envelope["content"])
        reason = envelope.get("error")
        if reason:
            summary.setdefault("provider_errors", []).append(reason)
            save_counts()
        return result

    def observe(argv, *args, **kwargs):
        nonlocal latest
        if not isinstance(argv, (tuple, list)) or not argv or Path(argv[-1]).name != "model_transport.py":
            return ordinary_run(argv, *args, **kwargs)
        try:
            packet = json.loads(kwargs["input"])
            payload = packet["payload"]
            assert packet["endpoint"] == "https://api.openai.com/v1"
            assert payload["model"] == "gpt-6.1-terra"
            system, user = payload["messages"]
            assert (system["role"], user["role"]) == ("system", "user")
            rows = [json.loads(line) for line in user["content"].splitlines()]
            assert all(local not in user["content"] and local.splitlines()[1].split()[-1] not in user["content"]
                       for local in local_markers)
            assert len(rows) > 0
            if "candidate" in rows[0]:
                stream = "".join(row["text"] for row in rows)
                assert all(set(row) == {"candidate", "text"} and row["candidate"] == index
                           for index, row in enumerate(rows, 1))
                name, = [key for key, original in originals.items() if original.startswith(
                    stream, state.get(key, {}).get("cursor", 0))]
                latest = name
                current = state.setdefault(name, {"cursor": 0, "initial": [], "rows": {}, "groups": [], "contributions": {}})
                summary = counts.setdefault(name, {"discovery": 0, "intermediate": 0, "final": 0,
                                                    "covered_source_bytes": 0, "final_fragments": 0,
                                                    "sent_windows": []})
                result = dispatch(name, summary, "discovery", payload, argv, args, kwargs)
                envelope = json.loads(result.stdout)
                if "content" in envelope:
                    current["cursor"] += len(stream)
                    summary["discovery"] += 1
                    summary["covered_source_bytes"] += len(stream.encode())
                    summary["sent_windows"].append(summary["covered_source_bytes"])
                    fragments = json.loads(envelope["content"]).get("fragments", [])
                    starts = [row["start"] - 1 for row in fragments]
                    if starts and starts[0] == 0 and starts == sorted(set(starts)):
                        for start, end in zip(starts, starts[1:] + [len(rows)], strict=True):
                            current["initial"].append("".join(row["text"] for row in rows[start:end]))
            else:
                name = latest
                assert name is not None
                current = state[name]
                summary = counts[name]
                assert current["cursor"] == len(originals[name])
                if set(rows[0]) == {"id", "fragment", "text"}:
                    assert summary["final"] == 1
                    assert set(rows[-1]) in ({"chapters", "overview", "outcomes"},
                                             {"chapters", "overview", "outcomes", "catalog"},
                                             {"chapters", "overview", "outcomes", "catalog", "local_concepts"})
                    if "catalog" in rows[-1]:
                        assert set(rows[-1]["catalog"]) == {"topic", "summary"}
                    agreement_check = "\nThis is the final challenge to alleged agreements." in system["content"]
                    combined = verify_native_review_rows(rows[:-1], current, agreement_check=agreement_check)
                    if agreement_check:
                        assert combined == originals[name]
                    else:
                        assert originals[name].startswith(combined)
                    patches = current.setdefault("concept_patches", {})
                    if "local_concepts" in rows[-1]:
                        local = rows[-1]["local_concepts"]
                        active_fragments = {row["fragment"] for row in rows[:-1]}
                        assert local and set(local) <= active_fragments
                        for fragment, labels in local.items():
                            start = current["rows"][int(fragment[1:])]
                            found = [entry["label"] for entry in start.get("concepts", ())]
                            assert labels[:len(found)] == found
                            assert set(labels[len(found):]) <= patches.get(fragment, set())
                    result = dispatch(name, summary, "source_review", payload, argv, args, kwargs)
                    reply = json.loads(result.stdout)
                    if "content" in reply:
                        answer = json.loads(reply["content"])
                        native = {row["id"]: row for row in rows[:-1]}
                        def supported(ref, row):
                            if row is None:
                                return False
                            clip = row["text"].strip()
                            return ((0 < len(clip) <= 800) if ref["quote"] == "@row"
                                    else ref["quote"] in row["text"])

                        def selectors(value):
                            if isinstance(value, dict):
                                if set(value) == {"row", "quote"} and value["quote"] == "@row":
                                    yield value
                                else:
                                    for item in value.values():
                                        yield from selectors(item)
                            elif isinstance(value, list):
                                for item in value:
                                    yield from selectors(item)

                        for ref in selectors(answer):
                            counter = ("source_review_row_selectors" if supported(ref, native.get(ref["row"]))
                                       else "source_review_invalid_row_selectors")
                            summary[counter] = summary.get(counter, 0) + 1
                        for concept in answer.get("concepts", ()):
                            grounded = [native.get(ref["row"]) for ref in concept["evidence"]]
                            if (grounded and all(supported(ref, row)
                                                for ref, row in zip(concept["evidence"], grounded, strict=True))
                                    and len({row["fragment"] for row in grounded}) == 1):
                                patches.setdefault(grounded[0]["fragment"], set()).add(" ".join(concept["label"].split()))
                        summary["source_review_windows"] = summary.get("source_review_windows", 0) + 1
                        summary["source_review_covered_bytes"] = len(combined.encode())
                    save_counts()
                    return result
                assert not summary["final"] and contiguous(rows)
                if "chapters" in rows[0] and "quotes" not in rows[0]:
                    assert rows[0]["first"] == 1 and rows[-1]["last"] == len(current["initial"])
                    assert sorted(current["rows"]) == list(range(1, rows[-1]["last"] + 1))
                    summary["editorial_candidates"] = verify_editorial(rows, current)
                    result = dispatch(name, summary, "synthesis", payload, argv, args, kwargs)
                    envelope = json.loads(result.stdout)
                    if "content" in envelope:
                        summary["editorial_selections"] = verify_editorial_choices(
                            rows, json.loads(envelope["content"]))
                        summary["final"] = summary["editorial"] = 1
                        summary["final_fragments"] = rows[-1]["last"]
                        summary["editorial_rows"] = len(rows)
                    save_counts()
                    return result
                for row in rows:
                    quotes = row["quotes"]
                    if "fragment_id" in row:
                        assert set(row) <= {"first", "last", "fragment_id", "title", "summary",
                                            "claims", "concepts", "mentions", "signals", "passages", "quotes"}
                        assert row["first"] == row["last"]
                        assert all(ref.startswith(row["fragment_id"] + ":") for ref in quotes)
                        assert all(quote in current["initial"][row["first"] - 1] for quote in quotes.values())
                        previous = current["rows"].setdefault(row["first"], row)
                        assert previous == row
                    else:
                        assert set(row) == {"first", "last", "contributions", "quotes"}
                        bounds = row["first"], row["last"]
                        known = [available for first, last, available in current["groups"] if (first, last) == bounds]
                        assert known and any(all(available.get(ref) == quote for ref, quote in quotes.items())
                                             for available in known)
                    assert set(quote_refs(row)) <= set(quotes)
                cleaned_schema = payload["response_format"]["json_schema"]["schema"]
                final = "doc_type" in cleaned_schema["properties"]
                first, last = rows[0]["first"], rows[-1]["last"]
                if final:
                    assert first == 1 and last == len(current["initial"])
                    assert sorted(current["rows"]) == list(range(1, last + 1))
                result = dispatch(name, summary, "synthesis", payload, argv, args, kwargs)
                envelope = json.loads(result.stdout)
                if "content" in envelope:
                    current["contributions"][(first, last)] = json.loads(envelope["content"])
                    current["groups"].append((first, last, {ref: quote for row in rows
                                                           for ref, quote in row["quotes"].items()}))
                    if final:
                        summary["final_fragments"] = last
                    summary["final" if final else "intermediate"] += 1
            save_counts()
            return result
        except (AssertionError, KeyError, ValueError, IndexError):
            import traceback
            receipt.with_suffix(".failure").write_text(traceback.format_exc())
            raise

    subprocess.run = observe
