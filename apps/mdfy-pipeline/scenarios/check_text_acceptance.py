"""Independent synthetic watched-folder, HTTP, SQLite and model acceptance for native text."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys

from markdown_it import MarkdownIt
import yaml

import check_http_service as http
from check_host_pipeline import MODEL_VARIABLES, Host, until
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_pdf_recovery import assert_empty, model_env, provider, service
from check_watched_text import watch_result
from compact_note_reader import read_note
from text_watch_fixtures import sources


def submit(server, source, digest=None, **kwargs):
    pair = {"format": "text", "expected_sha256": digest} if digest else {}
    return server.call("POST", "/v1/notes", {"path": str(source), **pair}, **kwargs)


def final(server, digest, after=None):
    def observe():
        item = server.get(digest)
        return item if item["final"] and (after is None or item["epoch"] > after) else None
    return until(observe, "terminal digest", 45)


def source(root, name, data):
    path = root / name
    path.write_bytes(data)
    return path, http.sha(data)


def split(note):
    markdown = note["markdown"]
    assert markdown.startswith("---\n") and http.sha(markdown.encode()) == note["sha256"]
    header, body = markdown[4:].split("\n---\n\n", 1)
    assert yaml.safe_load(header) == note["header"]
    return note["header"], body


def base(item, expected):
    assert item["kind"] == "text" and item["stages"]["convert"]["state"] == "done"
    fields, body = split(item["note"])
    assert body.encode() == expected
    assert set(fields) == {"kind", "media_type", "sha256", "size_bytes", "converter"}
    assert fields["kind"] == "text" and fields["media_type"] == "text/plain"
    assert fields["sha256"] == item["sha256"]
    assert all("pages" not in stage and "model" not in stage for stage in item["stages"].values())
    return item["note"]


def http_contract(work):
    work.mkdir()
    path, digest = source(work, "legacy.md", b"Fictional legacy text.\r\n")
    alias, _ = source(work, "extensionless", path.read_bytes())
    with service(work, "http", model_env()) as server:
        assert submit(server, path)["submission"]["outcome"] == "queued"
        old = final(server, digest)
        assert old["kind"] == "unknown" and old["note"] is None
        historical = server.feed(item=digest)["items"]
        for fields in ({"format": "text"}, {"expected_sha256": digest},
                       {"format": "text", "expected_sha256": digest.upper()},
                       {"format": "pdf", "expected_sha256": digest}):
            server.call("POST", "/v1/notes", {"path": str(alias), **fields}, status=400, code="usage")
        submit(server, alias, "0" * 64, status=409, code="changed_since_submitted")
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: submit(server, alias, digest), range(4)))
        item = final(server, digest, old["epoch"])
        assert item["item_id"] == old["item_id"]
        base(item, b"Fictional legacy text.\n")
        assert submit(server, path)["epoch"] == item["epoch"]
        history = server.feed(item=digest)["items"]
        assert history[:len(historical)] == historical
        assert sum(e["change"] == "started_again" for e in history) == 1
        pdf, pdf_digest, _ = http.fixture(work, "hinted")
        submit(server, pdf, pdf_digest)
        assert final(server, pdf_digest)["kind"] == "pdf"

    path, digest = source(work, "queued", b"Fictional queued text.")
    with http.service(work / "instance", work, "queued", holds=("pre_take",)) as server:
        submit(server, path, digest)
        server.receive("pre_take")
        changed = b"Different fictional text."
        path.write_bytes(changed)
        server.release("pre_take")
        server.get(digest, 10, status=409, code="changed_since_submitted")
        server.get(http.sha(changed), status=404, code="item_not_found")
        server.call("GET", f"/v1/changes?item={digest}", status=404, code="item_not_found")
    print("AC-2 HTTP validation, promotion, signature precedence and queued refusal", flush=True)


def local_boundaries(work):
    work.mkdir()
    normalized = "Résumé e\u0301\t  \n---\nordinary prose\n\n".encode()
    raws = [
        ("normalized", b"\xef\xbb\xbf" + normalized.replace(b"\n", b"\r\n", 1).replace(b"---\n", b"---\r"), normalized),
        ("break", b"---\nOrdinary prose after a thematic break.", b"---\nOrdinary prose after a thematic break."),
        ("examples", b'Examples follow: <html>\n\n```json\n{"story": true}\n```', None),
        ("inline", b'<!-- fiction -->\n<HTMLish> is a literal word', None),
    ]
    refusals = [
        (b"\xef\xbb\xbf \t\r\n", "empty_source", "unsupported"),
        ("Unicode".encode("utf-32"), "invalid_text_encoding", "failed"),
        (b"\xff\xfe" + "Unicode".encode("utf-16-le") + b"x", "invalid_text_encoding", "failed"),
        (b"\xc0" * 30 + b"\x98", "invalid_text_encoding", "failed"),
        ("Unicode".encode("utf-16-le"), "unsupported_format", "unsupported"),
        *((raw, "unsupported_format", "unsupported") for raw in
          (b"A\x00B", "A\u0085B".encode(), b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff",
           b"GIF87a", b"GIF89a", b"PK\x03\x04", b"\x1f\x8b", b"\x7fELF",
           b'{"example": 1}', b"[1, 2]", b"<!--prelude-->\r\n<!DOCTYPE HTML>",
           b"<HtMl>", b"<hEAd>", b"<Body>", b"<?XmL version='1.0'?>")),
    ]
    with provider([]) as (port, requests), service(work, "page-only", model_env(port, ("page",))) as server:
        for name, raw, expected in raws:
            path, digest = source(work, name, raw)
            submit(server, path, digest)
            item = final(server, digest)
            base(item, raw if expected is None else expected)
            assert item["note"]["header"]["size_bytes"] == len(raw)
            assert item["stages"]["describe"]["reason"] == "model_not_configured"

        def markdown_length(size):
            generator = item["note"]["markdown"].split("\n---\n\n", 1)[0]
            overhead = len(generator.encode()) + len(b"\n---\n\n") + len(str(size)) - len(str(len(raw)))
            return 16 * 1024 * 1024 - overhead

        limit = markdown_length(16 * 1024 * 1024)
        exact = b"x" * limit
        path, digest = source(work, "markdown-exact", exact)
        submit(server, path, digest)
        note = base(final(server, digest), exact)
        assert len(note["markdown"].encode()) == 16 * 1024 * 1024
        for name, raw_limit, reason in (
            ("markdown-over", limit + 1, "markdown_limit"),
            ("raw-exact", 50 * 1024 * 1024, "markdown_limit"),
            ("raw-over", 50 * 1024 * 1024 + 1, "source_limit"),
        ):
            path, digest = source(work, name, b"y" * raw_limit)
            submit(server, path, digest)
            http.check_reason(final(server, digest), reason)
        for index, (raw_bytes, reason, state) in enumerate(refusals):
            path, digest = source(work, f"refusal-{index}", raw_bytes)
            submit(server, path, digest)
            http.check_reason(final(server, digest), reason, state)
        assert_empty(requests)
    print("AC-3 normalized bytes, zero visual dispatch, typed refusals and inclusive byte limits", flush=True)


def encodings(work):
    """AC-1, AC-2, AC-3, AC-4, AC-5 and AC-13 of SPEC-023 through the service: older encodings, readable and refused."""
    from text_encoding_fixtures import small

    work.mkdir()
    items = small()
    with service(work, "plain", model_env()) as server:
        for item in (i for i in items if i.encoding):
            path, digest = source(work, item.name, item.data)
            submit(server, path, digest)
            done = final(server, digest)
            assert done["kind"] == "text" and done["stages"]["convert"]["state"] == "done", item.name
            assert done["stages"]["describe"]["reason"] == "model_not_configured"
            fields, body = split(done["note"])
            assert body.encode() == item.twin.replace(b"\r\n", b"\n"), item.name
            assert (fields["source_encoding"], fields["source_encoding_basis"]) == (item.encoding, item.basis)
            assert fields["converter"] == "utf8" and fields["sha256"] == digest and fields["size_bytes"] == len(item.data)
    refused = [i for i in items if not i.encoding]
    with provider([]) as (port, requests), service(work, "refused", model_env(port, ("text",))) as server:
        for item in refused:
            path, digest = source(work, "refused-" + item.name, item.data)
            submit(server, path, digest)
            http.check_reason(final(server, digest), item.reason,
                              "unsupported" if item.reason == "unsupported_format" else "failed")
        assert_empty(requests)
    print(f"AC-1..5, AC-13 {len(items) - len(refused)} readable and {len(refused)} refused files through the service, "
          "no model request", flush=True)


def rows(request):
    return [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]


def fragment_response(quote, *, title="Field notes", summary="Fictional observations.", **fields):
    return {"fragments": [{
        "start": 1, "title": title, "summary": summary, "credits": [], "claims": [],
        "concepts": [], "mentions": [], "time_cues": [], "signals": [],
        "passages": [{"quote": quote}], **fields,
    }]}


def single_discovery(request):
    body = "".join(row["text"] for row in rows(request))
    return fragment_response(body.strip(), summary=body.strip())


def evidence_ref(records, quote):
    candidates = [(value, ref) for row in records for ref, value in row["quotes"].items() if quote in value]
    return min(candidates, key=lambda item: len(item[0]))[1]


def synthesis_response(records, summary, chapters, overview, outcomes=()):
    properties = {
        "doc_type": "report", "topic": "Fictional field notes", "summary": summary,
        "people": [], "organizations": [], "places": [], "tags": [],
    }
    available = {ref for row in records for ref in row["quotes"]}
    for chapter in chapters:
        assert set(chapter["evidence"]) <= available
    return {
        **properties, "chapters": chapters,
        "synthesis": {"overview": overview, "outcomes": list(outcomes)},
    }


def single_type(request):
    """The answer to the type request (SPEC-071): the type the controlled notes carry, and no meeting claim."""
    return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "report"}


def single_synthesis(request):
    records = rows(request)
    row, = records
    ref, = row["quotes"]
    summary = row["summary"]
    return synthesis_response(records, summary,
                              [{"title": row["title"], "summary": summary, "evidence": [ref],
                                "fragment_ids": [row["fragment_id"]], "concepts": []}],
                              [{"statement": summary, "evidence": [ref]}])


def verified_v2_navigation(note, body, eligible):
    header, marked = split(note)
    fragments = header["fragment_map"]
    assert header["section_map_version"] == 2 and header["evidence_version"] == 1
    assert "section_toc" not in header
    marker_prefix = next(iter(fragments)).rsplit("-", 1)[0] + "-"
    assert marker_prefix not in body
    nav, remaining = marked.split(f"<!--/mdfy:toc:{marker_prefix}-->\n\n", 1)
    render = MarkdownIt("commonmark", {"html": True}).enable("table").render
    html = render(marked)
    nav_html = render(nav)
    unmarked = body.encode()
    assert header["unmarked_body_sha256"] == http.sha(unmarked)
    first = len(unmarked) - len(eligible.encode())

    def evidence_at(link, fragment_id):
        fragment = fragments[fragment_id]
        start, end = link["start_byte"], link["end_byte"]
        assert set(link) == {"fragment_id", "source", "quote", "start_byte", "end_byte"}
        assert link["fragment_id"] == fragment_id and link["source"] == "native"
        assert max(first, fragment["start_byte"]) <= start < end <= fragment["end_byte"]
        assert unmarked[start:end] == link["quote"].encode()

    def verify_links(links):
        assert links
        for link in links:
            evidence_at(link, link["fragment_id"])
        return {link["fragment_id"] for link in links}

    left = 0
    for fragment_id, fragment in fragments.items():
        assert fragment["anchor"] == "#" + fragment_id
        assert html.count(f'<a id="{fragment_id}"></a>') == 1
        opening = f'\n\n<a id="{fragment_id}"></a><!--mdfy:section:{fragment_id}-->\n\n'
        closing = f'\n\n<!--/mdfy:section:{fragment_id}-->\n\n'
        assert remaining.startswith(opening)
        chunk, remaining = remaining[len(opening):].split(closing, 1)
        right = left + len(chunk.encode())
        assert unmarked[left:right] == chunk.encode()
        assert (left, right) == (fragment["start_byte"], fragment["end_byte"])
        assert "first_page" not in fragment and "last_page" not in fragment
        inc = max(0, right - max(first, left))
        assert (fragment["eligible_bytes"], fragment["local_bytes"]) == (inc, right - left - inc)
        for claim in fragment["claims"]:
            evidence_at(claim["evidence"], fragment_id)
        for mention in fragment.get("mentions", []):
            evidence_at(mention, fragment_id)
        for cue in fragment.get("time_cues", []):
            assert all(cue["literal"] in link["quote"] for link in cue["evidence"])
        for record in fragment.get("concepts", []) + fragment.get("time_cues", []):
            assert verify_links(record["evidence"]) == {fragment_id}
        left = right
    assert remaining == "" and left == len(unmarked)
    credits = header["document_credits"]
    credit_records = [*credits.get("authors", []), *(credits[k] for k in ("title", "date") if k in credits)]
    for credit in credit_records:
        evidence_at(credit["evidence"], credit["fragment_id"])

    assert header["chapters"] and header["synthesis"]["overview"]
    chapter_ids = [chapter["id"] for chapter in header["chapters"]]
    assert len(set(chapter_ids)) == len(chapter_ids)
    order = {fragment_id: ordinal for ordinal, fragment_id in enumerate(fragments)}
    first_ordinals = []
    for chapter in header["chapters"]:
        refs = chapter["fragment_ids"]
        assert refs == sorted(verify_links(chapter["evidence"]), key=order.__getitem__)
        first_ordinals.append(order[refs[0]])
        for fragment_id in refs:
            assert f'href="#{fragment_id}"' in nav_html
        for concept in chapter.get("concepts", []):
            assert verify_links(concept["evidence"]) <= set(refs)
    assert first_ordinals == sorted(first_ordinals)
    for record in header["synthesis"]["overview"] + header["synthesis"].get("outcomes", []):
        verify_links(record["evidence"])
        for key in ("attribution", "actor", "due"):
            if key in record:
                verify_links(record[key]["evidence"])
    return header, marked


def controlled_watch(work):
    work.mkdir()
    inbox = work / "inbox"
    inbox.mkdir()
    prefix = "---\n# fictional metadata\n%YAML 1.2\n---\n{enriched_by: MetadataOnlyQuartz}\n...\n"
    eligible = (
        "# Fictional field notes\nAuthor: Mira Flint\nDate: circa 2048\n\n"
        "Mira Flint said no lantern should start until the ridge clears. "
        "00:12 Mira Flint: I will inspect the lantern mechanism.\n\n"
        "An identical refrain. An identical refrain.\n\n"
        "<!--mdfy:section:mdfy-smap-0-1-->\n\n"
        'Cinder Ridge excerpt: <html> [remote](https://example.invalid/nothing) [local](./missing.txt).\n\n'
        "| Sample | Value |\n| --- | --- |\n| Indigo | 1 |\n\n"
        "```text\nThis block has no meaning for runtime.\n```\n\n"
        + "".join(f"Fictional station {n:04d} records snowy weather and evening temperature measurements.\n\n"
                  for n in range(720))
        + "LateCopper recommended closing the circuit after the second chime. Café."
    )
    body = prefix + eligible
    received = []
    candidate_counts = []
    metadata = []
    quote = "Mira Flint said no lantern should start until the ridge clears."
    action = "00:12 Mira Flint: I will inspect the lantern mechanism."
    tail = "LateCopper recommended closing the circuit after the second chime."
    markup = "# [Injected](https://generated.invalid/remote) ![x](https://generated.invalid/image) <script>"
    expected_candidate_counts = [48] * 12 + [153]

    reviews = []
    def answer(request):
        records = rows(request)
        schema = request["response_format"]["json_schema"]["schema"]["properties"]
        raw_user = request["messages"][-1]["content"]
        assert "MetadataOnlyQuartz" not in raw_user
        if set(schema) == {"meeting_record", "doc_type"}:
            return single_type(request)
        if "concepts" in schema and "overview" in schema:
            assert all(r["text"] in eligible for r in records[:-1])
            reviews.append(records)
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": []}
        if "fragments" not in schema:
            assert "synthesis" in schema
            assert [(row["first"], row["last"], row["title"], row["summary"]) for row in records] == metadata
            first_id, last_id = records[0]["fragment_id"], records[-1]["fragment_id"]
            early_ref, tail_ref = evidence_ref(records, quote), evidence_ref(records, tail)
            action_ref = evidence_ref(records, action)
            summary = "Lantern readiness depends on a clear ridge and a circuit shutdown was suggested."
            return synthesis_response(records, summary, [{
                "title": markup, "summary": summary, "evidence": [early_ref, tail_ref],
                "fragment_ids": [first_id, last_id],
                "concepts": [{"label": "Safety conditions", "evidence": [early_ref]}],
            }], [{"statement": summary, "evidence": [early_ref, tail_ref]}], [{
                "kind": "action", "statement": "Mira Flint will inspect the lantern mechanism.",
                "modality": "commitment", "certainty": "explicit", "evidence": [action_ref],
                "attribution": None, "actor": {"value": "Mira Flint", "evidence": [action_ref]}, "due": None,
            }, {
                "kind": "proposal", "statement": tail,
                "modality": "recommendation", "certainty": "unconfirmed", "evidence": [tail_ref],
                "attribution": {"value": "LateCopper", "evidence": [tail_ref]}, "actor": None, "due": None,
            }])
        assert all(record.keys() == {"candidate", "text"} for record in records)
        part = "".join(row["text"] for row in records)
        received.append(part)
        candidate_counts.append(len(records))
        first_station = next((row["text"].strip() for row in records
                              if row["text"].startswith("Fictional station ")), None)
        response = fragment_response(tail if tail in part else first_station)
        fragment = response["fragments"][0]
        if quote in part:
            fragment["credits"] = [
                {"role": "title", "value": "Fictional field notes", "quote": "# Fictional field notes"},
                {"role": "author", "value": "Mira Flint", "quote": "Author: Mira Flint"},
                {"role": "date", "value": "circa 2048", "quote": "Date: circa 2048"},
                {"role": "author", "value": "LateCopper", "quote": "LateCopper"},
            ]
            claim = {"subject": "lantern", "relation": "should not start until", "object": "the ridge clears",
                     "attribution": "Mira Flint", "quote": quote}
            fragment["claims"] = [claim, {**claim, "quote": "An identical refrain."},
                                  {**claim, "quote": "Invented quotation."}]
            fragment["concepts"] = [{"label": "Ridge clearance", "quote": quote}]
            fragment["mentions"] = [{"quote": "Cinder Ridge"}]
            fragment["time_cues"] = [{"literal": "00:12", "quote": action}]
            fragment["signals"] = [{
                "kind": "action", "statement": "Mira Flint will inspect the lantern mechanism.",
                "modality": "commitment", "certainty": "explicit", "quotes": [action],
                "actor": [{"value": "Mira Flint", "quote": action}], "attribution": [], "due": [],
            }]
        if tail in part:
            fragment["summary"] = tail
        metadata.append((len(received), len(received), fragment["title"], fragment["summary"]))
        return response

    with provider([answer] * (len(expected_candidate_counts) + 12)) as (port, requests):
        previous = dict(os.environ)
        controlled_environment = model_env(port, ("text", "page"))
        try:
            os.environ.clear()
            os.environ.update(controlled_environment)
            with Host(work, "host").run() as host:
                host.ready()
                host.watch(inbox)
                raw = b"\xef\xbb\xbf" + body.replace("\n", "\r\n").encode()
                _, digest = source(inbox, "long.MD", raw)
                result = watch_result(host, digest)
                item = host.item(digest)
                assert item["reason"] == "described", item["stages"]
                assert "".join(received) == eligible
                assert candidate_counts == expected_candidate_counts, candidate_counts
                assert "LateCopper" in received[-1]
                assert all(requests.get(timeout=2)[0] == "/text" for _ in range(len(received) + 2 + len(reviews)))
                assert_empty(requests)
                assert raw == host.content(digest) and len(host.versions(digest)) == 1
                header, marked = split(item["note"])
                decoded = read_note(item["note"]["markdown"])
                assert decoded["source"] == body.encode() and decoded["eligible_start"] == len(prefix.encode())
                assert result["bodySha256"] == http.sha(marked.encode())
                assert result["markdownSha256"] == item["note"]["sha256"]
                assert item["stages"]["describe"]["model"] == header["enriched_by"] == "test-text"
                credits = {row["role"]: row["value"] for row in decoded["credits"]}
                assert credits == {"title":"Fictional field notes", "date":"circa 2048", "author":"Mira Flint"}
                fragments = decoded["fragments"]
                first, last = fragments[0], fragments[-1]
                claim, = [c for f in fragments for c in f["annotations"].get("claims", [])]
                spans = decoded["spans"]
                assert any(spans[i]["text"] == quote for i in claim[4])
                assert claim[5][0] == "Mira Flint" and claim[2] == "should not start until"
                topic = next(row for row in decoded["guide"] if row["id"] == "t1")
                assert topic["fields"]["title"] == markup and topic["links"] == [first["id"], last["id"]]
                nav_html = MarkdownIt("commonmark", {"html": True}).render(marked.split("-guide-end-->", 1)[0])
                assert "generated.invalid" in nav_html and not any(t in nav_html for t in ('href="https://generated.invalid', "<img", "<script"))
                assert any(r[1] == "time" and spans[r[2][0]]["text"] == "00:12" for r in first["annotations"]["cues"])
                assert first["annotations"]["concepts"][0][1] == "Ridge clearance"
                assert spans[first["annotations"]["mentions"][0][1]]["text"] == "Cinder Ridge"
                assert not {"concepts", "mentions"} & last["annotations"].keys()
                outcomes = [r for r in decoded["guide"] if r["id"].startswith("o")]
                assert [o["kind"] for o in outcomes] == ["action", "proposal"]
                assert "due" not in outcomes[0]["fields"] and outcomes[0]["fields"]["actor"] == "Mira Flint"
                assert last["id"] in outcomes[1]["links"]
                with closing(sqlite3.connect(host.instance / "door.sqlite3")) as db:
                    stored, = db.execute("SELECT note FROM items WHERE sha256=?", (digest,)).fetchone()
                    assert json.loads(stored) == item["note"]
                events = host.feed(digest)
                writes = [e for e in events if e["change"] == "note_written"]
                assert len(writes) == 2 and writes[-1]["note_sha256"] == item["note"]["sha256"]
        finally:
            os.environ.clear()
            os.environ.update(previous)
    print(f"AC-4/7 watched host: {len(eligible.encode())} eligible bytes, {len(received)} discovery windows "
          f"with candidate counts {candidate_counts}, exact links and evidence", flush=True)


def bad_synthesis_link(request):
    response = single_synthesis(request)
    response["synthesis"]["overview"][0]["evidence"] = ["invented-link"]
    return response


def bad_chapter_link(request):
    response = single_synthesis(request)
    response["chapters"][0]["fragment_ids"] = ["invented-fragment"]
    return response


def failures(work):
    work.mkdir()
    fixtures = [
        (b"---\n# local metadata\n", "source_frontmatter_unclosed", []),
        (b"---\n# local metadata\n{local: yes}\nOrdinary text", "source_frontmatter_unclosed", []),
        (b"---\n%YAML 1.2\n---\nlocal: yes\n", "source_frontmatter_unclosed", []),
        (b"---\n# local\n[opaque, yes]\n...\n \t\n", "no_eligible_text", []),
        (b"Absorbed section\n\n```\nFictional unfinished fence.", "section_map_invalid", []),
        # SPEC-017 retries a rejected discovery answer once for a single candidate.
        (b"Fictional invalid model case.", "section_map_invalid", ["invalid", "invalid"]),
        (b"Fictional invalid fragment response.", "section_map_invalid", [{"fragments": []}, {"fragments": []}]),
        (b"Fictional invalid required evidence.", "section_map_invalid", [single_discovery, single_type, bad_synthesis_link]),
        (b"Fictional invalid chapter reference.", "section_map_invalid", [single_discovery, single_type, bad_chapter_link]),
    ]
    for index, (raw, reason, plan) in enumerate(fixtures):
        case = work / str(index)
        case.mkdir()
        path, digest = source(case, "source", raw)
        with provider(plan) as (port, requests), service(case, "failure", model_env(port, ("text",))) as server:
            submit(server, path, digest)
            result = final(server, digest)
            base(result, raw)
            assert result["stages"]["describe"]["reason"] == reason, (index, result["stages"]["describe"])
            for _ in plan:
                assert requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    budget = work / "budget"
    budget.mkdir()
    path, digest = source(budget, "time", b"Fictional deadline test.")
    with provider(["hold"]) as (port, requests):
        env = model_env(port, ("text",))
        http.ENV = {**env, "MEMORY_OS_DOOR_TOKEN": http.TOKEN}
        http.CLI = (
            sys.executable, "-B", "-c",
            "from memory_os import door_steps, cli; door_steps.DESCRIBE_SECONDS = 1; "
            "door_steps.BUDGET_TERMS = {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS}; cli.main()", "serve",
        )
        with http.service(budget / "instance", budget, "deadline", controlled=False) as server:
            submit(server, path, digest)
            result = final(server, digest)
            base(result, path.read_bytes())
            assert result["stages"]["describe"]["reason"] == "model_budget"
            assert requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    reviewed = {"chapters": [], "overview": [], "outcomes": [], "concepts": []}
    oversized = work / "oversized"
    oversized.mkdir()
    raw = b"---\n# " + b"x" * (16 * 1024 * 1024 - 300) + b"\n---\nFictional packaging test."
    path, digest = source(oversized, "size", raw)
    with provider([single_discovery, single_type, single_synthesis, reviewed]) as (port, requests), service(
        oversized, "packaging", model_env(port, ("text",))
    ) as server:
        submit(server, path, digest)
        result = final(server, digest)
        base(result, raw)
        assert result["stages"]["describe"]["reason"] == "section_map_limit", result["stages"]["describe"]
        assert all(requests.get(timeout=2)[0] == "/text" for _ in range(4))
        assert_empty(requests)
    path, digest = source(work, "recover", b"Fictional recovery Alpha.")
    with provider(["hold", single_discovery, single_type, single_synthesis, reviewed,
                     single_discovery, single_type, single_synthesis, reviewed]) as (port, requests):
        env = model_env(port, ("text",))
        with service(work, "interrupted", env) as server:
            submit(server, path, digest)
            assert requests.get(timeout=5)[0] == "/text"
            first = server.get(digest)
            base_note = base(first, path.read_bytes())
            assert not first["final"] and first["stages"]["describe"]["state"] != "done"
        with service(work, "recovered", env) as server:
            recovered = final(server, digest)
            assert recovered["epoch"] == first["epoch"] and recovered["reason"] == "described"
            assert recovered["note"]["sha256"] != base_note["sha256"]
            server.again(digest)
            restarted = final(server, digest, recovered["epoch"])
            assert restarted["item_id"] == recovered["item_id"] and restarted["reason"] == "described"
            history = server.feed(item=digest)["items"]
            convert_units = {e["epoch"] for e in history if e["change"] == "step_finished" and e["step"] == "convert"}
            assert convert_units == {first["epoch"], restarted["epoch"]}
            path.unlink()
            server.again(digest)
            missing = final(server, digest, restarted["epoch"])
            assert missing["reason"] == "source_missing"
            path.write_bytes(b"Fictional different replacement")
            server.again(digest)
            changed = final(server, digest, missing["epoch"])
            assert changed["reason"] == "source_changed"
            for _ in range(8):
                assert requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    print("AC-5 failed description retains base; interrupted description recovered; same-digest restart, missing and changed source", flush=True)


def restricted(work):
    work.mkdir()
    pdf, pdf_hash, _ = http.fixture(work, "fictional-restriction")
    decoy, digest = source(work, "decoy", b"Fictional decoy source.")
    env = {**model_env(), "MEMORY_OS_TEXT_MODEL": "test-text",
           "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1",
           "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1", "MEMORY_OS_ALLOWED_MODEL": "test-text",
           "MEMORY_OS_ALLOWED_SHA256": pdf_hash, "OPENAI_API_KEY": "synthetic-never-dispatched"}
    with service(work, "restricted", env) as server:
        submit(server, decoy, digest)
        result = final(server, digest)
        assert result["stages"]["describe"]["reason"] == "source_not_authorized"
        base(result, decoy.read_bytes())
        submit(server, pdf, pdf_hash)
        pdf_item = final(server, pdf_hash)
        assert pdf_item["stages"]["describe"]["reason"] == "source_not_authorized"
    trace = (work / "restricted.log").read_text()
    assert "SECTION_MODEL_REQUEST" not in trace and "synthetic-never-dispatched" not in trace
    print("AC-8 synthetic restriction: unauthorized digest and digest-authorized PDF under text-only scope produced no dispatch", flush=True)


def live_artifacts(run, exports):
    audit = json.loads((run / "egress.json").read_text())
    result = json.loads((run / "result.json").read_text())
    assert result["egress"] == audit
    model = result["model"]
    expected = {
        "greenhouse.TXT": ("Журнал оранжереи «Медный лист»", "Ида Вель", "около 2041 года"),
        "paper-harbour.md": ("Атлас звукового спектакля «Бумажная гавань»", "Лио Ренн", "осень 2042 года"),
    }
    database = run / "isolated" / "data" / "mdfy-pipeline" / "door.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        schema = {r[1] for r in db.execute("PRAGMA table_info(items)")}
        assert {"sha256", "kind", "convert", "describe", "describe_model", "note"} <= schema
        for name, (raw, body, eligible) in sources().items():
            source_sha = http.sha(raw)
            kind, converted, described, actual_model, data = db.execute(
                "SELECT kind, convert, describe, describe_model, note FROM items WHERE sha256 = ?", (source_sha,)
            ).fetchone()
            assert (kind, converted, described, actual_model) == ("text", "done", "done", model)
            assert audit[name]["discovery"] == audit[name]["synthesis"] == 1
            note = json.loads(data)
            artifact = exports / (Path(name).stem + ".enriched.md")
            assert artifact.read_bytes() == note["markdown"].encode()
            assert result["items"][name]["note_sha256"] == note["sha256"]
            if note["header"]["section_map_version"] in (3, 4, 6):
                decoded = read_note(note["markdown"])
                assert decoded["source"] == body.encode() and audit[name]["review"] == 1
                assert [(r["role"], r["value"]) for r in decoded["credits"]] == list(zip(("title","author","date"), expected[name]))
                assert any(f["annotations"].get("claims") for f in decoded["fragments"])
                continue
            header, _ = verified_v2_navigation(note, body, eligible)
            assert header["enriched_by"] == model and header["size_bytes"] == len(raw)
            credits = header["document_credits"]
            title, author, date = expected[name]
            assert credits["title"]["value"] == title and credits["date"]["value"] == date
            assert [credit["value"] for credit in credits["authors"]] == [author]
            claims = [claim for section in header["fragment_map"].values() for claim in section["claims"]]
            assert claims
            summary = header["summary"].casefold()
            if name.endswith(".TXT"):
                assert all(word in summary for word in ("капл", "полив", "проветр"))
                assert any(all(word in " ".join((claim["subject"], claim["relation"], claim["object"], claim["attribution"])).casefold()
                                   for word in ("ид", "капл", "полив", "проветр"))
                           for claim in claims)
            else:
                assert all(word in summary for word in ("колокол", "лодк", "после"))
                assert any(all(word in " ".join((claim["subject"], claim["relation"], claim["object"],
                                                 claim["attribution"])).casefold()
                                   for word in ("колокол", "лодк", "после"))
                           for claim in claims)
    print("AC-4/7 live artifacts: input and note digests, egress counts, byte ranges, credits and late recommendations", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--live-exports", type=Path)
    parser.add_argument("--only", choices=("http", "local", "watch", "failure", "restricted", "encodings"))
    args = parser.parse_args()
    if args.live_exports:
        live_artifacts(args.work.resolve(), args.live_exports.resolve())
        return
    os.umask(0o077)
    work = args.work.resolve()
    work.mkdir()
    for label, run in (("http", http_contract), ("local", local_boundaries), ("watch", controlled_watch),
                       ("failure", failures), ("restricted", restricted), ("encodings", encodings)):
        if args.only in (label, None):
            run(work / label)


if __name__ == "__main__":
    main()
