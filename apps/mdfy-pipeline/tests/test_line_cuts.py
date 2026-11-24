"""SPEC-018: a long paragraph of native text is cut at line boundaries that change nothing it renders."""

import json
import os
import random
import subprocess
import sys
import time

import pytest
from markdown_it import MarkdownIt

import line_text_fixtures as fixtures
from memory_os import section_windows
from memory_os.section_windows import SectionMapError, SectionSource, _thin, split_window
from memory_os.text_fragments import build_fragments
from test_text_fragments import fragment

MD = MarkdownIt("commonmark").enable("table")


def source(body, prefix=""):
    raw = (prefix + body).encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    if prefix:
        spans = [{"start_byte": 0, "end_byte": len(prefix.encode()), "eligible": False},
                 {"start_byte": len(prefix.encode()), "end_byte": len(raw), "eligible": True}]
    return SectionSource(prefix + body, spans, paginated=False)


def windows(body, cap=None):
    src = source(body)
    return src, list(src.windows() if cap is None else src.windows(cap=cap))


def line_starts(body):
    starts = [0]
    for line in body.split("\n")[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    return starts


@pytest.fixture(scope="module")
def files():
    return fixtures.generate(20261123)


def test_the_generator_is_deterministic_and_keeps_the_stated_shapes(files):
    again = fixtures.generate(20261123)
    assert again == files and fixtures.generate(1)["chat"] != files["chat"]
    chat = files["chat"]
    lines = chat.splitlines()
    assert 3_900 <= len(lines) <= 4_100 and 300_100 <= len(chat) <= 305_000 and "\n\n" not in chat
    assert max(map(len, lines)) < 300
    assert len(files["log"]) > 120_000 and len(files["table"]) > 120_000
    assert files["edge"].index("\n\n") + 1 == 60_000 and len(files["long-line"].splitlines()[2]) == 70_000
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,!?-'")
    for line in lines[:200]:
        assert set(line.split(": ", 1)[1]) <= allowed


@pytest.mark.parametrize("name", ["chat", "log", "table"])
def test_a_long_line_text_is_cut_at_line_starts_into_windows_that_tile_the_stream(files, name):
    body = files[name]
    src, parts = windows(body)
    assert parts[0].start == 0 and parts[-1].end == len(body)
    assert all(a.end == b.start for a, b in zip(parts, parts[1:]))
    assert all(p.end - p.start <= 60_000 and len(p.positions) <= 48 for p in parts)
    starts = set(line_starts(body))
    assert all(position in starts for p in parts for position in p.positions)
    (paragraph,) = src.paragraph_lines
    assert paragraph["line_cuts"] == paragraph["lines"] - 1
    # a window holds its whole 60,000 characters: the dense-window cap does not shorten it
    assert all(p.end - p.start > 58_000 for p in parts[:-1])
    assert set(src.line_candidates) <= starts


def test_the_chat_gives_six_windows_and_the_expected_candidates(files):
    src, parts = windows(files["chat"])
    assert len(parts) == 6
    (paragraph,) = src.paragraph_lines
    assert 194 <= paragraph["line_candidates"] <= 244
    assert paragraph["stream_start"] == 0 and paragraph["characters"] == len(files["chat"])
    assert {p for part in parts for p in part.positions} - {0} == set(src.line_candidates)


def test_the_edge_and_boundary_shapes(files):
    src, parts = windows(files["edge"])
    assert len(parts) == 2 and src.paragraph_lines[0]["characters"] == 60_001
    assert parts[1].start in src.line_candidates
    src, parts = windows(files["boundary"])
    # the next block starts exactly 60,000 away: not a long block, the cutter works as before
    assert src.paragraph_lines == [] and src.line_candidates == frozenset()
    assert [(p.start, p.end, p.positions) for p in parts] == [(0, 60_000, (0,)), (60_000, len(files["boundary"]), (60_000,))]


@pytest.mark.parametrize("name, cause, block", [
    ("long-line", "long_line", "paragraph"), ("uncuttable", "no_neutral_cut", "paragraph"),
    ("protected-fence", "protected_block", "fence"), ("protected-list", "protected_block", "bullet_list"),
    ("protected-quote", "protected_block", "blockquote"), ("protected-table", "protected_block", "table"),
    ("protected-html", "protected_block", "html_block"),
])
def test_a_text_with_no_cut_fails_with_its_cause(files, name, cause, block):
    src = source(files[name])
    with pytest.raises(SectionMapError, match="section_map_limit") as raised:
        list(src.windows())
    uncut = raised.value.uncut
    assert (uncut["cause"], uncut["block_type"], uncut["cap"]) == (cause, block, 60_000)
    assert ("longest_line" in uncut) == (cause == "long_line")
    if cause == "long_line":
        assert uncut["longest_line"] == 70_000 and uncut["stream_start"] == 83


def head_tail_holds(paragraph, cut):
    """The literal test: the head and the tail rendered alone are the whole, apart from the kind of break."""
    return (MD.render(paragraph[:cut]) + MD.render(paragraph[cut:])).replace("</p>\n<p>", "\n") == MD.render(paragraph)


def test_no_cut_falls_where_the_paragraph_would_read_differently(monkeypatch):
    # every neutral cut becomes a candidate, so the candidates are exactly the neutral cuts
    monkeypatch.setattr(section_windows, "TEXT_DENSE_WINDOW_CANDIDATES", 10 ** 9)
    rng = random.Random(5)
    lines = [fixtures.chat_line(rng, n, 60) for n in range(200)]
    special = {20: lines[20][:40] + " `code starts here", 21: "middle of the code", 22: "code ends` and after",
               50: lines[50][:40] + " *emphasis begins", 51: "emphasis ends* and after",
               80: "    " + lines[80], 100: "[label]: /target", 120: "2. item", 140: "<span>"}
    for number, value in special.items():
        lines[number] = value
    body = "\n".join(lines) + "\n"
    starts = line_starts(body)
    _, parts = windows(body, cap=3_000)
    found = {position for part in parts for position in part.positions}
    blocked = {21, 22, 51, 80, 100, 120, 140}
    assert found == {starts[n] for n in range(len(lines)) if n not in blocked}
    for position in found - {0}:
        assert head_tail_holds(body, position), position


def candidates(body, cap=60):
    monkey = section_windows.TEXT_DENSE_WINDOW_CANDIDATES
    section_windows.TEXT_DENSE_WINDOW_CANDIDATES = 10 ** 9
    try:
        _, parts = windows(body, cap=cap)
    finally:
        section_windows.TEXT_DENSE_WINDOW_CANDIDATES = monkey
    starts = line_starts(body)
    return sorted(starts.index(p) for part in parts for p in part.positions if p in starts and p)


@pytest.mark.parametrize("body, expected", [
    # no inline construct: every line start but the first
    ("alpha one\nbeta two\ngamma three\ndelta four\nepsilon five\nzeta six\n", [1, 2, 3, 4, 5]),
    # a link, an image, a code span, an inline tag and an emphasis across lines
    ("alpha [one\ntwo](/x) beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    ("alpha ![one\ntwo](/x.png) beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    ("alpha `one\ntwo` beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    ("alpha <span\nclass=\"x\"> beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    ("alpha *one\ntwo* beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    # an unmatched marker contains nothing
    ("alpha *one\ntwo beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [1, 2, 3, 4, 5]),
    # a backslash break is not made by the line-break rule; two trailing spaces are
    ("alpha one\\\nbeta two\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 3, 4, 5]),
    ("alpha one  \nbeta two\ngamma three\ndelta four\nepsilon five\nzeta six\n", [1, 2, 3, 4, 5]),
    # a reference link across a line break uses the document's own definitions
    # (line 2 is the block start of the paragraph; the break inside the link is not a cut)
    ("[a b]: /u\n\nalpha [a\nb] beta\ngamma three\ndelta four\nepsilon five\nzeta six\n", [2, 4, 5, 6, 7]),
])
def test_neutral_cuts_by_inline_construct(body, expected):
    assert candidates(body) == expected


def test_thinning_keeps_candidates_apart_and_falls_back_to_the_last_cut():
    cuts = list(range(100, 5_000, 100))
    assert _thin(cuts, 0, 5_000, 3_000, 1_250) == [1_300, 2_600, 3_900]
    # no cut at least `gap` away but one nearer, and more than a window remains: the last cut within the window
    assert _thin([500, 900], 0, 9_000, 1_250, 1_250) == [900]
    # nothing remains to be cut
    assert _thin([500, 900], 0, 1_200, 1_250, 1_250) == []
    assert _thin([], 0, 9_000, 1_250, 1_250) == []


def test_a_text_with_no_long_block_has_no_line_candidates():
    body = ("Карта и берег. " * 100 + "\n\n") * 40
    src, parts = windows(body)
    assert src.paragraph_lines == [] and src.line_candidates == frozenset()
    assert all(part.positions[0] == part.start for part in parts)


def test_the_cut_follows_a_local_prefix_of_the_stream():
    rng = random.Random(3)
    native = "\n".join(fixtures.chat_line(rng, n, 80) for n in range(40)) + "\n"
    src = source(native, prefix="---\nprivate: LOCAL\n---\n\n")
    parts = list(src.windows(cap=1_000))
    assert src.stream == native and all(p == 0 or src.stream[p - 1] == "\n" for part in parts for p in part.positions)
    assert len(parts) > 2 and parts[-1].end == len(native) and src.line_candidates


def test_cutting_is_linear_and_fast():
    started = time.perf_counter()
    chat = fixtures.chat(random.Random(11))
    list(source(chat).windows())
    small = time.perf_counter() - started
    big = fixtures.chat(random.Random(12), 1_500_000)
    started = time.perf_counter()
    list(source(big).windows())
    large = time.perf_counter() - started
    assert small < 2 and large < 10, (small, large)


# ---- the description: events, requests, fragments ----------------------------------------------------------

class Scripted:
    """A stand-in text model: a valid one-fragment answer, an invalid one for the requests in `bad`."""

    def __init__(self, bad=()):
        self.bad, self.calls, self.requests = set(bad), 0, []

    def _ask(self, prompt, user, schema, **coverage):
        self.calls += 1
        self.requests.append(([json.loads(line) for line in user.splitlines()], coverage))
        return {"fragments": []} if self.calls in self.bad else {"fragments": [fragment(1)]}


def describe(body, model):
    events = []
    result = build_fragments(body, [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}], model,
                             lambda importance, block, /, **facts: events.append((importance, block, facts)))
    return result, events


def test_the_chat_is_described_in_six_windows_with_fragments_at_line_starts(files):
    body = files["chat"]
    model = Scripted()
    (fragments, _), events = describe(body, model)
    assert len(model.requests) == 6 and len(fragments) == 6
    raw, entries = body.encode(), list(fragments.values())
    assert entries[0]["start_byte"] == 0 and entries[-1]["end_byte"] == len(raw)
    assert all(a["end_byte"] == b["start_byte"] and raw[b["start_byte"] - 1:b["start_byte"]] == b"\n"
               for a, b in zip(entries, entries[1:]))
    blocks = [block for _, block, _ in events]
    assert blocks.count("SECTION_PARAGRAPH_LINES") == 1 and "SECTION_WINDOW_UNCUT" not in blocks
    assert blocks.index("SECTION_PARAGRAPH_LINES") < blocks.index("SECTION_WINDOW_PREPARED")
    (_, _, lines), = [event for event in events if event[1] == "SECTION_PARAGRAPH_LINES"]
    assert set(lines) == {"phase", "stream_start", "characters", "lines", "line_cuts", "line_candidates"}
    assert lines["line_cuts"] == lines["lines"] - 1 and 194 <= lines["line_candidates"] <= 244
    prepared = [facts for _, block, facts in events if block == "SECTION_WINDOW_PREPARED"]
    assert len(prepared) == 6 and all(row["line_candidates"] >= 1 for row in prepared)
    assert all(row["line_candidates"] <= row["candidates"] for row in prepared)
    assert all(imp == 8 for imp, block, _ in events if block in ("SECTION_PARAGRAPH_LINES", "SECTION_WINDOW_PREPARED"))


def test_a_rejected_window_splits_at_a_line_candidate(files):
    body = files["chat"]
    model = Scripted(bad=(3, 4))
    (fragments, _), events = describe(body, model)
    assert len(model.requests) == 9 and len(fragments) == 7
    raw = body.encode()
    assert all(raw[entry["start_byte"] - 1:entry["start_byte"]] == b"\n" for entry in list(fragments.values())[1:])
    split = [facts for _, block, facts in events if block == "SECTION_WINDOW_SPLIT"]
    assert [row["window"] for row in split] == [3]
    rows = [facts for _, block, facts in events if block == "SECTION_WINDOW_PREPARED" and facts["window"] == 3]
    part_rows = [row for row in rows if "part" in row]
    assert [row["part"] for row in part_rows] == [1, 2] and len(rows) == 3
    src, windows_ = windows(body)
    first, second = split_window(windows_[2], len(windows_[2].positions) // 2)
    assert second.start in src.line_candidates and body[second.start - 1] == "\n"
    # every position of a chat window is a line candidate, so each part reports its own positions
    assert [row["line_candidates"] for row in part_rows] == [len(first.positions), len(second.positions)]


@pytest.mark.parametrize("name, cause", [("long-line", "long_line"), ("uncuttable", "no_neutral_cut"),
                                         ("protected-fence", "protected_block")])
def test_a_text_that_cannot_be_cut_fails_before_any_request(files, name, cause):
    model = Scripted()
    events = []
    with pytest.raises(SectionMapError, match="section_map_limit"):
        build_fragments(files[name], [{"start_byte": 0, "end_byte": len(files[name].encode()), "eligible": True}],
                        model, lambda importance, block, /, **facts: events.append((importance, block, facts)))
    assert model.requests == []
    blocks = [block for _, block, _ in events]
    assert "SECTION_WINDOW_PREPARED" not in blocks and blocks[-1] == "SECTION_WINDOW_UNCUT"
    assert events[-1][0] == 8 and events[-1][2]["cause"] == cause and events[-1][2]["phase"] == "discovery"
    assert blocks.count("SECTION_PARAGRAPH_LINES") == (0 if cause == "protected_block" else 1)
    # no other key: the host's allowlist drops an event with an unknown one
    assert set(events[-1][2]) <= {"phase", "stream_start", "cap", "cause", "block_type", "longest_line"}
    assert text_free(events)


def text_free(events):
    return all(isinstance(value, (int, str)) and len(str(value)) < 40 for _, _, facts in events for value in facts.values())


def test_a_text_without_a_long_block_logs_no_new_key():
    body = "\n\n".join("Para %d of the fictional notes." % n for n in range(30)) + "\n"
    (_, _), events = describe(body, Scripted())
    assert {block for _, block, _ in events} == {"SECTION_WINDOW_PREPARED", "SECTION_WINDOW_VALIDATED"}
    assert all("line_candidates" not in facts for _, _, facts in events)


# ---- a text with no long block is unchanged against the reference copy -----------------------------------------

LISTING = """
import json, sys
from memory_os.section_windows import SectionSource
out = []
for body, prefix in json.load(sys.stdin):
    raw = (prefix + body).encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    if prefix:
        cut = len(prefix.encode())
        spans = [{"start_byte": 0, "end_byte": cut, "eligible": False}, {"start_byte": cut, "end_byte": len(raw), "eligible": True}]
    out.append([[w.start, w.end, list(w.positions)] for w in SectionSource(prefix + body, spans, paginated=False).windows()])
print(json.dumps(out))
"""


def listing(src_path, texts):
    environment = {**os.environ, "PYTHONPATH": src_path, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run([sys.executable, "-B", "-c", LISTING], input=json.dumps(texts), capture_output=True,
                          text=True, env=environment, check=True)
    return json.loads(done.stdout)


def window_texts(files):
    """The texts without a long block whose window cuts are frozen: the fixtures of the other scenarios."""
    import semantic_text_fixtures
    import text_watch_fixtures
    texts = [(files["boundary"], "")]
    for raw, body, native in text_watch_fixtures.sources().values():
        texts.append((native, body[:len(body) - len(native)]))
    texts += [(case.body, case.front) for case in semantic_text_fixtures.CASES]
    texts += [("\n\n".join(f"Paragraph {n} " + "word " * (n % 40) for n in range(900)) + "\n", ""),
              ("# Title\n\n" + "line of a prose paragraph\n" * 1_000 + "\n\nEnd.\n", "")]
    return texts


FROZEN = os.path.join(os.path.dirname(__file__), "fixtures", "line_cut_windows.json")
THIS_TREE = os.path.dirname(section_windows.__file__).rsplit("/memory_os", 1)[0]


def test_texts_without_a_long_block_have_the_frozen_windows(files):
    """The cut positions (start, end, candidate positions; no prompts) of a text with no long block are the
    ones a build from before SPEC-018 gave. Regenerate the fixture, from a copy of `src/` taken before the
    change under test or from this tree, with
    `uv run --locked python scenarios/regenerate_line_cut_windows.py [SRC_PATH]`."""
    with open(FROZEN) as stream:
        frozen = json.load(stream)
    assert frozen["texts"] == len(window_texts(files))
    assert listing(THIS_TREE, window_texts(files)) == frozen["windows"]


def test_the_uncut_event_with_a_block_key_goes_through_the_real_door_trace(caplog):
    """the Door's trace callables take their own arguments positionally only."""
    from memory_os import door
    identifiers = {"item_id": "i" * 8, "sha256": "b" * 64, "epoch": 1, "unit": "u" * 8}

    def trace(importance, block, /, **facts):  # the shape of the step's trace in `Door._run_step`
        door._trace(importance, "describe", block, "0" * 32, **identifiers, **facts)

    body = fixtures.long_line(random.Random(2))
    with caplog.at_level("INFO", logger=door.logger.name):
        with pytest.raises(SectionMapError):
            build_fragments(body, [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}],
                            Scripted(), trace)
    lines = [record.getMessage() for record in caplog.records if "SECTION_WINDOW_UNCUT" in record.getMessage()]
    assert len(lines) == 1 and "cause=long_line block_type=paragraph longest_line=70000" in lines[0]
