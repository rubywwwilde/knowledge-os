"""Export two fictional TXT/Markdown notes returned by the real watched-folder host."""
import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import yaml

from check_host_pipeline import MODEL_VARIABLES, Host, until
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from compact_note_reader import read_note
from text_watch_fixtures import sources


def digest(data):
    return sha256(data).hexdigest()


def watch_result(host, source_hash):
    def matching():
        return next((e["result"] for e in host.events()
                     if e.get("result", {}).get("digest") == source_hash), None)
    result = until(matching, "watched version completed", seconds=260)
    assert result["ok"], result.get("reason")
    return result


def check_navigation(header, marked, body, eligible):
    raw = body.encode()
    first_eligible = len(raw) - len(eligible.encode())
    version = header["section_map_version"]
    assert header["evidence_version"] == 1 and version in (1, 2)
    catalog = header["section_toc"] if version == 1 else header["fragment_map"]
    assert catalog
    if version == 2:
        assert "section_toc" not in header and header["unmarked_body_sha256"] == digest(raw)
    nonce = next(iter(catalog)).rsplit("-", 1)[0] + "-"
    nav, rest = marked.split(f"<!--/mdfy:toc:{nonce}-->\n\n", 1)
    cursor = 0
    claims = []
    for section_id, entry in catalog.items():
        assert entry["anchor"] == "#" + section_id
        if version == 1:
            assert nav.count(f"](#{section_id})") == 1 and entry["keywords"]
        assert entry["summary"] and entry["title"]
        opening = f'\n\n<a id="{section_id}"></a><!--mdfy:section:{section_id}-->\n\n'
        closing_marker = f'\n\n<!--/mdfy:section:{section_id}-->\n\n'
        assert rest.startswith(opening)
        piece, rest = rest[len(opening):].split(closing_marker, 1)
        end = cursor + len(piece.encode())
        assert (entry["start_byte"], entry["end_byte"]) == (cursor, end)
        assert raw[cursor:end] == piece.encode()
        assert "first_page" not in entry and "last_page" not in entry
        assert entry["eligible_bytes"] == max(0, end - max(cursor, first_eligible))
        assert entry["local_bytes"] == end - cursor - entry["eligible_bytes"]
        assert all(k.encode() in raw[max(cursor, first_eligible):end] for k in entry.get("keywords", []))
        claims.extend((entry, claim) for claim in entry["claims"])
        cursor = end
    assert not rest and cursor == len(raw)
    credits = header["document_credits"]
    records = [*credits.get("authors", []), *(credits[k] for k in ("title", "date") if k in credits)]
    identifier_key = "section_id" if version == 1 else "fragment_id"

    def verify_link(entry, evidence):
        left, right = evidence["start_byte"], evidence["end_byte"]
        assert first_eligible <= left and entry["start_byte"] <= left < right <= entry["end_byte"]
        assert evidence["quote"].encode() == raw[left:right]
        assert evidence["source"] == "native" and "page" not in evidence

    for entry, record in claims + [(catalog[c[identifier_key]], c) for c in records]:
        verify_link(entry, record["evidence"])
        if version == 2:
            assert catalog[record["evidence"]["fragment_id"]] is entry
    if version == 2:
        _check_guide(header, catalog, nav, verify_link)
    assert claims
    return len(catalog), len(claims)


def _check_guide(header, catalog, nav, verify_link):
    def links(item, linked_ids=None):
        evidence = item["evidence"]
        assert evidence
        ids = set()
        for record in evidence:
            fid = record["fragment_id"]
            verify_link(catalog[fid], record)
            ids.add(fid)
        assert linked_ids is None or ids <= linked_ids
        return ids

    def visible_ids(row):
        return set(re.findall(r"\]\(#([^)]*)\)", row))

    contents, synthesis = nav.split("\n## Synthesis\n", 1)
    rows = [row for row in contents.splitlines() if re.match(r"\d+\. ", row)]
    chapters = header["chapters"]
    assert chapters and len(rows) == len(chapters)
    assert len({entry["id"] for entry in chapters}) == len(chapters)
    order = {identifier: ordinal for ordinal, identifier in enumerate(catalog)}
    first_positions = []
    for row, entry in zip(rows, chapters, strict=True):
        assert entry["title"] and entry["summary"]
        ids = entry["fragment_ids"]
        assert ids == sorted(set(ids), key=order.__getitem__)
        first_positions.append(order[ids[0]])
        assert links(entry) == set(ids) == visible_ids(row)
        for concept in entry.get("concepts", []):
            assert concept["label"]
            links(concept, set(ids))
    assert first_positions == sorted(first_positions)

    guide = header["synthesis"]
    overview = guide["overview"]
    outcomes = guide.get("outcomes", [])
    rows = [row for row in synthesis.splitlines() if row.startswith("- ")]
    assert overview and len(rows) == len(overview) + len(outcomes)
    assert ("\n### Outcomes\n" in synthesis) == bool(outcomes)
    for row, entry in zip(rows, [*overview, *outcomes], strict=True):
        ids = links(entry)
        for key in ("actor", "attribution", "due"):
            if key in entry:
                assert entry[key]["value"]
                ids.update(links(entry[key]))
        assert entry["statement"] and visible_ids(row) == ids
    for identifier, entry in catalog.items():
        assert not {"keywords", "signals", "passages"} & entry.keys()
        for key in ("concepts", "time_cues"):
            for record in entry.get(key, []):
                links(record, {identifier})
                if key == "time_cues":
                    assert any(record["literal"] in part["quote"] for part in record["evidence"])
        for mention in entry.get("mentions", []):
            assert mention["fragment_id"] == identifier
            verify_link(entry, mention)


def verify(host, name, sample, model):
    raw, body, eligible = sample
    source_hash = digest(raw)
    result = watch_result(host, source_hash)
    item = host.item(source_hash)
    assert item["final"] and item["kind"] == "text" and item["reason"] == "described", item["reason"]
    assert result["epoch"] == item["epoch"] and host.versions(source_hash)
    assert host.content(source_hash) == raw
    for stage in ("convert", "describe"):
        assert item["stages"][stage]["state"] == "done" and "pages" not in item["stages"][stage]
    assert item["stages"]["describe"]["model"] == model
    note = item["note"]
    markdown = result["markdown"]
    assert markdown.startswith("---\n")
    fields, marked = markdown[4:].split("\n---\n\n", 1)
    header = yaml.safe_load(fields)
    assert note["header"] == header and header["kind"] == "text" and header["sha256"] == source_hash
    assert header["size_bytes"] == len(raw) and header["enriched_by"] == model
    assert header["topic"] and header["section_map_version"] in (3, 4, 6)
    assert note["markdown"] == markdown
    assert note["sha256"] == result["markdownSha256"] == digest(markdown.encode())
    assert result["bodySha256"] == digest(marked.encode())
    decoded = read_note(markdown)
    assert decoded["source"] == body.encode() and decoded["eligible_start"] == len(body.encode()) - len(eligible.encode())
    credits = decoded["credits"]
    author, printed_date = (("Ида Вель", "около 2041 года") if name.endswith(".TXT")
                            else ("Лио Ренн", "осень 2042 года"))
    assert {a["value"] for a in credits if a["role"] == "author"} == {author}
    assert any(c["role"] == "date" and c["value"] == printed_date for c in credits)
    assert any(c["role"] == "title" and c["value"] == eligible.splitlines()[0].removeprefix("# ") for c in credits)
    rows = decoded["guide"]
    subject_words = ("полив", "проветри") if name.endswith(".TXT") else ("колокол", "лодк")
    descriptions = " ".join(r["fields"]["statement"] for r in rows if "statement" in r["fields"]).casefold()
    assert all(word in descriptions for word in subject_words)
    if name.endswith(".md"):
        assert not any(r["id"].startswith("o") for r in rows)
    count = len(decoded["fragments"])
    claims = sum(len(f["annotations"].get("claims", [])) for f in decoded["fragments"])
    assert claims
    with closing(sqlite3.connect((host.instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        stored, = db.execute("SELECT note FROM items WHERE sha256 = ?", (source_hash,)).fetchone()
        assert json.loads(stored) == note
    events = host.feed(source_hash)
    units = {e["step"]: e["unit"] for e in events if e["change"] == "step_finished"
             and e["outcome"] == "done" and e["epoch"] == item["epoch"]}
    assert units == {"convert": result["unit"], "describe": result["describeUnit"]}
    writes = [e for e in events if e["change"] == "note_written" and e["epoch"] == item["epoch"]]
    assert len(writes) == 2 and writes[-1]["note_sha256"] == note["sha256"]
    assert (host.root.parent / "inbox" / name).read_bytes() == raw
    return markdown, {"fragments": count, "chapters": sum(r["id"].startswith("t") for r in rows), "claims": claims, "source_sha256": source_hash,
                      "note_sha256": note["sha256"], "units": units, "epoch": item["epoch"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new scratch directory")
    parser.add_argument("output", type=Path, help="new directory for the two verified notes")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("this verifier requires Python assertions")
    os.umask(0o077)
    work = args.work.resolve()
    work.mkdir()
    inbox = work / "inbox"
    inbox.mkdir()
    bootstrap = work / "audit-bootstrap"
    bootstrap.mkdir()
    (bootstrap / "sitecustomize.py").write_text("from text_watch_egress import install\ninstall()\n")
    receipt = work / "egress.json"
    os.environ.update(PYTHONPATH=os.pathsep.join([str(bootstrap), str(Path(__file__).resolve().parent)]),
                      MDFY_TEXT_WATCH_RECEIPT=str(receipt))
    model = os.environ["MEMORY_OS_TEXT_MODEL"]
    assert os.environ["MEMORY_OS_TEXT_ENDPOINT"] == "https://api.openai.com/v1"
    assert not os.environ.get("MEMORY_OS_PAGE_MODEL")
    notes = {}
    summary = {}
    with Host(work, "isolated").run() as host:
        host.ready()
        host.watch(inbox)
        for name, sample in sources().items():
            (inbox / name).write_bytes(sample[0])
            notes[name], summary[name] = verify(host, name, sample, model)
        audit = json.loads(receipt.read_text())
        assert all(audit[name] == {"discovery": 1, "type": 1, "synthesis": 1, "review": 1} for name in notes)
    args.output.mkdir()
    for name, markdown in notes.items():
        path = args.output / (Path(name).stem + ".enriched.md")
        path.write_bytes(markdown.encode())
        assert digest(path.read_bytes()) == summary[name]["note_sha256"]
    evidence = {"model": model, "items": summary, "egress": audit}
    (work / "result.json").write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
