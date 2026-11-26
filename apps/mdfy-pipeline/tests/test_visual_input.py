"""Regressions for the shared picture input: inspection, normalization and the bounded reading."""

import hashlib
import io
import json
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

import image_fixtures
from memory_os import visual_input
from memory_os.model_roles import ModelRoles, Role
from memory_os.visual_input import (NormalizedPicture, PictureInfo, PictureRefusal, VisualRefusal,
                                    inspect_picture, normalize_picture, open_visual_session, read_visual)
from conftest import reading

ACCEPTED = ["rotated.jpg", "pair.mpo", "exif.heic", "two.heic", "still.png", "anim.png", "still.webp",
            "anim.webp", "still.avif", "anim.avif", "three.tif", "lzw.tif", "anim.gif", "still.bmp", "cmyk.jpg",
            "gray16.png", "rgba.png", "planted.png", "planted.tif", "planted.gif", "noise.jpg",
            "transparent.gif", "wide.png"]
REFUSED = ["bomb.png", "band.png", "edge.png", "pages_2001.tif", "huge_second_page.tif", "long_text.png",
           "random.bin", "archive.zip", "movie.mp4", "drawing.eps", "drawing.svg", "truncated.heic", "float.tif",
           "lab.tif"]


def data(pictures, name):
    return (pictures[0] / name).read_bytes()


@pytest.mark.parametrize(("text", "has_value"), [
    ("[17, 29]", True), ('{"total": 0}', True), ('{"shapes": []}', False),
])
def test_strict_scan_distinguishes_transcribed_values_from_placeholders(pictures, monkeypatch, text, has_value):
    roles = ModelRoles(page_role=Role("page", "http://127.0.0.1:1", ""))
    session = open_visual_session(roles, "a" * 64)
    monkeypatch.setattr(session, "_read", lambda *_args, **_kwargs: {"text": text, "claims": [], "credits": []})
    picture = normalize_picture(data(pictures, "still.png"), session=session)
    assert isinstance(picture, NormalizedPicture)
    answer = read_visual("picture", 1, picture, "", session, lambda *_args, **_kwargs: None,
                         mode="scan", strict_reading=True)
    if has_value:
        assert not isinstance(answer, VisualRefusal)
        assert answer.text == text
    else:
        assert answer == VisualRefusal("model_abstained", "PdfReadError")


def png_chunks(png):
    chunks, offset = [], 8
    while offset < len(png):
        (length,) = struct.unpack(">I", png[offset:offset + 4])
        chunks.append(png[offset + 4:offset + 8].decode())
        offset += 12 + length
    return chunks


def png_size(png):
    return struct.unpack(">II", png[16:24])


@pytest.mark.parametrize("name", ACCEPTED)
def test_inspection_matches_the_measured_layout(pictures, name):
    expect = pictures[1][name]
    info = inspect_picture(data(pictures, name))
    assert isinstance(info, PictureInfo)
    assert info.media_type == expect["media_type"] and info.picture_format == expect["picture_format"]
    assert [[unit.width, unit.height] for unit in info.units] == expect["units"]
    assert info.frames_ignored == expect["frames_ignored"]
    assert info.captured_at == expect.get("captured_at")
    assert info.decoder_stderr_bytes == 0


def test_exif_tags_dropped_counts_planted_minus_read(pictures):
    for name in ("rotated.jpg", "exif.heic"):
        assert inspect_picture(data(pictures, name)).exif_tags_dropped == pictures[1][name]["exif_tags_dropped"] == 9


@pytest.mark.parametrize("name", REFUSED)
def test_hostile_sources_are_refused_with_the_stable_reason(pictures, name):
    expect = pictures[1][name]
    refusal = inspect_picture(data(pictures, name))
    assert isinstance(refusal, PictureRefusal)
    assert refusal.reason == expect["reason"]
    assert refusal.limit == expect.get("limit")
    assert refusal.decoder_warnings >= expect.get("decoder_warnings_min", 0)


def test_declared_media_type_selects_but_does_not_decide(pictures):
    png = data(pictures, "still.png")
    assert inspect_picture(png, "image/png").declared_matches is True
    assert inspect_picture(png, "image/jpeg").declared_matches is False
    assert inspect_picture(png).declared_matches is None


def test_every_normalized_picture_is_bounded_clean_and_repeatable(pictures):
    digests = {}
    for name in ACCEPTED:
        if name == "wide.png":
            continue
        info = inspect_picture(data(pictures, name))
        for unit in info.units:
            out = normalize_picture(data(pictures, name), None, unit=unit.ordinal)
            assert isinstance(out, NormalizedPicture), (name, out)
            width, height = png_size(out.data)
            assert (width, height) == (out.width, out.height)
            assert len(out.data) <= 4 * 1024 * 1024 and max(width, height) <= 2048 and width * height <= 4_000_000
            chunks = png_chunks(out.data)
            assert chunks[0] == "IHDR" and chunks[-1] == "IEND" and set(chunks[1:-1]) == {"IDAT"}, name
            digests[(name, unit.ordinal)] = hashlib.sha256(out.data).hexdigest()
    code = ("import sys, json, hashlib; sys.path.insert(0, %r)\n"
            "from memory_os.visual_input import normalize_picture\n"
            "from pathlib import Path\n"
            "out = {}\n"
            "for key in json.loads(sys.argv[2]):\n"
            "    name, unit = key.split('|')\n"
            "    out[key] = hashlib.sha256(normalize_picture(Path(sys.argv[1], name).read_bytes(), None, unit=int(unit)).data).hexdigest()\n"
            "print(json.dumps(out))\n") % str(Path(visual_input.__file__).parents[1])
    keys = [f"{name}|{unit}" for name, unit in digests]
    other = json.loads(subprocess.run([sys.executable, "-c", code, str(pictures[0]), json.dumps(keys)],
                                      capture_output=True, check=True).stdout)
    assert other == {f"{name}|{unit}": value for (name, unit), value in digests.items()}


def test_orientation_noise_and_extreme_shapes(pictures):
    rotated = normalize_picture(data(pictures, "rotated.jpg"))
    assert (rotated.width, rotated.height) == (1536, 2048)
    noise = normalize_picture(data(pictures, "noise.jpg"))
    assert noise.steps >= 1 and len(noise.data) <= 4 * 1024 * 1024
    wide = normalize_picture(data(pictures, "wide.png"))
    assert (wide.width, wide.height) == (2048, 1)


def test_sixteen_bit_values_and_transparency(pictures):
    from PIL import Image
    gray = Image.open(io.BytesIO(normalize_picture(data(pictures, "gray16.png")).data))
    assert gray.mode == "L" and list(gray.tobytes()) == [0, 128, 255]
    gif = Image.open(io.BytesIO(normalize_picture(data(pictures, "transparent.gif")).data)).convert("RGB")
    assert gif.getpixel((0, 0)) == (255, 255, 255)
    assert gif.getpixel((20, 10)) == (0, 0, 0)
    rgba = Image.open(io.BytesIO(normalize_picture(data(pictures, "rgba.png")).data))
    assert rgba.mode == "RGB" and rgba.getpixel((0, 0)) == (255, 255, 255)


def test_broken_pixels_are_malformed_after_a_clean_inspection(pictures):
    for name in ("truncated.jpg", "corrupt_lzw.tif"):
        assert isinstance(inspect_picture(data(pictures, name)), PictureInfo)
        refusal = normalize_picture(data(pictures, name))
        assert isinstance(refusal, PictureRefusal) and refusal.reason == "picture_malformed" and refusal.stage == "normalize"


def test_the_only_child_is_the_decoder_even_for_eps(pictures, monkeypatch):
    seen = []
    ordinary = subprocess.Popen

    class Watching(ordinary):
        def __init__(self, argv, *args, **kwargs):
            seen.append(Path(argv[2]).name)
            super().__init__(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", Watching)
    assert inspect_picture(data(pictures, "drawing.eps")).reason == "picture_unsupported"
    assert seen == ["visual_child.py"]


def test_child_stderr_is_counted_and_discarded(pictures):
    refusal = normalize_picture(data(pictures, "corrupt_lzw.tif"))
    assert refusal.decoder_stderr_bytes >= 1  # libtiff writes to descriptor 2; nothing reaches this process
    clean = normalize_picture(data(pictures, "still.png"))
    assert clean.decoder_stderr_bytes == 0


def png_of(width, height):
    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * 8)) + chunk(b"IEND", b""))


def picture(data_, media="image/png", w=10, h=10):
    return NormalizedPicture(data_, media, w, h, "PNG", 0, "L", 1, hashlib.sha256(data_).hexdigest())


def events():
    log = []
    return log, lambda importance, block, **facts: log.append((block, facts))


def test_read_visual_refuses_oversized_pictures_without_a_request(stub):
    server = stub(lambda body: reading("text"))
    session = open_visual_session(server.roles(), "0" * 64)
    log, trace = events()
    for item in (picture(png_of(2049, 4), w=2049, h=4), picture(b"\xff\xd8\xff", "image/jpeg")):
        outcome = read_visual("picture", 1, item, "", session, trace, mode="scan")
        assert outcome == VisualRefusal("visual_image_limit", "PdfReadError")
    assert server.requests == [] and session.requests == 0


def test_admit_checks_before_decoding(stub):
    digest = "a" * 64
    assert open_visual_session(None, digest).admit("picture", 1, "scan").reason == "model_not_configured"
    server = stub(lambda body: reading("text"))
    roles = server.roles(allowed_digest="b" * 64, allowed_pages=frozenset({1}), allowed_model="stub-model")
    assert open_visual_session(roles, digest).admit("picture", 1, "scan").reason == "source_not_authorized"
    roles = server.roles(allowed_digest=digest, allowed_pages=frozenset({1}), allowed_model="stub-model")
    session = open_visual_session(roles, digest)
    assert session.admit("picture", 1, "scan") is None
    assert session.admit("picture", 2, "scan").reason == "visual_unit_not_authorized"


def test_session_caps_decodes_without_starting_a_child(pictures, monkeypatch):
    session = open_visual_session(None, "0" * 64)
    png = data(pictures, "still.png")
    for _ in range(16):
        assert isinstance(normalize_picture(png, None, session=session), NormalizedPicture)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("child started"))
    assert normalize_picture(png, None, session=session).reason == "model_budget"


def test_a_reading_is_accepted_counted_and_reused(pictures, stub):
    server = stub(lambda body: reading("Visible words here"))
    session = open_visual_session(server.roles(), "0" * 64)
    log, trace = events()
    raw = data(pictures, "still.png")
    first = read_visual("picture", 1, normalize_picture(raw, None, session=session), "", session, trace, mode="scan")
    assert first.text == "Visible words here" and session.requests == 1
    again = session.reuse(raw, 1, "scan", 5, trace)
    assert again.reused and again.text == first.text and len(server.requests) == 1
    assert session.reuse(raw, 2, "scan", 5, trace) is None and session.reuse(raw, 1, "mixed", 5, trace) is None
    assert [block for block, _ in log] == ["PAGE_MODEL_STARTED", "PAGE_MODEL_ACCEPTED", "PAGE_EVIDENCE_VALIDATED",
                                           "PAGE_MODEL_ACCEPTED"]


def test_tiff_software_tag_is_counted_as_dropped():
    # SPEC-014 lists "software" among the tags never kept; on a TIFF it must be counted, not taken for structure.
    from PIL import Image
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    plain, tagged = io.BytesIO(), io.BytesIO()
    Image.new("L", (8, 8), 255).save(plain, format="TIFF")
    info = ImageFileDirectory_v2()
    info[305] = "Invented Scanner 1.0"
    Image.new("L", (8, 8), 255).save(tagged, format="TIFF", tiffinfo=info)
    before = inspect_picture(plain.getvalue()).exif_tags_dropped
    after = inspect_picture(tagged.getvalue()).exif_tags_dropped
    assert after == before + 1


def test_eps_never_reaches_ghostscript_inside_the_decoder(pictures, monkeypatch):
    # Runs the decoder's own open step in this process so that any program it starts would be seen here.
    from memory_os import visual_child as child
    started = []

    def refuse_start(*args, **kwargs):
        started.append(args[0] if args else kwargs.get("args"))
        raise AssertionError("the decoder started a program")

    monkeypatch.setattr(subprocess, "Popen", refuse_start)
    monkeypatch.setattr(subprocess, "run", refuse_start)
    monkeypatch.setattr(subprocess, "check_call", refuse_start)
    with pytest.raises(child.Refuse) as refusal:
        child._open(data(pictures, "drawing.eps"))
    assert refusal.value.reason == "picture_unsupported"
    assert started == []


NATIVE = ("Ведомость поставки партии оборудования для центрального склада подтверждается подписью "
          "ответственного лица и печатью.")


def test_native_repetition_refuses_only_mostly_repeated_descriptions(pictures, stub):
    assert len(NATIVE) == 107 or len(NATIVE) >= 40
    padding = " Дальше описана схема связей между блоками и направление стрелок на рисунке."
    cases = {
        "a_quotes_once": ("Схема показывает " + "связи блоков. " * 14 + NATIVE + " Конец описания.", True),
        "b_plus_forty": (NATIVE + " " + "x" * 40, False),
        "c_three_times": (" ".join([NATIVE] * 3), False),
    }
    for name, (answer, accepted) in cases.items():
        server = stub(lambda body, answer=answer: reading(answer))
        session = open_visual_session(server.roles(), "0" * 64)
        log, trace = events()
        out = read_visual("picture", 1, normalize_picture(data(pictures, "still.png"), None, session=session),
                          NATIVE, session, trace, mode="mixed")
        if accepted:
            assert out.text == answer, name
        else:
            assert out == VisualRefusal("native_text_repeated", "PdfReadError"), name
            assert ("PAGE_MODEL_REFUSED", True) in [(b, f.get("reason") == "native_text_repeated") for b, f in log]
    # the same answer as a transcription (scan mode) is never a repeat
    server = stub(lambda body: reading(NATIVE))
    session = open_visual_session(server.roles(), "0" * 64)
    assert read_visual("picture", 1, normalize_picture(data(pictures, "still.png"), None, session=session),
                       NATIVE, session, events()[1], mode="scan").text == NATIVE


def test_the_threshold_numbers_of_the_three_cases():
    from memory_os.visual_input import _mostly_repeated
    p = "а" * 120
    quoted = p + " " + "б" * 179
    assert not _mostly_repeated(quoted, p)                                  # 120/300 = 40%
    assert _mostly_repeated(p + " " + "б" * 40, p)                           # about 75%
    assert _mostly_repeated(" ".join([p] * 3), p)                            # 360/362


def test_the_russian_diagram_fixture_has_twelve_boxes_and_long_labels(pictures):
    expect = pictures[1]["diagram_ru.png"]
    assert len(expect["labels"]) == 12 and sum(len(label) >= 40 for label in expect["labels"]) >= 6


def forwarding_reader(recorded, scan_text="Привет, это длинное русское описание картинки без повторов."):
    """A stand-in for `page_reader` with the contract's shape; it records the mode and the code of each call."""
    def factory(self, digest, *, unit="page"):
        def read(ordinal, png, mode, *, language=None, use_transcription=True):
            assert type(mode) is str
            recorded.append((mode, language))
            if mode == "describe":
                return {"kind": "scene", "summary": "", "prose": "Схема блоков.", "nodes": [], "edges": [],
                        "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}
            return {"text": scan_text, "claims": [], "credits": []}
        read.default_language, read.transcription_digest = None, lambda ordinal, use_transcription=True: ""
        return read
    return factory


@pytest.mark.parametrize("setting, env, scan_text, expected", [
    (None, None, None, [("scan", None), ("describe", "ru")]),          # a Russian transcription gives ru
    ("kk", None, None, [("scan", "kk"), ("describe", "ru")]),          # the setting for the transcription
    ("ru", None, "", [("scan", "ru"), ("describe", "ru")]),            # a refused transcription: the setting again
    (None, "en", None, [("scan", None), ("describe", "ru")]),          # the process environment is not read
])
def test_language_reaches_each_request_from_the_roles_not_the_environment(pictures, monkeypatch, setting, env,
                                                                         scan_text, expected):
    import memory_os.converters.image as converter
    # a stand-in with a short rule: the real function needs 200 letters
    monkeypatch.setattr(converter, "language_hint",
                        lambda text: "ru" if any("а" <= c <= "я" for c in text.lower()) else None)
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""), visual_language=setting)
    raw = data(pictures, "still.png")
    recorded = []
    kwargs = {} if scan_text is None else {"scan_text": scan_text}
    monkeypatch.setattr(ModelRoles, "page_reader", forwarding_reader(recorded, **kwargs))
    monkeypatch.delenv("MEMORY_OS_VISUAL_LANGUAGE", raising=False)
    if env:
        monkeypatch.setenv("MEMORY_OS_VISUAL_LANGUAGE", env)
    log, trace = events()
    converter.convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles, trace)
    assert recorded == expected
    assert [f["language"] for b, f in log if b == "PAGE_MODEL_STARTED"] == [x[1] or "none" for x in expected]


def test_an_unknown_language_code_in_the_roles_refuses_every_reading_once_before_any_decode(pictures, monkeypatch):
    import memory_os.converters.image as converter
    recorded = []
    monkeypatch.setattr(ModelRoles, "page_reader", forwarding_reader(recorded))

    def only_inspection(argv, *args, **kwargs):
        assert "normalize" not in argv, "a decode started"
        return ordinary_run(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, "run", only_inspection)
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""), visual_language="xx")
    raw = data(pictures, "scan.tif")
    log, trace = events()
    result = converter.convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles, trace)
    assert recorded == [] and result.pictures["requests"] == 0
    assert all(r["transcription"] == r["description"] == "invalid_language" for r in result.pictures["readings"])
    assert [(b, f) for b, f in log if b.startswith(("PICTURE_READINGS", "PAGE_MODEL", "PICTURE_NORMALIZED"))] == [
        ("PICTURE_READINGS_REFUSED", {"reason": "invalid_language", "readings": 4, "units": 2, "first_picture": 1})]


ordinary_run = subprocess.run
