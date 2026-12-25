"""SPEC-121 (AC-1, AC-9, AC-10): the worker's own functions in the pinned interpreter (`MEMORY_OS_T325_PYTHON`, skipped
without it), on the invented screenshots of the host's normalized frames and on inputs built with Docling's own types."""

import json
import os
from pathlib import Path

import pytest

import spec121_support as support
import test_docling_holds_a10 as a10

from memory_os.converters import docling_comparison as _comparison

# the folder the imported package lives in, so a copy on PYTHONPATH (a mutant) is the one the worker files come from
SOURCE = Path(_comparison.__file__).resolve().parent
DRIVER = Path(__file__).with_name("spec121_driver.py")
pytestmark = [a10.needs_worker, support.needs_fonts]


def drive(tmp_path, mode, data=None):
    args = [a10.PYTHON, "-I", "-B", str(DRIVER), str(SOURCE / "docling_structured_child.py"),
            str(SOURCE / "docling_image_trial.py"), mode]
    if data is not None:
        (tmp_path / "frame.png").write_bytes(data)
        args.append(str(tmp_path / "frame.png"))
    env = {"PATH": os.defpath, "T325_TOKENIZER": a10.TOKENIZER, "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"),
           "HF_HUB_OFFLINE": "1", "ORT_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"}
    import subprocess
    done = subprocess.run(args, capture_output=True, env=env, timeout=600, check=False)
    assert done.returncode == 0, done.stderr.decode()[-2000:]
    reply = json.loads(done.stdout.decode().strip().splitlines()[-1])
    assert reply["ok"], reply
    return reply


# ---- AC-1: no OCR word is lost and none is added ----

@pytest.mark.parametrize("seed", [2, 3, 4, 5])
def test_the_worker_keeps_every_word_the_ocr_read_and_adds_none_and_chunks_every_recovered_line(tmp_path, seed):
    lines, _ = support.SCREENSHOT_LOSS[seed]
    reply = drive(tmp_path, "measure", support.normalized(support.screenshot(seed)))
    assert (reply["lost_words"], reply["added_words"]) == (0, 0)
    recovered = [row for row in reply["rows"] if row["table_text_for"]]
    assert len(recovered) == lines and all(row["chunked"] for row in recovered)
    assert len({row["table_text_for"] for row in recovered}) == 1
    assert reply["metrics"]["table_text_recovered"] == lines and "table_text_dropped" not in reply["metrics"]
    if seed == 2:
        assert "Night shift tray 253" in [row["text"] for row in recovered]
        assert any(row["text"].startswith("Wednesday walnuts supplier balance") for row in recovered)


def test_a_screenshot_whose_table_loses_nothing_reports_no_recovery(tmp_path):
    reply = drive(tmp_path, "measure", support.normalized(support.screenshot(8)))
    assert (reply["lost_words"], reply["added_words"]) == (0, 0)
    assert not any(row["table_text_for"] for row in reply["rows"])
    assert not {"table_text_recovered", "table_text_dropped"} & set(reply["metrics"])


# ---- AC-9: a loss the rule cannot recover is counted ----

def test_a_line_the_rule_does_not_recover_is_counted_in_words_and_the_other_one_is_still_recovered(tmp_path):
    reply = drive(tmp_path, "drop_one", support.normalized(support.screenshot(2)))
    assert reply["metrics"]["table_text_recovered"] == 1
    assert reply["metrics"]["table_text_dropped"] == len("Night shift tray 253".split())
    assert reply["lost_words"] == reply["metrics"]["table_text_dropped"]


# ---- AC-10: the heading rule and the recovery on constructed inputs ----

def test_the_image_routes_heading_rule_marks_a_heading_an_owned_caption_and_a_text_in_a_picture_and_no_other(tmp_path):
    reply = drive(tmp_path, "heading_rules")
    assert reply["marks"] == sorted([reply["header"], reply["owned"], reply["inside"]])
    # a caption no item owns and a plain paragraph are never marked, chunked or not
    assert reply["loose"] not in reply["marks"] and reply["plain"] not in reply["marks"]
    assert reply["named_plain_when_chunked"] == reply["marks"]


def test_the_pdf_routes_marks_are_the_ones_it_always_gave(tmp_path):
    reply = drive(tmp_path, "pdf_marks")
    # the header, the caption the table owns and the text in the picture; not the loose caption
    assert reply["marked"] == ["#/texts/0", "#/texts/1", "#/texts/3"]
    assert "#/texts/2" in reply["unmarked"]


def test_a_cell_a_picture_cluster_also_holds_is_not_recovered_and_not_counted(tmp_path):
    reply = drive(tmp_path, "recover_with_picture")
    assert reply["found"]["lines"] == {} and reply["found"]["tables"] == []
    assert reply["texts"] == []


def test_a_cell_nothing_else_holds_is_recovered_as_one_text_right_after_its_table(tmp_path):
    reply = drive(tmp_path, "recover_without_picture")
    assert reply["texts"] == ["Night shift tray 253"]
    assert reply["found"]["lines"] == {"#/texts/0": "#/tables/0"}
    assert reply["found"]["tables"] == [{"page": 1, "table": "#/tables/0", "lines": 1, "dropped": 0}]
    assert reply["order"] == ["#/tables/0", "#/texts/0"]


def test_a_recovered_line_follows_its_table_whatever_its_box_and_the_page_is_ordered_without_it(tmp_path):
    reply = drive(tmp_path, "order")
    assert reply["order"] == ["#/tables/0", "#/tables/0:table-text", "#/texts/1", "#/texts/0"]
    assert reply["docling_order"] == {}


def test_a_two_window_pdf_numbers_the_recovered_texts_after_every_window_and_moves_no_other_reference(tmp_path):
    from PIL import Image
    import io

    frames = [Image.open(io.BytesIO(support.screenshot(seed))).convert("RGB") for seed in (4, 5)]
    out = io.BytesIO()
    frames[0].save(out, "PDF", resolution=150, save_all=True, append_images=frames[1:])
    pdf = tmp_path / "frame.png"
    pdf.write_bytes(out.getvalue())
    import subprocess
    results = {}
    for window in (1, 2):
        args = [a10.PYTHON, "-I", "-B", str(DRIVER), str(SOURCE / "docling_structured_child.py"),
                str(SOURCE / "docling_image_trial.py"), f"windows:{window}", str(pdf)]
        env = {"PATH": os.defpath, "T325_TOKENIZER": a10.TOKENIZER, "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"),
               "HF_HUB_OFFLINE": "1", "ORT_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"}
        done = subprocess.run(args, capture_output=True, env=env, timeout=900, check=False)
        results[window] = json.loads(done.stdout.decode().strip().splitlines()[-1])
        assert results[window]["ok"], results[window]
    one_pass, windowed = results[2], results[1]
    assert one_pass["recovered"] and len(windowed["recovered"]) == len(one_pass["recovered"])
    # no other reference changes with the windows, and the recovered texts are the last numbers in both
    assert windowed["ids"] == one_pass["ids"]
    others = [i for i in windowed["ids"] if i not in windowed["recovered"]]
    texts = sorted(int(i.rsplit("/", 1)[1]) for i in others if i.startswith("#/texts/"))
    assert min(int(i.rsplit("/", 1)[1]) for i in windowed["recovered"]) > texts[-1]
    assert set(windowed["recovered"]) <= set(windowed["chunked"])


def test_the_extractor_marks_a_text_inside_a_picture_region_and_no_other(tmp_path):
    reply = drive(tmp_path, "in_picture", support.screenshot(3))
    texts = [row for row in reply["rows"] if row["kind"] == "paragraph"]
    assert [row["id"] for row in texts if row["in_picture"]] == ["#/texts/0"]
    others = [row for row in reply["rows"] if row["id"] != "#/texts/0"]
    assert others and all(row["in_picture"] is None for row in others)
