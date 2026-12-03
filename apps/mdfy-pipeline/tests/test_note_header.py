"""SPEC-073: the note header that holds everything Enrich knows, with anchors; Contents is the anchor dictionary.

Offline: scripted answers on invented sources. The real-call acceptance is the Verifier's."""

import json
import re
from pathlib import Path

import pytest
import yaml

import compact_note_reader
import pdf_note_reader
import speech_note_reader
from earlier_notes import as_version_3
from header_fact_cases import FIXTURES, describe_pdf, describe_text, fact
from memory_os import facts as header_facts, header_items
from memory_os.notes import enrich_note, render_note, split_note
from memory_os.speech.guide_wire import read_note as read_speech_note
from memory_os.text_guide import publish_text
from reader_digest import digest
from request_pins import pins
from speech_golden_cases import CASES, FIXTURES as SPEECH_V5, V3
from speech_guide_harness import ROLE  # noqa: F401  (the harness registers its fixtures)
from test_speech_guide_v2 import PLAN, described, meeting, standard
from test_text_guide import _fixture, _simple

# --- the quoting rule (AC-1) ---------------------------------------------------------------------------------

TRICKY = ["1e3", "2E-5", "0o17", "0x1F", "+12", ".inf", ".NaN", "True", "null", "~", "2026-12-03", "1_000", "12:30"]


class Core12(yaml.SafeLoader):
    """A reader of YAML 1.2 core-schema scalars: a plain scalar that is a null, a boolean, an integer or a float
    there comes back as a marker, never as the string (the host's parser reads a header this way)."""


Core12.yaml_implicit_resolvers = {}
for _tag, _pattern, _first in [
    ("tag:yaml.org,2002:null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
    ("tag:yaml.org,2002:bool", r"true|True|TRUE|false|False|FALSE", list("tTfF")),
    ("tag:yaml.org,2002:int", r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+", list("-+0123456789")),
    ("tag:yaml.org,2002:float", r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)",
     list("-+0123456789.")),
]:
    Core12.add_implicit_resolver(_tag, re.compile(f"^(?:{_pattern})$"), _first)


def _core_value(loader, node):
    """What the YAML 1.2 core schema makes of a plain scalar that is not a string."""
    raw, tag = node.value, node.tag.rsplit(":", 1)[1]
    if tag == "null":
        return None
    if tag == "bool":
        return raw.lower() == "true"
    if tag == "int":
        return int(raw[2:], 8) if raw.startswith("0o") else int(raw, 16) if raw.startswith("0x") else int(raw)
    return float(raw.replace(".inf", "inf").replace(".Inf", "inf").replace(".INF", "inf").replace(".nan", "nan"))


for _tag in ("null", "bool", "int", "float"):
    Core12.add_constructor(f"tag:yaml.org,2002:{_tag}", _core_value)


def read_both(markdown):
    """The header as PyYAML (YAML 1.1) and as a YAML 1.2 core-schema reader read it."""
    head = markdown[4:].split("\n---\n\n", 1)[0]
    return yaml.safe_load(head), yaml.load(head, Loader=Core12)


def test_the_core_schema_stand_in_reads_a_plain_number_as_a_number_and_a_quoted_one_as_a_string():
    assert yaml.load("a: 1e3\nb: '1e3'\nc: 12\n", Loader=Core12) == {"a": 1000.0, "b": "1e3", "c": 12}
    assert yaml.safe_load("a: 1e3\n") == {"a": "1e3"}  # PyYAML alone leaves it plain: the latent defect


def check_alike(markdown, expected_strings):
    one, two = read_both(markdown)
    assert one == two, "the two parsers read different values"
    found = {value for node in (one,) for value in walk(node)}
    assert set(expected_strings) <= found
    assert all(type(value) is str for value in walk(one) if not isinstance(value, (int, float, bool, type(None))))


def walk(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)
    else:
        yield node


def test_the_compact_writer_quotes_every_string_both_parsers_could_read_as_something_else():
    body = "Source text stays here."
    spans, fragments, evidence = _fixture(body)
    ref = evidence(body)
    data = _simple(ref, "Topic")
    data["synthesis"]["overview"] = [{"statement": "1e3", "evidence": [ref]}]
    data["synthesis"]["outcomes"] = [{"kind": "action", "statement": "Do it", "evidence": [ref],
                                      "due": {"value": "12:30", "evidence": [ref]}}]
    catalog = {"doc_type": "note", "topic": "T", "summary": "S", "tags": TRICKY, "people": TRICKY,
               "enriched_by": "fixture"}
    fields, marked = publish_text(body, spans, fragments, {}, data | catalog, None)
    # Fact values and dates ride on the same dumper: one fact per tricky string.
    fields = {**fields, "facts": [{"id": f"k{n}", "kind": "quantity", "topic": "t1", "statement": "s", "amount": value,
                                   "anchors": ["mdfy-v3-1-f1"]} for n, value in enumerate(TRICKY, 1)],
              "dates": [{"id": "d1", "date": "2026-12-03", "items": ["k1"], "anchors": ["mdfy-v3-1-f1"]}]}
    fields = {key: fields[key] for key in ("doc_type", "topic", "summary", "tags", "people", "enriched_by",
                                           "summary_points", "topics", "facts", "outcomes", "dates",
                                           "section_map_version", "evidence_version", "unmarked_body_sha256")}
    note = enrich_note(render_note(body, "0" * 64, len(body), "utf8", kind="text"), fields, marked_body=marked)
    check_alike(note, TRICKY)
    one, _ = read_both(note)
    assert one["tags"] == TRICKY and one["people"] == TRICKY and one["summary_points"][0]["statement"] == "1e3"
    assert [item["amount"] for item in one["facts"]] == TRICKY and one["outcomes"][0]["due"] == "12:30"
    assert one["dates"][0]["date"] == "2026-12-03"
    # The same bytes read with the offline reader of the note (it refuses what the index does not bind, so only the
    # header's strings are compared here).
    assert note.count("\n---\n") == 1 and note.split("\n---\n\n")[0].count("\n---") == 0


def test_the_speech_writer_quotes_the_same_strings_and_the_base_header_is_unchanged(monkeypatch):
    segments = meeting()
    events = []

    def final(rows):
        answer = standard(rows, segments, brief=[("1e3", [2], None)],
                          outcomes=[("action", "Build the pier", [2], {"actor": ("harbor", [3])})])
        return {**answer, "tags": TRICKY[:12], "people": TRICKY}

    state, reason, markdown, fake, wire, events = described(monkeypatch, segments, PLAN, final)
    assert (state, reason) == ("done", "described")
    check_alike(markdown, TRICKY)
    one, _ = read_both(markdown)
    assert one["tags"] == TRICKY[:12] and one["people"] == TRICKY
    assert one["summary_points"][0]["statement"] == "1e3" and one["outcomes"][0]["actor"] == "harbor"
    written = next(facts for event, facts in events if event == "NOTE_HEADER_WRITTEN")
    assert written["quoted"] >= 2 and (written["family"], written["version"]) == ("speech", 5)
    # The base header is rendered by the earlier dump, byte for byte: it is a prefix of the enriched header.
    base_head = wire[4:].split("\n---\n\n", 1)[0]
    assert markdown[4:].startswith(base_head + "\n")
    assert read_speech_note(markdown).version == 5
    assert speech_note_reader.read_speech_note(markdown.encode())["guide_version"] == 5


def test_the_pdf_writer_quotes_a_fact_value_that_reads_as_a_number(tmp_path, monkeypatch):
    lines = ["The ratio is 1e3 today.", "The date is 2026-12-03."]
    facts = [fact("quantity", "The ratio", ["The ratio is 1e3 today."], amount="1e3")]
    result, events, _ = describe_pdf(tmp_path, monkeypatch, lines=lines, facts=facts, credits=[], keyword="ratio")
    assert result.outcome == "done", result
    markdown = result.note["markdown"]
    check_alike(markdown, ["1e3"])
    one, _ = read_both(markdown)
    assert one["facts"][0]["amount"]["value"] == "1e3" and one["fact_version"] == 2
    assert pdf_note_reader.read_note(markdown)["header"]["facts"][0]["amount"]["value"] == "1e3"
    written = next(facts for event, facts in events if event == "NOTE_HEADER_WRITTEN")
    assert written["family"] == "pdf" and written["version"] == 2 and written["quoted"] >= 1


GOLDENS = [FIXTURES / "text_v6" / "facts.md", FIXTURES / "pdf_facts_v2" / "facts.md",
           *sorted(SPEECH_V5.glob("*.md"))]


@pytest.mark.parametrize("path", GOLDENS, ids=lambda path: f"{path.parent.name}/{path.name}")
def test_a_new_golden_is_one_header_both_parsers_read_alike_with_flat_keys_and_no_bare_fence(path):
    markdown = path.read_text(encoding="utf-8")
    head = markdown[4:].split("\n---\n\n", 1)[0]
    assert markdown.startswith("---\n") and not any(line in ("---", "...") for line in head.split("\n"))
    one, two = read_both(markdown)
    assert one == two
    for key in ("doc_type", "topic", "summary"):
        assert key not in one or isinstance(one[key], str)
    for key in ("tags", "people", "organizations", "places"):
        assert all(type(value) is str for value in one.get(key, []))


# --- the header and the log (AC-2, AC-3, AC-12) --------------------------------------------------------------

def test_the_text_header_counts_equal_the_log_and_the_facts_event(tmp_path, monkeypatch):
    result, events, _ = describe_text(tmp_path, monkeypatch)
    header = result.note["header"]
    written = next(facts for block, facts in events if block == "NOTE_HEADER_WRITTEN")
    assert (written["family"], written["version"]) == ("compact", 6)
    assert [written[key] for key in ("summary_points", "topics", "facts", "outcomes", "dates")] == [
        len(header.get(key, [])) for key in ("summary_points", "topics", "facts", "outcomes", "dates")] == [1, 2, 15, 0, 5]
    assert written["facts_identity"] == sum(item["kind"] == "identity" for item in header["facts"]) == 6
    published = next(facts for block, facts in events if block == "HEADER_FACTS_PUBLISHED")
    assert written["facts"] - written["facts_identity"] == published["facts"]
    assert written["facts_identity"] == published["identity_rows"]
    verified = next(facts for block, facts in events if block == "TEXT_GUIDE_VERIFIED")
    assert (verified["overview"], verified["chapters"], verified["outcomes"]) == (
        written["summary_points"], written["topics"], written["outcomes"])
    assert written["anchors"] == len(header_items.cited(header)) and written["header_bytes"] > 0
    packaged = next(facts for block, facts in events if block == "TEXT_NOTE_PACKAGED")
    assert 1 <= packaged["summary_line"] <= 20 and "guide_heading_line" not in packaged
    markdown = result.note["markdown"]
    assert written["header_lines"] == markdown[:markdown.index("\n---\n\n") + 5].count("\n")


def test_every_header_item_names_anchors_in_the_body_and_dates_come_from_the_items():
    markdown = (FIXTURES / "text_v6" / "facts.md").read_text(encoding="utf-8")
    note = compact_note_reader.read_note(markdown)
    header = note["header"]
    body_anchors = set(re.findall(r'<a id="(mdfy-v3-0-f[0-9]+)"></a>', markdown))
    cited = [anchor for key in header_items.ITEM_KEYS for item in header.get(key, []) for anchor in item["anchors"]]
    assert cited and set(cited) <= body_anchors
    carried = {item["id"]: item for item in header["facts"]}
    for date in header["dates"]:
        for ident in date["items"]:
            assert date["date"] in {carried[ident].get(name) for name in ("date", "period")}
    # Every dated item of the header is named by a date record.
    named = {ident for date in header["dates"] for ident in date["items"]}
    assert named == {item["id"] for item in header["facts"] if "date" in item or "period" in item}


def test_the_source_keeps_its_own_brief_heading_and_the_guide_holds_only_contents():
    body = "## Brief\n\nOwn words about the harbor.\n"
    spans, fragments, evidence = _fixture(body)
    fields, marked = publish_text(body, spans, fragments, {}, _simple(evidence("Own words about the harbor.")), None)
    note = enrich_note(render_note(body, "0" * 64, len(body), "utf8", kind="text"), fields, marked_body=marked)
    guide = marked.split("-guide-->", 1)[1].split("-guide-end-->", 1)[0]
    assert "## Brief" not in guide and guide.startswith("\n\n## Contents\n\n")
    assert marked.count("## Brief") == 1  # the source's own, inside its fragment
    assert compact_note_reader.read_note(note)["source"] == body.encode()


@pytest.mark.parametrize("name", sorted(CASES))
def test_a_speech_note_keeps_its_time_contents_and_transcript_byte_for_byte(name):
    def tail(path):
        # From the Time Contents through the transcript and the timeline rows (the index records after them
        # follow the header's order now).
        text = path.read_text(encoding="utf-8")
        rows = re.findall(r"(?m)^s[0-9]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+$", text)
        return text[text.index("## Time Contents"):text.index("<!-- mdfy-speech-timeline-v1")], rows

    assert tail(SPEECH_V5 / f"{name}.md") == tail(V3 / f"{name}.md")
    # The base keys at the head of the header are rendered as before, byte for byte.
    head = lambda path: path.read_text(encoding="utf-8").split("speech_guide_version")[0]  # noqa: E731
    assert head(SPEECH_V5 / f"{name}.md") == head(V3 / f"{name}.md")


# --- the caps (AC-7), at the level the header items are taken from the chosen rows ------------------------------

def test_sixty_content_facts_over_eight_topics_keep_forty_eight_and_every_topic_its_first():
    from collections import Counter

    def row(topic, n):
        return {"kind": "event", "statement": f"S{topic}-{n}", "values": {"date": f"d{topic}-{n}"},
                "evidence": {"statement": [{"start_byte": topic * 100 + n, "end_byte": topic * 100 + n + 1}],
                             "date": [{"start_byte": topic * 100 + n, "end_byte": topic * 100 + n + 1}]}}

    sizes = [8, 8, 8, 8, 8, 8, 6, 6]
    counts = Counter()
    kept = header_facts.choose([[row(t, n) for n in range(size)] for t, size in enumerate(sizes)], 48, counts)
    assert sum(sizes) == 60 and sum(map(len, kept)) == 48 and counts["facts_trimmed"] == 12
    assert all(rows for rows in kept) and all(rows[0]["statement"].endswith("-0") for rows in kept)


def test_ten_distinct_authors_publish_eight_and_count_the_rest():
    counts = Counter = __import__("collections").Counter()
    facts = []
    for n in range(10):
        quote = f"By Author {n}"
        record = {"start_byte": n * 20, "end_byte": n * 20 + len(quote), "quote": quote, "source": "native", "page": 1}
        facts.append({"id": f"s.k{n}", "kind": "identity", "statement": "", "evidence": [record],
                      "author": {"value": f"Author {n}", "evidence": [record]}})
    rows = header_facts.identity_rows({}, facts, counts)
    assert len(rows) == 8 and counts["identity_dropped"] == 2


# --- the model requests do not change (AC-8) ----------------------------------------------------------------------

def test_every_prompt_schema_and_limit_that_shapes_a_request_is_byte_for_byte_the_base_one():
    expected = json.loads((FIXTURES / "request_pins.json").read_text(encoding="utf-8"))
    assert pins() == expected and len(expected) > 100


# --- earlier notes read as before (AC-9) ----------------------------------------------------------------------------

def test_every_earlier_note_reads_exactly_as_the_base_build_read_it():
    expected = json.loads((FIXTURES / "earlier_results.json").read_text(encoding="utf-8"))
    root = FIXTURES.parent
    server = FIXTURES.parents[2] / "server" / "src" / "fixtures"
    got = {}
    for key in expected:
        name, _, how = key.partition("#")
        path = server / name.removeprefix("server/") if name.startswith("server/") else root / name
        data = path.read_bytes()
        if how == "reader":
            got[key] = digest(speech_note_reader.read_speech_note(data))
        elif how == "wire":
            got[key] = digest(read_speech_note(data.decode()))
        elif name.startswith("fixtures/pdf"):
            got[key] = digest(pdf_note_reader.read_note(data))
        else:
            got[key] = digest(compact_note_reader.read_note(data))
    assert got == expected and len(expected) == 51


def test_a_version_3_compact_note_and_the_earlier_families_are_read_by_the_new_reader():
    earlier = FIXTURES / "earlier_v4"
    assert {path.stem for path in earlier.glob("*.md")} >= {"text_plain", "text_v3", "text_facts", "direct", "docx",
                                                            "image", "pptx", "xlsx", "csv", "html", "epub"}
    versions = {path.stem: compact_note_reader.read_note(path.read_bytes())["header"]["section_map_version"]
                for path in earlier.glob("*.md")}
    assert versions["text_v3"] == 3 and {v for name, v in versions.items() if name != "text_v3"} == {4}


def test_a_kept_speech_note_of_an_earlier_version_is_rebuilt_from_a_new_one():
    note = (SPEECH_V5 / "brief_typed.md").read_text(encoding="utf-8")
    earlier = as_version_3(note)
    assert read_speech_note(earlier).version == 3 and "## Brief" in earlier
    assert speech_note_reader.read_speech_note(earlier.encode())["guide_version"] == 3
    assert split_note(earlier)[0]["speech_guide_version"] == 3
