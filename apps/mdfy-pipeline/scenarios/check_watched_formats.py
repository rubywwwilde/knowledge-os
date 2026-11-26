"""SPEC-022 acceptance: pictures, DOCX, PPTX, XLSX and CSV reach the watched folder directly.

    uv run --locked python -B scenarios/check_watched_formats.py NEW_DIRECTORY [CASE ...] [--run A|B]

Run A has no model role and takes every case. Run B gives the page and the text role `gpt-6.1-terra` at the OpenAI
endpoint, each through its own `counting_proxy.py` proxy (the key is read from `OPENAI_API_KEY` into the proxy only,
never into the host or the service), and takes the cases `image`, `docx`, `pptx` and `xlsx`.

Cases: image (AC-1), docx (AC-2), pptx (AC-3), xlsx (AC-4), refusals (AC-5), unsupported (AC-6), links (AC-7), again
(AC-8), startup (AC-12). AC-9 (the log reconstruction and `RELAY_DROPPED` counting 0) is checked at the end of every run.

Every file is invented, made by the formats' own fixture scripts. Each file is placed only after the previous one is
final, and no two placements of a run share a digest, except where AC-7 asks for it. Each note is read three ways and
compared by SHA-256: `GET /v1/notes/{sha256}`, the pipeline view (`states` and `note`, through the driver channel) and
the host's own `RESULT_VERIFIED` / `OUTCOME` record. Nothing of a file's content is printed.
"""

import argparse
import hashlib
import json
import os
import random
import re
import signal
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep, time
from uuid import uuid4

import yaml

from check_host_pipeline import MODEL_VARIABLES, Host, atomic_json, request, until
from check_http_service import fixture

import docx_fixtures
import image_fixtures
import pptx_fixtures
import sheet_fixtures
from compact_note_reader import read_note
from counting_proxy import CountingProxy
from memory_os.image_reader import read_host_image
from memory_os.converters.docx import read_host_docx
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.pptx_reader import read_host_pptx
from memory_os.sheet_reader import read_host_csv, read_host_xlsx

MODEL = "gpt-6.1-terra"
UPSTREAM = "https://api.openai.com"
ALL = ("docx", "image", "pptx", "xlsx", "refusals", "unsupported", "links", "again", "startup")
MODEL_CASES = ("docx", "image", "pptx", "xlsx")
READERS = {"image": read_host_image, "docx": read_host_docx, "pptx": read_host_pptx,
           "xlsx": read_host_xlsx, "csv": read_host_csv}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def say(label, **facts):
    print(json.dumps({"check": label, **facts}, sort_keys=True), flush=True)


# -- the host and the three readings ------------------------------------------------------------------------------


def command(host, **payload):
    """One acceptance command of the preload (`again`, `states`, `note`, ...), answered through its files."""
    name = uuid4().hex
    commands = host.control / "commands"
    atomic_json(commands / (name + ".request"), payload)
    answer = commands / (name + ".answer")
    value = until(lambda: json.loads(answer.read_text()) if answer.exists() else None, f"command {payload['method']}", 120)
    assert "driverError" not in value, value
    return value


def results_of(host, digest):
    return [event for event in host.events() if event.get("result", {}).get("digest") == digest]


def file_ref(host, digest, name=None):
    """The file ID and content ID of a version of the digest; of the file at `name` when it is given."""
    versions = [row for row in host.lake("v1.FileVersionStarted") if row["contentId"] == f"sha256:{digest}"]
    assert versions, "no version recorded"
    if name is not None:
        places = {row["id"]: row["path"] for row in host.lake("v1.FilePlacementStarted")}
        versions = [row for row in versions if places.get(row["id"]) == name] or versions
    return {"fileId": versions[-1]["id"], "contentId": versions[-1]["contentId"]}


class Run:
    def __init__(self, work, letter, proxies):
        self.work, self.letter, self.proxies = work, letter, proxies
        self.inbox = work / "inbox"
        self.inbox.mkdir()
        self.scratch = work / "scratch"
        self.scratch.mkdir()
        self.host = None
        self.model = letter == "B"
        self.summary = {}
        self.digests = set()

    def label(self, name):
        if self.proxies:
            for proxy in self.proxies.values():
                proxy.label = name

    def requests(self, name):
        return {role: len(proxy.take(name)) for role, proxy in (self.proxies or {}).items()}

    def place(self, name, data, *, shared=False):
        """Write one invented file as a finished one, and wait until the Lake has its version."""
        digest = sha(data)
        assert shared or digest not in self.digests, "two placements share a digest: " + name
        self.digests.add(digest)
        path = self.inbox / name
        path.write_bytes(data)
        past = time() - 8
        os.utime(path, (past, past))
        until(lambda: self.host.versions(digest), f"the Lake's version of {name}", 240)
        return digest

    def final(self, digest, *, seconds, after=0, ok=None, reason=None):
        """The result the host logged for the digest after `after` earlier ones, once the item is final."""
        def ended():
            found = results_of(self.host, digest)
            if len(found) <= after or not _exists(self.host, digest):
                return None
            result = found[-1]["result"]
            snapshot = self.host.item(digest)
            return (result, snapshot) if snapshot["final"] else None
        result, snapshot = until(ended, f"final result {digest[:8]}", seconds)
        if ok is not None:
            assert result["ok"] is ok, (ok, result.get("reason"))
        if reason is not None:
            assert result.get("reason") == reason, (reason, result.get("reason"))
        return result, snapshot

    def three_ways(self, digest, result, snapshot):
        """The note of a done item through the service, the view and the host's record, equal by SHA-256."""
        ref = file_ref(self.host, digest)
        shown = command(self.host, method="states", versions=[ref])["versions"][0]
        assert shown["handOff"] == {"kind": "given"}, shown["handOff"]
        service = shown["service"]
        assert service["known"] is True and service["final"] is True and service["kind"] == snapshot["kind"]
        note = command(self.host, method="note", contentId=ref["contentId"])
        assert note["found"] is True and note["final"] is True
        text = snapshot["note"]["markdown"]
        assert sha(text.encode()) == snapshot["note"]["sha256"] == note["sha256"] == result["markdownSha256"]
        assert note["markdown"] == text == result["markdown"]
        assert service["note"]["sha256"] == note["sha256"]
        return note["sha256"]

    def trace(self, block, **match):
        return [row for row in self.host.traces() if row["block"] == block
                and all(row.get(key) == value for key, value in match.items())]


def header_of(markdown):
    front = re.match(r"---\n(.*?)\n---\n", markdown, re.S)
    return yaml.safe_load(front.group(1))


def reference(run, kind, name, data, roles=None):
    """The note of the stage-A reader on the same bytes (outside the instance, with the same roles)."""
    path = run.scratch / f"reference-{uuid4().hex}-{name}"
    path.write_bytes(data)
    try:
        result = READERS[kind](str(path), sha(data), roles=roles or ModelRoles())
    finally:
        path.unlink()
    return result


def page_roles(run):
    proxy = run.proxies["page"]
    return ModelRoles(page_role=Role(MODEL, f"http://127.0.0.1:{proxy.port}/v1", ""))


def convert_done(run, kind, name, data, *, pictures, formatted=None):
    """AC-1 to AC-4 for one file: placed, final, kind, the three readings, and the run's own numbers."""
    run.label(name)
    before = len(run.host.events())
    started = monotonic()
    digest = run.place(name, data)
    result, snapshot = run.final(digest, seconds=600 if run.model else 120, ok=True)
    elapsed = monotonic() - started
    assert snapshot["kind"] == kind and snapshot["stages"]["convert"]["state"] == "done", snapshot["stages"]
    assert header_of(snapshot["note"]["markdown"])["kind"] == kind
    note_sha = run.three_ways(digest, result, snapshot)
    describe = snapshot["stages"]["describe"]
    reverified_event = {
        "pptx": "PPTX_REVERIFIED",
        "xlsx": "XLSX_REVERIFIED",
        "csv": "CSV_REVERIFIED",
    }.get(kind)
    if run.model:
        assert elapsed < 600
        counts = run.requests(name)
        if kind == "docx" or describe["state"] == "done":
            assert describe["state"] == "done" and describe["model"] == MODEL, describe
            decoded = read_note(snapshot["note"]["markdown"])
            assert decoded["eligible_runs"] and counts["text"] >= 2, counts
            assert run.trace("PROVENANCE_VERIFIED", sha256=digest)
            assert run.trace("TEXT_NOTE_PACKAGED", sha256=digest)
            if reverified_event:
                assert run.trace(reverified_event, sha256=digest, outcome="match")
                if not pictures:
                    expected = reference(run, kind, name, data)
                    assert decoded["source"] == split_note(expected.markdown)[1].encode()
        elif reverified_event:
            assert describe["state"] == "failed", describe
            assert run.trace("RESULT_COMMITTED", sha256=digest, step="describe", outcome="failed",
                             reason=describe["reason"]), describe
            assert "section_map_version" not in header_of(snapshot["note"]["markdown"])
            if not pictures:
                assert snapshot["note"]["markdown"] == reference(run, kind, name, data).markdown
        else:
            assert kind == "image" and (describe["state"], describe["reason"]) == ("skipped", "no_eligible_text"), describe
            assert counts["text"] == 0, counts
            assert int(run.trace("PROVENANCE_VERIFIED", sha256=digest)[-1]["eligible_bytes"]) == 0
        if pictures:
            assert snapshot["stages"]["convert"].get("model") == MODEL, snapshot["stages"]["convert"]
            assert "Visual content" in snapshot["note"]["markdown"] or "picture" in snapshot["note"]["markdown"].lower()
            # Every request the proxy counted is a `PAGE_MODEL_STARTED` of the host's own trace (so none is hidden)...
            started = len(run.trace("PAGE_MODEL_STARTED", sha256=digest))
            assert started == counts["page"] > 0, ("the proxy and the trace disagree", counts, started)
            # ... and the stage-A reader, run on the same bytes through the same proxy, is compared: a model that
            # answers differently can make one read ask once more, so a difference is reported, not failed.
            reference(run, kind, name, data, page_roles(run))
            reader_requests = len(run.proxies["page"].take(name)) - counts["page"]
            assert reader_requests > 0
            extra = {"reader_requests": reader_requests, "equal_to_reader": reader_requests == counts["page"]}
        summary = {"page_requests": counts["page"], "text_requests": counts["text"], "seconds": round(elapsed, 1),
                   **({"describe": describe["reason"]} if reverified_event else {}),
                   **(extra if pictures else {})}
    else:
        assert elapsed < 120
        expected = reference(run, kind, name, data)
        assert snapshot["note"]["markdown"] == expected.markdown and note_sha == sha(expected.markdown.encode())
        assert "model" not in snapshot["stages"]["convert"] and describe["state"] in ("waiting", "skipped")
        assert describe["reason"] in ("not_described", "model_not_configured")
        if kind in {"xlsx", "csv"}:
            assert (describe["state"], describe["reason"]) == ("skipped", "model_not_configured"), describe
        summary = {"seconds": round(elapsed, 1), "describe": describe["reason"]}
    assert run.trace("CANDIDATE_SELECTED", digest=digest, kind=kind)
    assert any(row.get("route") == kind for row in run.trace("READER_RETURNED", sha256=digest))
    assert any(row.get("outcome") == "done" for row in run.trace("READER_RETURNED", sha256=digest))
    assert any(row.get("kind") == kind for row in run.trace("ROUTE_SELECTED", sha256=digest))
    assert any(row.get("kind") == kind for row in run.trace("RECEIPT_COMMITTED", sha256=digest))
    assert results_of(run.host, digest)[-1]["result"]["ok"] is True and len(run.host.events()) > before
    run.summary[name] = {"kind": kind, "note_sha256": note_sha, **summary}
    say(name, kind=kind, **summary)
    return digest, header_of(snapshot["note"]["markdown"]), snapshot


# -- fixtures --------------------------------------------------------------------------------------------------


def picture_set(run):
    directory = run.scratch / "pictures"
    image_fixtures.build(directory)
    return {name: (directory / name).read_bytes() for name in sorted(p.name for p in directory.iterdir())}


def docx_set(run):
    directory = run.scratch / "docx"
    directory.mkdir()
    docx_fixtures.structure(directory / "structure.docx")
    docx_fixtures.pictures(directory / "pictures.docx")
    return {name: (directory / name).read_bytes() for name in ("structure.docx", "pictures.docx")}


def big_workbook(rows=50_001, columns=10):
    import xlsxwriter

    buffer = BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "constant_memory": True})
    sheet = book.add_worksheet("Big")
    for row in range(rows):
        for column in range(columns):
            sheet.write_number(row, column, row * columns + column)
    book.close()
    return buffer.getvalue()


def altered_workbook():
    """The main workbook with one changed cell, so that its bytes differ."""
    source = zipfile.ZipFile(BytesIO(sheet_fixtures.main_workbook()))
    target = BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for info in source.infolist():
            content = source.read(info)
            if info.filename == "xl/sharedStrings.xml":
                assert b"Rich " in content
                content = content.replace(b"Rich ", b"Rick ", 1)
            out.writestr(info, content)
    return target.getvalue()


# -- AC-1 to AC-4 ----------------------------------------------------------------------------------------------


def case_image(run):
    pictures = picture_set(run)
    for name, kind_name in (("scene.heic", "scene.heic"), ("three.tif", "three.tif"), ("diagram.png", "diagram.png")):
        _, _, snapshot = convert_done(run, "image", name, pictures[kind_name], pictures=True)
        if run.model and name == "three.tif":
            assert snapshot["stages"]["describe"]["state"] == "done", snapshot["stages"]


def case_docx(run):
    files = docx_set(run)
    convert_done(run, "docx", "structure.docx", files["structure.docx"], pictures=False)
    convert_done(run, "docx", "pictures.docx", files["pictures.docx"], pictures=True)


def case_pptx(run):
    convert_done(run, "pptx", "main.pptx", pptx_fixtures.main_deck(), pictures=False)
    convert_done(run, "pptx", "pictures.pptx", pptx_fixtures.picture_deck(), pictures=True)


def case_xlsx(run):
    convert_done(run, "xlsx", "main.xlsx", sheet_fixtures.main_workbook(), pictures=False)
    convert_done(run, "xlsx", "pictures.xlsx", sheet_fixtures.picture_workbook(), pictures=True)
    convert_done(run, "xlsx", "altered.xlsm", altered_workbook(), pictures=False)
    big = big_workbook()
    convert_done(run, "xlsx", "big.xlsx", big, pictures=False)
    variants = sheet_fixtures.csv_variants()
    convert_done(run, "csv", "comma.csv", variants["comma"], pictures=False)
    text = sheet_fixtures.csv_text(sheet_fixtures.RECORDS, "\t")
    _, tab, _ = convert_done(run, "csv", "table.tsv", b"\xff\xfe" + text.encode("utf-16-le"), pictures=False)
    assert tab["csv_dialect"]["delimiter"] == "tab" and tab["source_encoding"] == "utf-16-le", tab.get("csv_dialect")
    _, win, _ = convert_done(run, "csv", "names.csv", sheet_fixtures.csv_decimal_files()["names1251"], pictures=False)
    assert win["source_encoding"] == "windows-1251", win.get("source_encoding")


# -- AC-5 ------------------------------------------------------------------------------------------------------


def refused(run, name, data, kind, convert_state, reason, *, expect_ok=False):
    run.label(name)
    digest = run.place(name, data)
    result, snapshot = run.final(digest, seconds=120, ok=expect_ok)
    assert snapshot["kind"] == kind, (name, snapshot["kind"])
    if expect_ok:
        assert snapshot["stages"]["convert"]["state"] == "done"
        return digest, snapshot
    assert result["reason"] == reason, (name, result["reason"])
    assert snapshot["stages"]["convert"]["state"] == convert_state and snapshot["reason"] == reason
    assert snapshot["note"] is None and snapshot["state"] == "failed"
    assert snapshot["stages"]["describe"] == {"state": "skipped", "reason": "not_converted"}
    assert run.trace("OUTCOME", digest=digest, ok=False, reason=reason)
    reader = [row for row in run.trace("READER_RETURNED", sha256=digest)]
    assert reader and reader[-1]["outcome"] == convert_state and reader[-1]["reason"] == reason
    assert any(row["step"] == "convert" and row["reason"] == reason for row in run.trace("RESULT_COMMITTED", sha256=digest))
    if run.proxies:
        assert not any(run.requests(name).values())
    say(name, kind=kind, state=convert_state, reason=reason)
    return digest, snapshot


def case_refusals(run):
    refuse = run.scratch / "refuse"
    refuse.mkdir()
    docx_fixtures.refusals(refuse, docx_fixtures.DEFAULT_LISTENER)
    docx_file = lambda stem: next(refuse.glob(f"refuse-*-{stem}.docx")).read_bytes()  # noqa: E731
    pictures = picture_set(run)
    deck = pptx_fixtures.main_deck()
    cut = deck[: len(deck) - 60]
    refused(run, "empty.docx", docx_file("empty"), "docx", "unsupported", "empty_source")
    refused(run, "encrypted.docx", docx_file("encrypted-name"), "docx", "unsupported", "docx_encrypted")
    refused(run, "archive.docx", docx_file("plain-zip"), "docx", "unsupported", "not_docx")
    refused(run, "document.pptx", pptx_fixtures.docx_bytes(), "pptx", "unsupported", "pptx_not_presentation")
    refused(run, "cut.pptx", cut, "pptx", "failed", "pptx_malformed")
    refused(run, "legacy.xls", sheet_fixtures.cfb(False), "xlsx", "unsupported", "xlsx_legacy_binary")
    refused(run, "document.xlsx", docx_with("Invented words in a document named as a workbook."), "xlsx",
            "unsupported", "xlsx_not_workbook")
    refused(run, "wide.csv", sheet_fixtures.csv_decimal_files()["utf32le"], "csv", "unsupported",
            "csv_encoding_unsupported")
    refused(run, "words.png", "Invented words, not a picture.".encode(), "image", "unsupported", "picture_unsupported")
    refused(run, "clip.heic", pictures["movie.mp4"], "image", "unsupported", "picture_unsupported")
    source = run.scratch / "pdf"
    source.mkdir()
    pdf_path, _, _ = fixture(source, "formats")
    digest, snapshot = refused(run, "scan.jpg", pdf_path.read_bytes(), "pdf", "done", None, expect_ok=True)
    assert run.trace("ROUTE_SELECTED", sha256=digest, kind="pdf", format="image")
    refused(run, "image.txt", pictures["still.png"], "text", "unsupported", "unsupported_format")


# -- AC-6 ------------------------------------------------------------------------------------------------------


def big_file(path, size):
    block = os.urandom(16 * 1024 * 1024)
    with path.open("wb") as out:
        for _ in range(size // len(block)):
            out.write(block)


def case_unsupported(run):
    rng = random.Random(6)
    pdf_dir = run.scratch / "pdf-bare"
    pdf_dir.mkdir()
    pdf_path, _, _ = fixture(pdf_dir, "extensionless")
    files = {
        "notes.zip": zipfile_bytes("Invented note."), "legacy.doc": sheet_fixtures.cfb(True),
        "random": rng.randbytes(4096),
    }
    unsupported = []
    for name, data in files.items():
        run.label(name)
        digest = run.place(name, data)
        result, snapshot = run.final(digest, seconds=60, ok=False, reason="unsupported_source")
        convert = snapshot["stages"]["convert"]
        assert (snapshot["kind"], snapshot["epoch"], snapshot["final"], snapshot["state"], snapshot["stage"],
                snapshot["reason"], snapshot["note"]) == ("unknown", 0, True, "done", "convert", "unsupported_source", None)
        assert convert["state"] == "skipped" and convert["reason"] == "unsupported_source"
        assert snapshot["stages"]["describe"] == {"state": "skipped", "reason": "not_converted"}
        shown = command(run.host, method="states", versions=[file_ref(run.host, digest)])["versions"][0]
        assert shown["handOff"] == {"kind": "given"} and shown["service"]["known"] is True
        assert shown["service"]["final"] is True and shown["service"]["convert"]["state"] == "skipped"
        assert [e["change"] for e in run.host.feed(digest)] == ["received", "step_started", "skipped", "step_finished"]
        assert run.trace("CANDIDATE_SELECTED", digest=digest, kind="-")
        assert any(row.get("kind") == "unknown" and row.get("format") == "-" for row in run.trace("ROUTE_SELECTED", sha256=digest))
        assert run.trace("CONVERSION_SKIPPED", sha256=digest) and not run.trace("READER_RETURNED", sha256=digest)
        unsupported.append(digest)
    run.label("big.bin")
    big = run.scratch / "big.bin"
    big_file(big, 1024**3)
    digest = hashlib.sha256()
    with big.open("rb") as handle:
        while chunk := handle.read(16 * 1024 * 1024):
            digest.update(chunk)
    digest = digest.hexdigest()
    run.digests.add(digest)
    target = run.inbox / "big.bin"
    big.replace(target)
    past = time() - 8
    os.utime(target, (past, past))
    placed = monotonic()
    run.host.wait_version(digest)
    result, snapshot = run.final(digest, seconds=120, ok=False, reason="unsupported_source")
    taken = monotonic() - placed
    assert taken < 60, taken
    assert snapshot["kind"] == "unknown" and snapshot["final"]
    unsupported.append(digest)
    assert not run.trace("READER_RETURNED", sha256=digest)
    # An extensionless PDF is a pdf item, converted.
    bare = pdf_path.read_bytes()
    run.digests.add(sha(bare))
    target = run.inbox / "report"
    target.write_bytes(bare)
    past = time() - 8
    os.utime(target, (past, past))
    run.host.wait_version(sha(bare))
    result, snapshot = run.final(sha(bare), seconds=60, ok=True)
    assert snapshot["kind"] == "pdf" and snapshot["stages"]["convert"]["state"] == "done"
    assert not run.trace("PREFIX_SELECTED") and not run.trace("PREFIX_SKIPPED") and not run.trace("PREFIX_UNREADABLE")
    say("unsupported", items=len(unsupported), big_seconds=round(taken, 1))


def zipfile_bytes(text):
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("note.txt", text)
    return buffer.getvalue()


# -- AC-7 ------------------------------------------------------------------------------------------------------


def docx_with(text):
    return docx_fixtures.package(docx_fixtures.p(text))


def case_links(run):
    # 1. Two names for the same bytes, placed in one pass.
    data = docx_with("Invented report, first case.")
    digest = sha(data)
    run.digests.add(digest)
    for name in ("report.docx", "report.docx.bak"):
        path = run.inbox / name
        path.write_bytes(data)
        past = time() - 8
        os.utime(path, (past, past))
    until(lambda: len({row["id"] for row in run.host.versions(digest)}) >= 2, "two versions of the bytes")
    until(lambda: len(results_of(run.host, digest)) >= 2, "an outcome for each version", 120)
    result, snapshot = run.final(digest, seconds=60)
    assert snapshot["kind"] == "docx" and snapshot["stages"]["convert"]["state"] == "done"
    assert snapshot["note"]["markdown"] == reference(run, "docx", "report.docx", data).markdown
    assert_links(run, digest, {"report.docx": True, "report.docx.bak": None})
    # 2. The unhinted name first, the hinted one two seconds later.
    data = docx_with("Invented report, second case.")
    digest = sha(data)
    run.digests.add(digest)
    first = run.inbox / "second.docx.bak"
    first.write_bytes(data)
    past = time() - 8
    os.utime(first, (past, past))
    run.host.wait_version(digest)
    until(lambda: results_of(run.host, digest), "the unhinted version's outcome", 60)
    until(lambda: run.host.item(digest)["final"], "the unsupported item", 60)
    sleep(2)
    second = run.inbox / "second.docx"
    second.write_bytes(data)
    os.utime(second, (past, past))
    until(lambda: any(r["result"]["ok"] for r in results_of(run.host, digest)), "the docx version's outcome", 120)
    result, snapshot = run.final(digest, seconds=60, ok=True, after=1)
    assert snapshot["kind"] == "docx" and snapshot["epoch"] > 0
    assert run.trace("RECEIPT_COMMITTED", sha256=digest, kind="docx", promoted=True)
    assert_links(run, digest, {"second.docx": True, "second.docx.bak": None}, joined=False)
    # 3. An unsupported item, renamed to a registered name, found again by the next worker's reconciliation.
    png = image_fixtures.encode(image_fixtures.gradient(96, 64, 11), "PNG")
    digest = sha(png)
    run.label("scan.bin")
    placed = run.place("scan.bin", png)
    result, snapshot = run.final(digest, seconds=60, ok=False, reason="unsupported_source")
    assert snapshot["kind"] == "unknown"
    (run.inbox / "scan.bin").rename(run.inbox / "scan.png")
    until(lambda: any(row["path"] == "scan.png" for row in run.host.lake("v1.FilePlacementStarted")), "the rename")
    pid = run.host.owned["pid"]
    before = len(results_of(run.host, digest))
    os.kill(pid, signal.SIGKILL)
    run.host.ready(after=pid)
    until(lambda: len(results_of(run.host, digest)) > before, "the version under its new name", 180)
    result, snapshot = run.final(digest, seconds=120, ok=True, after=before)
    assert snapshot["kind"] == "image" and snapshot["epoch"] > 0 and snapshot["stages"]["convert"]["state"] == "done"
    assert run.trace("RECONCILE_FOUND", digest=digest) and run.trace("HANDOFF_ENQUEUED", digest=digest, origin="reconcile")
    assert run.trace("RECEIPT_COMMITTED", sha256=digest, kind="image", promoted=True)
    assert placed == digest
    say("links", cases=3)


def assert_links(run, digest, expected, *, joined=True):
    """Each named version ends as the case says: True for `ok=true`, None for `ok=true` or `unsupported_source`."""
    names = {row["id"]: row["path"] for row in run.host.lake("v1.FilePlacementStarted")}
    seen = {}
    for event in results_of(run.host, digest):
        registration = event.get("registration") or {}
        name = names.get(registration.get("fileId"))
        outcome = event["result"]
        assert outcome["ok"] or outcome["reason"] == "unsupported_source", outcome
        if name is not None:
            seen.setdefault(name, []).append(outcome["ok"])
    for name, must_succeed in expected.items():
        assert name in seen, (name, sorted(seen))
        if must_succeed:
            assert seen[name][-1] is True, (name, seen[name])
    assert not joined or run.trace("LINKED", digest=digest) or run.trace("LINK_DEFERRED", digest=digest)
    if run.trace("LINK_DEFERRED", digest=digest):
        assert any(row.get("origin") == "deferred" for row in run.trace("HANDOFF_ENQUEUED", digest=digest))


# -- AC-8 ------------------------------------------------------------------------------------------------------


def case_again(run):
    noted = {name: run.summary[name]["note_sha256"] for name in run.summary}
    wanted = {"scene.heic": "image", "structure.docx": "docx", "main.pptx": "pptx", "main.xlsx": "xlsx", "comma.csv": "csv"}
    for name, kind in wanted.items():
        assert name in noted, "run the cases that make " + name + " first"
        data = (run.inbox / name).read_bytes()
        digest = sha(data)
        before = len(results_of(run.host, digest))
        again = until(run.host.issue("again", digest), f"again {name}", 180)
        assert again["ok"] and again["markdownSha256"] == noted[name], (name, again.get("reason"))
        item = run.host.item(digest)
        assert item["final"] and item["kind"] == kind and item["epoch"] == again["epoch"] > 0
        assert run.trace("RESTART_COMMITTED", item_id=item["item_id"])
        assert len(results_of(run.host, digest)) > before
    zip_digest = sha((run.inbox / "notes.zip").read_bytes())
    again = until(run.host.issue("again", zip_digest), "again notes.zip", 60)
    assert again["ok"] is False and again["reason"] == "unsupported_source"
    item = run.host.item(zip_digest)
    assert item["final"] and item["kind"] == "unknown" and item["stages"]["convert"]["reason"] == "unsupported_source"
    refusal = json.loads(request(run.host.pipeline_port, "POST", f"/v1/notes/{sha((run.inbox / 'structure.docx').read_bytes())}/again",
                                 {"step": "describe"}, token=run.host.owned["token"], expected=422))
    assert refusal["errors"][0]["code"] == "step_not_supported"
    say("again", kinds=len(wanted) + 1)


# -- AC-12 -----------------------------------------------------------------------------------------------------


def case_startup(run):
    """Files already in a watched folder when the host starts are all handed over once."""
    folder = run.work / "startup-watch"
    folder.mkdir()
    first = Host(run.work, "startup-before")
    with first.run():
        first.ready()
        first.watch(folder)
    files = {}
    suffix = {"image": "png", "docx": "docx", "pptx": "pptx", "xlsx": "xlsx", "csv": "csv"}
    for index in range(4):
        files[f"p{index}.png"] = ("image", image_fixtures.encode(image_fixtures.gradient(80 + index, 60, 20 + index), "PNG"))
        files[f"d{index}.docx"] = ("docx", docx_with(f"Invented startup document {index}."))
        files[f"s{index}.pptx"] = ("pptx", pptx_fixtures.main_deck_with("Harbor Visits", f"Harbor Visits {index:02d}"))
        files[f"w{index}.xlsx"] = ("xlsx", sheet_fixtures.small_workbook([sheet_fixtures.row(1, sheet_fixtures.c("A1", 100 + index))]))
        files[f"c{index}.csv"] = ("csv", f"id;value\n{index};{index * 7}\n".encode())
    rng = random.Random(12)
    for index, name in enumerate(("u0.zip", "u1.doc", "u2.bin", "u3", "u4.dat")):
        files[name] = ("unknown", zipfile_bytes(f"Invented {index}.") if name.endswith("zip") else rng.randbytes(2048 + index))
    assert len(files) == 25 and len({sha(data) for _, data in files.values()}) == 25
    assert suffix  # the five kinds are the suffixes above
    past = time() - 8
    for name, (_, data) in files.items():
        (folder / name).write_bytes(data)
        os.utime(folder / name, (past, past))
    restarted = Host(run.work, "startup-after", persisted=first.root)
    with restarted.run():
        restarted.ready()
        ready = until(lambda: next((row for row in restarted.traces() if row["block"] == "READY_VALIDATED"), None), "ready")
        started = monotonic()
        for name, (kind, data) in files.items():
            digest = sha(data)
            until(lambda d=digest: restarted.item(d, expected=200) if _exists(restarted, d) else None,
                  f"item {name}", max(5, 300 - (monotonic() - started)))
        for name, (kind, data) in files.items():
            digest = sha(data)
            snapshot = until(lambda d=digest: (lambda s: s if s["final"] else None)(restarted.item(d)), f"final {name}", 300)
            want = kind
            assert snapshot["kind"] == want, (name, snapshot["kind"])
            if kind == "unknown":
                assert snapshot["stages"]["convert"]["reason"] == "unsupported_source"
            else:
                assert snapshot["stages"]["convert"]["state"] == "done", (name, snapshot["stages"]["convert"])
            assert [e["change"] for e in restarted.feed(digest)].count("received") == 1
        assert monotonic() - started < 300
        # Each placement was handed over once. The folder pass of a started host commits its versions a moment after
        # the worker is ready, so the first worker's reconciliation may find none of them yet: the pass's own hand-offs
        # carry them (SPEC-022 AC-12 counts them as observed only when the pass came first).
        first_reconciled = until(lambda: next((row for row in restarted.traces() if row["block"] == "RECONCILED"), None), "RECONCILED")
        handed = [row for row in restarted.traces() if row["block"] == "HANDOFF_ENQUEUED"]
        assert len(handed) == 25 and len({row["digest"] for row in handed}) == 25, len(handed)
        assert first_reconciled["lookup_failed"] == 0
        # The next worker's reconciliation finds all 25 final and submits nothing again.
        pid = restarted.owned["pid"]
        os.kill(pid, signal.SIGKILL)
        restarted.ready(after=pid)
        reconciled = until(lambda: next(iter([row for row in restarted.traces() if row["block"] == "RECONCILED"][1:2]), None),
                           "the next worker's RECONCILED")
        assert reconciled["submitted"] + reconciled["observed"] + reconciled["final"] == 25, reconciled
        assert reconciled["lookup_failed"] == 0 and reconciled["submitted"] == 0, reconciled
        for _, (kind, data) in files.items():
            assert [e["change"] for e in restarted.feed(sha(data))].count("received") == 1
        assert not [row for row in restarted.traces() if row["block"] == "OUTCOME" and row.get("reason") == "unsupported_source"
                    and row.get("digest") in {sha(d) for k, d in files.values() if k != "unknown"}]
        assert not [row for row in restarted.traces() if row["block"] == "RELAY_DROPPED"]
        say("startup", files=25, first_worker_versions=first_reconciled["versions"], handed_over=len(handed),
            next_worker_final=reconciled["final"], next_worker_observed=reconciled["observed"],
            next_worker_submitted=reconciled["submitted"], ready=ready["timestamp"])


def _exists(host, digest):
    try:
        host.item(digest)
        return True
    except AssertionError:
        return False


# -- the end of a run (AC-9) -----------------------------------------------------------------------------------


def logs(run):
    host = run.host
    traces = host.traces()
    assert not [row for row in traces if row["block"] == "RELAY_DROPPED"], "the host dropped a relayed line"
    operational = "\n".join(json.dumps(row) for row in traces)
    assert host.owned["token"] not in operational and str(host.root.parent) not in operational
    for digest in list(run.digests):
        outcomes = [row for row in traces if row["block"] == "OUTCOME" and row.get("digest") == digest]
        if not outcomes:
            continue
        operation = outcomes[-1]["operation_id"]
        chain = [row["block"] for row in traces if row.get("operation_id") == operation]
        assert "OUTCOME" in chain
    for digest in list(run.digests):
        if [row for row in traces if row["block"] == "OUTCOME" and row.get("digest") == digest]:
            assert [row for row in traces if row.get("digest") == digest
                    and row["block"] in ("CANDIDATE_SELECTED", "TEXT_CANDIDATE_SELECTED")], digest
    say("logs", lines=len(traces), relay_dropped=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("work", type=Path, help="new scratch directory outside version control")
    parser.add_argument("cases", nargs="*", choices=ALL)
    parser.add_argument("--run", choices=("A", "B"), default="A")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("this verifier requires Python assertions")
    cases = args.cases or (list(MODEL_CASES) if args.run == "B" else list(ALL))
    if args.run == "B" and set(cases) - set(MODEL_CASES):
        parser.error("run B takes only: " + ", ".join(MODEL_CASES))
    os.umask(0o077)
    work = args.work.resolve()
    if any((ancestor / ".git").exists() for ancestor in work.parents):
        parser.error("place the workspace outside version control")
    work.mkdir(mode=0o700)
    proxies = None
    stack = []
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("MEMORY_OS_") and name != "OPENAI_API_KEY"}
    key = os.environ.get("OPENAI_API_KEY", "")
    if args.run == "B":
        assert key, "run B needs OPENAI_API_KEY in the environment (it is given to the proxies only)"
        proxies = {"page": CountingProxy(UPSTREAM, key, record_path=work / "page-proxy.jsonl"),
                   "text": CountingProxy(UPSTREAM, key, record_path=work / "text-proxy.jsonl")}
        for proxy in proxies.values():
            proxy.__enter__()
            stack.append(proxy)
        environment.update(
            MEMORY_OS_PAGE_MODEL=MODEL, MEMORY_OS_PAGE_ENDPOINT=f"http://127.0.0.1:{proxies['page'].port}/v1",
            MEMORY_OS_TEXT_MODEL=MODEL, MEMORY_OS_TEXT_ENDPOINT=f"http://127.0.0.1:{proxies['text'].port}/v1")
    os.environ.clear()
    os.environ.update(environment)
    Host.allow = tuple(name for name in MODEL_VARIABLES if name != "OPENAI_API_KEY")
    run = Run(work, args.run, proxies)
    try:
        startup = "startup" in cases
        hosted = [case for case in cases if case != "startup"]
        if hosted:
            with Host(work, "formats").run() as host:
                host.ready()
                host.watch(run.inbox)
                run.host = host
                for case in hosted:
                    globals()["case_" + case](run)
                logs(run)
        if startup:
            case_startup(run)
        (work / "result.json").write_text(json.dumps({"run": args.run, "cases": cases, "files": run.summary}, indent=1))
        say("passed", run=args.run, cases=cases)
    finally:
        for proxy in reversed(stack):
            proxy.__exit__(None, None, None)


if __name__ == "__main__":
    main()
