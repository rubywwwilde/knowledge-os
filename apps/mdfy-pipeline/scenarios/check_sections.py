"""Independently replay the section map through HTTP and the watched-folder Host."""

import argparse
import hashlib
import html as html_entities
import json
import os
import re
import signal
import sqlite3
import sys
from pathlib import Path
from time import monotonic

import pypdfium2
import yaml
from markdown_it import MarkdownIt

import check_http_service as http
from check_host_pipeline import MODEL_VARIABLES, Host, sql_rows, until
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from check_mixed_pdf_host import wait_result
from check_pdf_recovery import (
    DESCRIPTION, HIDDEN, IMAGE, assert_empty, discover, layer, model_env, provider,
    service, until_final, visual_answer, write_pdf,
)

BEFORE = "GeneratedScanBefore"
AFTER = "GeneratedScanAfter"
VISUAL = "GeneratedVisualSentinel"
FIRST = "FoundationsQuartz"
MIDDLE = "MechanismBirch"
LAST = "ApplicationCopper"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def split(markdown):
    header, body = markdown.split("\n---\n\n", 1)
    assert header.startswith("---\n")
    return yaml.safe_load(header[4:]), body


def drawing_for_lines(lines):
    drawing = b"BT /F 8 Tf 20 178 Td 14 TL "
    for index, line in enumerate(lines):
        raw = line.encode("cp1252").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        if index:
            drawing += b"T* "
        drawing += b"(" + raw + b") Tj "
    return drawing + b"ET "


def rendered(markdown):
    return MarkdownIt("commonmark", {"html": True}).enable("table").render(markdown)


def verify_map(markdown, base, spans):
    header, marked = split(markdown)
    unmarked = base.encode()
    toc = header["section_toc"]
    assert header["section_map_version"] == 1
    nonce = 0
    while f"mdfy-smap-{nonce}-".encode() in unmarked:
        nonce += 1
    prefix = f"mdfy-smap-{nonce}-"
    start, end = f"<!--mdfy:toc:{prefix}-->\n", f"<!--/mdfy:toc:{prefix}-->\n\n"
    assert marked.startswith(start)
    contents, marked = marked.split(end, 1)
    html = rendered(contents.removeprefix(start))
    document = rendered(marked)
    cursor = 0
    recovered = b""
    for number, (key, entry) in enumerate(toc.items(), 1):
        assert key == prefix + str(number) and entry["anchor"] == "#" + key
        opening = f'\n\n<a id="{key}"></a><!--mdfy:section:{key}-->\n\n'
        closing = f"\n\n<!--/mdfy:section:{key}-->\n\n"
        assert marked.startswith(opening)
        piece, marked = marked.removeprefix(opening).split(closing, 1)
        data = piece.encode()
        stop = cursor + len(data)
        assert (entry["start_byte"], entry["end_byte"]) == (cursor, stop)
        assert data == unmarked[cursor:stop]
        assert document.count(f'<a id="{key}"></a>') == html.count(f'href="#{key}"') == 1
        rendered_entry = re.search(rf'<li><a href="#{key}">(.*?)</li>', html, re.S)
        assert rendered_entry is not None
        literal = html_entities.unescape(re.sub(r"<[^>]+>", "", rendered_entry.group(1)))
        assert all(value in literal for value in (entry["title"], entry["summary"], *entry["keywords"]))
        ranges = [(page, allowed, unmarked[max(cursor, first):min(stop, last)])
                  for first, last, page, allowed in spans if first < stop and last > cursor]
        assert entry["first_page"] == ranges[0][0] and entry["last_page"] == ranges[-1][0]
        assert entry["eligible_bytes"] == sum(len(piece) for _, allowed, piece in ranges if allowed)
        assert entry["local_bytes"] == sum(len(piece) for _, allowed, piece in ranges if not allowed)
        assert all(any(key_text.encode() in piece for _, allowed, piece in ranges if allowed)
                   for key_text in entry["keywords"])
        recovered += data
        cursor = stop
    assert not marked and recovered == unmarked
    assert html.count("<li>") == len(toc)
    return header, document


def normal_map(work):
    work.mkdir(mode=0o700)
    source = work / "PrivateFilenameSentinel.pdf"
    # PDF text is drawn directly. U+00E9 uses the PDF font's WinAnsi encoding below.
    intro = ["# Fictional observatory", "", "- First sample", "- Second sample", "", "```",
             "Fenced café", "```", "", "| sample | result |", "| --- | --- |", "| quartz | good |"]
    paragraphs = [f"Repeat QuartzMarker {index:03d} " + "A" * 195 for index in range(340)]
    drawings = [IMAGE, drawing_for_lines(intro), layer("VisibleMixedQuartz") + IMAGE]
    drawings.extend(drawing_for_lines(paragraphs[index:index + 11]) for index in range(0, len(paragraphs), 11))
    drawings += [layer("mdfy-smap-0-existing"), IMAGE, b"", layer(HIDDEN, hidden=True) + IMAGE]
    write_pdf(source, drawings, width=1350)
    conversion = []

    def observe(request):
        if not conversion:
            conversion.append(server.get(digest(source.read_bytes()))["note"]["markdown"])
        answer = discover(request)
        answer["sections"][0]["title"] = "Fictional [results] <b>"
        answer["sections"][0]["summary"] = "Literal **characters** with & symbols."
        return answer

    plan = [visual_answer(BEFORE), visual_answer(VISUAL + "\n\n> fictional local quote"), visual_answer(AFTER), "refuse"]
    with provider(plan + [observe] * 2 + [DESCRIPTION]) as (port, requests):
        with service(work, "normal", model_env(port, ("page", "text"))) as server:
            server.submit(source)
            item = until_final(server, source, 30)
            trace = (work / "normal.log").read_text()
        assert item["stages"]["describe"]["state"] == "done", item["stages"]["describe"]
        payloads = [requests.get(timeout=2) for _ in range(len(plan) + 3)]
        assert_empty(requests)
    source_strings = []
    pdf = pypdfium2.PdfDocument(source)
    for index in range(len(pdf)):
        if index in {0, len(pdf) - 3, len(pdf) - 2, len(pdf) - 1}:
            continue
        text_page = pdf[index].get_textpage()
        source_strings.append((index + 1, text_page.get_text_range().strip().replace("\r\n", "\n")))
    base_header, base_body = split(conversion[0])
    # Locate native text only where the fixture drew it, using its original page order.
    positions = []
    cursor = 0
    base = base_body.encode()
    for page, source_text in source_strings:
        content = source_text.encode()
        first = base.index(content, cursor)
        positions.append((first, first + len(content), page, True))
        cursor = first + len(content)
    expected_stream = "\n\n".join(text for _, text in source_strings)
    text_packets = [request["messages"][-1]["content"] for path, request in payloads if path == "/text"]
    windows = [list(map(json.loads, packet.splitlines())) for packet in text_packets[:-1]]
    for rows in windows:
        assert [row["candidate"] for row in rows] == list(range(1, len(rows) + 1))
        for row in rows:
            assert set(row) == {"candidate", "text", "keyword_options"}
            assert all(any(hint in line for line in row["text"].splitlines())
                       for hint in row["keyword_options"])
    assert any(row["keyword_options"] for rows in windows for row in rows)
    actual_stream = "".join(row["text"] for rows in windows for row in rows)
    assert actual_stream == expected_stream and len(actual_stream) > 60_000
    assert all(marker not in "".join(text_packets) for marker in (BEFORE, AFTER, VISUAL, HIDDEN,
                                                                   "PrivateFilenameSentinel"))
    # Cross-check every persisted interval against fixture-native positions. The independently
    # identified scan and mixed blocks account for the remaining bytes.
    database = work / "instance" / "door.sqlite3"
    row, = sql_rows(database, "SELECT provenance, note FROM items")
    assert json.loads(row["note"]) == item["note"]
    spans = [(span["start_byte"], span["end_byte"], span["page"], span["eligible"])
             for span in json.loads(row["provenance"])["spans"]]
    assert [span for span in spans if span[3]] == positions
    header, html = verify_map(item["note"]["markdown"], base_body, spans)
    assert all(header[key] == value for key, value in base_header.items())
    assert all(element in html for element in ("<h1>", "<ul>", "<pre><code>", "<table>", "<blockquote>"))
    for token, page in ((BEFORE, 1), (VISUAL, 3), (AFTER, len(drawings) - 2)):
        at = base.index(token.encode())
        assert any(first <= at and at + len(token) <= last and actual == page and not allowed
                   for first, last, actual, allowed in spans)
    assert all(page != len(drawings) for _, _, page, _ in spans)
    assert "mdfy-smap-0-existing" in base_body
    assert all(marker not in trace for marker in (BEFORE, AFTER, VISUAL, HIDDEN, str(work)))
    assert trace.count("SECTION_WINDOW_VALIDATED") == 2 and "SECTION_BODY_VERIFIED" in trace
    print(f"AC-1 map passed: {len(header['section_toc'])} sections, {len(base)} base bytes", flush=True)


def watched_map(work, large):
    work.mkdir(mode=0o700)
    inbox = work / "inbox"
    inbox.mkdir()
    count = 150 if large else 3
    names = [FIRST, *(f"Topic{index:03d}" for index in range(1, count - 1)), LAST]
    names[count // 2] = MIDDLE
    source = work / "FictionalFilenameSentinel.pdf"
    write_pdf(source, [layer(name + " RawSourceSentinel") for name in names])
    reductions = []

    def model(request):
        body = request["messages"][-1]["content"]
        records = list(map(json.loads, body.splitlines()))
        if "candidate" in records[0]:
            sections = []
            for record in records:
                keyword = record["text"].split()[0]
                sections.append({"start": record["candidate"], "title": keyword,
                                 "summary": keyword + " illustrates calibration. " + "X" * 357,
                                 "keywords": [keyword], "credits": [], "claims": []})
            return {"sections": sections}
        assert len(body) <= 60_000 and "RawSourceSentinel" not in body and source.name not in body
        reductions.append(records)
        terms = [name for name in (FIRST, MIDDLE, LAST) if name in body]
        return {**DESCRIPTION, "summary": "Calibration integrates " + ", ".join(terms or ["observations"]) + "."}

    previous = os.environ.copy()
    try:
        with provider([model] * 20) as (port, requests):
            os.environ.clear()
            os.environ.update(model_env_from(previous, port))
            with Host(work, "host").run() as host:
                host.ready()
                host.watch(inbox)
                content = source.read_bytes()
                source.rename(inbox / source.name)
                sha = digest(content)
                result = wait_result(host, sha)
                item = host.item(sha)
                feed = host.feed(sha)
                row, = sql_rows(host.instance / "door.sqlite3", "SELECT note, epoch FROM items WHERE sha256 = ?", (sha,))
                assert json.loads(row["note"]) == item["note"] and row["epoch"] == result["epoch"] == item["epoch"]
                markdown = result["markdown"]
                assert result["markdownSha256"] == item["note"]["sha256"] == digest(markdown.encode())
                header, marked = split(markdown)
                assert result["bodySha256"] == digest(marked.encode())
                assert item["stages"]["describe"]["state"] == "done"
                assert all(name in header["summary"] for name in (FIRST, MIDDLE, LAST))
                current = [row for row in feed if row.get("epoch") == result["epoch"]]
                started = {row["step"]: row for row in current if row["change"] == "step_started"}
                finished = {row["step"]: row for row in current if row["change"] == "step_finished"}
                assert set(started) == set(finished) == {"convert", "describe"}
                assert all(finished[step]["unit"] == event["unit"] and finished[step]["outcome"] == "done"
                           for step, event in started.items())
                assert any(row.get("note_sha256") == result["markdownSha256"] for row in current)
                toc = header["section_toc"]
                initial_groups = [rows for rows in reductions if "id" in rows[0]]
                assert len(initial_groups) == (2 if large else 1)
                initial_entries = [row for rows in initial_groups for row in rows]
                assert initial_entries == [
                    {"id": key, **{field: value[field] for field in
                                   ("title", "summary", "keywords", "eligible_bytes", "local_bytes")}}
                    for key, value in toc.items()]
                assert [row["keywords"][0] for row in initial_entries] == names
                if large:
                    descendants = reductions[-1]
                    assert set(descendants[0]) == {"first", "last", "description"}
                    cursor = 1
                    for child, group in zip(descendants, initial_groups, strict=True):
                        assert (child["first"], child["last"]) == (cursor, cursor + len(group) - 1)
                        assert all(name in child["description"]["summary"] for name in (FIRST, MIDDLE, LAST)
                                   if any(name in row["keywords"] for row in group))
                        cursor += len(group)
                    assert cursor == len(toc) + 1
                assert "SECTION_BODY_VERIFIED" in host.err.read_text()
                print(f"AC-2 Host passed: {count} sections, {len(reductions)} reduction requests", flush=True)
            for _ in range(len(reductions) + 1):
                assert requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    finally:
        os.environ.clear()
        os.environ.update(previous)


def model_env_from(previous, port):
    return {**{k: v for k, v in previous.items() if not k.startswith("MEMORY_OS_") and k != "OPENAI_API_KEY"},
            "MEMORY_OS_TEXT_MODEL": "test-text", "MEMORY_OS_TEXT_ENDPOINT": f"http://127.0.0.1:{port}/text"}


def negative_cases(work):
    work.mkdir(mode=0o700)
    source = write_pdf(work / "fiction.pdf", [layer("EarlyQuartz"), layer("LateCopper")])
    sha = digest(source.read_bytes())

    def invalid(request, case):
        answer = discover(request)
        rows = list(map(json.loads, request["messages"][-1]["content"].splitlines()))
        one = answer["sections"][0]
        if case == "outside":
            one["start"] = 999_999
        elif case == "repeated":
            answer["sections"].append(one.copy())
        elif case == "reversed":
            other = {**one, "start": rows[1]["candidate"] if len(rows) > 1 else 0, "keywords": ["LateCopper"]}
            answer["sections"].extend([other, one.copy()])
        elif case == "cross-section":
            other = {**one, "start": rows[1]["candidate"] if len(rows) > 1 else 0, "keywords": ["LateCopper"]}
            answer["sections"].append(other)
            one["keywords"] = ["LateCopper"]
        return answer

    fence = write_pdf(work / "untidy.pdf", [drawing_for_lines(["```", "Unfinished prose"])])
    for case, plan, reason, fixture in (
        # SPEC-017: an invalid answer is asked again, then the two-candidate window is split and its first part is
        # asked twice: four requests, each answered invalid, then `section_map_invalid`.
        *((case, [lambda request, case=case: invalid(request, case)] * 4, "section_map_invalid", source)
          for case in ("outside", "repeated", "reversed", "cross-section")),
        ("refusal", ["refuse"], "model_refused", source),
        ("reduction", [discover, "invalid"], "section_map_invalid", source),
        ("unterminated", [], "section_map_invalid", fence),
    ):
        root = work / case
        root.mkdir()
        with service(root, "base", model_env()) as server:
            server.submit(fixture)
            base = until_final(server, fixture)
            assert base["stages"]["describe"]["state"] == "waiting"
        with provider(plan) as (port, requests), service(root, "failure", model_env(port, ("text",))) as server:
            fixture_sha = digest(fixture.read_bytes())
            server.again(fixture_sha)
            until(lambda: server.get(fixture_sha)["epoch"] > base["epoch"], "new epoch")
            result = until_final(server, fixture)
            assert result["note"] == base["note"]
            assert result["stages"]["describe"]["reason"] == reason, (case, result["stages"]["describe"])
            for _ in plan:
                assert requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    root = work / "preupgrade"
    root.mkdir()
    with provider([discover, "hold"]) as (port, requests), service(root, "legacy-seed", model_env(port, ("text",))) as server:
        server.submit(source)
        assert requests.get(timeout=10)[0] == requests.get(timeout=10)[0] == "/text"
        base = server.get(sha)
        server.process.send_signal(signal.SIGKILL)
        assert server.process.wait(timeout=10) == -signal.SIGKILL
    with sqlite3.connect(root / "instance" / "door.sqlite3") as database:
        for column in ("provenance", "legacy_description"):
            database.execute(f"ALTER TABLE items DROP COLUMN {column}")
        database.execute("PRAGMA user_version=2")
    with provider([discover, DESCRIPTION]) as (port, requests), service(root, "legacy-resume", model_env(port, ("text",))) as server:
        result = until_final(server, source)
        assert result["epoch"] == base["epoch"] and result["note"] == base["note"]
        assert result["stages"]["describe"]["reason"] == "section_map_unavailable"
        assert_empty(requests)
        server.again(sha)
        until(lambda: server.get(sha)["epoch"] > base["epoch"], "new epoch")
        assert until_final(server, source)["stages"]["describe"]["state"] == "done"
        assert requests.get(timeout=2)[0] == requests.get(timeout=2)[0] == "/text"
        assert_empty(requests)
    print("AC-3 invalid replies, refusal, fence, reduction failure and legacy pending recovery passed", flush=True)



def restrictions(work):
    work.mkdir(mode=0o700)
    source = write_pdf(work / "wrong-source.pdf", [layer("Fictional observations")])
    sha = digest(source.read_bytes())
    with provider([]) as (port, requests):
        env = {**model_env(port, ("text",)), "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1",
               "MEMORY_OS_ALLOWED_MODEL": "test-text",
               "MEMORY_OS_ALLOWED_PAGES": "1", "MEMORY_OS_ALLOWED_SHA256": sha}
        try:
            with service(work, "wrong-recipient", env):
                raise RuntimeError("unapproved text endpoint started")
        except (AssertionError, EOFError):
            assert "invalid_model_config" in (work / "wrong-recipient.log").read_text()
        assert_empty(requests)
        env.update(MEMORY_OS_TEXT_ENDPOINT="https://api.openai.com/v1",
                   MEMORY_OS_ALLOWED_SHA256="0" * 64, OPENAI_API_KEY="fictional-key-never-sent")
        with service(work, "wrong-source", env) as server:
            server.submit(source)
            item = until_final(server, source)
            assert item["stages"]["describe"]["reason"] == "source_not_authorized"
        trace = (work / "wrong-source.log").read_text()
        assert "SECTION_MODEL_REQUEST" not in trace and "fictional-key-never-sent" not in trace
    scan_work = work / "scan"
    scan_work.mkdir()
    scan = write_pdf(scan_work / "isolated-scan.pdf", [IMAGE])
    with provider([visual_answer(BEFORE)]) as (port, requests):
        with service(scan_work, "scan", model_env(port, ("page", "text"))) as server:
            server.submit(scan)
            item = until_final(server, scan)
            assert item["stages"]["convert"]["state"] == "done"
            assert item["stages"]["describe"]["reason"] == "no_eligible_text"
            assert BEFORE in item["note"]["markdown"]
            assert requests.get(timeout=2)[0] == "/page"
            assert_empty(requests)
    for action in ("changed", "missing"):
        root = work / action
        root.mkdir()
        pending = write_pdf(root / "pending.pdf", [layer("Fictional original")])
        pending_sha = digest(pending.read_bytes())
        bases = []

        def mutate(request):
            bases.append(server.get(pending_sha)["note"])
            if action == "changed":
                write_pdf(pending, [layer("Fictional replacement")])
            else:
                pending.unlink()
            return discover(request)

        with provider([mutate]) as (port, requests):
            with service(root, action, model_env(port, ("text",))) as server:
                server.submit(pending)
                def final():
                    item = server.get(pending_sha)
                    return item if item["final"] else None
                result = until(final, "source mutation outcome")
                assert result["stages"]["describe"]["reason"] == "source_" + action
                assert result["note"] == bases[0]
                assert requests.get(timeout=2)[0] == "/text"
                assert_empty(requests)
    print("AC-1/3 restricted source and recipient, scan-only, missing and changed source passed", flush=True)


def budget(work):
    work.mkdir(mode=0o700)
    from memory_os.section_models import TEXT_CALLS
    assert TEXT_CALLS == 128
    # Lower only the dispatch cap in this isolated subprocess. The 2M-character PDF
    # conversion limit otherwise prevents this fixture from generating 128 windows.
    script = ("from memory_os import door_steps, section_models, cli; section_models.TEXT_CALLS = 1; "
              "door_steps.BUDGET_TERMS = {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS}; cli.main()")
    source = write_pdf(work / "broad.pdf", [layer("BudgetQuartz")])
    queued = write_pdf(work / "following.pdf", [layer("FollowingQuartz")])
    source_sha = digest(source.read_bytes())
    with provider([discover, discover]) as (port, requests):
        env = model_env(port, ("text",))
        http.ENV = {**env, "MEMORY_OS_DOOR_TOKEN": http.TOKEN, "PYTHONDONTWRITEBYTECODE": "1"}
        http.CLI = (sys.executable, "-B", "-c", script, "serve")
        with http.service(work / "instance", work, "budget", controlled=False) as server:
            server.submit(source)
            assert requests.get(timeout=180)[0] == "/text"
            base = server.get(source_sha)["note"]
            server.submit(queued)
            failed = until_final(server, source, 180)
            assert failed["stages"]["describe"]["reason"] == "model_budget", failed["stages"]["describe"]
            assert failed["note"] == base and not failed["note"]["header"].get("section_toc")
            following = until_final(server, queued)
            assert following["stages"]["convert"]["state"] == "done"
            assert following["stages"]["describe"]["reason"] == "model_budget"
        trace = (work / "budget.log").read_text()
        assert trace.count("SECTION_MODEL_REQUEST") == 2
        assert trace.count("DESCRIPTION_FAILED") == 2
        assert all("phase=reduction" in row and "reason=model_budget" in row
                   for row in trace.splitlines() if "DESCRIPTION_FAILED" in row)
    from memory_os.door_steps import DESCRIBE_SECONDS
    assert DESCRIBE_SECONDS == 1_200
    timed = work / "deadline"
    timed.mkdir()
    script = ("from memory_os import door_steps, cli; door_steps.DESCRIBE_SECONDS = 1; "
              "door_steps.BUDGET_TERMS = {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS}; cli.main()")
    with provider(["hold", discover, DESCRIPTION]) as (port, requests):
        env = model_env(port, ("text",))
        http.ENV = {**env, "MEMORY_OS_DOOR_TOKEN": http.TOKEN, "PYTHONDONTWRITEBYTECODE": "1"}
        http.CLI = (sys.executable, "-B", "-c", script, "serve")
        with http.service(timed / "instance", timed, "deadline", controlled=False) as server:
            server.submit(source)
            assert requests.get(timeout=10)[0] == "/text"
            start = monotonic()
            base = server.get(source_sha)["note"]
            server.submit(queued)
            failed = until_final(server, source, 5)
            assert 0.5 < monotonic() - start < 3
            assert failed["stages"]["describe"]["reason"] == "model_budget"
            assert failed["note"] == base
            assert until_final(server, queued)["stages"]["describe"]["state"] == "done"
            assert requests.get(timeout=2)[0] == requests.get(timeout=2)[0] == "/text"
            assert_empty(requests)
    print("AC-3 isolated call and cumulative time budgets bounded dispatch; the next queued item ran", flush=True)


def long_line(work):
    work.mkdir(mode=0o700)
    word = b"QuartzAlpha "
    drawing = b"BT /F 0.3 Tf 20 178 Td " + (b"(" + word * 1700 + b") Tj ") * 3 + b"ET"
    source = write_pdf(work / "long-line.pdf", [drawing], width=16000)
    with provider([discover, discover, DESCRIPTION]) as (port, requests):
        with service(work, "long-line", model_env(port, ("text",))) as server:
            server.submit(source)
            item = until_final(server, source)
        assert item["stages"]["describe"]["state"] == "done", item["stages"]["describe"]
        payloads = [requests.get(timeout=2)[1]["messages"][-1]["content"] for _ in range(3)]
        assert_empty(requests)
    packets = [list(map(json.loads, payload.splitlines())) for payload in payloads[:2]]
    assert list(map(len, packets)) == [1, 1]
    expected = (word * 5100).decode().rstrip()
    assert [packet[0]["text"] for packet in packets] == [expected[:60_000], expected[60_000:]]
    header, html = verify_map(item["note"]["markdown"], expected + "\n",
                              [(0, len(expected), 1, True), (len(expected), len(expected) + 1, 1, False)])
    assert html.count("<p>QuartzAlpha") == len(header["section_toc"]) == 2
    fenced = (b"BT /F 8 Tf 20 195 Td (```) Tj ET " + drawing
              + b" BT /F 8 Tf 20 161 Td (```) Tj ET")
    protected = write_pdf(work / "protected-line.pdf", [fenced], width=16000)
    with provider([]) as (port, requests):
        with service(work, "protected-limit", model_env(port, ("text",))) as server:
            server.submit(protected)
            failed = until_final(server, protected)
            assert failed["stages"]["describe"]["reason"] == "section_map_limit", failed["stages"]["describe"]
            assert failed["note"] and "section_toc" not in failed["note"]["header"]
        assert_empty(requests)
    print("AC-1 ordinary prose split inside one 61,199-character line; oversized fence preserved the base", flush=True)


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("work", type=Path)
    command.add_argument("case", choices=("map", "small", "large", "negative", "restrictions", "budget", "long-line"))
    args = command.parse_args()
    {"map": normal_map, "small": lambda path: watched_map(path, False),
     "large": lambda path: watched_map(path, True), "negative": negative_cases,
     "restrictions": restrictions, "budget": budget, "long-line": long_line}[args.case](args.work.resolve())
