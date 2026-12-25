"""SPEC-118 part 2 (AC-3): what the worker does with the OCR scale, driven directly in the pinned interpreter
(`spec118_driver.py`), and what the host does with a worker reply that names another scale."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from PIL import Image

import spec118_pictures as pictures
import test_docling_holds_a10 as a10
import test_docling_image_trial as base
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_image_trial as trial

SOURCE = Path(__file__).resolve().parents[1] / "src" / "memory_os" / "converters"
DRIVER = Path(__file__).with_name("spec118_driver.py")


def drive(tmp_path, data, mode):
    png = tmp_path / "frame.png"
    png.write_bytes(data)
    env = {"PATH": os.defpath, "T325_TOKENIZER": a10.TOKENIZER, "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"),
           "HF_HUB_OFFLINE": "1", "ORT_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"}
    done = subprocess.run([a10.PYTHON, "-I", "-B", str(DRIVER), str(SOURCE / "docling_structured_child.py"),
                           str(SOURCE / "docling_image_trial.py"), mode, str(png)],
                          capture_output=True, env=env, timeout=300, check=False)
    assert done.returncode == 0, done.stderr.decode()[-2000:]
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


@a10.needs_worker
def test_the_worker_reads_a_frame_over_the_old_limit_at_its_scale_and_echoes_it(tmp_path):
    png = pictures.encode(Image.new("L", (2048, 1536), 255), "PNG")
    reply = drive(tmp_path, png, "plain")
    assert reply["ok"] and reply["metrics"]["ocr_scale_milli"] == 2254 and reply["converted"] == 1


@a10.needs_worker
def test_a_frame_within_the_old_limit_sets_nothing_and_echoes_3000(tmp_path):
    png = pictures.encode(Image.new("L", (1000, 1300), 255), "PNG")
    reply = drive(tmp_path, png, "plain")
    assert reply["ok"] and reply["metrics"]["ocr_scale_milli"] == 3000


@a10.needs_worker
@pytest.mark.parametrize("mode", ["other_model", "scale_not_3"])
def test_a_pipeline_that_is_not_the_one_the_pinned_runtime_builds_ends_the_worker_before_any_conversion(tmp_path, mode):
    png = pictures.encode(Image.new("L", (2048, 1536), 255), "PNG")
    reply = drive(tmp_path, png, mode)
    assert not reply["ok"] and reply["error"].endswith("image-ocr-scale-unavailable") and reply["converted"] == 0


@a10.needs_worker
def test_a_scale_that_lets_a_box_pass_the_strips_edge_fails_the_worker_where_the_edge_rule_does_not(tmp_path):
    data, _ = pictures.strip()
    forced = drive(tmp_path, data, "force:2998")
    assert not forced["ok"] and "ValueError" in forced["error"]
    rule = drive(tmp_path, data, "plain")
    assert rule["ok"] and rule["metrics"]["ocr_scale_milli"] == 2966
    assert all(0 <= b["l"] < b["r"] <= 1734 for b in rule["boxes"])


def test_a_worker_reply_that_names_another_scale_ends_the_attempt_binding_invalid(tmp_path, monkeypatch):
    def worker(cfg, kind, png, **kwargs):
        reply = base.worker_reply(png)
        reply["metrics"]["ocr_scale_milli"] = 2000 if reply["metrics"]["ocr_scale_milli"] != 2000 else 2001
        return reply

    monkeypatch.setattr(common, "read_worker", worker)
    with pytest.raises(common.ComparisonError, match="comparison_image_binding_invalid"):
        base.run(tmp_path, base.source_image(size=(1224, 1584)))
    monkeypatch.setattr(common, "read_worker", lambda c, k, p, **kw: base.worker_reply(p))
    (tmp_path / "same").mkdir()
    base.run(tmp_path / "same", base.source_image(size=(1224, 1584)))
