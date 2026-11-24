"""SPEC-015 AC-1, AC-5 and AC-6 on generated fictional fixtures: structure, refusals, hostile packages."""

import hashlib
import json

import pytest
import yaml

from docx_support import fixtures, read, run_scenario, split

AUTHOR_VALUES = ("Invented Author", "Invented Editor", "Invented Reviewer")


def expectations():
    target, _, _ = fixtures()
    return json.loads((target / "expectations.json").read_text())


def test_structure_body_equals_the_hand_written_expectation():
    target, _, _ = fixtures()
    result = read("structure.docx")
    assert result.outcome == "done" and result.reason is None
    header, body = split(result.markdown)
    assert body == (target / "structure.expected.md").read_text(encoding="utf-8")
    assert body.endswith("\n") and not body.endswith("\n\n") and "\r" not in body


def test_structure_header_census_and_properties():
    target, _, _ = fixtures()
    expected = json.loads((target / "structure.expected.json").read_text())
    header_text, _ = split(read("structure.docx").markdown)
    header = yaml.safe_load(header_text)
    assert list(header)[:5] == ["kind", "media_type", "sha256", "size_bytes", "converter"]
    assert header["kind"] == "docx"
    assert header["media_type"].endswith("wordprocessingml.document")
    assert header["converter"] == "mammoth 1.13.0; mdfy-docx 2"
    assert header["docx_properties"] == expected["docx_properties"]
    assert header["docx_census"] == expected["docx_census"]
    assert "picture_readings" not in header
    # The Kazakh title stays readable on one line, and no author or editor value is stored.
    assert "title: Бақ шаруашылығының жылдық есебі\n" in header_text
    note = read("structure.docx").markdown
    assert not any(value in note for value in AUTHOR_VALUES)


def test_structure_spans_cover_the_body_on_utf8_boundaries():
    result = read("structure.docx")
    _, body = split(result.markdown)
    raw = body.encode("utf-8")
    spans = result.spans
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(raw)
    for before, after in zip(spans, spans[1:]):
        assert before["end_byte"] == after["start_byte"] and before["eligible"] != after["eligible"]
    for span in spans:
        raw[span["start_byte"]:span["end_byte"]].decode("utf-8")
    assert result.provenance["note_sha256"] == hashlib.sha256(result.markdown.encode()).hexdigest()


def test_two_processes_give_the_same_markdown():
    target, _, _ = fixtures()
    digests = set()
    for _ in range(2):
        code, output, _ = run_scenario(target / "structure.docx")
        assert code == 0 and output["outcome"] == "done"
        digests.add(hashlib.sha256(output["markdown"].encode()).hexdigest())
    assert len(digests) == 1


@pytest.mark.parametrize("number", range(14))
def test_each_admission_rule_gives_its_stable_reason(number):
    case = expectations()["refusals"][number]
    result = read(case["file"])
    assert (result.outcome, result.reason, result.check) == (case["outcome"], case["reason"], case["check"])
    assert result.markdown is None and result.reason != "unexpected_error"


@pytest.mark.parametrize("number", [1, 2, 3, 4, 6, 8, 9, 10])
def test_hostile_packages_are_refused_and_nothing_outside_the_file_is_read(number):
    target, listener, _ = fixtures()
    case = expectations()["hostile"][number - 1]
    result = read(case["file"])
    assert (result.outcome, result.reason, result.check) == (case["outcome"], case["reason"], case["check"])
    assert result.markdown is None and listener.connections == 0
    assert "SENTINEL-CONTENT-INVENTED" not in json.dumps(result.to_json())


def test_nested_tables_at_depth_100_convert_and_external_references_are_not_followed():
    _, listener, _ = fixtures()
    deep = read("hostile-07-tables-depth-100.docx")
    assert deep.outcome == "done" and "deep" in deep.markdown
    external = read("hostile-11-external-references.docx")
    assert external.outcome == "done"
    header, body = split(external.markdown)
    census = yaml.safe_load(header)["docx_census"]
    assert census["pictures_remote"] == 1 and census["external_relationships"] == 3
    # The link is kept as written and never opened; the linked picture and the template are only counted.
    assert body == f"[Remote link]({listener.url}/link)\n" and "picture.png" not in external.markdown
    assert listener.connections == 0


def test_worst_case_package_converts_within_the_limits():
    import os
    if not os.environ.get("DOCX_WORST_CASE"):
        pytest.skip("set DOCX_WORST_CASE=1: about 18 s and 0.9 GB")
    assert read("hostile-05-worst-case-24mib.docx").outcome == "done"


def test_pictures_without_a_page_role_are_placed_and_unread():
    result = read("pictures.docx")
    assert result.outcome == "done"
    assert [p["reason"] for p in result.pictures] == ["model_not_configured"] * 5
    header, body = split(result.markdown)
    census = yaml.safe_load(header)["docx_census"]
    assert (census["pictures"], census["pictures_read"], census["pictures_unread"]) == (5, 0, 5)
    assert (census["pictures_remote"], census["pictures_missing"]) == (2, 1)
    assert body.count("[Picture 1: Invented chart of orchard yields]") == 2
    assert "Picture 6" not in body and "model reading" not in body
    assert [s["eligible"] for s in result.spans][:3] == [True, False, True]


def test_pictures_only_without_a_role_fails_and_empty_documents_are_unsupported():
    only = read("pictures-only.docx")
    assert (only.outcome, only.reason) == ("failed", "visual_unread")
    empty = read("no-content.docx")
    assert (empty.outcome, empty.reason) == ("unsupported", "empty_source")
