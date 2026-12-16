"""SPEC-121 through the Docling default route for pictures (AC-1, AC-3, AC-4, AC-6, AC-9 on the host side): the pinned
worker reads invented pictures, no page model is configured and Granite is off, so no model is called."""

import hashlib

import pytest

import spec118_pictures as pictures
import spec121_support as support
from spec118_route import convert, needs_worker, stand  # noqa: F401  (the fixture)

pytestmark = [needs_worker, support.needs_fonts]
# the notes the code before SPEC-121 wrote for the same input (note SHA-256 of the receipt), measured on 2026-12-16
OLD_NOTE = {
    "scan1": "c2de4ec3ac8cac867d973408b67d200a300a0eceebddab3fd20302d1eeebd809",
    "photo3": "1c01b2404d42238719d615d384d4fff46ffe434c0374fdd2280b8baba30fa5b6",
    "shot8": "34beaaa0683472f12cc27feb3702ba04346a4646c8f196b89b749286a4d2b5e4",
    "shot6": "b97397e2078ce6b0e178eea5347485ad386d041530cb68afde9bf6a315a5ecd4",
    "shot7": "baaf0a5029d5308b484fb1305efe3366a8045dfe2bd90bc60bdd4f7497173ea8",
    "tiff2": "04d88208d33cbed26bf13de2a31c34d956fbf77027dd3b667b734f32216e9c18",
    "blank_photo": "f68ea51f485c369716d51b755ba51178a61643bc4ae9799ab81c1f1944a65284",
    "blank_tiff": "47a2236dcc1b30eebfdf1caf5c33854298c4285cef48dacc8f84610a07b8be5b",
    "title_picture": "ebf42c307aaf70cba5fd290326b922ece15ea3c2f7641e35af9a38bec4e3f30a",
}


def blocks_of(got):
    """The note's body in blocks, with each block's text as one line."""
    return support.note_lines(got.body)


def covered(got, record):
    return any(chunk["start_byte"] <= record["start_byte"] and record["end_byte"] <= chunk["end_byte"]
               for chunk in got.receipt["chunks"] or [])


def assert_every_record_is_chunked_or_a_supplement(got):
    for record in got.receipt["items"]:
        assert covered(got, record) or record.get("supplement"), record["id"]


# ---- AC-1: every line the OCR read is in the note, under the table's label ----

@pytest.mark.parametrize("seed", [2, 3, 4, 5])
def test_a_screenshot_whose_table_loses_lines_has_them_after_the_table_under_one_label(stand, seed):
    lines, _ = support.SCREENSHOT_LOSS[seed]
    got = convert(stand, support.screenshot(seed), name="shot.png")
    assert got.result.outcome == "done" and got.receipt["status"] == "ready", got.receipt["reason"]
    blocks = blocks_of(got)
    assert blocks.count(support.LABEL) == 1
    at = blocks.index(support.LABEL)
    assert blocks[at - 1].startswith("<table>")
    recovered = [item for item in got.receipt["items"]
                 if item["location"].get("table_text_for") and item["location"]["origin"] == "ocr"]
    assert len(recovered) == lines
    body = got.body.encode()
    # the label, then the recovered lines, in the note's order, before anything else that followed the table
    assert [support.norm(body[item["start_byte"]:item["end_byte"]].decode()) for item in recovered] == blocks[at + 1:at + 1 + lines]
    assert len({item["location"]["table_text_for"] for item in recovered}) == 1
    assert all(covered(got, item) for item in recovered)
    [label] = [item for item in got.receipt["items"] if item["id"].endswith(":table-text")]
    assert label.get("supplement") is True and label["location"]["origin"] == "generated"
    assert label["location"]["table_text_for"] == recovered[0]["location"]["table_text_for"]
    pixels = got.receipt["image"]["pixels"]["1"]
    assert pixels["table_text_recovered"] == lines and "table_text_dropped" not in pixels
    assert got.trace.of("DOCLING_TABLE_TEXT_RECOVERED") == [
        {"kind": "image", "pictures": 1, "tables": 1, "lines": lines, "dropped": 0}]
    names = got.trace.blocks()
    assert names.index("DOCLING_TABLE_TEXT_RECOVERED") < names.index("DOCLING_COMPARISON_HANDOFF")


def test_the_seed_2_note_holds_the_two_lines_the_table_model_left_out(stand):
    got = convert(stand, support.screenshot(2), name="shot.png")
    assert "Night shift tray 253" in got.body
    assert any(block.startswith("Wednesday walnuts supplier balance") for block in blocks_of(got))


# ---- AC-3: where nothing was left out, the note is the same bytes and nothing is logged ----

@pytest.mark.parametrize("name,build,file", [
    ("scan1", lambda: pictures.scan(seed=1)[0], "scan.png"),
    ("photo3", lambda: pictures.photo(seed=3)[0], "photo.jpg"),
    ("shot8", lambda: pictures.screenshot(seed=8)[0], "shot.png"),
    ("shot6", lambda: pictures.screenshot(seed=6)[0], "shot.png"),
    ("shot7", lambda: pictures.screenshot(seed=7)[0], "shot.png"),
    ("tiff2", lambda: pictures.tiff(2)[0], "two.tiff"),
])
def test_a_picture_that_loses_nothing_keeps_its_note_bytes_and_logs_no_recovery(stand, name, build, file):
    got = convert(stand, build(), name=file)
    assert got.receipt["note_sha256"] == OLD_NOTE[name]
    assert support.LABEL not in got.body
    assert not got.trace.of("DOCLING_TABLE_TEXT_RECOVERED")
    assert not any({"table_text_recovered", "table_text_dropped"} & set(pixel) for pixel in got.receipt["image"]["pixels"].values())


# ---- AC-4: a picture's title line no longer fails the receipt, and the note does not change ----

@pytest.mark.parametrize("name,build,file", [
    ("shot2", lambda: pictures.screenshot(seed=2)[0], "shot.png"),
    ("photo3", lambda: pictures.photo(seed=3)[0], "photo.jpg"),
    ("shot7", lambda: pictures.screenshot(seed=7)[0], "shot.png"),
    ("tiff2", lambda: pictures.tiff(2)[0], "two.tiff"),
])
def test_a_title_line_no_chunk_names_is_a_supplement_and_the_receipt_is_ready(stand, name, build, file):
    got = convert(stand, build(), name=file)
    assert got.receipt["status"] == "ready" and got.receipt["reason"] is None, got.receipt["reason"]
    assert got.receipt["chunks"]
    assert_every_record_is_chunked_or_a_supplement(got)
    [handoff] = got.trace.of("DOCLING_COMPARISON_HANDOFF")
    assert handoff["outcome"] == "ready" and handoff["count"] >= 1


def test_the_photos_title_record_is_a_supplement_inside_the_first_chunk_and_the_note_is_unchanged(stand):
    got = convert(stand, pictures.photo(seed=3)[0], name="photo.jpg")
    [title] = [item for item in got.receipt["items"] if item["id"] == "picture-1/#/texts/0"]
    assert title["supplement"] is True
    first = got.receipt["chunks"][0]
    assert first["start_byte"] <= title["start_byte"] and title["end_byte"] <= first["end_byte"]
    assert got.receipt["note_sha256"] == OLD_NOTE["photo3"]


# ---- AC-6: a note with nothing to chunk has a ready receipt with no chunk ----

@pytest.mark.parametrize("name,build,file", [
    ("blank_photo", lambda: pictures.blank_photo(), "blank.jpg"),
    ("blank_tiff", lambda: support.blank_tiff(2), "blank.tiff"),
    ("title_picture", lambda: support.title_only_picture(), "title.png"),
])
def test_a_picture_with_nothing_to_chunk_is_published_with_a_ready_receipt_and_no_chunk(stand, name, build, file):
    got = convert(stand, build(), name=file)
    assert got.result.outcome == "done"
    assert (got.receipt["status"], got.receipt["reason"], got.receipt["chunks"]) == ("ready", None, [])
    assert got.receipt["note_sha256"] == OLD_NOTE[name]
    [handoff] = got.trace.of("DOCLING_COMPARISON_HANDOFF")
    assert handoff["outcome"] == "ready" and handoff["count"] == 0
    assert handoff["reason"] == "-" and "docling_reason" not in handoff


# ---- 1.6: under Granite the label goes with the OCR lines it introduces ----

from spec118_route import needs_granite  # noqa: E402


@needs_granite
def test_with_granite_on_no_label_stands_without_its_lines_and_the_counts_stay(stand):
    got = convert(stand, support.screenshot(2), name="shot.png", granite=True)
    assert got.result.outcome == "done" and got.receipt["status"] == "ready", got.receipt["reason"]
    assert got.receipt["image"]["pixels"]["1"]["table_text_recovered"] == 2
    labels = [item for item in got.receipt["items"] if item["id"].endswith(":table-text")]
    granite = [item for item in got.receipt["items"] if item["location"].get("origin") == "granite"]
    # Granite replaced the OCR items of the picture, the recovered lines among them, so the label has gone with them
    assert granite and not labels and support.LABEL not in got.body
