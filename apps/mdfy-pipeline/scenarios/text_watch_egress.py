"""Pre-send observer used only by the isolated, small synthetic watched-folder examples."""

import json
import os
import re
import subprocess
from pathlib import Path

from text_watch_fixtures import sources


def _same_quote(left, right):
    return left.split() == right.split()


def _expected_fragments(candidates, discoveries):
    starts = [entry["start"] for entry in discoveries]
    assert starts and starts[0] == 1 and starts == sorted(set(starts))
    assert 1 <= starts[-1] <= len(candidates)
    return [
        (entry, "".join(row["text"] for row in candidates[start - 1:end - 1]))
        for entry, start, end in zip(discoveries, starts, starts[1:] + [len(candidates) + 1], strict=True)
    ]


def _check_derived(rows, expected):
    if len(rows) != len(expected):
        return False
    if any((row.get("title"), row.get("summary")) != (entry["title"], entry["summary"])
           for row, (entry, _) in zip(rows, expected, strict=True)):
        return False
    assert len(rows) and len({row["fragment_id"] for row in rows}) == len(rows)
    fields = {"first", "last", "fragment_id", "title", "summary", "claims", "concepts",
              "mentions", "signals", "passages", "quotes", "facts"}
    for ordinal, (row, (entry, chunk)) in enumerate(zip(rows, expected, strict=True), 1):
        assert set(row) <= fields and row["first"] == row["last"] == ordinal
        fid = row["fragment_id"]
        assert re.fullmatch(rf"mdfy-smap-[0-9]+-{ordinal}", fid)
        refs = row["quotes"]
        assert isinstance(refs, dict)
        assert all(re.fullmatch(re.escape(fid) + r":[1-9][0-9]*", ref) for ref in refs)
        assert all(isinstance(quote, str) and quote in chunk and 1 <= len(quote) <= 800
                   for quote in refs.values())
        used = set()

        def quote(ref):
            used.add(ref)
            return refs[ref]

        for claim in row.get("claims", []):
            keys = ("subject", "relation", "object", "attribution")
            assert set(claim) == {*keys, "evidence"}
            actual = quote(claim["evidence"])
            assert any(all(claim[key] == offered[key] for key in keys)
                       and _same_quote(actual, offered["quote"]) for offered in entry["claims"])
        for concept in row.get("concepts", []):
            assert set(concept) == {"label", "evidence"} and concept["evidence"]
            for ref in concept["evidence"]:
                actual = quote(ref)
                assert any(concept["label"] == offered["label"] and actual == offered["quote"]
                           for offered in entry["concepts"])
        for key in ("mentions", "passages"):
            for ref in row.get(key, []):
                grounded = quote(ref)
                if key == "passages":
                    assert any(offered["quote"] in grounded for offered in entry[key])
                else:
                    assert grounded in {offered["quote"] for offered in entry[key]}
        for signal in row.get("signals", []):
            descriptive = {"kind", "statement", "modality", "certainty"}
            optional = {"attribution", "actor", "due"}
            assert descriptive | {"evidence"} <= signal.keys() <= descriptive | {"evidence"} | optional
            assert signal["evidence"]
            evidence = {quote(ref) for ref in signal["evidence"]}
            matching = [
                offered for offered in entry["signals"]
                if all(signal[key] == offered[key] for key in descriptive) and evidence <= set(offered["quotes"])
            ]
            for key in signal.keys() & optional:
                field = signal[key]
                assert set(field) == {"value", "evidence"} and field["evidence"]
                support = {quote(ref) for ref in field["evidence"]}
                matching = [
                    offered for offered in matching
                    if support <= {part["quote"] for part in offered[key] if part["value"] == field["value"]}
                ]
            assert matching
        assert refs.keys() == used
    return True


def install():
    documents = sources()
    ordinary_run = subprocess.run
    pending = {}
    accepted_guides = {}
    allowed_model = os.environ["MEMORY_OS_TEXT_MODEL"]
    receipt = Path(os.environ["MDFY_TEXT_WATCH_RECEIPT"])
    counts = {name: {"discovery": 0, "type": 0, "synthesis": 0, "review": 0} for name in documents}

    def dispatch(name, phase, argv, args, kwargs):
        try:
            completed = ordinary_run(argv, *args, **kwargs)
        except (OSError, subprocess.SubprocessError) as error:
            receipt.with_suffix(".failure").write_text(json.dumps({
                "fixture": name, "phase": phase, "exception": type(error).__name__,
                "exit": getattr(error, "returncode", None), "errno": getattr(error, "errno", None),
            }))
            raise
        return completed

    def observe(argv, *args, **kwargs):
        if not isinstance(argv, (tuple, list)) or not argv or Path(argv[-1]).name != "model_transport.py":
            return ordinary_run(argv, *args, **kwargs)
        packet = json.loads(kwargs["input"])
        payload = packet["payload"]
        assert packet["endpoint"] == "https://api.openai.com/v1" and payload["model"] == allowed_model
        system, user = payload["messages"]
        assert (system["role"], user["role"]) == ("system", "user")
        rows = [json.loads(line) for line in user["content"].splitlines()]
        if set(payload["response_format"]["json_schema"]["schema"]["properties"]) == {"meeting_record", "doc_type"}:
            # The type request (SPEC-071): the document's own non-blank lines, numbered, and nothing else.
            lines = {key: "".join(line.strip() for line in eligible.splitlines() if line.strip())
                     for key, (_, _, eligible) in documents.items()}
            name, = [key for key, joined in lines.items() if "".join(row["text"] for row in rows) == joined]
            assert all(set(row) == {"id", "text"} and row["id"] == f"L{i}" for i, row in enumerate(rows, 1))
            result = dispatch(name, "type", argv, args, kwargs)
            counts[name]["type"] += 1
        elif "candidate" in rows[0]:
            stream = "".join(row["text"] for row in rows)
            name, = [key for key, (_, _, eligible) in documents.items() if stream == eligible]
            assert all(row["candidate"] == i and set(row) == {"candidate", "text"}
                       for i, row in enumerate(rows, 1))
            result = dispatch(name, "discovery", argv, args, kwargs)
            envelope = json.loads(result.stdout)
            if "content" in envelope:
                fragments = json.loads(envelope["content"])["fragments"]
                pending[name] = _expected_fragments(rows, fragments)
            counts[name]["discovery"] += 1
        elif "text" in rows[0]:
            source_rows, guide = rows[:-1], rows[-1]
            material = "".join(r["text"] for r in source_rows)
            name, = [k for k, (_, _, eligible) in documents.items() if material == eligible]
            assert all(set(row) == {"id", "fragment", "text"} and row["id"] == f"r{index}"
                       and re.fullmatch(r"f[1-9][0-9]*", row["fragment"]) for index, row in enumerate(source_rows, 1))
            assert set(guide) == {"chapters", "overview", "outcomes", "catalog", "local_concepts"}
            previous = accepted_guides[name]
            known = set()
            def collect(node):
                if isinstance(node, str):
                    known.add(node)
                elif isinstance(node, list):
                    for value in node:
                        collect(value)
                elif isinstance(node, dict):
                    for value in node.values():
                        collect(value)
            collect(previous)
            for fid, labels in guide["local_concepts"].items():
                entry = pending[name][int(fid[1:]) - 1][0]
                assert set(labels) <= {c["label"] for c in entry["concepts"]}
            assert guide["catalog"] == {key: previous[key] for key in ("topic", "summary")}
            for name_of_group in ("chapters", "overview", "outcomes"):
                candidates = guide[name_of_group]
                for row in candidates:
                    for key, value in row.items():
                        if key == "id":
                            assert re.fullmatch(r"[cos][1-9][0-9]*", value)
                        elif key == "fragments":
                            assert all(re.fullmatch(r"f[1-9][0-9]*", v) for v in value)
                        else:
                            assert all(v in known for v in (value if isinstance(value, list) else [value]))
            result = dispatch(name, "review", argv, args, kwargs)
            counts[name]["review"] += 1
        else:
            # The records of a synthesis request stay within 60,000 characters; its offered facts add at most 12,000.
            plain = "\n".join(json.dumps({key: value for key, value in row.items() if key != "facts"},
                                         ensure_ascii=False, separators=(",", ":")) for row in rows)
            assert len(plain) <= 60_000 and len(user["content"]) - len(plain) <= 12_000
            name, = [key for key, expected in pending.items() if _check_derived(rows, expected)]
            result = dispatch(name, "synthesis", argv, args, kwargs)
            envelope = json.loads(result.stdout)
            if "content" in envelope:
                accepted_guides[name] = json.loads(envelope["content"])
            counts[name]["synthesis"] += 1
        temporary = receipt.with_suffix(".tmp")
        temporary.write_text(json.dumps(counts))
        temporary.replace(receipt)
        return result

    subprocess.run = observe
