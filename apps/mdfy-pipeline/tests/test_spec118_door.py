"""SPEC-118 part 7 (AC-10) and part 8 (AC-8's `again`): a picture the route refuses as a whole ends under the profile
with the refusal's own reason, and a picture stored held for the raster limit gets a note when it is converted again.

No Docling worker runs: a refusal comes before any, and the workers of the `again` test are stubbed. The decoder child
of the inspection runs as in production. The pictures are invented here."""

import hashlib
import io
import struct
import zlib
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

import spec118_pictures as pictures
import test_docling_image_trial as base
from memory_os import door_steps
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_route
from memory_os.model_roles import ModelRoles

UNIT = "00000000-0000-7000-8000-000000000002"


@pytest.fixture
def stand(tmp_path, monkeypatch):
    """The route configured with files that only have to exist (nothing here runs a worker)."""
    python, tokenizer, sandbox = tmp_path / "python", tmp_path / "tokenizer.json", tmp_path / "sandbox-exec"
    for path in (python, tokenizer, sandbox):
        path.write_bytes(b"x")
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", str(python))
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", str(tokenizer))
    monkeypatch.setattr(docling_route, "SANDBOX", str(sandbox))
    folder = tmp_path / "docling"
    folder.mkdir(mode=0o700)
    docling_route.configure(folder)
    yield SimpleNamespace(tmp=tmp_path, monkeypatch=monkeypatch)
    docling_route.configure(None)


class Trace:
    def __init__(self):
        self.lines = []

    def __call__(self, importance, block, /, **facts):
        self.lines.append((block, facts))

    def of(self, block):
        return [facts for name, facts in self.lines if name == block]


def convert(stand, data, *, profile, name="picture.png", earlier=False):
    path = stand.tmp / name
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    if profile:
        stand.monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    else:
        stand.monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    trace = Trace()
    result = door_steps.convert({"kind": "image", "source": str(path), "sha256": digest, "epoch": 1}, ModelRoles(), trace,
                                conversion_unit=UNIT, deadline=monotonic() + 600, confirm_attempt=lambda: None,
                                cancelled=lambda: False)
    return result, trace


# ---- the invented files ----

def price_list_png():
    """Dauren Alzhanov's bakery price list as a PNG."""
    image = Image.new("RGB", (400, 300), (250, 245, 235))
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(["Alzhanov Bakery, Almaty", "Samsa 450 tenge", "Baursak 120 tenge", "Lepeshka 200 tenge"]):
        draw.text((20, 20 + 40 * row), line, fill=(20, 20, 20))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def damaged_png():
    """The price list with its header chunk's length damaged: the inspection refuses the whole file.

    A PNG cut short in its image data (`cut_short_png`) passes the inspection and is refused at normalization; as the
    only unit, that is a refusal of the whole file too (part 7.4)."""
    whole = price_list_png()
    return whole[:8] + struct.pack(">I", 5) + whole[12:]


def cut_short_png():
    whole = price_list_png()
    return whole[:len(whole) // 2]


def oversized_png():
    """A PNG whose header declares 40,000 x 40,000 pixels and whose data is a single empty chunk."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", 40_000, 40_000, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


def unknown_compression_tiff():
    """A one-strip TIFF whose compression code (9999) the decoder does not know."""
    entries = [(256, 3, 1, 8), (257, 3, 1, 8), (258, 3, 1, 8), (259, 3, 1, 9999), (262, 3, 1, 1),
               (273, 4, 1, 8 + 2 + 9 * 12 + 4), (277, 3, 1, 1), (278, 3, 1, 8), (279, 4, 1, 64)]
    out = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(entries))
    for tag, kind, count, value in entries:
        out += struct.pack("<HHII", tag, kind, count, value)
    return out + struct.pack("<I", 0) + b"\0" * 64


def large_tiff(tmp_path):
    """Three uncompressed A4 pages at 300 dpi in RGB: about 78 MB, over the 50 MiB the route reads a source within."""
    path = tmp_path / "large.tif"
    page = Image.new("RGB", (2480, 3508), (240, 240, 240))
    page.save(path, "TIFF", save_all=True, append_images=[page, page], compression="raw")
    assert path.stat().st_size > 50 * 1024**2
    return path.read_bytes()


CASES = [
    ("damaged", damaged_png, "failed", "picture_malformed", "inspect", "failed"),
    ("oversized", oversized_png, "failed", "picture_limit", "inspect", "failed"),
    ("unknown compression", unknown_compression_tiff, "unsupported", "picture_unsupported", "unsupported", "unsupported"),
    ("empty", lambda: b"", "unsupported", "empty_source", "unsupported", "unsupported"),
]


@pytest.mark.parametrize("label,make,outcome,reason,stage,_", CASES, ids=[c[0] for c in CASES])
def test_under_the_profile_a_picture_refused_as_a_whole_ends_with_the_refusals_own_reason(stand, label, make, outcome, reason, stage, _):
    result, trace = convert(stand, make(), profile=True)
    assert (result.outcome, result.reason) == (outcome, reason) and result.note is None
    [failed] = trace.of("UNIT_FAILED")
    assert failed["stage"] == stage and failed["reason"] == reason and failed["docling_reason"] == reason
    assert failed["route"] == common.READER and not trace.of("DOCLING_FALLBACK")
    if label != "empty":
        refused = trace.of("PICTURE_REFUSED")[0]
        assert refused["reason"] == reason and refused["stage"] == "inspect"


def test_under_the_profile_a_picture_over_the_source_limit_ends_failed_source_limit(stand):
    result, trace = convert(stand, large_tiff(stand.tmp), profile=True, name="large.tif")
    assert (result.outcome, result.reason) == ("failed", "source_limit")
    [failed] = trace.of("UNIT_FAILED")
    assert failed["stage"] == "source" and failed["reason"] == "source_limit" and failed["docling_reason"] == "source_limit"


@pytest.mark.parametrize("label,make,outcome,reason,stage,_", CASES, ids=[c[0] for c in CASES])
def test_without_the_profile_each_falls_back_to_the_earlier_reader_which_stores_the_same_reasons(stand, label, make, outcome, reason, stage, _):
    result, trace = convert(stand, make(), profile=False)
    assert (result.outcome, result.reason) == (outcome, reason)
    [fallback] = trace.of("DOCLING_FALLBACK")
    assert fallback["docling_reason"] == reason and not trace.of("UNIT_FAILED")


def test_without_the_profile_a_picture_over_the_source_limit_falls_back_and_the_earlier_reader_stores_source_limit(stand):
    result, trace = convert(stand, large_tiff(stand.tmp), profile=False, name="large.tif")
    assert (result.outcome, result.reason) == ("failed", "source_limit")
    assert trace.of("DOCLING_FALLBACK")[0]["docling_reason"] == "source_limit"


def test_under_the_profile_a_png_cut_short_ends_failed_with_the_trace_of_part_7_4(stand):
    result, trace = convert(stand, cut_short_png(), profile=True)
    assert (result.outcome, result.reason) == ("failed", "picture_malformed") and result.note is None
    blocks = [name for name, _ in trace.lines]
    assert [b for b in blocks if b in {"PICTURE_REFUSED", "DOCLING_IMAGE_PREFLIGHT", "UNIT_FAILED"}] == [
        "PICTURE_REFUSED", "DOCLING_IMAGE_PREFLIGHT", "UNIT_FAILED"]
    [refused] = trace.of("PICTURE_REFUSED")
    assert refused["stage"] == "normalize" and refused["reason"] == "picture_malformed"
    assert trace.of("DOCLING_IMAGE_PREFLIGHT")[0]["units"] == 0
    [failed] = trace.of("UNIT_FAILED")
    assert (failed["stage"], failed["route"], failed["reason"], failed["docling_reason"]) == (
        "inspect", common.READER, "picture_malformed", "picture_malformed")


def test_without_the_profile_a_png_cut_short_is_published_as_before_with_its_line_and_no_fallback(stand):
    """Part 7.4 is the profile's: without it nothing changes (the Docling note, `done`, no fallback)."""
    result, trace = convert(stand, cut_short_png(), profile=False)
    assert result.outcome == "done" and "Picture 1 not read: picture\\_malformed." in result.note["markdown"]
    assert not trace.of("DOCLING_FALLBACK") and not trace.of("UNIT_FAILED")


def test_a_file_whose_units_were_refused_picture_limit_then_picture_malformed_ends_with_the_first_reason(stand):
    from memory_os import visual_input

    reasons = {1: "picture_limit", 2: "picture_malformed"}
    stand.monkeypatch.setattr(visual_input, "normalize_picture",
                              lambda source, unit, session: visual_input.PictureRefusal(reasons[unit]))
    result, trace = convert(stand, pictures.small_pages(2), profile=True, name="two.tif")
    assert (result.outcome, result.reason) == ("failed", "picture_limit")
    assert trace.of("UNIT_FAILED")[0]["docling_reason"] == "picture_limit"


def test_a_frame_the_normalizer_refuses_in_a_file_of_several_is_one_frame_not_read_in_a_published_note(stand):
    """Only a file of which every unit was refused is a refusal of the whole file (part 7.4)."""
    from memory_os import visual_input

    real = visual_input.normalize_picture
    stand.monkeypatch.setattr(visual_input, "normalize_picture", lambda source, unit, session: (
        visual_input.PictureRefusal("picture_malformed") if unit == 2 else real(source, unit=unit, session=session)))
    stand.monkeypatch.setattr(common, "read_worker", lambda c, k, p, **kw: base.worker_reply(p, "Invented bakery line"))
    stand.monkeypatch.setattr(docling_route, "trial_for", lambda kind: common.Trial(
        docling_route.directory(), stand.tmp / "python", stand.tmp / "tokenizer.json", "local-image", default=True))
    result, trace = convert(stand, pictures.small_pages(3), profile=True, name="three.tif")
    assert result.outcome == "done" and "Picture 2 not read: picture\\_malformed." in result.note["markdown"]
    assert "Invented bakery line" in result.note["markdown"] and not trace.of("UNIT_FAILED")


def test_part_7_holds_on_the_picture_route_only(stand):
    """A source over the limit on another route ends `source_limit` under the profile (SPEC-333; it was `docling_held`)."""
    big = stand.tmp / "big.docx"
    with big.open("wb") as stream:
        stream.truncate(50 * 1024**2 + 1)
    digest = "0" * 64
    stand.monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    trace = Trace()
    result = door_steps.convert({"kind": "docx", "source": str(big), "sha256": digest, "epoch": 1}, ModelRoles(), trace,
                                conversion_unit=UNIT, deadline=monotonic() + 600, confirm_attempt=lambda: None,
                                cancelled=lambda: False)
    assert (result.outcome, result.reason) == ("failed", "source_limit")


def test_the_other_routes_keep_docling_held_for_a_source_over_the_limit():
    from memory_os.reader import SourceError

    assert docling_route.classify(SourceError("source_limit")) == ("fallback", "held", "source", "source_limit")


# ---- AC-8: an item stored held for the raster limit gets a note when it is converted again ----

def test_a_picture_stored_held_for_the_raster_limit_gets_a_note_when_the_door_converts_it_again(stand, tmp_path):
    """The Door end to end with stubbed workers: the first conversion stores `failed / docling_held` (the held case of
    before SPEC-118, a worker answering `comparison_image_raster_limit`), then `again` restarts it and it gets a note."""
    from test_door import running

    stand.monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    stand.monkeypatch.setattr(docling_route, "trial_for", lambda kind: common.Trial(
        docling_route.directory(), stand.tmp / "python", stand.tmp / "tokenizer.json", "local-image", default=True))
    held = {"on": True}

    def worker(cfg, kind, png, **kwargs):
        if held["on"]:
            raise common.ComparisonError("scope", "comparison_image_raster_limit")
        return base.worker_reply(png, "Invented photo line")

    stand.monkeypatch.setattr(common, "read_worker", worker)
    instance = tmp_path / "instance"
    instance.mkdir()
    data = base.source_image(size=(2048, 1536))
    source = tmp_path / "photo.png"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    with running(instance) as door:
        door.submit(str(source), 30, "first", format="image", expected_sha256=digest)
        before = door.get(digest, 30, "before")
        assert before["final"] and before["stages"]["convert"]["reason"] == "docling_held"
        held["on"] = False
        again = door.again(digest, 30, "again")
        assert again["again"]["outcome"] == "restarted" and again["again"]["from"] == 0 and again["final"]
        after = door.get(digest, 30, "after")
        assert after["stages"]["convert"].get("reason") != "docling_held", after["stages"]["convert"]
        assert "Invented photo line" in after["note"]["markdown"]
