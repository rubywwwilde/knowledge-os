"""The largest admitted inputs stay within the measured bounds (SPEC-014 AC-12)."""

import logging
import sys
from time import monotonic

import pytest

import image_fixtures
import trace_support
from conftest import reading
from memory_os.image_reader import read_host_image
from memory_os.visual_input import inspect_picture, normalize_picture


@pytest.fixture(scope="module")
def large(tmp_path_factory):
    root = tmp_path_factory.mktemp("large")
    return root, image_fixtures.build(root, large=True)


def test_the_largest_rgba_png_normalizes_within_time_and_memory(large):
    data = (large[0] / "largest.png").read_bytes()
    started = monotonic()
    out = normalize_picture(data, None, _report_rss=True)
    assert monotonic() - started < 10
    assert out.width * out.height <= 4_000_000 and out.max_rss_bytes < 2 * 1024 ** 3
    assert out.memory_guard == ("watchdog" if sys.platform == "darwin" else "rlimit")   # normalized under the 4 GiB limit


@pytest.mark.parametrize("name", ["pages_2000.tif", "pages_2000_same.tif"])
def test_a_2000_page_scan_inspects_fast_and_decodes_sixteen_units(large, stub, name):
    root, expect = large
    started = monotonic()
    info = inspect_picture((root / name).read_bytes())
    assert len(info.units) == 2000 and monotonic() - started < 2
    server = stub(lambda body: reading("Words"))
    handler = trace_support.Capture()
    logger = logging.getLogger("memory_os.image_reader")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        result = read_host_image(root / name, expect[name]["sha256"], roles=server.roles())
    finally:
        logger.removeHandler(handler)
    names = [trace_support.parse(line)[0] for line in handler.lines]
    assert result.reason is None and len(server.requests) == result.pictures["requests"] == 16
    assert names.count("PICTURE_NORMALIZED") == 16
    assert any("PICTURE_INSPECTED" in line and "units=2000" in line for line in handler.lines)
    # One line counts the 3,984 readings refused for the budget; the trace stays short (AC-28).
    refused = [line for line in handler.lines if "PICTURE_READINGS_REFUSED" in line]
    assert len(refused) == 1 and "reason=model_budget readings=3984 units=2000 first_picture=1" in refused[0]
    assert len(handler.lines) <= 120, len(handler.lines)
