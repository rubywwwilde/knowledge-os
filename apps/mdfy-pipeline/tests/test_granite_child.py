"""T-146 (SPEC-115): the Granite worker.

The pure tests run everywhere: the worker imports only the standard library, so its constants and its size rule
can be read with no Granite runtime. The worker tests run the real worker in the Granite runtime, in the macOS
sandbox with the network denied, on pages the tests draw themselves (invented text); they skip, and say so, when
`MEMORY_OS_GRANITE_PYTHON` and `MEMORY_OS_GRANITE_WEIGHTS` are not set. No model API is called; nothing leaves the Mac.
"""

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from memory_os.converters import granite_child as child

PYTHON = os.environ.get("MEMORY_OS_GRANITE_PYTHON", "")
WEIGHTS = os.environ.get("MEMORY_OS_GRANITE_WEIGHTS", "")
SANDBOX = "/usr/bin/sandbox-exec"
FONT = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
BOLD = Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
needs_granite = pytest.mark.skipif(
    not (PYTHON and WEIGHTS and Path(PYTHON).is_file() and Path(WEIGHTS).is_dir() and Path(SANDBOX).is_file()
         and FONT.is_file()),
    reason="the Granite runtime (MEMORY_OS_GRANITE_PYTHON, MEMORY_OS_GRANITE_WEIGHTS) is not configured")


def test_the_weights_table_is_the_pinned_one_and_its_manifest_digest_is_the_recorded_one():
    assert sorted(child.WEIGHTS) == ["chat_template.jinja", "config.json", "generation_config.json",
                                     "model.safetensors", "model.safetensors.index.json", "processor_config.json",
                                     "tokenizer.json", "tokenizer_config.json"]
    assert child.WEIGHTS["model.safetensors"] == "26ec996ed1a8790482751d935280d6c5e9cb19644032558a9abd213059d2e62f"
    assert child.manifest_sha256() == child.MANIFEST_SHA256 == \
        "d9cac68d421add665bf609e16862fa252172e6849dfa62128e0157fd7c6e0da9"


def test_the_constants_are_those_of_part_6():
    assert (child.GRANITE_MODEL, child.GRANITE_ROUTE, child.GRANITE_MAX_TOKENS, child.GRANITE_MAX_PIXELS,
            child.GRANITE_PAGE_MIN) == ("500m", "fine", 4096, 2_100_000, 15)


@pytest.mark.parametrize("size, expected", [
    ((1191, 1685), (1191, 1685)), ((1191, 1684), (1191, 1684)), ((1224, 1584), (1224, 1584)),
    ((1654, 2339), (1219, 1722)), ((1448, 2048), (1219, 1722)),
    ((1684, 2382), (1218, 1723)), ((1224, 2016), (1129, 1860)),
])
def test_the_size_rule_of_part_3(size, expected):
    assert child.scaled_size(*size) == expected


def test_the_size_rule_never_exceeds_the_limit_over_a_sweep():
    for width in range(300, 6001, 391):
        for height in range(300, 12001, 733):
            w, h = child.scaled_size(width, height)
            assert w * h <= child.GRANITE_MAX_PIXELS
            if width * height <= child.GRANITE_MAX_PIXELS:
                assert (w, h) == (width, height)


def test_a_png_header_gives_its_size_and_anything_else_gives_none():
    png = b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + (30).to_bytes(4, "big") + (20).to_bytes(4, "big")
    assert child.png_size(png) == (30, 20)
    assert child.png_size(b"\xff\xd8\xff" + bytes(30)) is None and child.png_size(b"") is None


def test_the_words_of_a_unit_are_runs_of_letters_and_digits_counted_from_zero():
    assert child.words_of("Смета: 85 000, ул. Абая_5") == [(0, "Смета"), (1, "85"), (2, "000"), (3, "ул"), (4, "Абая"),
                                                           (5, "5")]


def test_units_of_an_item_name_its_text_its_list_lines_and_its_cells():
    table = {"n": 3, "kind": "table", "rows": [[{"text": "a"}, {"text": "b"}], [{"text": "c"}]]}
    assert child.units_of(table) == [("c0.0", "a"), ("c0.1", "b"), ("c1.0", "c")]
    assert child.units_of({"n": 4, "kind": "list", "text": "one\ntwo"}) == [("m0", "one"), ("m1", "two")]
    assert child.units_of({"n": 5, "kind": "paragraph", "text": "text"}) == [("t", "text")]


def test_a_spoken_word_finds_its_item_word_and_only_the_low_ones_are_reported():
    blocks = [{"n": 1, "kind": "paragraph", "text": "Место: село Ажар"},
              {"n": 2, "kind": "table", "rows": [[{"text": "Полки"}, {"text": "85 000"}]]}]
    spoken = [("место", 0.99), ("село", 0.95), ("Ажар", 0.6873), ("Полки", 0.5), ("85", 0.99), ("000", 0.99)]
    low, aligned, unaligned = child.attach_words(blocks, spoken)
    assert low == [{"item": 1, "unit": "t", "ord": 2, "word": "Ажар", "p": 0.6873},
                   {"item": 2, "unit": "c0.0", "ord": 0, "word": "Полки", "p": 0.5}]
    assert (aligned, unaligned) == (6, 0)


def test_a_word_with_no_counterpart_has_no_probability_and_is_not_reported():
    blocks = [{"n": 1, "kind": "paragraph", "text": "alpha beta gamma"}]
    low, aligned, unaligned = child.attach_words(blocks, [("alpha", 0.1), ("gamma", 0.1)])
    assert [w["word"] for w in low] == ["alpha", "gamma"] and (aligned, unaligned) == (2, 1)


# ---- the real worker ----

def draw(size=(1191, 1685), text=True):
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", size, "white")
    if text:
        draw_ = ImageDraw.Draw(image)
        bold, plain = ImageFont.truetype(str(BOLD), 34), ImageFont.truetype(str(FONT), 26)
        draw_.text((100, 100), "Протокол собрания читателей", font=bold, fill="black")
        for number, line in enumerate(["Дата: 14 марта 2026 года. Место: село Акжар, библиотека.",
                                       "Председатель: Даурен Альжанов. Секретарь: Айгерим Сапарова.",
                                       "1. Слушали отчёт о работе библиотеки за зимний сезон.",
                                       "2. Решили открыть кружок чтения для школьников."]):
            draw_.text((100, 180 + 50 * number), line, font=plain, fill="black")
        for r, row in enumerate([["Статья", "Сумма"], ["Полки", "85 000"], ["Книги", "42 500"]]):
            for c, cell in enumerate(row):
                x, y = 100 + c * 350, 500 + r * 60
                draw_.rectangle([x, y, x + 350, y + 60], outline="black", width=2)
                draw_.text((x + 15, y + 15), cell, font=plain, fill="black")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def last_line(result):
    return result.stderr.decode().strip().splitlines()[-1]


def run_worker(pages, *, budget=120, weights=None, python=None):
    request = {"budget_seconds": budget, "pages": [
        {"key": key, "sha256": digest or hashlib.sha256(data).hexdigest(), "png": base64.b64encode(data).decode()}
        for key, data, digest in pages]}
    env = {"PATH": "/usr/bin:/bin", "GRANITE_WEIGHTS": weights or WEIGHTS, "HF_HUB_OFFLINE": "1",
           "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1",
           "TOKENIZERS_PARALLELISM": "false"}
    return subprocess.run([SANDBOX, "-p", "(version 1) (allow default) (deny network*)", python or PYTHON, "-I", "-B",
                           child.__file__], input=json.dumps(request).encode(), capture_output=True, env=env,
                          timeout=300)


@pytest.fixture(scope="module")
def reading():
    """One run on three inputs: a page with a table, a blank page and a page larger than the limit."""
    if not (PYTHON and WEIGHTS and Path(PYTHON).is_file() and Path(WEIGHTS).is_dir() and FONT.is_file()):
        pytest.skip("the Granite runtime is not configured")
    page, blank, large = draw(), draw(text=False), draw((1654, 2339))
    result = run_worker([("page", page, None), ("blank", blank, None), ("large", large, None)])
    assert result.returncode == 0, result.stderr[-300:]
    reply = json.loads(result.stdout)
    return {row["key"]: row for row in reply["pages"]} | {"_reply": reply}


@needs_granite
def test_the_worker_reads_a_page_with_a_heading_a_list_and_a_table_on_the_gpu_in_the_sandbox(reading):
    page, reply = reading["page"], reading["_reply"]
    assert page["outcome"] == "read" and page["scaled"] == 0 and page["dimensions"] == [1191, 1685]
    assert reply["manifest_sha256"] == child.MANIFEST_SHA256
    assert reply["versions"]["mlx-vlm"] == "0.8.4" and reply["versions"]["docling-core"] == "2.110.0"
    kinds = [item["kind"] for item in page["items"]]
    assert kinds[0] == "heading" and "list" in kinds and kinds[-1] == "table"
    table = page["items"][-1]
    assert [[cell["text"] for cell in row] for row in table["rows"]] == [["Статья", "Сумма"], ["Полки", "85 000"],
                                                                         ["Книги", "42 500"]]
    for item in page["items"]:
        left, top, right, bottom = item["box"]
        assert 0 <= left < right <= 512 and 0 <= top < bottom <= 512
    members = next(item for item in page["items"] if item["kind"] == "list")["members"]
    assert [m["marker"] for m in members] == ["1.", "2."] and all(m["ordered"] for m in members)
    assert page["tokens"] > 0 and reply["peak_mib"] > 0


@needs_granite
def test_every_word_the_worker_reports_is_at_a_place_that_holds_that_word(reading):
    page = reading["page"]
    places = {(item["n"], unit, ordinal): word for item in page["items"] for unit, text in child.units_of(item)
              for ordinal, word in child.words_of(text)}
    assert page["words"], "the page holds no word under 0.9"
    for found in page["words"]:
        assert places[(found["item"], found["unit"], found["ord"])] == found["word"] and 0 <= found["p"] < 0.9
    assert page["aligned"] > 0


@needs_granite
def test_a_blank_page_gives_no_item_and_a_page_over_the_limit_is_scaled_before_the_reading(reading):
    assert reading["blank"]["outcome"] in {"empty", "invalid"} and not reading["blank"]["items"]
    large = reading["large"]
    assert large["outcome"] == "read" and large["scaled"] == 1 and large["dimensions"] == [1654, 2339]


@needs_granite
def test_a_png_whose_digest_is_not_the_one_sent_is_refused_before_anything_loads():
    result = run_worker([("page", draw(), "0" * 64)])
    assert result.returncode == 1 and last_line(result) == "granite-child:input-invalid"


@needs_granite
def test_a_page_with_less_than_the_minimum_of_the_budget_left_is_not_started():
    result = run_worker([("page", draw((300, 300), text=False), None)], budget=10)
    assert result.returncode == 0
    assert [row["outcome"] for row in json.loads(result.stdout)["pages"]] == ["not_started"]


@needs_granite
def test_a_missing_weights_file_and_a_changed_one_are_named_and_load_nothing(tmp_path):
    missing = tmp_path / "missing"
    missing.mkdir()
    shutil.copyfile(Path(WEIGHTS) / "config.json", missing / "config.json")
    result = run_worker([("page", draw((300, 300), text=False), None)], weights=str(missing))
    assert last_line(result) == "granite-child:weights-unavailable"
    changed = tmp_path / "changed"
    changed.mkdir()
    for name in child.WEIGHTS:
        if name == "generation_config.json":
            (changed / name).write_bytes((Path(WEIGHTS) / name).read_bytes() + b" ")
        else:
            (changed / name).symlink_to(Path(WEIGHTS) / name)
    result = run_worker([("page", draw((300, 300), text=False), None)], weights=str(changed))
    assert result.returncode == 1 and last_line(result) == "granite-child:weights-mismatch"


@needs_granite
def test_a_folder_with_extra_files_is_loaded_through_the_eight_links_only(tmp_path):
    """The MTP heads, the card and the cache of the download sit beside the eight files and never reach the loader."""
    extra = tmp_path / "extra"
    extra.mkdir()
    for name in child.WEIGHTS:
        (extra / name).symlink_to(Path(WEIGHTS) / name)
    (extra / "model-mtp.safetensors").write_bytes(b"not a model")
    (extra / "mtp").mkdir()
    result = run_worker([("page", draw((300, 300), text=False), None)], weights=str(extra))
    assert result.returncode == 0, result.stderr[-200:]


# ---- the review's corrections (T-146) ----

def test_a_zero_dimension_is_read_at_one_pixel_at_least():
    assert child.scaled_size(0, 5) == (1, 5) and child.scaled_size(7, 0) == (7, 1)
    assert child.scaled_size(1, 5_000_000)[0] >= 1


class FakeTokenizer:
    """Decodes ids to text; id 9 is the first half of a character that the next id completes."""
    PIECES = {1: "ab", 2: " c", 3: "d", 9: "�", 10: "é"}

    def decode(self, ids, skip_special_tokens=False):
        out = ""
        for i, token in enumerate(ids):
            if token == 9 and i + 1 < len(ids) and ids[i + 1] == 10:
                continue
            out += self.PIECES[token]
        return out


def test_the_character_probabilities_keep_the_lowest_of_the_tokens_that_make_a_character():
    text, chars = child.char_probabilities(FakeTokenizer(), [1, 2, 3], [0.9, 0.5, 0.7])
    assert text == "ab cd" and chars == [0.9, 0.9, 0.5, 0.5, 0.7]
    text, chars = child.char_probabilities(FakeTokenizer(), [1, 9, 10], [0.9, 0.4, 0.8])
    assert text == "abé" and chars == [0.9, 0.9, 0.4]


@needs_granite
def test_a_key_value_item_becomes_a_paragraph_and_a_table_with_no_text_is_not_an_item():
    code = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import granite_child as c\n"
        "from docling_core.types.doc import DoclingDocument, TableData, TableCell\n"
        "from docling_core.types.doc.document import GraphData, GraphCell, GraphLink, GraphCellLabel\n"
        "d = DoclingDocument(name='x')\n"
        "cells = [GraphCell(label=GraphCellLabel.KEY, cell_id=1, text='Name', orig='Name'),\n"
        "         GraphCell(label=GraphCellLabel.VALUE, cell_id=2, text='Azhar', orig='Azhar')]\n"
        "d.add_key_values(graph=GraphData(cells=cells, links=[GraphLink(label='to_value', source_cell_id=1, target_cell_id=2)]))\n"
        "d.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[TableCell(text='', start_row_offset_idx=0,\n"
        "    end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1)]))\n"
        "print([(b['kind'], b.get('text')) for b in c.items_of(d)])\n")
    done = subprocess.run([PYTHON, "-I", "-c", code, str(Path(child.__file__).parent)], capture_output=True, text=True)
    assert done.stdout.strip() == "[('paragraph', 'Name Azhar')]", done.stderr


@needs_granite
def test_a_reply_under_the_token_limit_is_judged_by_the_deserializer_and_only_the_limit_makes_it_truncated():
    code = (
        "import sys\nsys.path.insert(0, sys.argv[1])\nimport granite_child as c\n"
        "t = '<doclang><text>Hello world</text></doclang>'\n"
        "print(c.analyse(t[:-len('</doclang>')], [], 50)[0], c.analyse(t[:-len('</doclang>')], [], c.GRANITE_MAX_TOKENS)[0])\n"
        "print(c.analyse(t + ' ', [0.9] * 60, 50)[0])\n")
    done = subprocess.run([PYTHON, "-I", "-c", code, str(Path(child.__file__).parent)], capture_output=True, text=True)
    assert done.stdout.split() == ["invalid", "truncated", "read"], done.stderr
