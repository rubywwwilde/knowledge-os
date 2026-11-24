import pytest

from memory_os.section_map import SectionMapError, build_section_map, document_credits


def _source(*parts):
    start = 0
    spans = []
    for text, page, eligible, gap_before in parts:
        end = start + len(text.encode("utf-8"))
        spans.append(dict(start_byte=start, end_byte=end, page=page, eligible=eligible, gap_before=gap_before))
        start = end
    return "".join(part[0] for part in parts), spans


def _discover_row(keyword, *, start=1, credits=(), claims=()):
    return dict(start=start, title="Synthetic", summary="Fictional example.",
                keywords=[keyword], credits=list(credits), claims=list(claims))


def _claim(quote):
    return dict(subject="Mira", relation="left", object="the town", attribution="narrator", quote=quote)


def _credit(role, value, quote):
    return dict(role=role, value=value, quote=quote)


def test_credit_and_claim_evidence_recovers_literal_utf8_bytes():
    opening = "# Étoiles sur la colline\nBy Iris Vale and Sam Thorn\nDate: circa 1912\n\n"
    physical_quote = "Mira left for the\n  town at dawn."
    body, spans = _source(
        ("Unrelated rendered content.\n\n", 1, False, False),
        (opening, 2, True, False),
        (physical_quote + "\n\n", 2, True, False),
    )
    credits = [
        _credit("title", "Étoiles sur la colline", "Étoiles sur la colline"),
        _credit("author", "Iris Vale", "By Iris Vale and Sam Thorn"),
        _credit("author", "Sam Thorn", "By Iris Vale and Sam Thorn"),
        _credit("date", "circa 1912", "Date: circa 1912"),
        _credit("date", "1912", "Date: circa 1912"),  # Keep the printed precision.
        _credit("author", "Mira", physical_quote),
    ]
    events = []
    toc, _ = build_section_map(
        body, spans,
        lambda _: [_discover_row("Étoiles", credits=credits, claims=[_claim("Mira left for the town at dawn.")])],
        trace=lambda _, label, **data: events.append((label, data)), recover=False,
    )
    section_id = next(iter(toc))
    book = document_credits(toc)
    assert book["title"]["value"] == "Étoiles sur la colline"
    assert [author["value"] for author in book["authors"]] == ["Iris Vale", "Sam Thorn"]
    assert book["date"]["value"] == "circa 1912"
    assert all(item["section_id"] == section_id for item in [book["title"], *book["authors"], book["date"]])
    claim = toc[section_id]["claims"][0]
    assert claim["attribution"] == "narrator"
    assert claim["evidence"]["quote"] == physical_quote
    raw = body.encode("utf-8")
    for item in [book["title"], *book["authors"], book["date"], claim]:
        evidence = item["evidence"]
        assert evidence["source"] == "native" and evidence["page"] == 2
        assert raw[evidence["start_byte"]:evidence["end_byte"]].decode() == evidence["quote"]
    rejected = [data["check"] for label, data in events if label == "SECTION_EVIDENCE_REJECTED"]
    assert rejected == ["credit_role_or_value", "credit_role_or_value"]


@pytest.mark.parametrize("parts, quote", [
    ([("Begin. Repeated quote.\nRepeated quote.\n", 1, True, False)], "Repeated quote."),
    ([("Begin. First sentence.\n\nAnother paragraph.\n", 1, True, False)], "First sentence. Another paragraph."),
    ([("Begin. Mira left", 1, True, False), (" image ", 1, False, False),
      ("the town.\n", 1, True, False)], "Mira left the town."),
    ([("Begin. Mira left", 1, True, False), (" the town.\n", 1, True, True)], "Mira left the town."),
    ([("Begin. Mira left", 1, True, False), (" the town.\n", 2, True, False)], "Mira left the town."),
    ([("Begin. Real reading.\n", 1, True, False)], "Invented quote."),
])
def test_ambiguous_unbacked_and_discontinuous_quotes_are_dropped(parts, quote):
    body, spans = _source(*parts)
    toc, _ = build_section_map(body, spans, lambda _: [_discover_row("Begin", claims=[_claim(quote)])], recover=False)
    assert next(iter(toc.values()))["claims"] == []


def test_conflicting_scalars_and_cited_credits_are_omitted():
    body, spans = _source(("Title: Original\nDate: 2022\n\n", 1, True, False),
                          ("Document title: Other\nDocument date: 2024\n\nReferences\nAuthor: Iris Vale\n",
                           2, True, False))
    credits = [_credit("title", "Original", "Title: Original"),
               _credit("title", "Other", "Document title: Other"),
               _credit("date", "2022", "Date: 2022"),
               _credit("date", "2024", "Document date: 2024"),
               _credit("author", "Iris Vale", "Author: Iris Vale")]
    toc, _ = build_section_map(body, spans, lambda _: [_discover_row("Original", credits=credits)], recover=False)
    assert len(next(iter(toc.values()))["credits"]) == 4
    assert document_credits(toc) == {}


def test_credit_protocol_remains_closed_and_claim_is_section_local():
    body, spans = _source(("Start.\n\nMira left for the town.\n", 1, True, False))
    row = _discover_row("Start", claims=[_claim("Mira left for the town.")])
    toc, _ = build_section_map(body, spans, lambda _: [row, _discover_row("Mira", start=2)], recover=False)
    assert all(not entry["claims"] for entry in toc.values())
    row["claims"][0]["page"] = 1
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_section_map(body, spans, lambda _: [row], recover=False)


def test_opening_credits_support_multiline_titles_and_other_writing_systems():
    body, spans = _source(("塔の\n春\n著者：青樹\n日付：およそ明治末期\n", 1, True, False))
    credits = [
        _credit("title", "塔の 春", "塔の 春"),
        _credit("author", "青樹", "著者：青樹"),
        _credit("date", "およそ明治末期", "日付：およそ明治末期"),
    ]
    toc, _ = build_section_map(body, spans, lambda _: [_discover_row("塔の", credits=credits)], recover=False)
    result = document_credits(toc)
    assert result["title"]["value"] == "塔の\n春"
    assert result["authors"][0]["value"] == "青樹"
    assert result["date"]["value"] == "およそ明治末期"


def test_opening_author_may_use_initials_without_a_label():
    body, spans = _source(("The Glass Forest\nJ. R. Elm\n\nFictional material.\n", 1, True, False))
    credits = [_credit("author", "J. R. Elm", "J. R. Elm")]
    toc, _ = build_section_map(body, spans, lambda _: [_discover_row("Forest", credits=credits)], recover=False)
    assert document_credits(toc)["authors"][0]["value"] == "J. R. Elm"


def test_unrelated_opening_labels_never_supply_bibliographic_values():
    body, spans = _source((
        "The Glass Forest: Monitoring Notes\n"
        "Instrument operator: Mira\n"
        "Run date: 2002\n"
        "Recorded by — Nell\n"
        "e. e. plym\n",
        1, True, False,
    ))
    credits = [
        _credit("title", "The Glass Forest: Monitoring Notes", "The Glass Forest: Monitoring Notes"),
        _credit("author", "Mira", "Instrument operator: Mira"),
        _credit("author", "Instrument operator: Mira", "Instrument operator: Mira"),
        _credit("date", "2002", "Run date: 2002"),
        _credit("date", "Run date: 2002", "Run date: 2002"),
        _credit("author", "Recorded by — Nell", "Recorded by — Nell"),
        _credit("author", "e. e. plym", "e. e. plym"),
    ]
    toc, _ = build_section_map(body, spans, lambda _: [_discover_row("Forest", credits=credits)], recover=False)
    result = document_credits(toc)
    assert result["title"]["value"] == "The Glass Forest: Monitoring Notes"
    assert [author["value"] for author in result["authors"]] == ["e. e. plym"]
    assert "date" not in result
