"""Picture handling and re-derivation of SPEC-015, with a fake of SPEC-014's picture input."""

import json
import types

import yaml

import docx_fixtures
from docx_support import digest, fixtures, read, run_scenario, split
import docx_picture_stub as stub
from memory_os.converters.docx import reverify_docx

ICON = docx_fixtures.flat_png(32)


def fake_visual(answers=None, seen=None, refuse_admit=(), abstain=(), scanned=None, scan_refusal=None):
    """A picture input that reads pictures 1 and 2, refuses 3, and judges the icon and EMF as the spec says.

    The argument abstain gives the pictures whose mixed reading finds no figure in; scanned gives what the one scan
    reading of such a picture answers, and scan_refusal a reason it fails with instead.
    """
    answers = answers if answers is not None else {1: "The bar is labelled 4172.", 2: "  A photo.\r\nSecond line.  \r\n"}
    seen = seen if seen is not None else []
    scanned = scanned if scanned is not None else {}
    scan_refusal = scan_refusal if scan_refusal is not None else {}

    class Session(stub.VisualSession):
        def admit(self, unit, ordinal, mode, *, decoded=False):
            seen.append(("admit", unit, ordinal, mode))
            return stub.VisualRefusal("visual_unit_not_authorized") if ordinal in refuse_admit else None

    def inspect_picture(data, declared):
        if declared == "image/x-emf":
            return stub.PictureRefusal("picture_unsupported")
        size = 32 if data == ICON else 64
        return stub.PictureInfo(declared, (stub.PictureUnit(size, size),))

    def normalize_picture(data, declared, *, unit=1, session=None):
        seen.append(("normalize", len(data)))
        return stub.NormalizedPicture(b"png", "image/png", 64, 64, steps=0, mode="RGB")

    def read_visual(unit, ordinal, picture, native_text, session, trace, *, mode, language=None):
        seen.append(("read", unit, ordinal, mode, native_text))
        trace(9, "PAGE_EVIDENCE_VALIDATED", picture=ordinal)
        if mode == "scan":
            if ordinal in scan_refusal:
                return stub.VisualRefusal(scan_refusal[ordinal])
            text = scanned.get(ordinal)
            return stub.VisualReading(text) if text else stub.VisualRefusal("model_abstained")
        if ordinal in abstain:
            return stub.VisualRefusal("model_abstained")
        if ordinal in answers:
            return stub.VisualReading(answers[ordinal])
        return stub.VisualRefusal("model_timeout")

    return types.SimpleNamespace(
        open_visual_session=lambda roles, digest: Session(roles, digest), inspect_picture=inspect_picture,
        normalize_picture=normalize_picture, read_visual=read_visual, PictureRefusal=stub.PictureRefusal,
        VisualRefusal=stub.VisualRefusal), seen


def read_with(visual, name="pictures.docx"):
    return read(name, visual=visual)


def test_each_picture_is_handled_once_in_number_order_and_stops_at_its_first_refusal():
    visual, seen = fake_visual()
    result = read_with(visual)
    assert result.outcome == "done"
    assert [(p["picture"], p["read"], p["reason"]) for p in result.pictures] == [
        (1, True, None), (2, True, None), (3, False, "model_timeout"),
        (4, False, "picture_decorative"), (5, False, "picture_unsupported")]
    # The icon is never decoded and the EMF is refused at inspection: three normalizations only.
    assert len([item for item in seen if item[0] == "normalize"]) == 3
    assert [item[2] for item in seen if item[0] == "admit"] == [1, 2, 3, 4, 5]
    assert all(item[3] == "mixed" for item in seen if item[0] in ("admit", "read"))


def test_native_text_given_to_a_reading_has_no_placements_and_no_earlier_readings():
    visual, seen = fake_visual()
    read_with(visual)
    texts = {item[2]: item[4] for item in seen if item[0] == "read"}
    # Picture 1 first sits alone in a block, so its text is that empty block and the next block.
    assert texts[1] == "\n\nBetween pictures"
    assert all("[Picture" not in text and "model reading" not in text for text in texts.values())


def test_readings_are_placed_after_the_first_placement_and_are_not_eligible():
    visual, _ = fake_visual()
    result = read_with(visual)
    header, body = split(result.markdown)
    meta = yaml.safe_load(header)
    census = meta["docx_census"]
    assert (census["pictures"], census["pictures_read"], census["pictures_unread"]) == (5, 2, 3)
    assert body.count("**Picture 1 · model reading**") == 1 and body.count("The bar is labelled 4172.") == 1
    assert "**Picture 2 · model reading**\n\nA photo.\nSecond line.\n\n**End of picture 2**\n" in body
    raw = body.encode()
    assert [[n, raw[s:e].decode().startswith("\n**Picture " + str(n))] for n, s, e in meta["picture_readings"]] == [
        [1, True], [2, True]]
    spans = result.spans
    eligible_text = "".join(raw[s["start_byte"]:s["end_byte"]].decode() for s in spans if s["eligible"])
    assert "4172" not in eligible_text and "Invented chart" not in eligible_text and "[Picture" not in eligible_text

    def inside(start, end):
        return any(not s["eligible"] and s["start_byte"] <= start and end <= s["end_byte"] for s in spans)

    assert all(inside(s, e) for _, s, e in meta["picture_readings"])
    assert body.index("[Picture 1: Invented chart of orchard yields]") < body.index("**Picture 1 · model reading**")
    assert body.count("[Picture 1: Invented chart of orchard yields]") == 2
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(raw)
    assert result.reading_ranges == {n: [s, e] for n, s, e in meta["picture_readings"]}


def test_a_refusal_at_admission_decodes_nothing():
    visual, seen = fake_visual(refuse_admit={1, 2, 3, 4, 5})
    result = read_with(visual)
    assert [p["reason"] for p in result.pictures] == ["visual_unit_not_authorized"] * 5
    assert not [item for item in seen if item[0] in ("normalize", "read")]


def test_a_conversion_with_readings_but_no_native_text_is_done():
    visual, _ = fake_visual()
    result = read_with(visual, "pictures-only.docx")
    assert result.outcome == "done" and "model reading" in result.markdown


def test_an_empty_answer_is_an_unread_picture():
    visual, _ = fake_visual({1: "  \r\n ", 2: "ok"})
    result = read_with(visual)
    assert result.pictures[0]["reason"] == "model_answer_invalid" and result.pictures[1]["read"]


def test_a_picture_the_mixed_reading_finds_no_figure_in_is_transcribed_once_in_scan_mode():
    visual, seen = fake_visual(answers={1: "The bar is labelled 4172."}, abstain={2},
                               scanned={2: "ИНЕЙ-46\nВедомость вымышленной станции."})
    result = read_with(visual)
    assert result.outcome == "done"
    assert [(p["picture"], p["read"], p["reason"]) for p in result.pictures] == [
        (1, True, None), (2, True, None), (3, False, "model_timeout"),
        (4, False, "picture_decorative"), (5, False, "picture_unsupported")]
    reads = [item for item in seen if item[0] == "read"]
    # One request for a picture the mixed reading reads; one more, the scan, only for the one it did not.
    assert [(item[2], item[3]) for item in reads] == [(1, "mixed"), (2, "mixed"), (2, "scan"), (3, "mixed")]
    assert [item for item in reads if item[3] == "scan"] == [("read", "picture", 2, "scan", "")]
    header, body = split(result.markdown)
    assert yaml.safe_load(header)["docx_census"]["pictures_read"] == 2
    # The transcription stands where the picture is, in the body's flow.
    assert ("**Picture 2 · model reading**\n\nИНЕЙ-46\nВедомость вымышленной станции.\n\n"
            "**End of picture 2**\n") in body
    assert body.index("Between pictures") < body.index("**Picture 2 · model reading**")


def test_both_readings_finding_nothing_leave_the_sentence_at_the_marker():
    for scanned in ({}, {2: "   \r\n "}):
        visual, _ = fake_visual(answers={1: "The bar is labelled 4172."}, abstain={2}, scanned=scanned)
        result = read_with(visual)
        header, body = split(result.markdown)
        assert (result.pictures[1]["picture"], result.pictures[1]["read"], result.pictures[1]["reason"]) == (
            2, False, "model_abstained")
        assert yaml.safe_load(header)["docx_census"]["pictures_unread"] == 4
        assert body.count("**Picture 2 · not read: the model found no readable content.**") == 1
        assert "**Picture 2 · model reading**" not in body
        assert body.index("Between pictures") < body.index("**Picture 2 · not read")


def test_a_scan_that_fails_keeps_its_own_reason_and_no_sentence():
    visual, _ = fake_visual(answers={1: "The bar is labelled 4172."}, abstain={2}, scan_refusal={2: "model_timeout"})
    result = read_with(visual)
    _header, body = split(result.markdown)
    assert (result.pictures[1]["read"], result.pictures[1]["reason"]) == (False, "model_timeout")
    assert "not read: the model found no readable content" not in body


def test_a_picture_the_mixed_reading_reads_is_asked_once():
    visual, seen = fake_visual()
    read_with(visual)
    assert [item for item in seen if item[0] == "read" and item[3] == "scan"] == []


def saved_json(result):
    return json.loads(json.dumps(result.to_json()))


def reverify(name, saved):
    target, _, _ = fixtures()
    path = target / name
    return reverify_docx(str(path), digest(path), saved)


def test_the_native_layer_rederives_the_stored_note_exactly_with_no_model():
    visual, _ = fake_visual()
    result = read_with(visual)
    assert "not_read" not in result.provenance
    again = reverify("pictures.docx", saved_json(result))
    assert again.outcome == "done" and again.markdown == result.markdown and again.spans == result.spans
    assert again.provenance == result.provenance
    assert again.reading_ranges == result.reading_ranges
    assert yaml.safe_load(split(again.markdown)[0])["picture_readings"] == [
        [n, s, e] for n, (s, e) in sorted(again.reading_ranges.items())]


def test_the_native_layer_rederives_an_unread_picture_marker_and_checks_its_ordinal():
    visual, _ = fake_visual(answers={1: "The bar is labelled 4172."}, abstain={2})
    result = read_with(visual)
    assert result.provenance["not_read"] == [2]
    saved = saved_json(result)
    again = reverify("pictures.docx", saved)
    assert again.outcome == "done" and again.markdown == result.markdown
    assert again.provenance == result.provenance
    for invalid in ([True], [2, 2], [1, 2]):
        saved["provenance"]["not_read"] = invalid
        refused = reverify("pictures.docx", saved)
        assert (refused.outcome, refused.reason, refused.check) == ("failed", "docx_note_invalid", "not_read")


def test_a_tampered_note_or_provenance_gives_docx_note_invalid_with_its_check():
    visual, _ = fake_visual()
    saved = saved_json(read_with(visual))
    cases = {
        "note": lambda s: s["provenance"]["visual_answers"].update({"1": "A different reading."}),
        "ordinal": lambda s: s["provenance"]["visual_answers"].update({"9": "x"}),
        "answer": lambda s: s["provenance"]["visual_answers"].update({"1": " padded "}),
        "census": lambda s: s.update(markdown=s["markdown"].replace("pictures_read: 2", "pictures_read: 3")),
        "converter": lambda s: s.update(markdown=s["markdown"].replace("mdfy-docx 2", "mdfy-docx 1")),
        "provenance": lambda s: s.pop("provenance"),
    }
    for check, mutate in cases.items():
        copy = json.loads(json.dumps(saved))
        mutate(copy)
        result = reverify("pictures.docx", copy)
        assert (result.outcome, result.reason, result.check) == ("failed", "docx_note_invalid", check), check


def test_changed_source_bytes_give_source_changed():
    visual, _ = fake_visual()
    saved = saved_json(read_with(visual))
    target, _, _ = fixtures()
    assert reverify_docx(str(target / "pictures.docx"), "0" * 64, saved).reason == "source_changed"


def test_reverify_through_the_scenario(tmp_path):
    target, _, _ = fixtures()
    _, output, _ = run_scenario(target / "pictures.docx")
    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps(output), encoding="utf-8")
    code, again, stderr = run_scenario(target / "pictures.docx", "--reverify", str(saved))
    assert code == 0 and again["markdown"] == output["markdown"] and "REVERIFIED" in stderr
