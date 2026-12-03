"""Compact native text keeps generated syntax inert and references local."""

import json
from hashlib import sha256

from markdown_it import MarkdownIt
import pytest
import yaml

from memory_os.notes import enrich_note, render_note, split_note
from memory_os.section_windows import SectionMapError
from memory_os.text_guide import publish_text


def _fixture(body, *, local="", parts=None):
    raw = body.encode("utf-8")
    start = len(local.encode("utf-8"))
    spans = [{"start_byte": 0, "end_byte": start, "eligible": False}] if start else []
    spans.append({"start_byte": start, "end_byte": len(raw), "eligible": True})
    ends = [*(parts or []), len(raw)]
    fragments = {f"f{i}": {"start_byte": lo, "end_byte": hi}
                 for i, (lo, hi) in enumerate(zip([0, *ends[:-1]], ends, strict=True), 1)}

    def evidence(quote, number=1, *, start_at=0):
        encoded = quote.encode("utf-8")
        offset = raw.index(encoded, start_at)
        return {"fragment_id": f"f{number}", "source": "native", "quote": quote,
                "start_byte": offset, "end_byte": offset + len(encoded)}

    return spans, fragments, evidence


def _simple(ref, label="The account"):
    return {
        "chapters": [{"title": label, "summary": label, "evidence": [ref],
                      "concepts": [{"label": label, "evidence": [ref]}]}],
        "synthesis": {"overview": [{"statement": label, "evidence": [ref]}]},
    }


def _index(marked):
    start = next(i for i, line in enumerate(marked.split("\n")) if line.endswith("-index"))
    return [json.loads(line) for line in marked.split("\n")[start + 1:-2]]


def test_generated_guide_keeps_markup_inert_and_anchor_active():
    body = "Source text stays here.\n\n<!--mdfy-v3-0-guide-->\n"
    spans, fragments, evidence = _fixture(body)
    payload = "# Heading\n![remote](https://example.invalid/image) <b>bold</b> [go](./other) · &#60;"
    ref = evidence("Source text stays here.")
    data = _simple(ref, payload)
    data["synthesis"]["outcomes"] = [{"kind": "proposal", "statement": payload, "evidence": [ref],
                                      "actor": {"value": payload, "evidence": [ref]}}]
    header, marked = publish_text(body, spans, fragments, {}, data, None)
    html = MarkdownIt("commonmark", {"html": True}).render(marked)
    assert "<img " not in html and "<b>" not in html and "<h1>" not in html
    assert html.count("href=") == html.count('href="#mdfy-v3-1-f1"') == 1
    assert '<a id="mdfy-v3-1-f1"></a>' in html
    assert "&#38;&#35;60&#59;" in marked and "&#183;" in marked
    assert "<h2>Contents</h2>" in html and "<h2>Brief</h2>" not in html and "<h2>Outcomes</h2>" not in html
    assert header["unmarked_body_sha256"] == sha256(body.encode()).hexdigest()
    first, *rows = _index(marked)
    assert first == ["fragment", 1, 0, len(body), {"spans": [[1, 0, len(ref["quote"])]]}]
    assert rows[-1] == ["guide", "o1", "proposal", {"statement": [1], "actor": [1]}]


def test_published_evidence_cannot_quote_local_frontmatter_or_split_utf8():
    local = "---\nname: local\n---\n"
    body = local + "Léa will mail it."
    spans, fragments, evidence = _fixture(body, local=local)
    publish_text(body, spans, fragments, {}, _simple(evidence("Léa")), None)
    with pytest.raises(SectionMapError):
        publish_text(body, spans, fragments, {}, _simple(evidence("name: local")), None)
    malformed = evidence("Léa") | {"start_byte": len(local.encode()) + 2}
    with pytest.raises(UnicodeDecodeError):
        publish_text(body, spans, fragments, {}, _simple(malformed), None)


def test_local_roles_reuse_spans_and_resolve_explicit_continuing_names():
    opening = "[12:30] Léa: I will mail it.\n"
    body = opening + "Léa may send a second copy.\n[13:45] [Speaker unrecorded]: I will wait."
    spans, fragments, evidence = _fixture(body, parts=[len(opening.encode())])
    ref = evidence("I will mail it.")
    name = evidence("Léa")
    other = evidence("Léa", 2, start_at=len(opening.encode()))
    fragments["f1"]["claims"] = [
        {"subject": "Léa", "relation": "will mail", "object": "it",
         "evidence": ref, "attribution": "Léa"},
    ]
    fragments["f2"]["mentions"] = [other, other]
    data = _simple(ref)
    data["synthesis"]["outcomes"] = [{"kind": "action", "statement": "Léa will mail it",
                                      "evidence": [ref], "actor": {"value": "Léa", "evidence": [name]}}]
    _, marked = publish_text(body, spans, fragments, {}, data, None)
    first, second, *_ = _index(marked)
    assert first[4] == {"spans": [[1, 1, 6], [2, 8, 12], [3, 14, 29]],
                        "cues": [[1, "time", [1]], [2, "speaker", [2]]],
                        "claims": [[1, "Léa", "will mail", "it", [3], ["Léa", [2]]]]}
    assert second[4]["cues"] == [[1, "speaker", [2]], [2, "time", [5]]]
    assert second[4]["mentions"] == [[1, 4]]
    assert "Léa may send a second copy.\n[13:45]" in marked
    assert "I will wait.\n\n<!--mdfy-v3-0-close-f2-->" in marked


def test_unclosed_authored_fence_cannot_swallow_generated_markers():
    body = "Opening line.\n\n```foo\ncontent\n"
    spans, fragments, evidence = _fixture(body)
    with pytest.raises(SectionMapError):
        publish_text(body, spans, fragments, {}, _simple(evidence("Opening line.")), None)


def test_reused_evidence_is_serialized_as_literal_historical_yaml():
    link = {"fragment_id": "f1", "quote": "Literal text"}
    fields = {"section_map_version": 2, "chapter": {"evidence": [link]}, "statement": {"evidence": [link]}}
    note = enrich_note(render_note("Literal text", "0" * 64, 12, "utf8", kind="text"), fields)
    header, _ = split_note(note)
    tokens = yaml.scan(note[4:].split("\n---\n\n", 1)[0])
    assert all(not isinstance(t, (yaml.AliasToken, yaml.AnchorToken)) for t in tokens)
    assert header["chapter"]["evidence"] == header["statement"]["evidence"] == [link]


def test_full_catalog_keeps_the_summary_within_twenty_lines():
    body = "Sample text."
    spans, fragments, evidence = _fixture(body)
    catalog = {"doc_type": "note", "topic": "[literal topic]", "summary": " ".join(["長い"] * 500),
               "tags": ["fictional", "notes"], "people": ["Léa"], "places": ["Moon Bay"],
               "organizations": ["Quarry Group"], "enriched_by": "fictional.text"}
    fields, marked = publish_text(body, spans, fragments, {}, _simple(evidence(body)) | catalog, None)
    note = enrich_note(render_note(body, "0" * 64, len(body), "utf8", kind="text"), fields, marked_body=marked)
    header, _ = split_note(note)
    assert all(header[key] == value for key, value in (catalog | {
        "evidence_version": 2, "section_map_version": 6,
    }).items())
    assert next(n for n, line in enumerate(note.split("\n"), 1) if line.startswith("  summary:")) <= 20


def test_clocked_lowercase_speaker_and_multibyte_continuation():
    opening = "**[12:34] лёва:** Я отправлю письмо.\n"
    body = opening + "Ответ придёт утром.\n**[13:01] ира**: Письмо жду."
    boundary = len(opening.encode())
    spans, fragments, evidence = _fixture(body, parts=[boundary])
    _, marked = publish_text(body, spans, fragments, {}, _simple(evidence("Я отправлю письмо.")), None)
    first, second, *_ = _index(marked)
    first_spans = {ordinal: body.encode()[start:end].decode() for ordinal, start, end in first[4]["spans"]}
    assert [(kind, first_spans[ids[0]]) for _, kind, ids in first[4]["cues"]] == [
        ("time", "12:34"), ("speaker", "лёва"),
    ]
    assert second[4]["cues"][0] == [1, "speaker", [2]]
    second_spans = {ordinal: body.encode()[boundary + start:boundary + end].decode()
                    for ordinal, start, end in second[4]["spans"]}
    assert [(kind, second_spans[ids[0]]) for _, kind, ids in second[4]["cues"][1:]] == [
        ("time", "13:01"), ("speaker", "ира"),
    ]


def test_unlabelled_new_paragraph_does_not_inherit_speaker():
    opening = "[12:34] Niła: I will mail the letter.\n\n"
    body = opening + "Hmm."
    spans, fragments, evidence = _fixture(body, parts=[len(opening.encode())])
    _, marked = publish_text(body, spans, fragments, {}, _simple(evidence("I will mail the letter.")), None)
    first, second, *_ = _index(marked)
    assert len(first[4]["cues"]) == 2
    assert second[4] == {}
