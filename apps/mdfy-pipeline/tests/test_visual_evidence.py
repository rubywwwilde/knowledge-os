"""Ground page-model records in the precise visual block of the base note."""

import pytest

from memory_os.provenance import NativePage, assemble_body
from memory_os.visual_evidence import attach_visual_evidence, validate_visual_answer, visual_records


def test_visual_claims_use_exact_utf8_placement_despite_identical_native_text():
    quote = "L’écluse → rivière"
    claim = {"subject": "L’écluse", "relation": "flows to", "object": "rivière",
             "attribution": "Diagram", "quote": quote}
    credit = {"role": "author", "value": "Éva", "quote": "By Éva"}
    pages = (
        NativePage("text", ((quote, True, False),)),
        NativePage("mixed", (("Élévation", True, False),)),
        NativePage("scan", ()),
    )
    answers = {2: quote, 3: "By Éva"}
    entries = {"2": {"claims": [claim], "credits": []}, "3": {"claims": [], "credits": [credit]}}
    body, spans = assemble_body(pages, answers)
    raw = body.encode()
    claims, credits = visual_records(pages, answers, entries)

    for record, page, expected in ((claims[0], 2, quote), (credits[0], 3, "By Éva")):
        evidence = record["evidence"]
        start, end = evidence["start_byte"], evidence["end_byte"]
        assert evidence["source"] == "page_model" and evidence["page"] == page
        assert raw[start:end].decode() == expected == evidence["quote"]
        assert not any(s["eligible"] for s in spans if s["start_byte"] <= start < s["end_byte"])
        assert start != 0

    split = raw.index("Élévation".encode())
    toc = {"first": {"start_byte": 0, "end_byte": split},
           "second": {"start_byte": split, "end_byte": len(raw)}}
    attach_visual_evidence(toc, claims, credits)
    assert "claims" not in toc["first"]
    assert toc["second"]["claims"] == claims
    assert toc["second"]["credits"] == credits


def test_optional_ungrounded_records_are_excluded_but_malformed_pages_are_rejected():
    claim = {"subject": "Map", "relation": "shows", "object": "river",
             "attribution": "Diagram", "quote": "Map"}
    credit = {"role": "author", "value": "Ada", "quote": "Asha"}
    reply = {"text": "Map\nAsha\nMap", "claims": [claim], "credits": [credit]}
    assert validate_visual_answer(reply, allow_ungrounded=True) == {
        "text": reply["text"], "claims": [], "credits": [],
    }
    with pytest.raises(ValueError, match="invalid_visual_evidence"):
        validate_visual_answer(reply)
    with pytest.raises(ValueError, match="invalid_visual_evidence"):
        validate_visual_answer({**reply, "claims": [{**claim, "subject": False}]}, allow_ungrounded=True)


def test_saved_visual_evidence_must_reference_an_accepted_answer():
    with pytest.raises(ValueError, match="invalid_visual_evidence"):
        visual_records((NativePage("scan", ()),), {}, {"1": {"claims": [], "credits": []}})


@pytest.mark.parametrize("mixed", [True, False])
def test_credit_needs_an_entire_line_with_a_document_role_cue(mixed):
    caption = "Figure 2 depicts Li Zhao sitting by the gate."
    caption_title = "Figure 2: Gate Square"
    timeline = "1893: Lift installed"
    explicit_byline = "Document author: 李静"
    reply = {
        "text": "\n".join([caption, caption_title, timeline, "By 李静", explicit_byline,
                           "Document title: Carte fluviale", "Document date: Circa 1900"]),
        "claims": [],
        "credits": [
            {"role": "author", "value": "Li Zhao", "quote": caption},
            {"role": "author", "value": "Li Zhao", "quote": "Li Zhao"},
            {"role": "title", "value": "Gate Square", "quote": caption_title},
            {"role": "date", "value": "1893", "quote": timeline},
            {"role": "author", "value": "李静", "quote": "By 李静"},
            {"role": "author", "value": "李静", "quote": explicit_byline},
            {"role": "title", "value": "Carte fluviale", "quote": "Document title: Carte fluviale"},
            {"role": "date", "value": "Circa 1900", "quote": "Document date: Circa 1900"},
        ],
    }
    accepted = reply["credits"][5 if mixed else 4:]
    assert validate_visual_answer(reply, mixed=mixed, allow_ungrounded=True)["credits"] == accepted
