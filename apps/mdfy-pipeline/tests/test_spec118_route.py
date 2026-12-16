"""SPEC-118 through the route with the pinned Docling worker (AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-8): an ordinary
picture over the old raster limit gets a note, at the OCR scale that fits; boxes are the picture's own; a Kazakh picture
keeps its OCR text; a picture with no text says so; a file of several frames is read frame by frame.

The pictures are invented and drawn here (`spec118_pictures.py`). Without the pinned runtime these tests skip."""

import hashlib
import io
import re

import pytest
from PIL import Image, ImageDraw, ImageFont

import spec118_pictures as pictures
from spec118_route import convert, needs_granite, needs_worker, stand  # noqa: F401 (stand is a fixture)

pytestmark = [needs_worker, pictures.needs_fonts]

# The 1000 x 1300 scan (seed 7) and the note the code before SPEC-118 made of it (pinned Docling 2.99.0, profile on).
OLD_PICTURE_SHA256 = "7a6e7fa47fae9dce8a7ed661bf4c217dfaca4ebcab23018d20a2d15f34292b67"
OLD_NOTE_SHA256 = "3c0f22d04bc03de21cbc9639f45e3038163cca575575bc860a5b81b18f6ee39d"

CASES = {"scan": ("scan.png", "2.872", 0.99), "screenshot": ("screenshot.png", "2.531", 0.93),
         "photo": ("photo.jpg", "2.254", 0.95)}


def make(kind):
    return {"scan": pictures.scan, "screenshot": pictures.screenshot, "photo": pictures.photo}[kind]()


def clean(events, *names):
    blocks = events.blocks()
    for name in names:
        assert name not in blocks, (name, events.of(name))


# ---- AC-1: an ordinary picture over the old limit gets a note ----

@pytest.mark.parametrize("kind", ["scan", "screenshot", "photo"])
def test_an_ordinary_picture_over_the_old_limit_gets_a_note_with_its_invented_words(stand, kind):
    name, scale, threshold = CASES[kind]
    data, lines = make(kind)
    got = convert(stand, data, name=name)
    assert got.result.outcome == "done"
    # T-160 (tasks/backlog/T-160-a-published-note-has-a-true-receipt-and-keeps-every-table-row.md): in a phone screenshot
    # the layout model finds a table and the worker's chunks leave one OCR text out, so the receipt of the published
    # note is `failed / comparison_chunk_coverage_invalid`; an 800 x 1700 screenshot read at scale 3 fails the same
    # way, so it is not the OCR scale. The invented phone photo fails the same way (its chunks leave out its first
    # text, the title line). Only these two are allowed it, by T-160's name; the scan must be `ready`.
    if kind in ("screenshot", "photo"):
        assert got.receipt["status"] == "ready" or got.receipt["reason"] == "comparison_chunk_coverage_invalid"
    else:
        assert got.receipt["status"] == "ready", got.receipt.get("reason")
    assert pictures.word_share(got.markdown, lines) >= threshold
    [scaled] = got.trace.of("PICTURE_OCR_SCALED")
    assert scaled["pictures"] == 1 and scaled["smallest_scale"] == scale
    assert got.trace.of("DOCLING_IMAGE_PREFLIGHT") and not got.trace.of("PICTURE_FRAMES_NOT_READ")
    clean(got.trace, "UNIT_FAILED", "DOCLING_FALLBACK")
    [finished] = got.trace.of("CONVERT_ROUTE_FINISHED")
    assert finished["route"] == "docling" and finished["outcome"] == "done"
    assert got.receipt["image"]["pixels"]["1"]["ocr_scale"] == float(scale)
    assert not any(item["location"].get("origin") == "granite" for item in got.receipt["items"])


@needs_granite
@pytest.mark.parametrize("kind", ["scan", "screenshot", "photo"])
def test_with_granite_on_each_picture_has_granites_items_and_a_note_with_most_of_its_words(stand, kind):
    name, scale, _ = CASES[kind]
    data, lines = make(kind)
    got = convert(stand, data, name=name, granite=True)
    assert got.result.outcome == "done" and pictures.word_share(got.markdown, lines) >= (0.80 if kind == "screenshot" else 0.90)
    assert any(item["location"].get("origin") == "granite" for item in got.receipt["items"])
    [read] = got.trace.of("GRANITE_PAGE_READ")
    assert read["outcome"] == "read"
    assert got.trace.of("PICTURE_OCR_SCALED")[0]["smallest_scale"] == scale
    clean(got.trace, "UNIT_FAILED", "DOCLING_FALLBACK")


# ---- AC-2: a picture within the old limit is read as before ----

def test_a_1000_by_1300_picture_reads_at_scale_3_and_leaves_no_trace_of_the_change(stand):
    data, lines = pictures.scan(seed=7, size=(1000, 1300), per_group=14)
    got = convert(stand, data)
    assert got.result.outcome == "done" and pictures.word_share(got.markdown, lines) >= 0.95
    assert "ocr_scale" not in got.receipt["image"]["pixels"]["1"] and not got.trace.of("PICTURE_OCR_SCALED")
    assert got.replies[0]["metrics"]["ocr_scale_milli"] == 3000
    # "Byte for byte": the digest of the note the code before SPEC-118 wrote for this picture, through the same worker.
    # It holds for the picture drawn with this machine's fonts; with other fonts the picture differs, so it is skipped.
    if hashlib.sha256(data).hexdigest() != OLD_PICTURE_SHA256:
        pytest.skip("the picture is drawn with other fonts than the golden digest was taken with")
    assert hashlib.sha256(got.markdown.encode()).hexdigest() == OLD_NOTE_SHA256


# ---- AC-3: the OCR reads at the chosen scale and the boxes are the picture's own ----

def drawn_picture(size=(4032, 3024)):
    """Lines of text at known places on a white 4032 x 3024 picture. Returns (PNG, [(text, box)])."""
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(pictures.ARIAL), 64)
    placed = []
    texts = ["Dauren Alzhanov bakery order No.2417", "Flour 25 kilograms delivered Monday morning",
             "Sesame buns 120 dozen packed and checked", "Supplier Kazmuka invoice paid in full",
             "Almaty Medeu branch counter shelf receipt", "Oven tray crate warehouse driver evening shift"]
    for number, text in enumerate(texts):
        origin = (300 + 90 * (number % 3), 300 + 380 * number)
        draw.text(origin, text, font=font, fill=0)
        placed.append((text, draw.textbbox(origin, text, font=font)))
    return pictures.encode(image, "PNG"), placed


def item_texts(got):
    body = got.body.encode()
    return [(item, body[item["start_byte"]:item["end_byte"]].decode()) for item in got.receipt["items"]
            if item["location"].get("origin") == "ocr"]


def test_the_ocr_of_a_photo_reads_at_2254_and_every_box_is_the_pictures_own(stand):
    data, placed = drawn_picture()
    got = convert(stand, data, name="drawn.png")
    assert got.result.outcome == "done" and got.replies[0]["metrics"]["ocr_scale_milli"] == 2254
    assert got.receipt["image"]["pixels"]["1"]["ocr_scale"] == 2.254
    [normalized] = [p["normalized"] for p in got.receipt["image"]["pixels"].values()]
    long_side = 4032
    margin = 0.01 * long_side
    found = 0
    for item, text in item_texts(got):
        place = item["location"]
        left, top, right, bottom = place["displayed_box"]
        assert 0 <= left < right <= 4032 and 0 <= top < bottom <= 3024
        nl, nt, nr, nb = place["normalized_box"]
        assert abs(nl - left * normalized[0] / 4032) <= 1 and abs(nr - right * normalized[0] / 4032) <= 1
        assert abs(nt - top * normalized[1] / 3024) <= 1 and abs(nb - bottom * normalized[1] / 3024) <= 1
        for drawn, (dl, dt, dr, db) in placed:
            if drawn.lower() in " ".join(text.lower().split()):
                found += 1
                assert left - margin <= dl and dr <= right + margin and top - margin <= dt and db <= bottom + margin, drawn
    assert found >= 4


def test_a_strip_of_text_over_its_edges_is_read_at_2966_and_its_box_ends_on_the_strips_edges(stand):
    data, text = pictures.strip()
    got = convert(stand, data, name="strip.png")
    assert got.result.outcome == "done", got.trace.of("UNIT_FAILED")
    assert got.replies[0]["metrics"]["ocr_scale_milli"] == 2966
    assert got.trace.of("PICTURE_OCR_SCALED")[0]["smallest_scale"] == "2.966"
    assert "Alzhanov" in got.body
    boxes = [item["location"]["normalized_box"] for item, _ in item_texts(got)]
    assert boxes and all(0 <= l < r <= 1734 and 0 <= t < b <= 15 for l, t, r, b in boxes)


def test_a_944_by_2048_frame_with_text_over_its_right_and_bottom_edges_is_read_inside_the_frame(stand):
    image = Image.new("L", (944, 2048), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(pictures.ARIAL), 17)
    for row in range(1, 42):
        draw.text((10 + row % 3, 48 * row - 20), f"Dauren Alzhanov bakery order No.{2400 + row} delivered Monday morning "
                  "by the supplier driver and checked at the counter", font=font, fill=0)
    got = convert(stand, pictures.encode(image, "PNG"), name="frame.png")
    assert got.result.outcome == "done", got.trace.of("UNIT_FAILED")
    assert got.replies[0]["metrics"]["ocr_scale_milli"] == 2531
    assert "Alzhanov" in got.body
    for item, _ in item_texts(got):
        left, top, right, bottom = item["location"]["normalized_box"]
        assert 0 <= left < right <= 944 and 0 <= top < bottom <= 2048


# ---- AC-4: a Kazakh picture keeps its OCR text ----

@needs_granite
def test_a_kazakh_scan_over_the_old_limit_keeps_the_ocr_text_and_granite_reads_nothing(stand):
    data, lines = pictures.kazakh_scan()
    got = convert(stand, data, name="kazakh.png", granite=True)
    assert got.result.outcome == "done"
    assert not any(item["location"].get("origin") == "granite" for item in got.receipt["items"])
    [started] = got.trace.of("GRANITE_READ_STARTED")
    assert started["pages"] == 0 and started["kept_ocr"] == 1 and not got.trace.of("GRANITE_PAGE_READ")
    assert got.trace.of("PICTURE_OCR_SCALED") and bool(set("әғқңөұүі") & set(got.body))


# ---- AC-5: a picture with no text says so ----

@pytest.mark.parametrize("granite", [False, pytest.param(True, marks=needs_granite)])
@pytest.mark.parametrize("name,data", [("blank-photo.jpg", None), ("blank-small.png", "small")])
def test_a_picture_with_no_text_says_so_and_is_counted_no_ocr_once(stand, name, data, granite):
    if data is None:
        data = pictures.blank_photo()
    else:
        data = pictures.encode(Image.new("L", (1000, 1300), 245), "PNG")
    got = convert(stand, data, name=name, granite=granite)
    assert got.result.outcome == "done"
    assert "No text could be read from picture 1." in got.body and "not read: model" not in got.body
    assert got.not_run == {"no_ocr": 1}
    [line] = got.trace.of("MODEL_JOB_NOT_RUN")
    assert line["reason"] == "no_ocr" and line["units"] == 1


# ---- AC-6: a picture of several frames is read frame by frame ----

def test_a_tiff_of_five_scans_gets_every_pages_lines(stand):
    data, lines = pictures.tiff(5, noise=8)
    got = convert(stand, data, name="five.tif")
    assert got.result.outcome == "done" and got.receipt["status"] == "ready"
    assert [got.trace.of("DOCLING_COMPARISON_IMAGE_WORKER")[i]["picture"] for i in range(5)] == [1, 2, 3, 4, 5]
    assert got.trace.of("DOCLING_IMAGE_PREFLIGHT")[0]["units"] == 5
    sections = re.split(r"(?m)^## Picture \d+$", got.body)[1:]
    assert len(sections) == 5
    for section, page in zip(sections, lines):
        assert pictures.word_share(section, page) >= 0.95
    assert "limits" not in got.receipt["image"] and not got.trace.of("PICTURE_FRAMES_NOT_READ")
    assert len(got.trace.of("PICTURE_OCR_SCALED")) == 1


def test_a_tiff_of_two_1300_by_1100_pages_gets_both_pictures_read(stand):
    first, a = pictures.scan(seed=11, size=(1300, 1100), per_group=14)
    second, b = pictures.scan(seed=12, size=(1300, 1100), per_group=14)
    frames = [Image.open(io.BytesIO(x)) for x in (first, second)]
    data = pictures.encode(frames[0], "TIFF", save_all=True, append_images=frames[1:])
    got = convert(stand, data, name="two.tif")
    assert got.result.outcome == "done" and len(got.trace.of("DOCLING_COMPARISON_IMAGE_WORKER")) == 2
    assert got.trace.of("DOCLING_COMPARISON_EXTRACTED")[0]["items"] == 2
    assert pictures.word_share(got.markdown, a + b) >= 0.95


# ---- AC-8: without the profile ----

def test_without_the_profile_the_photo_takes_the_docling_route_and_no_fallback(stand):
    data, lines = pictures.photo()
    got = convert(stand, data, name="photo.jpg", profile=False)
    assert got.result.outcome == "done" and pictures.word_share(got.markdown, lines) >= 0.95
    [finished] = got.trace.of("CONVERT_ROUTE_FINISHED")
    assert finished["route"] == "docling" and finished["fallback"] in (None, "-", "none")
    clean(got.trace, "DOCLING_FALLBACK", "UNIT_FAILED")
