"""The shared escaping of source text for notes: stdlib only, no converter imports."""

import re

import pytest
from markdown_it import MarkdownIt

from memory_os.markdown_escape import escape_block, escape_inline

HOSTILE = ["<!-- open", "<div>x</div>", "```", "~~~", "> quote", "# head", "---", "===", "1. item", "2) item",
           "- item", "+ item", "    text", "\ttext", "[link](http://example.invalid)", "[[wiki]]",
           "![x](http://example.invalid/x.png)", "$x$", "*em*", "a | b", "&amp;", "\\", "`code`", "~~gone~~"]


STAND = "\ufffc"
STAND_IN_CASES = [f"x!{STAND}", f"x ^{STAND}", f"{STAND}(u)", f"{STAND}: u", f"!{STAND}(", f"a{STAND}!"]


CR_CASES = {
    "a\r# H": "a\r\\# H", "a\r\n# H": "a\r\n\\# H", "a\r  - x": "a\r\\- x", "x\r> q": "x\r\\> q",
    "a\r\r1. x": "a\r\r1\\. x", "a\r=\r": "a\r\\=\r", "a\r    code": "a\rcode",
    "Plan #\rx": "Plan \\#\rx", "\r": "\r", "\r\n": "\r\n",
}
CR_INPUTS = [*CR_CASES, "a\r2) x\r+ y\r\n- z", "a\r\n  \t> q\r   # h", "x #\r\ny ##\r"]


def unescape(text):
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def test_inline_escapes_each_special_character():
    assert escape_inline("\\`*_[]<$~|&") == "\\\\\\`\\*\\_\\[\\]\\<\\$\\~\\|\\&"
    assert escape_inline("plain text, 3.5 and e-mail # - >") == "plain text, 3.5 and e-mail # - >"


def test_block_escapes_line_start_markers_only_at_the_start():
    assert escape_block("# a\n> b\n- c\n+ d\n= e\n1. f\n2) g\nplain - not # here") == \
        "\\# a\n\\> b\n\\- c\n\\+ d\n\\= e\n1\\. f\n2\\) g\nplain - not # here"
    assert escape_block("3.5 is a number") == "3\\.5 is a number"  # a leading number marks a possible list


def test_block_removes_leading_spaces_and_tabs_of_every_line():
    assert escape_block("first\n    second\n\t\tthird\n  - item") == "first\nsecond\nthird\n\\- item"


@pytest.mark.parametrize("value", HOSTILE)
def test_escaped_text_is_inert_in_markdown_it(value):
    for text in (escape_block(value), f"before {escape_inline(value)} after", f"first\n{escape_block(value)}"):
        tokens = MarkdownIt("commonmark").enable("table").parse(text)
        flat = [child for token in tokens for child in [token, *(token.children or [])]]
        kinds = {t.type for t in flat}
        assert not kinds & {"html_block", "html_inline", "fence", "code_block", "blockquote_open", "hr",
                            "heading_open", "bullet_list_open", "ordered_list_open", "link_open", "image", "em_open",
                            "strong_open", "s_open", "code_inline"}, (value, kinds)


@pytest.mark.parametrize("value", HOSTILE)
def test_unescaping_gives_back_the_source_except_leading_whitespace(value):
    assert unescape(escape_block(value)) == value.lstrip(" \t")
    assert unescape(escape_inline(value)) == value


def test_obsidian_markers():
    assert escape_inline("50% off, 100%") == "50% off, 100%"
    assert escape_inline("%%comment%%") == "\\%\\%comment\\%\\%"
    assert escape_inline("a = b") == "a = b" and escape_inline("==mark==") == "\\=\\=mark\\=\\="
    assert escape_inline("see #tag and a#b, # x, ## y, #") == "see \\#tag and a#b, # x, ## y, \\#"
    assert escape_block("#tag\nnext #other") == "\\#tag\nnext \\#other"
    assert escape_block("## y") == "\\## y"


@pytest.mark.parametrize("value", HOSTILE + ["%%c%%", "==m==", "x #tag y", "^blockid", "see ^a-1 here", "2^3 and x^2", "50%", "  - a\n\t> b\n#t"]
                         + ["Plan #", "Plan ##", "Plan # ", "C #", "#", "a # b", "C#"] + STAND_IN_CASES + CR_INPUTS)
@pytest.mark.parametrize("function", [escape_inline, escape_block])
def test_the_map_places_every_source_character(function, value):
    escaped, offsets = function(value, with_map=True)
    assert escaped == function(value) and len(offsets) == len(value) + 1 and offsets[-1] == len(escaped)
    assert offsets == sorted(offsets)
    for index, character in enumerate(value):
        end = offsets[index + 1]
        piece = escaped[offsets[index]:end]
        assert piece in (character, "\\" + character, "") and (piece == "" or piece[-1] == character)
        if piece == "":
            assert function is escape_block and character in " \t"
    for start in range(len(value) + 1):
        for stop in range(start, len(value) + 1):
            assert unescape(escaped[offsets[start]:offsets[stop]]) == _kept(function, value, start, stop)


def _kept(function, value, start, stop):
    """The source range without the leading whitespace `escape_block` removes."""
    if function is escape_inline:
        return value[start:stop]
    kept, at_start = [], True
    for index, character in enumerate(value):
        if at_start and character in " \t":
            continue
        at_start = character in "\r\n"
        if start <= index < stop:
            kept.append(character)
    return "".join(kept)


def test_block_id_marker():
    assert escape_inline("^id") == "\\^id" and escape_inline("see ^a-1 and ^-x") == "see \\^a-1 and \\^-x"
    assert escape_inline("2^3, x^2, ^ , ^.") == "2^3, x^2, ^ , ^."
    assert escape_block("a\n^b") == "a\n\\^b"


# -- the same behaviour as the reference, and bounded memory ----------------------------------

import random  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import markdown_escape_reference as reference  # noqa: E402


@pytest.mark.parametrize("chunk", [1 << 16, 3, 1])
def test_the_implementation_matches_the_reference_on_random_text(monkeypatch, chunk):
    from memory_os import markdown_escape
    monkeypatch.setattr(markdown_escape, "CHUNK", chunk)  # a tiny chunk exercises the cuts of long texts
    generator = random.Random(20261123)
    alphabet = list(" \t\n#>-+=%^*_[]<$~|&\\.)0123456789aB!é\r(:\ufffc")
    for _ in range(6000):
        text = "".join(generator.choice(alphabet) for _ in range(generator.randint(0, 60)))
        for function in ("escape_inline", "escape_block"):
            new = globals()[function](text, with_map=True)
            old = getattr(reference, function)(text, with_map=True)
            assert new[0] == old[0] == getattr(reference, function)(text) == globals()[function](text), (function, text)
            assert list(new[1]) == old[1], (function, text)
            assert new[1] == old[1] and new[1][-1] == len(old[0]) and new[1][len(text) // 2:] == old[1][len(text) // 2:]


PURE_MEASURE = """
import resource, sys
sys.path[:0] = [{src!r}]
from memory_os.markdown_escape import escape_block
text = ("*_[%" * 2_000_000)[:8_000_000]
escaped, offsets = escape_block(text, with_map=True)
assert offsets[-1] == len(escaped) and len(escaped) > 8_000_000
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // (1 if sys.platform == "darwin" else 1024))
"""


def test_eight_million_escapable_characters_with_a_map_stay_under_200_mib():
    import pathlib
    src = str(pathlib.Path(__file__).resolve().parents[1] / "src")
    done = subprocess.run([sys.executable, "-I", "-c", PURE_MEASURE.format(src=src)], capture_output=True,
                          text=True, timeout=120)
    assert int(done.stdout.split()[0]) < 200 * 1024 * 1024, done.stderr[-500:]


def test_a_headings_closing_hash_run_is_escaped():
    assert escape_block("Plan #") == "Plan \\#" and escape_block("Plan ##") == "Plan \\##"
    assert escape_block("Plan # ") == "Plan \\# " and escape_block("C #") == "C \\#" and escape_block("#") == "\\#"
    assert escape_block("a # b") == "a # b" and escape_block("C#") == "C#" and escape_block("x\n## y") == "x\n\\## y"
    assert escape_inline("a ## y") == "a ## y"


@pytest.mark.parametrize("value", ["Plan #", "Plan ##", "#"])
def test_a_closing_hash_run_stays_in_the_heading_text(value):
    tokens = MarkdownIt("commonmark").parse("# " + escape_block(value))
    heading = next(t for t in tokens if t.type == "inline")
    assert unescape(heading.content) == value


def test_the_neighbours_of_a_stand_in_are_escaped_and_the_stand_in_is_not():
    assert escape_inline(f"x!{STAND}") == f"x\\!{STAND}" and escape_inline(f"x ^{STAND}") == f"x \\^{STAND}"
    assert escape_inline(f"{STAND}(u)") == f"{STAND}\\(u)" and escape_inline(f"{STAND}: u") == f"{STAND}\\: u"
    assert escape_inline(f"!{STAND}(") == f"\\!{STAND}\\(" and escape_inline(f"a{STAND}!") == f"a{STAND}!"


ITEMS = ["[Picture 1]", "[^1]", "[l](https://e.invalid)"]


@pytest.mark.parametrize("item", ITEMS)
@pytest.mark.parametrize("prefix", ["", "a "])
@pytest.mark.parametrize("case", STAND_IN_CASES)
def test_text_beside_a_generated_item_does_not_join_it(case, prefix, item):
    pieces = escape_block(prefix + case).split(STAND)
    text = item.join(pieces)
    parser = MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")
    flat = [child for token in parser.parse(text) for child in [token, *(token.children or [])]]
    kinds = [t.type for t in flat]
    assert "image" not in kinds and "definition" not in kinds, (case, item, kinds)
    assert kinds.count("link_open") <= (1 if item.startswith("[l]") else 0), (case, item, kinds)


@pytest.mark.parametrize("source", CR_CASES)
def test_a_cr_and_a_cr_lf_end_a_line_like_an_lf(source):
    assert escape_block(source) == CR_CASES[source] == reference.escape_block(source)
    kinds = {t.type for t in MarkdownIt("commonmark").enable("table").parse(escape_block(source))}
    assert not kinds & {"heading_open", "bullet_list_open", "ordered_list_open", "blockquote_open", "hr",
                        "code_block", "fence"}, (source, kinds)


def test_a_closing_run_ends_at_a_cr_and_the_heading_keeps_its_text():
    assert escape_inline("Plan #\r") == "Plan \\#\r" == reference.escape_inline("Plan #\r")
    heading = next(t for t in MarkdownIt("commonmark").parse("# " + escape_block("Plan #\rx")) if t.type == "inline")
    assert unescape(heading.content.split("\n")[0]) == "Plan #"


def test_what_a_cr_removes_has_zero_width_in_the_map():
    escaped, offsets = escape_block("a\r    code", with_map=True)
    assert escaped == "a\rcode" and offsets[2:7] == [2, 2, 2, 2, 2] and offsets[-1] == len(escaped)


def test_chunked_escaping_with_line_ends_equals_unchunked(monkeypatch):
    from memory_os import markdown_escape
    generator = random.Random(7)
    alphabet = list("ab #>-+=.)1 2\t\r\n%=^!(:*_[]\\\ufffc")
    texts = ["".join(generator.choice(alphabet) for _ in range(120)) for _ in range(1500)]
    whole = [escape_block(text, with_map=True) for text in texts]
    monkeypatch.setattr(markdown_escape, "CHUNK", 4)
    for text, (escaped, offsets) in zip(texts, whole):
        assert escape_block(text) == escaped
        assert not {t.type for t in MarkdownIt("commonmark").enable("table").parse(escaped)} & {
            "heading_open", "bullet_list_open", "ordered_list_open", "blockquote_open", "hr", "code_block",
            "fence", "html_block"}, text
