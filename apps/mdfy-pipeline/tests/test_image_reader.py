"""Regressions for the standalone picture reader: local notes, refusals, model readings and re-derivation."""

import copy
import json
import logging
import re
import socket
from pathlib import Path

import pytest
import yaml

import image_fixtures
import trace_support
from conftest import described, reading, is_description
from memory_os.image_reader import read_host_image, reverify_image
from memory_os.model_roles import ModelRoles, Role

SEEN = trace_support.SEEN
LOCAL = ["rotated.jpg", "pair.mpo", "exif.heic", "two.heic", "still.png", "anim.png", "still.webp", "anim.webp",
         "still.avif", "anim.avif", "three.tif", "lzw.tif", "anim.gif", "still.bmp", "cmyk.jpg", "gray16.png",
         "rgba.png", "planted.png", "planted.tif", "planted.gif"]
BAD = {"bomb.png": "picture_limit", "band.png": "picture_limit", "edge.png": "picture_limit",
       "pages_2001.tif": "picture_limit", "huge_second_page.tif": "picture_limit",
       "long_text.png": "picture_malformed", "random.bin": "picture_unsupported",
       "archive.zip": "picture_unsupported", "movie.mp4": "picture_unsupported",
       "drawing.eps": "picture_unsupported", "drawing.svg": "picture_unsupported",
       "truncated.heic": "picture_unsupported", "float.tif": "picture_unsupported",
       "lab.tif": "picture_unsupported", "empty.bin": "empty_source", "oversized.bin": "source_limit"}


def run(pictures, name, roles=None, digest=None, reverify=None):
    root, expect = pictures
    handler = trace_support.Capture()
    logger = logging.getLogger("memory_os.image_reader")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        digest = digest or expect[name]["sha256"]
        if reverify:
            result = reverify_image(root / name, digest, *reverify)
        else:
            result = read_host_image(root / name, digest, roles=roles)
    finally:
        logger.removeHandler(handler)
    trace_support.check(handler.lines, SEEN)
    return result, handler.lines


def blocks(lines):
    return [trace_support.parse(line)[0] for line in lines]


def header(markdown):
    return yaml.safe_load(markdown.split("\n---\n\n", 1)[0][4:])


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.parametrize("name", LOCAL)
def test_local_note_names_every_unit_unread_and_sends_nothing(pictures, name):
    result, lines = run(pictures, name)
    expect = pictures[1][name]
    assert result.reason is None and result.kind == "image" and result.reader == "pillow"
    head = header(result.markdown)
    assert head["media_type"] == expect["media_type"] and head["picture_format"] == expect["picture_format"]
    assert len(head["pictures"]) == len(expect["units"]) and head.get("frames_ignored", 0) == expect["frames_ignored"]
    assert result.pictures["requests"] == 0 and result.pictures["unread"] == len(expect["units"])
    assert all(r["transcription"] == r["description"] == "model_not_configured" for r in result.pictures["readings"])
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert body.count("not read: model_not_configured") == len(expect["units"])
    names = blocks(lines)
    assert names[:7] == ["STARTED", "VALIDATED", "SOURCE_OPENED", "SOURCE_READ", "IDENTITY_VERIFIED",
                         "ROUTE_SELECTED", "PICTURE_INSPECTED"]
    assert names[-3:] == ["NOTE_RENDERED", "SOURCE_CONFIRMED", "FINISHED"]
    # One line counts the refused readings of all units; no unit had a reading past `admit`.
    refused = [line for line in lines if "PICTURE_READINGS_REFUSED" in line]
    n = len(expect["units"])
    assert len(refused) == 1 and f"reason=model_not_configured readings={2 * n} units={n} first_picture=1" in refused[0]
    assert names[7:-3] == ["PICTURE_READINGS_REFUSED"]
    assert "PICTURE_FINISHED" not in names and "PICTURE_NORMALIZED" not in names
    assert not any(n.startswith("PAGE_MODEL") for n in names)


def test_the_rotated_jpeg_header_is_byte_equal_to_the_measured_layout(pictures):
    result, _ = run(pictures, "rotated.jpg")
    expect = pictures[1]["rotated.jpg"]
    assert result.markdown.startswith(
        f"---\nkind: image\nmedia_type: image/jpeg\nsha256: {expect['sha256']}\nsize_bytes: {expect['size_bytes']}\n"
        "converter: pillow\npicture_format: JPEG\npictures:\n- picture: 1\n  width: 3024\n  height: 4032\n"
        "captured_at: '2026-05-14T10:22:31+05:00'\n---\n\n")
    mpo, _ = run(pictures, "pair.mpo")
    assert "frames_ignored: 1\n" in mpo.markdown


def test_personal_metadata_reaches_no_note_trace_or_provenance(pictures):
    values = list(image_fixtures.PLANTED.values()) + ["51.0"]
    for name in ("rotated.jpg", "exif.heic", "planted.png", "planted.tif", "planted.gif", "still.webp"):
        result, lines = run(pictures, name)
        text = result.markdown + json.dumps(result.provenance) + "\n".join(lines)
        for value in values:
            assert value not in text, (name, value)
        assert not any("2026-05-14" in line or "10:22:31" in line for line in lines)


@pytest.mark.parametrize("name", sorted(BAD))
def test_hostile_sources_fail_fast_with_a_stable_reason_and_no_pixels(pictures, name, stub):
    server = stub(lambda body: reading("x"))
    result, lines = run(pictures, name, roles=server.roles())
    assert result.reason == BAD[name] and result.markdown is None
    assert server.requests == [] and "PICTURE_NORMALIZED" not in blocks(lines)
    assert blocks(lines)[-2:] == ["FAILED", "FINISHED"]
    if BAD[name].startswith("picture_"):
        assert "PICTURE_REFUSED" in blocks(lines)


def test_wrong_digest_is_source_changed(pictures):
    result, _ = run(pictures, "still.png", digest="0" * 64)
    assert result.reason == "source_changed"


def test_band_png_counts_a_decoder_warning(pictures):
    _, lines = run(pictures, "band.png")
    refused = next(line for line in lines if "PICTURE_REFUSED" in line)
    assert int(re.search(r"decoder_warnings=(\d+)", refused).group(1)) >= 1 and "limit_kind=pixels" in refused


def test_unreadable_pixels_with_a_page_role_are_a_named_unread_unit(pictures, stub):
    server = stub(lambda body: reading("x"))
    for name in ("truncated.jpg", "corrupt_lzw.tif"):
        result, lines = run(pictures, name, roles=server.roles())
        assert result.reason is None and result.pictures["requests"] == 0
        assert result.pictures["readings"][0] == {"picture": 1, "transcription": "picture_malformed",
                                                  "description": "picture_malformed", "kind": "none",
                                                  "fallback": "none"}
        assert "not read: picture_malformed" in result.markdown and server.requests == []
        assert "PICTURE_REFUSED" in blocks(lines)
    local, _ = run(pictures, "truncated.jpg")
    assert local.pictures["readings"][0]["transcription"] == "model_not_configured"


def scan_answers(body):
    if is_description(body):
        return described("A page of printed text lines.")
    return reading("Delivery note for the Harbour Lantern Society.\n\nReference code 7341-KESTREL",
                   [{"subject": "Reference code", "relation": "is", "object": "7341-KESTREL",
                     "attribution": "Observation of the page", "quote": "Reference code 7341-KESTREL"}])


def test_readings_evidence_and_reverification(pictures, stub):
    server = stub(scan_answers)
    result, lines = run(pictures, "scan.tif", roles=server.roles())
    assert result.reason is None and result.model == "stub-model"
    assert result.pictures["requests"] == len(server.requests) == 4
    head = header(result.markdown)
    assert head["evidence_version"] == 1 and {entry["picture"] for entry in head["picture_evidence"]} == {1, 2}
    for request in server.requests:
        parts = request["messages"][1]["content"]
        # A description also carries the picture's own accepted transcription as its one data part.
        assert [part["type"] for part in parts] == (["text", "image_url", "text"] if is_description(request)
                                                    else ["text", "image_url"])
        assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    body_bytes = result.markdown.split("\n---\n\n", 1)[1].encode()
    saved = {"markdown": result.markdown, "provenance": result.provenance}
    again, lines2 = run(pictures, "scan.tif", reverify=(saved["markdown"], saved["provenance"]))
    assert again.outcome == "verified" and again.body == body_bytes.decode() and again.spans == result.spans
    assert len(server.requests) == 4 and "REVERIFIED" in blocks(lines2)
    assert not any(span["eligible"] for span in again.spans)
    ranges = [tuple(r) for r in again.reading_ranges]
    body = body_bytes
    for entry in head["picture_evidence"]:
        for claim in entry["claims"]:
            evidence = claim["evidence"]
            assert body[evidence["start_byte"]:evidence["end_byte"]].decode() == evidence["quote"]
            assert any(start <= evidence["start_byte"] and evidence["end_byte"] <= end for start, end in ranges)
    flipped = copy.deepcopy(saved["provenance"])
    flipped["readings"]["1"]["transcription"] = flipped["readings"]["1"]["transcription"].replace("Delivery", "Deliveru")
    broken_header = saved["markdown"].replace("size_bytes:", "size_bytes: 1", 1)
    for note, prov in ((saved["markdown"], flipped), (saved["markdown"].replace("Reference", "Referencf", 1),
                                                       saved["provenance"]), (broken_header, saved["provenance"])):
        failed, _ = run(pictures, "scan.tif", reverify=(note, prov))
        assert failed.reason == "image_reading_invalid" and failed.outcome == "failed"


def test_model_failures_leave_a_local_note_with_named_reasons(pictures, stub):
    closed = ModelRoles(page_role=Role("stub-model", f"http://127.0.0.1:{free_port()}/v1", ""))
    result, lines = run(pictures, "still.png", roles=closed)
    assert result.reason is None and result.pictures["requests"] == 2
    assert result.pictures["readings"][0]["transcription"] == result.pictures["readings"][0]["description"] == "model_unreachable"
    assert "not read: model_unreachable" in result.markdown
    assert blocks(lines).count("PAGE_MODEL_REFUSED") == 2

    broken = stub(lambda body: ("not json", 200))
    result, _ = run(pictures, "still.png", roles=broken.roles())
    assert [result.pictures["readings"][0][k] for k in ("transcription", "description")] == ["model_answer_invalid"] * 2
    assert result.pictures["requests"] == len(broken.requests) == 2

    paragraph = "This paragraph is clearly longer than forty characters in total."
    repeating = stub(lambda body: described(paragraph + " Extra words.") if is_description(body)
                     else reading(paragraph))
    result, _ = run(pictures, "still.png", roles=repeating.roles())
    # A standalone picture has no native text, so its own transcription never makes a description a repeat.
    assert result.pictures["readings"][0] == {"picture": 1, "transcription": "accepted", "description": "accepted",
                                              "kind": "scene", "fallback": "none"}
    assert "### Visual content (picture 1)" in result.markdown and result.markdown.count(paragraph) == 2


def test_a_17_page_scan_reads_16_and_names_the_budget(pictures, stub):
    server = stub(lambda body: reading("Words on a page"))
    result, lines = run(pictures, "pages_17.tif", roles=server.roles())
    assert len(server.requests) == result.pictures["requests"] == 16
    names = blocks(lines)
    assert names.count("PICTURE_NORMALIZED") == 16
    refused = [line for line in lines if "PICTURE_READINGS_REFUSED" in line]
    assert len(refused) == 1 and "reason=model_budget readings=18 units=17 first_picture=1" in refused[0]
    assert not any("PAGE_MODEL_REFUSED" in line and "reason=model_budget" in line for line in lines)
    assert names.count("PICTURE_FINISHED") == 16
    readings = result.pictures["readings"]
    assert all(r["transcription"] == "accepted" for r in readings[:16]) and readings[16]["transcription"] == "model_budget"
    assert all(r["description"] == "model_budget" for r in readings)


def test_restricted_mode_lets_out_only_the_listed_picture(pictures, stub):
    digest = pictures[1]["scan.tif"]["sha256"]
    server = stub(lambda body: reading("Words"))
    roles = server.roles(allowed_digest=digest, allowed_pages=frozenset({1}), allowed_model="stub-model")
    result, lines = run(pictures, "scan.tif", roles=roles)
    two = result.pictures["readings"][1]
    assert two == {"picture": 2, "transcription": "visual_unit_not_authorized",
                   "description": "visual_unit_not_authorized", "kind": "none", "fallback": "none"}
    assert result.pictures["readings"][0]["transcription"] == "accepted"
    assert len(server.requests) == 2 and blocks(lines).count("PICTURE_NORMALIZED") == 1
    refused = [line for line in lines if "PICTURE_READINGS_REFUSED" in line]
    assert len(refused) == 1 and "reason=visual_unit_not_authorized readings=2 units=1 first_picture=2" in refused[0]
    wrong = stub(lambda body: reading("Words"))
    roles = wrong.roles(allowed_digest="f" * 64, allowed_pages=frozenset({1}), allowed_model="stub-model")
    result, lines = run(pictures, "scan.tif", roles=roles)
    assert {r["transcription"] for r in result.pictures["readings"]} == {"source_not_authorized"}
    assert wrong.requests == [] and "PICTURE_NORMALIZED" not in blocks(lines)
    refused = [line for line in lines if "PICTURE_READINGS_REFUSED" in line]
    assert len(refused) == 1 and "reason=source_not_authorized readings=4 units=2 first_picture=1" in refused[0]


def test_stage_a_leaves_the_existing_pdf_route_alone():
    from memory_os import read_host_pdf
    assert read_host_pdf.__module__ == "memory_os.reader"
