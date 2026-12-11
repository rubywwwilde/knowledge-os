"""SPEC-095 part I (AC-25 to AC-28): one parse per body and a guard before it, a literal value in its quote, a description in the file's
language, broker rows whole and in order. Offline: invented bodies, stub answers, no model, no server, no container.

The large-body checks (I-5) run in a child interpreter (`python -I -B -c`, the module's `src` on its path), each with its own memory
and time: a child's peak is its `ru_maxrss` at the end minus its `ru_maxrss` right after its imports and body are built, so the pytest
process's own peak does not rise (`test_text_decoding.py` reads that lifetime peak). Time is asserted as a ratio."""

import json
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

from memory_os import harness_broker, harness_note_reader, harness_passes as hp, harness_sections as hs, harness_validation as hv
from memory_os import harness_worker, language
from harness_support import HEADER
from test_harness_spec095 import KEYS, Run, claim, clean  # noqa: F401  (the autouse fixture `clean`)
from test_harness_spec095_size import Unix, Upstream, feed, post, real_broker, spend  # noqa: F401  (fixtures and helpers)

SRC = str(Path(hv.__file__).resolve().parents[1])
MIB = 1 << 20


# --- the references: the round-2 parse (inline on, no cap) and the round-2 functions built on it ------------------------------------

REFERENCE = MarkdownIt("commonmark", {"html": True}).enable("table")


def reference_tokens(source):
    return tuple((t.type, tuple(t.map), t.level, t.tag) for t in REFERENCE.parse(source.decode())
                 if t.map and (t.type in hv.PROTECTED_TYPES or t.type == "heading_open"))


def reference_positions(source):
    positions = [0]
    for line in source.split(b"\n")[:-1]:
        positions.append(positions[-1] + len(line) + 1)
    return positions


def reference_boundaries(source, line_starts=False):
    """The round-2 `_boundaries`: a full parse, a line list, a quadratic scan; the definition the new one must equal."""
    lines = source.split(b"\n")
    positions = reference_positions(source)
    if b"\r" in source.replace(b"\r\n", b""):
        return {0, len(source)}
    protected = [m for kind, m, _l, _t in reference_tokens(source) if kind in hv.PROTECTED_TYPES]
    if lines[0].strip() == b"---":
        closing = next((i for i in range(1, len(lines)) if lines[i].strip() in {b"---", b"..."}), None)
        protected.append((0, len(lines) if closing is None else closing + 1))
    first = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    found = {0, len(source)} | {positions[i] for i in range(first + 1, len(lines))
                               if not lines[i - 1].strip() and lines[i].strip()
                               and not any(start < i < end for start, end in protected)}
    if not line_starts:
        return found
    inside = {i for start, end in protected for i in range(max(start + 1, 0), min(end, len(lines)))}
    index = {position: i for i, position in enumerate(positions)}
    edges, extra = sorted(found), set()
    for left, right in zip(edges, edges[1:]):
        if len(source[left:right].decode()) <= hv.WINDOW_MAX_CHARS or left not in index:
            continue
        i = index[left] + 1
        while i < len(lines) and positions[i] < right:
            if lines[i].strip() and i not in inside:
                extra.add(positions[i])
            i += 1
    return found | extra


def reference_heading_lines(source):
    if b"\r" in source.replace(b"\r\n", b""):
        return set()
    positions = reference_positions(source)
    return {positions[m[0]] for kind, m, _l, _t in reference_tokens(source) if kind == "heading_open" and m[0] < len(positions)}


def reference_heading_starts(source, allowed):
    if b"\r" in source.replace(b"\r\n", b""):
        return [], 0
    positions = reference_positions(source)
    found, skipped = set(), 0
    for kind, m, _l, _t in reference_tokens(source):
        if kind == "heading_open" and m[0] < len(positions):
            if positions[m[0]] in allowed:
                found.add(positions[m[0]])
            else:
                skipped += 1
    return sorted(found), skipped


def reference_marks_of(source):
    """The round-2 `harness_sections.marks_of`: its own full parse and its own list of line positions."""
    if b"\r" in source.replace(b"\r\n", b""):
        return {}
    positions = reference_positions(source)
    found = {}
    for token in REFERENCE.parse(source.decode("utf-8")):
        if not token.map or token.map[0] >= len(positions):
            continue
        if token.type == "heading_open":
            found[positions[token.map[0]]] = token.tag
        elif token.type in hs.BLOCK_MARKS and token.level == 0:
            found.setdefault(positions[token.map[0]], hs.BLOCK_MARKS[token.type])
    return found


class ReferenceQuotes:
    """The round-2 `Quotes`: `_normalise`'s lists of characters and of (start, end) tuples, one pair for each run."""

    def __init__(self, plan):
        self.runs = []
        for left, right in plan.eligible:
            text = plan.view[left:right].decode("utf-8")
            chars, spans = hv._normalise(text)
            self.runs.append((left, text, "".join(chars), spans))

    def find(self, quote):
        needle = hv._needle(quote)
        if not needle:
            return [], 0, False
        hits, verbatim = [], False
        for left, text, haystack, spans in self.runs:
            at = haystack.find(needle)
            while at >= 0:
                hits.append((left + spans[at][0], left + spans[at + len(needle) - 1][1]))
                at = haystack.find(needle, at + 1)
            verbatim = verbatim or quote.strip() in text
        return hits, len(hits), verbatim


# --- AC-25 (1): the same outputs, old and new, over at least 1,600 invented bodies ------------------------------------------------

PIECES = [
    "para text here\n", "\n", "\n\n", "   \n", "\t\n", " \t \n", "- item a\n", "- item b\n  - nested\n", "1. one\n2. two\n", "10) ten\n",
    "| a | b |\n|---|---|\n| 1 | 2 |\n", "a | b\n--|--\n1 | 2\n", "| a | b |\n|---|---|\n| 1 \\| x | 2 |\n",
    "```\ncode\n\nmore\n```\n", "~~~\ntilde\n\nblock\n~~~\n", "````\nfour\n```\nstill\n````\n", "```python\nx = 1\n", "~~~ a`b\nq\n~~~\n",
    "    indented code\n\n    more code\n", "> quote\n> more\n", ">> deep\n", "> lazy\ncontinued\n", "---\n", "***\n", "# Head\n", "Setext\n=====\n",
    "Setext two\n----------\n", "## Two\n", "x" * 60 + "\n", "Привет, мир. Это строка кириллицей.\n", "<div>\n\nhtml\n</div>\n",
    "<!-- a comment\n\nmore -->\n", "<script>\nx\n</script>\n", "<pre>\nraw\n</pre>\n", "<?php\n?>\n", "<![CDATA[\nx\n]]>\n", "<!DOCTYPE html>\n",
    "<custom-tag>\n\ntext\n", "[ref]: http://example.test\n  \"a multi-line\n  title\"\n", "[a]: <b>\n", "-\ta\n", "1.\tb\n", "\ttabbed\n",
    "line one\nline two\nline three\n", "word " * 40 + "\n", "word " * 2400 + "\n",
]
FRONT = ["", "", "---\ntitle: t\n---\n", "---\ntitle: t\n...\n", "---\nunclosed: front matter\n", "---   \nk: v\n---   \n"]


def fuzz_bodies(count):
    rng = random.Random(95_025)
    for n in range(count):
        body = rng.choice(FRONT) + "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 50 if n % 8 else 220)))
        if n % 9 == 0:
            body = body.replace("\n", "\r\n")
        if n % 31 == 0:
            body = body.replace("\n", "\r", 1)
        if n % 7 == 0:
            body = body.rstrip("\n")
        yield body.encode()


def test_the_new_parse_and_everything_built_on_it_equal_the_round_2_outputs_on_1600_bodies():
    rng = random.Random(7)
    checked = 0
    for raw in fuzz_bodies(1600):
        if not raw.strip():
            continue
        checked += 1
        assert hv._block_tokens(raw) == reference_tokens(raw)
        for lined in (False, True):
            assert hv._boundaries(raw, lined) == reference_boundaries(raw, lined)
            assert hv._boundaries(raw, lined, hv.PARSE_BOUND) == reference_boundaries(raw, lined)   # the cap rule present, not reached
        allowed = hv._boundaries(raw, True)
        assert hv.heading_starts(raw, allowed) == reference_heading_starts(raw, allowed)
        assert hs.marks_of(raw) == reference_marks_of(raw)
        assert hs.marks_of(raw, hv.PARSE_BOUND) == reference_marks_of(raw)
        # `prepare`: the allowed and the required starts.
        plan = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False, line_starts=True, parse_bound=hv.PARSE_BOUND)
        expected = {i for i in reference_boundaries(raw, True) if i == 0 or (i < len(raw) and raw[i - 1:i] == b"\n")}
        assert plan.allowed_starts == tuple(sorted(expected)) and plan.parse_skip == "-"
        windows = hv.reading_windows(raw, expected)
        found = reference_heading_starts(raw, expected)[0] if len(windows) > 1 else []
        assert plan.required_starts == tuple(sorted({0, *found, *(left for left, _ in windows)}) if len(windows) > 1 else (0,))
        # I-8: the headings map's sections, mapped to their fragments by the lookup, equal the fragment found by a scan of the required starts.
        made, _kind, _refused = hp.pass_plan(plan, None, None, False)
        for number, item in enumerate(made.sections, 1):
            fragment = made.required_starts.index(item["start_byte"]) + 1
            assert (item["fragment"], item["anchor"], item["id"]) == (fragment, f"{made.namespace}f{fragment}", f"s{number}"), (raw[:80], number)
            assert item["title_from"] != "none" or item["title"] == f"§{fragment}"
        # `Quotes.find` for 200 quotes: pieces of the body, the same with the spacing and the quote marks N reads past, and misses.
        text = raw.decode()
        old, new = ReferenceQuotes(plan), hp.Quotes(plan)
        for k in range(200):
            at = rng.randrange(len(text))
            quote = text[at:at + rng.randint(1, 60)]
            quote = {0: quote, 1: quote.replace(" ", "  "), 2: quote.replace('"', "“").replace("'", "’"),
                     3: quote + " not in the body", 4: "**" + quote + "**", 5: quote.replace(" ", "\n")}[k % 6]
            assert new.find(quote) == old.find(quote), (raw[:80], quote)
    assert checked >= 1600 - 60


def test_the_compact_normalisation_equals_n_character_for_character_and_span_for_span():
    rng = random.Random(3)
    alphabet = list("ab  \n\t  \x1c\x85​ё я&x") + ["&#33;", "&#9999;", "&amp;", "**", "__", "*", "_", "&#35;", "&#40;",
                                                                   "“", "”", "‘", "’", "«", "»", "–",
                                                                   "—", "…", "‐", "−", "\U0001f600", "अ"]
    for _ in range(4000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
        chars, spans = hv._normalise(text)
        joined, starts, ends = hv.normalise_compact(text)
        assert (joined, list(starts), list(ends)) == ("".join(chars), [a for a, _ in spans], [b for _, b in spans]), text
    long = ("Привет, мир. " * 9000) + "tail &#33; — end"
    joined, starts, ends = hv.normalise_compact(long)
    chars, spans = hv._normalise(long)
    assert joined == "".join(chars) and list(starts) == [a for a, _ in spans] and list(ends) == [b for _, b in spans]
    assert starts.itemsize == 4 and ends.itemsize == 4


# --- AC-25 (2): one parse per body over a whole passes run ---------------------------------------------------------------------------

BODY = ("# Chapter one\n\n" + "\n\n".join(f"The pilot boat {n} was inspected by Mara on day {n}." for n in range(10, 24))
        + "\n\n# Chapter two\n\n" + "\n\n".join(f"The pilot boat {n} was inspected by Mara on day {n}." for n in range(30, 44)) + "\n")


def parses(monkeypatch):
    calls = []
    for owner in (hv, hs):
        parser = getattr(owner, "MARKDOWN", None)
        if parser is not None:
            original = parser.parse
            monkeypatch.setattr(parser, "parse", lambda *a, _o=original, **k: calls.append(1) or _o(*a, **k))
    return calls


def good_answer():
    return {"fields": {"doc_type": claim("document", "The pilot boat 11 was inspected"),
                       "summary": claim("Boats were inspected.", "The pilot boat 21 was inspected"),
                       "summary_points": [{"statement": claim("Boat 11 was inspected.", "pilot boat 11 was inspected by Mara")}]}}


def test_one_parse_over_a_run_with_a_base_plan_two_passes_and_the_headings_fallback(monkeypatch):
    hv._PARSED = (None, (), None)
    calls = parses(monkeypatch)
    run = Run(monkeypatch, BODY, [good_answer(), {**good_answer(), "changed": True}, {"fields": {}, "changed": False}])
    markdown = run.run()
    assert len(run.calls) == 3 and run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "headings"     # no section rows: the fallback by code
    assert markdown.reason == "described"
    assert len(calls) == 1, len(calls)


# --- the guard: lines, tokens, the cap ---------------------------------------------------------------------------------------------

def test_the_capped_list_raises_on_the_token_past_its_limit_and_holds_no_more():
    held = hv._Capped(3)
    for token in range(3):
        held.append(token)
    with pytest.raises(hv.TokenCap):
        held.append(3)
    assert list(held) == [0, 1, 2]


def test_a_bound_stops_the_parse_by_lines_or_by_tokens_and_the_stop_is_cached_with_the_body(monkeypatch):
    hv._PARSED = (None, (), None)
    many_lines = b"a\n" * 12
    with pytest.raises(hv.ParseSkipped) as stopped:
        hv._block_tokens(many_lines, (10, 1000))
    assert stopped.value.reason == "lines"
    table = b"| a | b |\n|---|---|\n" + b"| 1 | 2 |\n" * 40
    with pytest.raises(hv.ParseSkipped) as stopped:
        hv._block_tokens(table, (1000, 50))
    assert stopped.value.reason == "tokens"
    calls = []
    original = hv.MARKDOWN.parse
    monkeypatch.setattr(hv.MARKDOWN, "parse", lambda *a, **k: calls.append(1) or original(*a, **k))
    for _ in range(3):
        assert hv.parse_skip(table, (1000, 50)) == "tokens"
    assert not calls                                                  # the abort was cached, not parsed again
    assert hv.parse_skip(table, (1000, 5000)) == "-" and len(calls) == 1
    assert hv._block_tokens(table) and hv.parse_skip(table, None) == "-"          # no bound: always parsed, no cap
    assert hv.PARSE_MAX_LINES == 500_000 and hv.PARSE_MAX_TOKENS == 2_000_000 and hv.PARSE_BOUND == (500_000, 2_000_000)


def test_the_cap_stops_a_table_inside_one_call_of_the_table_rule():
    rows = b"|" + b"|".join(b"h" for _ in range(64)) + b"|\n|" + b"|".join(b"-" for _ in range(64)) + b"|\n"
    body = rows + (b"|" + b"|".join(b"c" for _ in range(64)) + b"|\n") * 400
    with pytest.raises(hv.ParseSkipped) as stopped:
        hv._block_tokens(body, (10_000, 3_000))
    assert stopped.value.reason == "tokens"
    assert hv.parse_skip(body, (10_000, 400 * 200)) == "-"            # the same body under a larger cap parses


def test_a_standalone_cr_body_is_not_parsed_and_is_not_skipped():
    raw = b"one\rtwo\r\n\r\nthree\n" * 50
    assert hv.parse_skip(raw, (10, 10)) == "-" and hv._boundaries(raw, True, (10, 10)) == {0, len(raw)}
    assert hs.marks_of(raw, (10, 10)) == {}


def test_the_checked_route_parses_as_before_with_no_bound(monkeypatch):
    """A body past the passes route's bound (made tiny here, so the test stays small: I-5 allows a test 256 MiB) is still parsed whole
    when `prepare` is given no `parse_bound`, as the checked route calls it."""
    monkeypatch.setattr(hv, "PARSE_BOUND", (10, 10))
    raw = (b"a\n\n" * 200) + b"tail\n"
    assert hv.parse_skip(raw, hv.PARSE_BOUND) == "lines"                    # the bound would skip it ...
    plan = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False)
    assert plan.parse_skip == "-" and plan.parse_bound is None              # ... and the checked route's call has none
    assert plan == hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False)


# --- the skipped path ---------------------------------------------------------------------------------------------------------------

def thin(starts):
    kept, last = [], None
    for start in sorted(starts):
        if start == 0 or last is None or start - last >= hv.THIN_BYTES:
            kept.append(start)
            last = start
    return kept


def paragraphs(rng, count):
    return [("Привет, мир. " if rng.random() < .5 else "word ") * rng.randint(120, 260) + "\n" for _ in range(count)]


def test_the_skipped_scan_equals_the_parsed_rule_thinned_on_paragraphs_fences_and_front_matter():
    rng = random.Random(21)
    for n in range(60):
        parts = []
        for paragraph in paragraphs(rng, rng.randint(3, 14)):
            parts.append(paragraph)
            kind = rng.random()
            if kind < .25:
                parts.append("\n```\ncode line\n\nstill code\n```\n" + "filler " * 200 + "\n")
            elif kind < .35:
                parts.append("\n~~~~ info\n\nin tilde\n~~~~~~\n" + "filler " * 200 + "\n")
            elif kind < .42:
                parts.append("\n```\nunclosed fence\n\n" + "inside " * 200 + "\n")
            parts.append("\n" * rng.randint(1, 3))
        body = "".join(parts)
        if n % 4 == 0:
            body = "---\ntitle: t\n---\n\n" + body
        elif n % 4 == 1:
            body = "---\ntitle: t\n...\n" + body
        raw = body.encode()
        for lined in (False, True):
            assert sorted(hv._skipped_boundaries(raw, lined)) == sorted({*thin(hv._boundaries(raw, lined)), len(raw)}), (n, lined)


def test_the_skipped_scan_keeps_a_start_only_1024_bytes_after_the_previous_kept_one_and_never_the_start_of_a_fence_interior():
    raw = ("a\n\n" * 2000).encode()
    kept = sorted(hv._skipped_boundaries(raw, False))
    assert kept[0] == 0 and kept[-1] == len(raw)
    assert all(b - a >= hv.THIN_BYTES for a, b in zip(kept[:-2], kept[1:-1])) and 5 < len(kept) < 10
    fenced = ("x" * 40 + "\n\n```\n" + ("in\n\nside\n\n" * 600) + "```\n\n" + "y" * 40 + "\n").encode()
    starts = hv._skipped_boundaries(fenced, False)
    inner = (fenced.index(b"```\n") + 4, fenced.rindex(b"```\n"))
    assert not any(inner[0] <= s <= inner[1] for s in starts) and fenced.index(b"y" * 40) in starts


@pytest.mark.parametrize("opener,closer,closes", [
    ("```", "```", True), ("```", "````", True), ("```", "``", False), ("```", "~~~", False), ("~~~", "~~~~", True),
    ("   ```", "   ```", True), ("```", "    ```", False), ("```", "```  \t", True), ("```", "``` x", False), ("~~~ a`b", "~~~", True)])
def test_the_skipped_scan_reads_fences_as_commonmark_does(opener, closer, closes):
    pad = "pad " * 300
    body = ("word " * 300 + f"\n\n{opener}\n\ninside one\n\n{pad}\n\n{closer}\n\nafter one\n\n{pad}\n\ninside two\n\n{pad}\n")
    raw = body.encode()
    starts = hv._skipped_boundaries(raw, False)
    assert (raw.index(b"inside one") in starts) is False
    # Closed: "after one" starts a fragment and the fence's interior is not; not closed: the fence runs to the end of the body.
    assert (raw.index(b"after one") in starts) is closes
    assert (raw.index(b"inside two") in starts) is closes


def test_a_backtick_fence_whose_info_string_holds_a_backtick_is_not_a_fence():
    body = "word " * 300 + "\n\n``` a`b\n\n" + "pad " * 300 + "\n\nline after\n\n" + "tail " * 400 + "\n"
    raw = body.encode()
    assert raw.index(b"line after") in hv._skipped_boundaries(raw, False)


def test_part_e_line_starts_apply_to_a_skipped_text_body_and_not_to_a_docling_base():
    raw = ("\n".join(f"line {n} of one long block of the invented body" for n in range(900)) + "\n").encode()
    lined = hv._skipped_boundaries(raw, True)
    assert len(lined) > 20 and all(b - a >= hv.THIN_BYTES for a, b in zip(sorted(lined)[:-2], sorted(lined)[1:-1]))
    assert hv._skipped_boundaries(raw, False) == {0, len(raw)}
    plan = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False, line_starts=True, parse_bound=(10, 10))
    assert plan.parse_skip == "lines" and set(plan.allowed_starts) == lined - {len(raw)}


def test_a_skipped_plan_has_no_headings_and_pass_plan_chooses_between_the_model_map_and_size():
    raw = (("# Heading\n\n" + "para " * 300 + "\n\n") * 40).encode()
    plan = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False, line_starts=True, parse_bound=(10, 10))
    assert plan.parse_skip == "lines" and plan.heading_starts == 0
    made, kind, refused = hp.pass_plan(plan, None, None, False)
    assert (kind, made is plan, refused) == ("size", True, 0)
    quotes = hp.Quotes(plan)
    placed = hp.place_sections(plan, {"sections": [{"level": 1, "title": "One", "start": "# Heading"}, {"level": 2, "title": "Two", "start": "para para para"}]},
                               None, quotes)
    made, kind, refused = hp.pass_plan(plan, placed, None, False)
    assert kind == "model" and made.parse_skip == "lines" and made.parse_bound == (10, 10) and len(made.sections) >= 1
    assert hv.render_note(made, {"doc_type": "document", "summary": "s"}, "m/m")
    assert harness_note_reader.read_note(hv.render_note(made, {"doc_type": "document", "summary": "s"}, "m/m").encode())["header"]["section_map"] == "model"


def test_every_plan_of_a_run_follows_the_first_ones_decision_and_the_run_logs_it(monkeypatch):
    monkeypatch.setattr(hv, "PARSE_BOUND", (50, 1000))
    monkeypatch.setattr("memory_os.harness_enrich.PARSE_BOUND", (50, 1000))
    body = BODY * 2
    run = Run(monkeypatch, body, [good_answer(), {"fields": {}, "changed": False}])
    markdown = run.run()
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert decided["parse_skipped"] == 1 and decided["parse_skip"] == "lines" and decided["language_remark"] == 0
    assert isinstance(decided["peak_rss_mib"], int) and decided["peak_rss_mib"] > 0
    assert run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "size" and markdown.reason == "described"
    assert harness_note_reader.read_note(markdown.encode())["header"]


def test_the_passes_run_of_an_ordinary_body_logs_no_skip(monkeypatch):
    run = Run(monkeypatch, BODY, [good_answer(), {"fields": {}, "changed": False}])
    run.run()
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert (decided["parse_skipped"], decided["parse_skip"], decided["language_remark"]) == (0, "-", 0)
    assert hp.peak_rss_mib() > 0


# --- AC-25 (3), (4), (5): the host's work on a large body, each case in its own child interpreter -----------------------------------

CHILD = r'''
import inspect, json, resource, sys, time
SPEC = json.loads(sys.argv[1])
sys.path.insert(0, SPEC["src"])
from memory_os import harness_validation as hv, harness_passes as hp, harness_note_reader

COUNT = [0]


if hasattr(hv, "_Capped"):          # the round-2 code has no cap: the child then measures its unbounded parse
    class Counting(hv._Capped):
        """Counts the tokens the parse makes (the cap stops it at its limit)."""

        def append(self, token):
            try:
                super().append(token)
            finally:
                COUNT[0] = len(self)

    hv._Capped = Counting


def takes(function, name):
    return name in inspect.signature(function).parameters
RUS = ("Даурен Альжанов обсудил с командой план на квартал, сроки поставки и бюджет склада; решили перенести запуск на март "
       "и собрать отчёт к пятнице. ")


def table(columns, cell):
    return "|" + "|".join(cell for _ in range(columns)) + "|\n"


def body(shape, size):
    head = ""
    if shape == "prose":
        unit = RUS * 3 + "\n\n"
    elif shape == "transcript":
        unit = "Даурен: " + RUS[:60] + "\nМара: хорошо, " + RUS[10:50] + "\n"
    elif shape == "table":
        head, unit = table(8, " a ") + table(8, "---"), table(8, " a ")
    elif shape == "table_bomb":
        head, unit = table(64, "h") + table(64, "-"), "a\n"
    elif shape in ("pipes64", "pipes256"):
        n = int(shape[5:])
        head, unit = table(n, "h") + table(n, "-"), table(n, "c")
    elif shape == "h_a":
        unit = "# a\n"
    elif shape == "h_ru":
        unit = "# Раздел\n\n"
    elif shape == "newlines":
        return ("# Title\n\n" + "line\n" * 8 + "\n" * (size - 60) + "tail line\n").encode()
    else:
        unit = {"q20": ">" * 20 + "a\n\n", "q8": ">" * 8 + "a\n\n", "tab_list": "-\ta\n", "tab_nested": "-\t-\t-\t-\ta\n\n",
                "tab_num": "1.\ta\n", "ab": "ab\n", "para": "a\n\n", "list": "- a\n", "emoji": "x" * 15996 + "\U0001F600\n"}[shape]
    raw = (head + unit * (size // len(unit.encode()) + 1)).encode()[:size]
    return raw[:raw.rfind(b"\n") + 1]


def with_markers(raw, n=70):
    """Unique lines at line-aligned offsets spread over the body, which the stub answer quotes (a model quotes a phrase)."""
    out, last = [], 0
    for k in range(n):
        at = raw.find(b"\n", len(raw) * (k + 1) // (n + 1)) + 1
        if at <= last:
            continue
        out += [raw[last:at], f"Quote marker number {k} is here.\n".encode()]
        last = at
    out.append(raw[last:])
    return b"".join(out)


def rss():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def pick(k):
    return f"Quote marker number {k % 70} is here."


def claim(value, k):
    return {"value": value, "evidence": [pick(k)]}


raw = with_markers(body(SPEC["shape"], SPEC["size"]))
header = {"kind": "text", "sha256": "0" * 64, "media_type": "text/markdown", "size_bytes": len(raw), "converter": "text"}
base = rss()
if SPEC.get("trace"):
    import tracemalloc
    tracemalloc.start()
out = {"shape": SPEC["shape"], "bytes": len(raw), "lines": raw.count(b"\n") + 1}
started = time.perf_counter()
if SPEC["mode"] == "map":        # I-8 alone: `prepare` given the whole headings map, as the fallback did before the I-9 cap
    from memory_os import harness_sections as hs
    bound = {"parse_bound": hv.PARSE_BOUND} if takes(hv.prepare, "parse_bound") else {}
    plan = hv.prepare(raw, raw, [(0, len(raw))], header, size_bound=False, line_starts=True, **bound)
    units = hs.units_of(plan.source, plan.eligible, plan.allowed_starts, None, plan.parse_bound)
    heads = hs.headings_map(units, plan.source)
    started = time.perf_counter()
    mapped = hv.prepare(raw, raw, [(0, len(raw))], header, size_bound=False, line_starts=True, sections=heads, section_map="headings", **bound)
    out.update(skip="-", kind="headings", sections=len(mapped.sections), tokens=0, fragments=len(mapped.required_starts),
               map_seconds=round(time.perf_counter() - started, 3))
elif SPEC["mode"] == "parse":
    try:
        hv._block_tokens(raw, hv.PARSE_BOUND)
        out["skip"] = "-"
    except hv.ParseSkipped as skipped:
        out["skip"] = skipped.reason
    out["tokens"] = COUNT[0]
else:
    marks = {}
    bound = {"parse_bound": hv.PARSE_BOUND} if takes(hv.prepare, "parse_bound") else {}
    plan = hv.prepare(raw, raw, [(0, len(raw))], header, size_bound=False, line_starts=True, **bound)
    quotes = hp.Quotes(plan)
    rows = [{"level": 1 if k == 0 else 2, "title": f"Part {k + 1}", "start": pick(k * 11)} for k in range(6)] if SPEC["sections"] else []
    placed = hp.place_sections(plan, {"sections": rows}, None, *([quotes] if takes(hp.place_sections, "quotes") else []))
    made, kind, refused = hp.pass_plan(plan, placed, None, False)
    answer = {"fields": {"doc_type": claim("document", 1), "summary": claim("A summary.", 2),
              "summary_points": [{"statement": claim(f"Point {i}.", 3 + i)} for i in range(24)],
              "topics": [{"title": claim(f"Topic {i}", 4 + i), "description": claim("About it.", 5 + i),
                          "keywords": [claim("word", 6 + i)]} for i in range(12)]}}
    extra = {"quotes": quotes, "language": None} if takes(hp.check, "quotes") else {}
    checked = hp.check(made, answer, review=False, latest=None, sections=True, **extra)
    markdown = hv.render_note(made, checked.fields, "m/m") if SPEC["mode"] == "host" else None      # "plan" stops before the render
    out.update(skip=getattr(plan, "parse_skip", "-"), kind=kind, sections=len(made.sections), allowed=len(plan.allowed_starts), kept=checked.kept,
               tokens=COUNT[0], dropped=checked.dropped)
out["seconds"] = round(time.perf_counter() - started, 3)
out["peak_mib"] = round((rss() - base) / 2**20)
if SPEC.get("trace"):
    out["traced_peak_mib"] = round(tracemalloc.get_traced_memory()[1] / 2**20)
    tracemalloc.stop()
if SPEC["mode"] == "host":
    read = harness_note_reader.read_note(markdown.encode())
    out["read_map"] = read["header"].get("section_map")
    out["read_fragments"] = len(read["fragments"])
print(json.dumps(out))
'''


def child(shape, size, mode="host", sections=True, trace=False):
    spec = {"src": SRC, "shape": shape, "size": size, "mode": mode, "sections": sections, "trace": trace}
    done = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, json.dumps(spec)], capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout.splitlines()[-1])


def work_ratio(shape, runs=3):
    """The host's work on 16 MiB over its work on 4 MiB, each the minimum of three runs, each time taken as at least 0.5 s (linear
    work gives 4, quadratic 16)."""
    small = min(max(.5, child(shape, 4 * MIB)["seconds"]) for _ in range(runs))
    large = min(max(.5, child(shape, 16 * MIB)["seconds"]) for _ in range(runs))
    return large / small


ORDINARY = ("prose", "transcript")
DENSE = ("para", "list", "table", "newlines", "ab")
LINES, TOKENS, PARSED = "lines", "tokens", "-"


@pytest.mark.parametrize("shape", ORDINARY)
def test_an_ordinary_body_of_4_mib_is_parsed_and_its_host_work_stays_under_512_mib(shape):
    row = child(shape, 4 * MIB)
    assert row["skip"] == PARSED and row["kind"] == "model" and row["read_map"] == "model" and row["dropped"] == 0
    assert row["peak_mib"] <= 512, row


@pytest.mark.parametrize("shape,size,skip", [
    ("para", 4 * MIB, LINES), ("list", 4 * MIB, LINES), ("table", 4 * MIB, TOKENS), ("newlines", 4 * MIB, LINES), ("ab", 4 * MIB, LINES),
    ("ab", 3645 * 1024, LINES), ("para", 1822 * 1024, LINES),                      # just under the first draft's estimate
    ("ab", 1_400_000, PARSED), ("para", 700_000, PARSED), ("list", 1_500_000, PARSED), ("table", 2 * MIB, PARSED),   # the largest the bounds parse
])
def test_a_dense_body_is_parsed_up_to_the_bounds_and_skipped_past_them_and_each_case_stays_within_1_gib(shape, size, skip):
    row = child(shape, size)
    assert row["skip"] == skip, row
    assert row["kind"] == "model" and row["read_map"] == "model" and row["sections"] >= 1, row
    assert row["peak_mib"] <= 1024 and row["seconds"] < 30, row
    if skip == TOKENS:
        assert row["tokens"] == hv.PARSE_MAX_TOKENS
    elif skip == PARSED:
        assert row["tokens"] <= hv.PARSE_MAX_TOKENS


@pytest.mark.parametrize("shape,size,skip", [
    ("table_bomb", 64 * 1024, PARSED), ("table_bomb", 960 * 1024, PARSED), ("q20", 64 * 1024, PARSED), ("q20", 2 * MIB, TOKENS),
    ("q8", 64 * 1024, PARSED), ("tab_list", 64 * 1024, PARSED), ("tab_list", 1900 * 1024, TOKENS), ("tab_nested", 2 * MIB, TOKENS),
    ("tab_num", 2 * MIB, TOKENS), ("pipes64", 64 * 1024, PARSED), ("pipes64", 4 * MIB, TOKENS), ("pipes256", 64 * 1024, PARSED),
    ("pipes256", 2 * MIB, TOKENS), ("emoji", 4 * MIB, PARSED),
])
def test_the_cap_stops_each_adversarial_shape_with_at_most_2_million_tokens_within_10_seconds_and_1_gib(shape, size, skip):
    row = child(shape, size, mode="parse", trace=True)
    assert row["skip"] == skip, row
    assert row["tokens"] <= hv.PARSE_MAX_TOKENS and (skip != TOKENS or row["tokens"] == hv.PARSE_MAX_TOKENS), row
    assert row["seconds"] < 10 * 4, row                        # tracemalloc slows the parse several times; the plain run is below
    assert row["traced_peak_mib"] <= 1024, row                 # the traced run's RSS also holds tracemalloc's own tables: not bounded
    plain = child(shape, size, mode="parse")
    assert plain["skip"] == skip and plain["seconds"] < 10 and plain["peak_mib"] <= 1024, plain
    host = child(shape, size)
    assert host["skip"] == skip and host["kind"] == "model" and host["read_map"] == "model" and host["peak_mib"] <= 1024, host


def test_the_headings_fallback_of_a_heading_dense_body_is_linear_and_finishes_in_seconds():
    """I-8: 125,000 headings (`# a\n` at 0.5 MB), no sections in the answer, so `pass_plan` takes the headings map; the round-3 scan
    per section took over 30 s here. I-9 caps that map, so the plan stops before any render (125,000 rows would not fit a header)."""
    row = child("h_a", 500_000, mode="plan", sections=False)
    assert row["kind"] == "size" and row["skip"] == PARSED, row                      # 125,000 level-1 rows: past 64, so the size cut
    assert row["seconds"] < 10 and row["peak_mib"] <= 1024, row
    # I-8 itself: I-9 cuts the map before `prepare`, so `prepare` is given the whole headings map directly (the scan per section was here).
    row = child("h_a", 500_000, mode="map", sections=False)
    assert row["sections"] > 100_000 and row["seconds"] < 10 and row["peak_mib"] <= 1024, row


def test_ac25_6_a_heading_dense_body_under_the_stub_renders_and_reads_with_no_more_than_64_section_rows(monkeypatch):
    """I-9: `# a\n` x 10,000 (40,000 bytes), an answer with no `sections`: all headings are level 1 and over 64, so the headings map
    is not used and the note is cut by size; before the cap this note's 10,000 rows passed the header limit (`harness_header_framing`)."""
    body = "# a\n" * 10_000
    answer = {"fields": {"doc_type": claim("document", "# a"), "summary": claim("Headings.", "# a"),
                         "summary_points": [{"statement": claim("A heading.", "# a")}]}}
    run = Run(monkeypatch, body, [answer, {"fields": {}, "changed": False}])
    markdown = run.run()
    assert markdown.reason == "described"
    assert run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "size"
    read = harness_note_reader.read_note(markdown.encode())
    assert len(read["header"].get("sections") or []) <= 64 and read["header"].get("section_map") in (None, "-")
    assert len(read["fragments"]) >= 1


def test_the_headings_fallback_keeps_at_most_64_sections_level_1_first():
    """I-9 on `pass_plan`: at most 64 rows, the map as it is; more, only the level-1 rows when they are 64 or fewer; else the size cut."""
    def plan_of(text):
        raw = text.encode()
        plan = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False, line_starts=True, parse_bound=hv.PARSE_BOUND)
        return hp.pass_plan(plan, None, None, False)
    few, kind, _ = plan_of("".join(f"## h{i}\n\ntext {i}\n\n" for i in range(64)))
    assert kind == "headings" and len(few.sections) == 64
    mixed = "# top\n\n" + "".join(f"## h{i}\n\ntext {i}\n\n" for i in range(100))
    made, kind, _ = plan_of(mixed)
    assert kind == "headings" and 1 <= len(made.sections) <= 64 and all(item["level"] == 1 for item in made.sections)
    made, kind, _ = plan_of("".join(f"# h{i}\n\ntext {i}\n\n" for i in range(100)))
    assert kind == "size" and not made.sections


@pytest.mark.parametrize("shape", ("para", "table"))
def test_a_skipped_body_without_sections_ends_the_map_by_size_and_reads_through_read_note(shape):
    row = child(shape, 4 * MIB, sections=False)
    assert row["skip"] != PARSED and row["kind"] == "size" and row["read_map"] in (None, "-") and row["read_fragments"] > 1, row


@pytest.mark.parametrize("shape", ("prose", "para", "table", "ab"))
def test_the_host_work_is_linear_16_mib_over_4_mib_is_at_most_6_by_the_minimum_of_three_runs(shape):
    assert work_ratio(shape) <= 6


@pytest.mark.benchmark
@pytest.mark.parametrize("shape", ("transcript", "list", "newlines", "q8", "q20", "table_bomb", "tab_list", "tab_nested", "tab_num",
                                   "emoji", "pipes64", "pipes256"))
def test_benchmark_the_host_work_ratio_of_the_remaining_shapes(shape):
    assert work_ratio(shape) <= 6


@pytest.mark.benchmark
@pytest.mark.parametrize("shape", ORDINARY + DENSE + ("q8", "q20", "table_bomb", "tab_list", "tab_nested", "tab_num", "emoji", "pipes64", "pipes256"))
def test_benchmark_each_16_mib_case_within_30_seconds_and_1_gib_by_rss_and_tracemalloc(shape):
    row = child(shape, 16 * MIB, trace=True)
    plain = child(shape, 16 * MIB)
    assert row["kind"] == "model" and row["read_map"] == "model", row
    assert plain["seconds"] < 30 and plain["peak_mib"] <= (512 if shape in ORDINARY else 1024), plain
    assert row["traced_peak_mib"] <= 1024, row
    print(json.dumps({"rss": plain, "traced": row}))
    assert (plain["skip"] == PARSED) is (shape in ORDINARY or shape == "emoji"), plain
    assert shape not in ORDINARY or plain["skip"] == PARSED


# --- AC-26: a literal value that its quotes do not hold is dropped and reported ----------------------------------------------------

NOTE = ("# Мои задачи\n\nПереписал 25.10, после Стамбула.\n\nСрок: 25.10 \"по плану\", после Стамбула.\n\n"
        "Даурен Альжанов просмотрел все документы и сказал, что ответит до следующей недели. Для встречи с партнёрами назначили новую дату.\n")


def plan_of(body):
    raw = body.encode()
    return hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False)


def fields_for(extra=None, outcomes=None):
    fields = {"doc_type": claim("document", "Переписал 25.10, после Стамбула."), "summary": claim("Заметки о задачах.", "Мои задачи"),
              "summary_points": [{"statement": claim("Переписал 25.10.", "Переписал 25.10, после Стамбула.")}]}
    fields.update(extra or {})
    if outcomes is not None:
        fields["outcomes"] = outcomes
    return {"fields": fields}


def remark_rows(checked):
    return {(r["id"], r["reason"], r["kept"]) for r in checked.remarks}


def test_s19_drops_an_author_that_no_quote_holds_and_keeps_a_date_and_a_title_the_quotes_hold():
    plan = plan_of(NOTE)
    answer = fields_for({"author": claim("не указан", "Переписал 25.10, после Стамбула.", "Мои задачи"),
                         "date": claim("25.10", "Переписал 25.10, после Стамбула."), "title": claim("Мои задачи", "# Мои задачи")})
    checked = hp.check(plan, answer, review=False, latest=None, sections=True)
    assert ("author", "value_not_in_quote", False) in remark_rows(checked)
    assert "author" not in checked.fields and checked.fields["date"] == "25.10" and checked.fields["title"] == "Мои задачи"
    assert checked.dropped == 1 and checked.proposed == 6 and checked.kept == 5
    assert "author" not in checked.idmap or checked.idmap["author"]["note_id"] is None
    row = [r for r in hp.remarks_json(checked) if r["reason"] == "value_not_in_quote"][0]
    assert row["path"] == "/fields/author" and row["kept"] is False and row["value"] == "не указан"


def test_s19_drops_an_outcomes_actor_that_its_quotes_lack_and_keeps_a_due_up_to_spacing_and_quote_marks():
    plan = plan_of(NOTE)
    outcomes = [{"kind": claim("action", "Срок: 25.10 \"по плану\""), "statement": claim("Ответить до следующей недели.", "ответит до следующей недели"),
                 "actor": claim("Марат", "Срок: 25.10 \"по плану\", после Стамбула."),
                 "due": claim("25.10 «по плану»", "Срок:  25.10  «по плану»")}]
    checked = hp.check(plan, fields_for(outcomes=outcomes), review=False, latest=None, sections=True)
    row = checked.fields["outcomes"][0]
    assert "actor" not in row and row["due"] == "25.10 «по плану»" and row["statement"].startswith("Ответить")
    assert ("o1.actor", "value_not_in_quote", False) in remark_rows(checked)
    assert not any(r[0] == "o1.due" for r in remark_rows(checked))


@pytest.mark.parametrize("value", ["**", "__", " ** "])
def test_s19_drops_a_title_that_normalises_to_nothing(value):
    checked = hp.check(plan_of(NOTE), fields_for({"title": claim(value, "Мои задачи")}), review=False, latest=None, sections=True)
    assert ("title", "value_not_in_quote", False) in remark_rows(checked) and "title" not in checked.fields


def test_s19_leaves_a_front_matter_credit_as_it_was():
    front = "---\ntitle: Мои задачи\ndate: 25.10\n---\n"
    raw = (front + "\n" + NOTE).encode()
    cut = len(front.encode())
    view = bytes(32 if (i < cut and b not in (10, 13)) else b for i, b in enumerate(raw))
    plan = hv.prepare(raw, view, [(cut, len(raw))], dict(HEADER), None, size_bound=False)
    checked = hp.check(plan, fields_for({"title": claim("Мои задачи", "# Мои задачи")}), review=False, latest=None, sections=True)
    assert ("title", "front_matter", False) in remark_rows(checked)


def test_s19_the_second_pass_gets_the_remark_and_the_prompts_hold_the_new_text_word_for_word(monkeypatch):
    first = fields_for({"author": claim("не указан", "Переписал 25.10, после Стамбула.", "Мои задачи")})
    run = Run(monkeypatch, NOTE, [first, {"fields": {}, "changed": False}])
    markdown = run.run()
    assert not hasattr(markdown, "author") and "не указан" not in markdown
    reasons = [(r["field"], r["reason"], r["kept"]) for r in run.named("HARNESS_CLAIM_REMARK")]
    assert ("author", "value_not_in_quote", 0) in reasons
    second = run.calls[1]
    rows = json.loads(second["extra"]["REMARKS.json"])
    assert [(r["path"], r["reason"], r["kept"]) for r in rows if r["reason"] == "value_not_in_quote"] == [("/fields/author", "value_not_in_quote", False)]
    evidence = ("A title, author, date, actor or due whose value itself does not occur word for word in one of its quotes is dropped too.")
    assert evidence in hp.EVIDENCE and evidence in hp.EVIDENCE_MEDIA and evidence in second["prompt"] and evidence in run.calls[0]["prompt"]
    assert "value_not_in_quote (a title, author, date, actor or due whose value does not occur in any of its quotes), " in second["prompt"]
    assert "quote_not_found (no quote of it occurs in the file), value_not_in_quote (" in second["prompt"]
    assert ("with its actor and due date where the file states them, copied as the file writes them. A request" in hp.FIELD_LIST
            and "copied as the file writes them. A request" in hp.FIELD_LIST_MEDIA)


# --- AC-27: a description in another language than the file is a remark, and the next pass rewrites it -----------------------------

RU = ("Сегодня мы обсудили план нового проекта. Сотрудники согласились перенести срок работы на март. "
      "Отчёт нужно подготовить к пятнице. Количество товаров на складе нужно проверить, а бюджет уточнить. "
      "Даурен Альжанов просмотрел все документы и сказал, что ответит до следующей недели. Для встречи с партнёрами назначили новую дату.")
KK = ("Бүгін біз жаңа жобаның жоспарын талқыладық. Қызметкерлер жұмыс мерзімін наурыз айына ауыстыруға келісті. "
      "Есепті жұма күніне дейін дайындау керек. Қоймадағы тауарлардың санын тексеріп, бюджетті нақтылау қажет. "
      "Даурен Алжанов барлық құжаттарды қарап шығып, келесі аптаға дейін жауап беретінін айтты. Серіктестермен кездесу үшін жаңа күн белгіленді.")
EN = ("Today we reviewed the plan for the new project. The staff agreed to move the work deadline to March. "
      "The report must be ready by Friday. The stock count in the warehouse has to be checked and the budget clarified. "
      "Dauren Alzhanov went through all the documents and said he would answer before next week. A new date was set for the partner meeting.")


def sentences(text):
    return [s.strip() + "." for s in text.split(".") if s.strip()]


def chat(text):
    return "\n".join(f"Мара: {s}" if i % 2 else f"Даурен: {s}" for i, s in enumerate(sentences(text)))


def described_in(text, source):
    """A stub answer whose summary, points and a topic are `text`'s sentences, each quoting a line of `source`."""
    parts, lines = sentences(text), [l for l in source.splitlines() if l.strip()]
    quote = lambda i: lines[i % len(lines)]  # noqa: E731
    return {"fields": {"doc_type": claim("note", quote(0)), "summary": claim(" ".join(parts[:2]), quote(1)),
                       "summary_points": [{"statement": claim(p, quote(i + 2))} for i, p in enumerate(parts[2:5])],
                       "topics": [{"title": claim(parts[5][:40], quote(5)), "description": claim(parts[5], quote(6))}]}}


def with_changed(answer, changed):
    return {**answer, "changed": changed}


def passes(run):
    return [(f["outcome"], f["reason"], f["changed"]) for f in run.named("HARNESS_PASS_ENDED")]


def language_rows(run):
    return [(r["field"], r["reason"], r["kept"]) for r in run.named("HARNESS_CLAIM_REMARK") if r["field"] == "language"]


SENTENCE = ("A row with the reason wrong_language is about the whole description: it is not in the language of the file's main prose, "
            'which "published" names; write the whole description in that language.')


def test_s20_case_1_pass_1_in_kazakh_pass_2_in_russian_and_pass_3_unchanged(monkeypatch):
    source = chat(RU)
    run = Run(monkeypatch, source, [described_in(KK, source), with_changed(described_in(RU, source), True), {"fields": {}, "changed": False}])
    markdown = run.run()
    checks = run.named("HARNESS_PASS_CHECKED")
    assert [(c["source_language"], c["description_language"]) for c in checks] == [("ru", "kk"), ("ru", "ru")]
    assert language_rows(run) == [("language", "wrong_language", 1)]
    plain = hp.check(plan_of(source), described_in(RU, source), review=False, latest=None, sections=True)
    first = checks[0]
    assert (first["proposed"], first["kept"], first["dropped"]) == (plain.proposed, plain.kept, plain.dropped)
    second = run.calls[1]
    rows = json.loads(second["extra"]["REMARKS.json"])
    assert [(r["path"], r["value"], r["reason"], r["kept"], r["published"]) for r in rows] == [("/fields", "kk", "wrong_language", True, "Russian")]
    assert SENTENCE in second["prompt"] and "main prose, Russian." in second["prompt"]
    assert markdown.reason == "described" and run.named("HARNESS_PASSES_DECIDED")[0]["language_remark"] == 0
    assert "Сегодня мы обсудили" in markdown and "Бүгін" not in markdown
    assert [p[0] for p in passes(run)] == ["described", "described", "unchanged"]


def test_s20_case_2_all_three_passes_in_kazakh_publish_pass_3_with_the_mark(monkeypatch):
    source = chat(RU)
    run = Run(monkeypatch, source, [described_in(KK, source), with_changed(described_in(KK, source), True), with_changed(described_in(KK, source), True)])
    markdown = run.run()
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert (decided["language_remark"], decided["harness_attempt"], decided["reason"]) == (1, 3, "three_passes")
    assert markdown.reason == "described_language_remark" and "Бүгін" in markdown
    assert len(language_rows(run)) == 3 and all(c["description_language"] == "kk" for c in run.named("HARNESS_PASS_CHECKED"))
    assert harness_note_reader.read_note(markdown.encode())["header"]


def test_s20_case_3_pass_1_in_kazakh_and_pass_2_unchanged_publish_pass_1_with_the_mark(monkeypatch):
    source = chat(RU)
    run = Run(monkeypatch, source, [described_in(KK, source), {"fields": {}, "changed": False}])
    markdown = run.run()
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert (decided["language_remark"], decided["harness_attempt"], decided["reason"]) == (1, 1, "unchanged")
    assert markdown.reason == "described_language_remark"


def test_s20_case_4_the_cap_stops_pass_3_and_the_reason_stays_described_capped_with_the_mark_logged(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .0)
    source = chat(RU)
    run = Run(monkeypatch, source, [spend(monkeypatch, .02, described_in(KK, source)),
                                    spend(monkeypatch, .43, with_changed(described_in(KK, source), True))])
    markdown = run.run()
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert len(run.calls) == 2 and (decided["reason"], decided["language_remark"]) == ("description_cap", 1)
    assert markdown.reason == "described_capped"


@pytest.mark.parametrize("source,answer_text,remarked", [(KK, KK, False), (EN, EN, False), (RU, KK, True), (RU, RU, False), (RU, EN, True)])
def test_s20_a_description_in_the_files_language_gives_no_remark_and_another_gives_one(monkeypatch, source, answer_text, remarked):
    body = chat(source)
    run = Run(monkeypatch, body, [described_in(answer_text, body), {"fields": {}, "changed": False}])
    markdown = run.run()
    assert bool(language_rows(run)) is remarked
    assert markdown.reason == ("described_language_remark" if remarked else "described")


def test_s20_a_recordings_transcript_is_checked_too(monkeypatch):
    body = chat(RU)
    for text, remarked in ((RU, False), (KK, True)):
        run = Run(monkeypatch, body, [described_in(text, body), {"fields": {}, "changed": False}], media=True)
        markdown = run.run()
        assert bool(language_rows(run)) is remarked and markdown.reason == ("described_language_remark" if remarked else "described")
        prompt = run.calls[0]["prompt"]
        assert "- sections:" not in prompt and "<<SECTION" not in prompt and '"sections": [' not in prompt       # a recording has no sections line


def test_s20_a_source_under_200_letters_is_not_checked_and_its_prompt_is_unchanged(monkeypatch):
    short = chat(RU)[:150]
    assert language.language_hint(short) is None
    run = Run(monkeypatch, short, [described_in(KK, short), {"fields": {}, "changed": False}])
    run.run()
    assert not language_rows(run) and run.named("HARNESS_PASS_CHECKED")[0]["source_language"] == "-"
    assert "in the language of its main prose.\n" in run.calls[0]["prompt"] and ", Russian" not in run.calls[0]["prompt"]


def test_s20_the_draft_and_review_prompts_name_the_language_only_when_the_host_knows_it():
    view = chat(RU).encode()
    assert "Describe the work in the language of its main prose, Russian.\n" in hp.draft_prompt(view, (), True, "Russian")
    assert "not in the language of the file's main prose, Kazakh. Correct it" in hp.review_prompt(view, (), True, "Kazakh")
    assert "main prose.\n" in hp.draft_prompt(view, ()) and "main prose. Correct it" in hp.review_prompt(view, ())
    assert "{LANGUAGE}" not in hp.draft_prompt(view, ()) + hp.review_prompt(view, (), False, "English")


def test_s20_the_remark_is_no_claims_and_stays_out_of_the_idmap(monkeypatch):
    source = chat(RU)
    checked = hp.check(plan_of(source), described_in(KK, source), review=False, latest=None, sections=True)
    assert checked.language_remark and (checked.source_language, checked.description_language) == ("ru", "kk")
    assert "language" not in checked.idmap
    assert [(r["id"], r["path"], r["value"], r["reason"], r["kept"], r["published"]) for r in checked.remarks] == [
        ("language", "/fields", "kk", "wrong_language", True, "Russian")]
    assert checked.dropped == 0 and checked.kept == 7
    assert json.loads(json.dumps({"claims": checked.idmap, "remarks": hp.remarks_json(checked)}))["remarks"][0]["published"] == "Russian"


def test_s20_the_source_hint_reads_only_the_opening_262144_characters():
    opening = (chat(RU) + "\n") * 720
    body = opening + ("Today we reviewed the plan for the new project and the stock. " * 60_000)
    assert len(opening) > 262_144 and len(body) > 4 * 262_144
    assert hp.source_language(plan_of(body)) == language.language_hint(body[:262_144]) == "ru"
    assert language.language_hint(body) != "ru"           # the whole body would not be judged Russian
    two = (chat(RU) + "\n").encode()
    joined, view = two + b"x" * 10 + two, two + b" " * 10 + two
    plan = hv.prepare(joined, view, [(0, len(two)), (len(two) + 10, len(joined))], dict(HEADER), None, size_bound=False)
    assert hp.source_language(plan) == "ru"


# --- AC-28: broker rows are whole lines, in the order of the reservations --------------------------------------------------------

def test_ac28_1_eight_threads_write_40000_rows_of_2_to_8_kib_to_a_pipe_and_none_is_lost_or_split(tmp_path):
    """The child's 200 MB of rows go to a file and are read back one line at a time: the test process never holds them
    (collected whole they stayed resident, about 0.75 GiB, for the rest of the run: SPEC-099 fix round, M4)."""
    code = r'''
import json, sys, threading
sys.path.insert(0, %r)
from memory_os import harness_broker
def work(n):
    for i in range(5000):
        harness_broker._record("row", thread=n, number=i, text="x" * (2048 + (i * 37 + n * 101) %% 6144))
threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
for t in threads: t.start()
for t in threads: t.join()
''' % SRC
    rows_file = tmp_path / "rows.jsonl"
    with rows_file.open("wb") as out:
        done = subprocess.run([sys.executable, "-I", "-B", "-c", code], stdout=out, stderr=subprocess.PIPE, timeout=300)
    assert done.returncode == 0, done.stderr[-500:]
    seen, count = set(), 0
    with rows_file.open("rb") as rows:
        for line in rows:
            assert line.endswith(b"\n")
            row = json.loads(line)
            assert 2048 <= len(row["text"]) < 8192
            seen.add((row["thread"], row["number"]))
            count += 1
    assert count == 40_000 and seen == {(n, i) for n in range(8) for i in range(5000)}


def test_ac28_record_serialises_first_and_writes_one_line_under_the_lock(monkeypatch):
    writes = []

    class Out:
        def write(self, text):
            assert harness_broker.LOCK._is_owned()
            writes.append(text)

        def flush(self):
            assert harness_broker.LOCK._is_owned()
            writes.append("flush")

    monkeypatch.setattr(harness_broker.sys, "stdout", Out())
    harness_broker._record("request", role="generation", request=1)
    assert len(writes) == 2 and writes[0].endswith("\n") and writes[0].count("\n") == 1 and writes[1] == "flush"
    assert isinstance(harness_broker.LOCK, type(threading.RLock()))


def slow_upstream(first_delay):
    """The provider's answer, the first request's held for `first_delay` seconds, so that it is in flight while the second is decided."""
    inner = Upstream()
    calls = []

    def call(key, raw, deadline):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(first_delay)
        return inner(key, raw, deadline)
    call.bodies = inner.bodies
    return call


def request_of(size):
    return json.dumps({"model": harness_broker.MODEL, "max_tokens": 50, "messages": [{"role": "user", "content": "x" * size}]})


def two_requests(real_broker, monkeypatch, capsys):
    """A and B against the generation server's budget; the limit holds A's reservation but not A's and B's together. The `request`
    row of A is held 0.4 s in `_record`; B is posted 0.1 s after A."""
    size = 1000
    one = harness_broker.ceiling_reservation(len(harness_broker._json(
        harness_broker._generation_request(json.loads(request_of(size))))), 50)
    path = real_broker(slow_upstream(.8), request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES,
                       max_requests=harness_broker.PASSES_MAX_REQUESTS, limit=one * 1.5)
    original = harness_broker._record
    stamps = {}

    def held(event, **fields):
        if event == "request" and fields.get("request") == 1:
            time.sleep(.4)
        original(event, **fields)
        stamps.setdefault((event, fields.get("request")), time.monotonic())
        if event == "denied":
            stamps["denied"] = time.monotonic()

    monkeypatch.setattr(harness_broker, "_record", held)
    replies = {}

    def go(name, delay):
        time.sleep(delay)
        connection = Unix(path)
        connection.request("POST", "/v1/messages", request_of(size), {"Content-Type": "application/json"})
        response = connection.getresponse()
        replies[name] = (response.status, response.read(), time.monotonic())
        connection.close()

    threads = [threading.Thread(target=go, args=("A", 0)), threading.Thread(target=go, args=("B", .1))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    time.sleep(.2)
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return rows, replies, stamps


def test_ac28_2_a_reserved_first_is_logged_before_the_refusal_its_reservation_caused(real_broker, monkeypatch, capsys):
    rows, replies, stamps = two_requests(real_broker, monkeypatch, capsys)
    kinds = [(r["event"], r.get("request")) for r in rows]
    assert replies["A"][0] == 200 and replies["B"][0] == 429, replies
    denied = [r for r in rows if r["event"] == "denied"]
    requests = [r for r in rows if r["event"] == "request"]
    assert len(requests) == 1 and requests[0]["request"] == 1 and len(denied) == 1, kinds
    assert (denied[0]["reason"], denied[0]["status"], denied[0]["permanent"]) == ("budget", 429, False)
    assert rows.index(requests[0]) < rows.index(denied[0]), kinds
    assert replies["B"][2] >= stamps[("request", 1)], "B's refusal is answered only after A's row is written"


def test_ac28_3_the_meter_charges_a_and_reads_b_as_the_last_refusal(real_broker, monkeypatch, capsys):
    rows, replies, stamps = two_requests(real_broker, monkeypatch, capsys)
    meter = harness_worker._PilotBudget(5., .04, max_requests=harness_broker.PASSES_MAX_REQUESTS, max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES)
    seen = feed(meter, rows)
    assert 1 in meter.requests and meter.charge() > 0 and meter.last_refusal == ("budget", False) and not meter.budget_permanent
    assert [n for n, _ in seen].count("harness_model_request") == 1 and meter.refused["transient"] == 1


def test_ac28_4_the_checked_routes_review_and_structure_calls_keep_todays_rows(monkeypatch, capsys):
    refusing = harness_broker.Budget(0., 1)
    assert refusing.rows is False and refusing.lock is not harness_broker.LOCK
    with pytest.raises(harness_broker.Refused):
        refusing.reserve(100, 10)
    assert capsys.readouterr().out == ""                                            # a refusal writes no `denied` row here
    payload = harness_broker._base_request([{"role": "user", "content": "hi"}], 100, stream=False)
    call = harness_broker.Call("k" * 8, payload, harness_broker.Budget(10., 1), time.monotonic() + 10, "review")
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["event"] for r in rows] == ["request"] and rows[0]["role"] == "review" and list(rows[0]) == [
        "event", "role", "request", "request_bytes", "max_tokens", "charged_upper_usd", "basis"]
    assert call.request == 1
    for name, limit in (("_review", harness_broker.REVIEW_LIMIT), ("_structure", harness_broker.STRUCTURE_LIMIT)):
        monkeypatch.setattr(harness_broker.Budget, "reserve", lambda self, size, tokens, role=None, row=None: (_ for _ in ()).throw(
            harness_broker.Refused("budget", True)))
        with pytest.raises(harness_broker.Refused):
            getattr(harness_broker, name)("k" * 8, time.monotonic() + 5, "prompt")
        assert capsys.readouterr().out == ""
        monkeypatch.undo()
    server_budget = harness_broker.UnixServer.__init__.__code__.co_names
    assert "Budget" in server_budget


def test_ac28_the_generation_servers_budget_writes_whole_rows_for_a_success_and_each_refusal_kind():
    import io
    from contextlib import redirect_stdout
    budget = harness_broker.Budget(.01, 2, None, rows=True)      # a reservation of 4,000 tokens is about .0054
    assert budget.lock is harness_broker.LOCK
    out = io.StringIO()
    with redirect_stdout(out):
        first = budget.reserve(100, 4000, "generation")
        with pytest.raises(harness_broker.Refused):                       # for now: the first's reservation is in flight
            budget.reserve(100, 4000, "generation")
        budget.settle(first[1], first[1], first[2], first[3])
        with pytest.raises(harness_broker.Refused):                       # permanent: the settled spend plus this one passes the limit
            budget.reserve(100, 4000, "generation")
        budget.reserve(100, 10, "generation")
        with pytest.raises(harness_broker.Refused):
            budget.reserve(100, 10, "generation")
    rows = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [(r["event"], r.get("reason"), r.get("status"), r.get("permanent")) for r in rows] == [
        ("request", None, None, None), ("denied", "budget", 429, False), ("denied", "budget", 400, True), ("request", None, None, None),
        ("denied", "requests", 400, True)]
    assert [r["request"] for r in rows if r["event"] == "request"] == [1, 2] and all(r["role"] == "generation" for r in rows)
