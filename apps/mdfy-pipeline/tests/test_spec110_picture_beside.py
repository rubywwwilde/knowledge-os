"""SPEC-110: a picture stored as a file beside a local HTML page is named `picture_beside` and counted.

AC-1 the reason of each kind of `<img src>`; AC-2 the count, once, on each route; AC-3 a stored item keeps its bytes
and `again` writes the new mark and count. Invented pages only; the Docling worker is a scripted double, and no model,
server or network is used."""

import base64
import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import closing
from time import monotonic

import pytest

from memory_os import door_steps, not_run
from memory_os.converters import docling_comparison, local_document
from memory_os.model_roles import ModelRoles
from test_docling_default import Trace, isolated_route, runtime  # noqa: F401
from test_local_document import _body, _epub
from test_door import running
from test_harness_amendment10 import VERSIONS, files

UNIT = "00000000-0000-7000-8000-000000000110"
BESIDE = "the picture is a separate file beside the page and is not read"
DATA = "data:image/png;base64," + base64.b64encode(files.png(1)).decode()


@pytest.fixture
def pandoc(monkeypatch):
    executable = shutil.which("pandoc")
    if executable is None:
        pytest.skip("requires an installed Pandoc")
    monkeypatch.setenv(local_document.SETTING, executable)


def page(*images):
    return ("<html><body><h1>Harbour</h1><p>Harbour lanterns.</p>"
            + "".join(f"<p>{image}</p>" for image in images) + "</body></html>").encode()


TWO_BESIDE = page('<img src="pic.png" alt="a">', '<img src="page_files/pic.png" alt="b">')


# --- AC-1 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("source", "reason"), [
    ("pic.png", "picture_beside"), ("page_files/a.png", "picture_beside"), ("../a.png", "picture_beside"),
    ("a\\b.png", "picture_beside"), ("#x", "picture_beside"), ("  pic.png ", "picture_beside"),
    ("", "picture_missing"), ("   ", "picture_missing"),
    ("/abs/a.png", "picture_external"), ("//host/a.png", "picture_external"),
    ("https://example.com/a.png", "picture_external"), ("file:///a.png", "picture_external"),
])
def test_html_picture_names_the_reason_of_each_source(source, reason):
    assert local_document._html_picture(source).reason == reason


def test_the_words_of_the_reason_say_it_is_not_read_and_do_not_claim_it_exists():
    assert local_document.PICTURE_WORDS["picture_beside"] == BESIDE
    assert "picture_beside" not in not_run.NOT_DUE


def run_earlier(tmp_path, raw):
    path = tmp_path / "page.html"
    path.write_bytes(raw)
    item = {"kind": "html", "sha256": hashlib.sha256(raw).hexdigest(), "epoch": 1, "source": str(path)}
    trace = Trace()
    return door_steps.convert(item, ModelRoles(), trace), trace


def test_a_local_page_marks_each_kind_of_source_in_the_note_and_the_log(tmp_path, pandoc):
    raw = page('<img src="pic.png" alt="one">', '<img src="page_files/a.png" alt="two">', '<img src="" alt="three">',
               '<img srcset="a.png 1x" alt="four">', '<img src="/abs/a.png" alt="five">',
               '<img src="https://example.com/a.png" alt="six">')
    result, trace = run_earlier(tmp_path, raw)
    assert result.outcome == "done"
    body = result.note["markdown"]
    assert body.count(BESIDE) == 2 and "pic.png" not in body and "example.com" not in body
    reasons = [facts["reason"] for block, _, facts in trace.events if block == "PICTURE_UNREAD"]
    assert reasons == ["picture_beside", "picture_beside", "picture_missing", "picture_missing",
                       "picture_external", "picture_external"]
    assert result.jobs_not_run == ({"job": "read_pages", "reason": "picture_beside", "units": 2},)


def test_a_data_uri_with_a_leading_space_is_read_like_any_data_uri():
    assert local_document._html_picture(" \n" + DATA) == local_document._html_picture(DATA)
    assert local_document._html_picture(" " + DATA).reason != "picture_beside"
    assert local_document._html_picture(" " + DATA).reason != "picture_external"


SIX = ('<img src="pic.png" alt="one">', '<img src="page_files/a.png" alt="two">', '<img src="" alt="three">',
       '<img srcset="a.png 1x" alt="four">', '<img src="/abs/a.png" alt="five">',
       '<img src="https://example.com/a.png" alt="six">')
SIX_REASONS = ["picture_beside", "picture_beside", "picture_missing", "picture_missing",
               "picture_external", "picture_external"]


def test_the_docling_route_marks_each_kind_of_source_in_the_note_and_the_log(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(docling_comparison, "read_worker", web_worker)
    result, trace = converts(tmp_path, page(*SIX))
    assert result.outcome == "done" and result.note["header"]["converter"] == docling_comparison.READER
    body = result.note["markdown"]
    assert body.count(BESIDE) == 2 and body.count("the embedded picture is missing") == 2
    assert body.count(local_document.PICTURE_WORDS["picture_external"]) == 2
    assert "pic.png" not in body and "example.com" not in body
    unread = [(facts["picture"], facts["reason"]) for block, _, facts in trace.events if block == "PICTURE_UNREAD"]
    assert unread == list(enumerate(SIX_REASONS, 1))


def test_an_epub_naming_a_member_the_package_lacks_stays_picture_missing(tmp_path, pandoc):
    raw = _epub(chapter=_body("../media/absent.png"))
    path = tmp_path / "book.epub"
    path.write_bytes(raw)
    item = {"kind": "epub", "sha256": hashlib.sha256(raw).hexdigest(), "epoch": 1, "source": str(path)}
    trace = Trace()
    result = door_steps.convert(item, ModelRoles(), trace)
    assert result.outcome == "done"
    assert "the embedded picture is missing" in result.note["markdown"] and BESIDE not in result.note["markdown"]
    reasons = [facts["reason"] for block, _, facts in trace.events if block == "PICTURE_UNREAD"]
    assert "picture_missing" in reasons and "picture_beside" not in reasons


# --- AC-2 ---------------------------------------------------------------------------------------------------

def web_worker(trial, kind, source, **_options):
    """The reply of the web worker for `page(...)`: the heading and the paragraph carry text, a picture block none."""
    texts = [("Harbour", "h1"), ("Harbour lanterns.", "p")]
    blocks = len(re.findall(rb"<(?:h1|p)[ >]", source))
    items = []
    for n in range(1, blocks + 1):
        observed = ([{"ref": f"1/#/texts/{n - 1}", "text": texts[n - 1][0], "label": "text"}] if n <= len(texts) else [])
        items.append({"ordinal": 1, "block": n, "observed": observed})
    return {"items": items, "chunks": [[f"1/#/texts/{n}" for n in range(len(texts))]],
            "versions": VERSIONS | {"docling-parse": "6.2.0"}, "metrics": {}}


def failing_worker(trial, kind, source, **_options):
    raise docling_comparison.ComparisonError("worker", "comparison_reply_invalid")


def converts(tmp_path, raw, roles=None):
    path = tmp_path / "page.html"
    path.write_bytes(raw)
    item = {"kind": "html", "sha256": hashlib.sha256(raw).hexdigest(), "epoch": 3, "source": str(path)}
    trace = Trace()
    result = door_steps.convert(item, roles or ModelRoles(), trace, conversion_unit=UNIT, deadline=monotonic() + 600,
                                confirm_attempt=lambda: None, cancelled=lambda: False)
    return result, trace


def counted(result, trace, reason, units):
    assert result.jobs_not_run == ({"job": "read_pages", "reason": reason, "units": units},)
    notes = [facts for block, _, facts in trace.events if block == "MODEL_JOB_NOT_RUN"]
    assert [(n["reason"], n["units"]) for n in notes] == [(reason, units)]


def test_the_earlier_reader_counts_two_relative_pictures_once_each(tmp_path, pandoc):
    result, trace = converts(tmp_path, TWO_BESIDE)
    assert result.outcome == "done"
    counted(result, trace, "picture_beside", 2)


def test_the_docling_route_counts_two_relative_pictures_once_each(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(docling_comparison, "read_worker", web_worker)
    result, trace = converts(tmp_path, TWO_BESIDE)
    assert result.outcome == "done" and result.note["header"]["converter"] == docling_comparison.READER
    assert BESIDE in result.note["markdown"]
    assert "DOCLING_FALLBACK" not in trace.blocks()
    counted(result, trace, "picture_beside", 2)


def test_a_docling_attempt_that_fails_drops_its_count_and_the_fallback_counts_each_picture_once(
        runtime, tmp_path, monkeypatch, pandoc):
    monkeypatch.setattr(docling_comparison, "read_worker", failing_worker)
    result, trace = converts(tmp_path, TWO_BESIDE)
    assert result.outcome == "done" and "DOCLING_FALLBACK" in trace.blocks()
    counted(result, trace, "picture_beside", 2)


def test_under_the_profile_a_failing_worker_leaves_no_entry(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    monkeypatch.setattr(docling_comparison, "read_worker", failing_worker)
    result, trace = converts(tmp_path, TWO_BESIDE)
    assert (result.outcome, result.reason) == ("failed", "docling_failed")
    assert result.jobs_not_run is None and "MODEL_JOB_NOT_RUN" not in trace.blocks()


def test_the_docling_route_counts_a_picture_left_unread_for_want_of_a_page_model(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(docling_comparison, "read_worker", web_worker)
    result, trace = converts(tmp_path, page(f'<img src="{DATA}" alt="inline">'))
    assert result.outcome == "done"
    counted(result, trace, "model_not_configured", 1)


def test_a_trial_that_is_not_the_default_route_counts_nothing(runtime, tmp_path, monkeypatch):
    """`prepare_web` counts only on the default route, as `note_unread_crops` does for PDF crops."""
    monkeypatch.setattr(docling_comparison, "read_worker", web_worker)
    raw = TWO_BESIDE
    path = tmp_path / "page.html"
    path.write_bytes(raw)
    trial = docling_comparison.Trial(runtime.folder, runtime.python, runtime.tokenizer, "local-web", False)
    with not_run.collecting() as ledger:
        docling_comparison.prepare_web(trial, str(path), "html", hashlib.sha256(raw).hexdigest(), 1, UNIT,
                                       ModelRoles(), lambda *a, **k: None)
    assert not ledger


# --- AC-3 ---------------------------------------------------------------------------------------------------

def test_a_stored_item_keeps_its_bytes_and_again_writes_the_new_mark_and_count(tmp_path, monkeypatch, pandoc):
    instance = tmp_path / "instance"
    instance.mkdir()
    raw = page('<img src="plate.png" alt="plate">')
    path = tmp_path / "page.html"
    path.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()

    def before_the_change(source):
        picture = local_document.Picture(reason="picture_missing" if not source.startswith(("/", "data:")) else
                                         "picture_external")
        return picture

    with monkeypatch.context() as old:
        old.setattr(local_document, "_html_picture", before_the_change)
        with running(instance) as door:
            door.submit(str(path), 0, "submit", format="html", expected_sha256=digest)
            first = door.get(digest, 20, "complete")
    assert "the embedded picture is missing" in first["note"]["markdown"]
    assert "jobs_not_run" not in first["stages"]["convert"]

    with running(instance) as door:
        kept = door.get(digest, 20, "kept")
        assert kept["note"]["markdown"] == first["note"]["markdown"]
        assert "jobs_not_run" not in kept["stages"]["convert"]
        door.again(digest, 20, "again")
        after = door.get(digest, 20, "complete")
    assert BESIDE in after["note"]["markdown"] and "the embedded picture is missing" not in after["note"]["markdown"]
    assert after["stages"]["convert"]["jobs_not_run"] == [{"job": "read_pages", "reason": "picture_beside", "units": 1}]
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        stored = db.execute("SELECT convert_jobs_not_run FROM items WHERE sha256 = ?", (digest,)).fetchone()[0]
    assert json.loads(stored) == after["stages"]["convert"]["jobs_not_run"]


# --- a page made only of relative pictures, and a hidden picture ---------------------------------------------

ONLY_PICTURES = (b'<html><body><p><img src="a.png" alt="a"></p><p><img src="page_files/b.png" alt="b"></p></body></html>')


def pictures_only_worker(trial, kind, source, **_options):
    """A reply for a page whose blocks are all pictures: no block has text."""
    blocks = len(re.findall(rb"<p[ >]", source))
    return {"items": [{"ordinal": 1, "block": n, "observed": []} for n in range(1, blocks + 1)], "chunks": [],
            "versions": VERSIONS | {"docling-parse": "6.2.0"}, "metrics": {}}


def test_a_page_of_only_relative_pictures_fails_visual_unread_on_the_earlier_reader_with_the_count(tmp_path, pandoc):
    result, trace = converts(tmp_path, ONLY_PICTURES)
    assert (result.outcome, result.reason) == ("failed", "visual_unread")
    counted(result, trace, "picture_beside", 2)


def test_a_page_of_only_relative_pictures_falls_back_and_is_counted_once(runtime, tmp_path, monkeypatch, pandoc):
    monkeypatch.setattr(docling_comparison, "read_worker", pictures_only_worker)
    result, trace = converts(tmp_path, ONLY_PICTURES)
    assert "DOCLING_FALLBACK" in trace.blocks()
    assert (result.outcome, result.reason) == ("failed", "visual_unread")
    counted(result, trace, "picture_beside", 2)


def test_under_the_profile_a_page_of_only_relative_pictures_fails_docling_failed_with_no_entry(
        runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    monkeypatch.setattr(docling_comparison, "read_worker", pictures_only_worker)
    result, trace = converts(tmp_path, ONLY_PICTURES)
    assert (result.outcome, result.reason) == ("failed", "docling_failed")
    assert result.jobs_not_run is None and "MODEL_JOB_NOT_RUN" not in trace.blocks()


HIDDEN = page('<img src="x.png" alt="">'.join(('<div aria-hidden="true">', "</div>")), '<img src="y.png" alt="visible">')


def test_a_hidden_picture_counts_on_the_earlier_reader(tmp_path, pandoc):
    # No `runtime`: the Docling route is off, so the earlier reader converts and keeps the hidden picture's slot.
    result, trace = converts(tmp_path, HIDDEN)
    assert result.outcome == "done" and result.note["header"]["converter"] != docling_comparison.READER
    counted(result, trace, "picture_beside", 2)


def test_a_hidden_picture_does_not_count_on_the_docling_route(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(docling_comparison, "read_worker", web_worker)
    result, trace = converts(tmp_path, HIDDEN)
    assert result.outcome == "done" and result.note["header"]["converter"] == docling_comparison.READER
    counted(result, trace, "picture_beside", 1)
