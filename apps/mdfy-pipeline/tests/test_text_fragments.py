import json

import pytest

from memory_os.section_windows import SectionMapError
from memory_os.text_fragments import build_fragments


class Discovery:
    def __init__(self, fragments):
        self.fragments = fragments
        self.requests = []

    def _ask(self, prompt, user, schema, **coverage):
        self.requests.append(([json.loads(line) for line in user.splitlines()], coverage))
        return {"fragments": self.fragments}


def fragment(start, **fields):
    return {
        "start": start, "title": "Tide gauges", "summary": "The group discussed tide gauges.",
        "credits": [], "claims": [], "time_cues": [], "concepts": [],
        "mentions": [], "passages": [], "signals": [], **fields,
    }


def spans_with_prefix(prefix, native):
    return [
        {"start_byte": 0, "end_byte": len(prefix.encode()), "eligible": False},
        {"start_byte": len(prefix.encode()), "end_byte": len((prefix + native).encode()), "eligible": True},
    ]


def test_native_fragments_cover_local_prefix_and_ground_distinct_roles():
    local = "---\nprivate: LOCAL-ONLY\n---\n\n"
    opening = "# Tide gauges\n\nBy Léa Miron\n\n"
    statement = "01:43 Léa: I will calibrate the tide gauge by Friday."
    native = opening + statement + "\n"
    body = local + native
    model = Discovery([
        fragment(1, credits=[
            {"role": "title", "value": "Tide gauges", "quote": "Tide gauges"},
            {"role": "author", "value": "Léa Miron", "quote": "By Léa Miron"},
        ]),
        fragment(3,
            claims=[{"subject": "Léa", "relation": "will calibrate", "object": "the tide gauge",
                     "attribution": "Léa's commitment", "quote": statement}],
            concepts=[{"label": "Gauge calibration", "quote": statement}],
            mentions=[{"quote": "Léa"}],
            time_cues=[{"literal": "01:43", "quote": "01:43 Léa:"}],
            passages=[{"quote": statement}],
            signals=[{
                "kind": "action", "statement": "Léa will calibrate the tide gauge.",
                "modality": "commitment", "certainty": "explicit",
                "quotes": [statement], "attribution": [],
                "actor": [{"value": "Léa", "quote": statement}],
                "due": [{"value": "Friday", "quote": statement}],
            }],
        ),
    ])
    fragments, credits = build_fragments(body, spans_with_prefix(local, native), model)
    (first_id, first), (second_id, second) = fragments.items()
    assert first["start_byte"] == 0
    assert first["end_byte"] == second["start_byte"] == len((local + opening).encode())
    assert second["end_byte"] == len(body.encode())
    assert first["local_bytes"] == len(local.encode())
    assert second["eligible_bytes"] == len((statement + "\n").encode())
    rows, coverage = model.requests[0]
    assert "".join(row["text"] for row in rows) == native
    assert all(row.keys() == {"candidate", "text"} for row in rows)
    assert coverage == {"phase": "discovery", "window": 1, "source_characters": len(native), "candidates": 3}
    assert credits["title"]["fragment_id"] == credits["authors"][0]["fragment_id"] == first_id
    assert credits["authors"][0]["evidence"]["quote"] == "By Léa Miron"
    assert second["time_cues"][0]["literal"] == "01:43"
    signal = second["signals"][0]
    assert signal["actor"]["value"] == "Léa"
    assert signal["due"]["value"] == "Friday"
    links = [
        second["claims"][0]["evidence"], *second["mentions"], *second["passages"],
        *second["concepts"][0]["evidence"], *second["time_cues"][0]["evidence"],
        *signal["evidence"], *signal["actor"]["evidence"], *signal["due"]["evidence"],
    ]
    for link in links:
        assert link["fragment_id"] == second_id
        assert link["source"] == "native"
        assert second["start_byte"] <= link["start_byte"] < link["end_byte"] <= second["end_byte"]
        assert body.encode()[link["start_byte"]:link["end_byte"]].decode() == link["quote"]
        assert "page" not in link


def test_ambiguous_quotes_and_unmatched_literals_are_counted_and_omitted():
    body = "Water rises. Water rises.\n\n12:34 The shore is flooded.\n"
    traces = []
    model = Discovery([fragment(1,
        concepts=[{"label": "Repetition", "quote": "Water rises."}],
        time_cues=[{"literal": "23:45", "quote": "12:34 The shore is flooded."}],
        passages=[{"quote": "12:34 The shore is flooded."}],
    )])
    fragments, _ = build_fragments(body, [{"start_byte": 0, "end_byte": len(body), "eligible": True}], model,
                                   lambda level, event, **values: traces.append((event, values)))
    entry, = fragments.values()
    assert "concepts" not in entry
    assert "time_cues" not in entry
    assert entry["passages"][0]["quote"] == "12:34 The shore is flooded."
    assert {row["check"]: row["count"] for event, row in traces if event == "FRAGMENT_EVIDENCE_OMITTED"} == {
        "concepts_quote": 1, "time_cues_literal": 1,
    }
    assert "Water rises" not in repr(traces)


@pytest.mark.parametrize("entries", [[], [fragment(2)], [fragment(True)], [fragment(1), fragment(1)]])
def test_discovery_requires_ordered_complete_window(entries):
    body = "One topic.\n\nAnother topic.\n"
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_fragments(body, [{"start_byte": 0, "end_byte": len(body), "eligible": True}], Discovery(entries))


def test_every_window_includes_its_final_candidate(monkeypatch):
    from memory_os.section_windows import SectionSource

    original = SectionSource.windows
    monkeypatch.setattr(SectionSource, "windows", lambda source: original(source, cap=20))
    body = "First explanation.\n\nSecond excerpt.\n\nFinal sentence.\n"
    model = Discovery([fragment(1)])
    fragments, _ = build_fragments(body, [{"start_byte": 0, "end_byte": len(body), "eligible": True}], model)
    assert len(model.requests) == len(fragments) == 3
    decoded_requests = [
        "".join(row["text"] for row in rows) for rows, _ in model.requests
    ]
    assert "".join(decoded_requests) == body
    assert decoded_requests[-1] == "Final sentence.\n"
    assert [entry["start_byte"] for entry in fragments.values()] == [0, 20, 37]
    assert [entry["end_byte"] for entry in fragments.values()] == [20, 37, len(body)]


def test_initial_credit_block_needs_corroborating_printed_byline_and_date():
    from memory_os.section_evidence import native_opening_credits

    text = "# Field notes\n\nA report by Mika Flint\n\n17 March 2043\n\nObservations."
    assert [(row["role"], row["value"]) for row in native_opening_credits(text)] == [
        ("author", "Mika Flint"), ("date", "17 March 2043")
    ]
    assert native_opening_credits(text.replace("A report by", "An observer heard from")) == []
    assert native_opening_credits(text.replace("17 March 2043", "They met on 17 March 2043.")) == []


def test_repeated_passage_can_select_an_exact_source_candidate_in_its_own_fragment():
    body = "Repeated fact.\n\nRepeated fact.\n\nLast paragraph."
    model = Discovery([
        fragment(1, passages=[{"candidate": 2, "quote": "Repeated fact."},
                              {"quote": "Repeated fact."}, {"candidate": 3, "quote": "Last paragraph."}]),
        fragment(3),
    ])
    fragments, _ = build_fragments(body, [{"start_byte": 0, "end_byte": len(body), "eligible": True}], model)
    first = next(iter(fragments.values()))
    assert len(first["passages"]) == 1
    assert first["passages"][0]["start_byte"] == body.rindex("Repeated fact.")


def test_identified_passage_keeps_adjacent_mechanism_without_crossing_paragraph():
    body = "First unrelated topic.\n\nÉclosion releases steam. Reading number 8 was repeated.\n\nLast unrelated topic."
    model = Discovery([fragment(1, passages=[{"candidate": 2, "quote": "Reading number 8 was repeated."}])])
    fragments, _ = build_fragments(body, [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}], model)
    evidence, = next(iter(fragments.values()))["passages"]
    assert evidence["quote"] == "Éclosion releases steam. Reading number 8 was repeated."
    assert body.encode()[evidence["start_byte"]:evidence["end_byte"]].decode() == evidence["quote"]


def test_soft_wrapped_time_cue_preserves_original_byte_range():
    from memory_os.text_guide import _Evidence, _local_annotations

    body = "Éva recorded rainfall in the early\nspring of that year.\n"
    literal = "early\nspring"
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}]
    rows = [fragment(1, time_cues=[{"literal": literal, "quote": body.strip()}])]
    fragments, _ = build_fragments(body, spans, Discovery(rows))
    index = _Evidence(body, spans, fragments)
    entry, = fragments.values()
    annotations = _local_annotations(1, entry, index, [], lambda _: None)
    [(kind, [ref])] = annotations["cues"]
    assert kind == "time"
    assert index.literal(ref) == literal
