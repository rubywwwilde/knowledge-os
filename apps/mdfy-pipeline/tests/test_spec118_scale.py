"""SPEC-118 part 1 (AC-2): the OCR scale of a frame, the per-frame raster charge and the bounds that keep every frame
`normalize_picture` can make within it. No worker, no model: arithmetic on frame sizes."""

import math
import random

import pytest

from memory_os import visual_child
from memory_os.converters import docling_image_trial as trial

EXAMPLES = [((2048, 1536), 2254), ((944, 2048), 2531), ((1224, 1584), 2872), ((1448, 2048), 2322),
            ((1734, 15), 2966), ((2000, 2000), 2000), ((2048, 1953), 2000), ((1733, 15), 3000), ((1000, 1300), 3000)]


def render(side, k):
    return (side * k + 999) // 1000


def fits(width, height, k):
    w, h = render(width, k), render(height, k)
    return max(w, h) <= trial.RASTER_EDGE and w * h <= trial.RASTER_AREA


def inside(width, height, k):
    s = k / 1000
    return all(round(side * s) / s <= side for side in (width, height))


@pytest.mark.parametrize("size,milli", EXAMPLES)
def test_the_ocr_scale_of_the_examples_of_part_1(size, milli):
    assert trial.ocr_scale_milli(*size) == milli


@pytest.mark.parametrize("size,milli", EXAMPLES)
def test_each_scale_is_the_largest_below_3000_that_fits_and_keeps_boxes_inside(size, milli):
    width, height = size
    trial.raster_bytes(width, height)   # it passes the limit at its scales
    if milli == 3000:
        assert fits(width, height, 3000)
        return
    assert fits(width, height, milli) and inside(width, height, milli)
    for larger in range(milli + 1, 3000):
        assert not (fits(width, height, larger) and inside(width, height, larger)), larger


def test_the_edge_rule_gives_the_strip_2966_and_not_2998():
    # at 2.998 the render rounds up past the strip's side, so a box on its edge would come back outside the frame
    assert fits(1734, 15, 2998) and not inside(1734, 15, 2998)
    assert trial.ocr_scale_milli(1734, 15) == 2966 and inside(1734, 15, 2966)


def test_a_frame_within_the_old_limit_keeps_scale_3_and_its_charge():
    assert trial.ocr_scale_milli(1733, 15) == 3000
    assert trial.raster_bytes(1000, 1300) == sum(
        math.ceil(1000 * s) * math.ceil(1300 * s) * 8 for s in (1, 2, 3))


def test_raster_bytes_charges_scales_1_2_and_the_ocr_scale_with_the_same_bytes_a_unit():
    assert trial.raster_bytes(2048, 1536) == 253_738_488
    assert trial.raster_bytes(2000, 2000) == 288_000_000 <= trial.RASTER_BYTES


@pytest.mark.parametrize("size", [(2600, 2600), (2049, 2049), (5201, 10), (4000, 4001)])
def test_a_frame_that_does_not_fit_at_scale_2_is_refused(size):
    with pytest.raises(ValueError, match="comparison_image_raster_limit"):
        trial.raster_bytes(*size)


@pytest.mark.parametrize("size", [(0, 5), (5, -1), (5.0, 5)])
def test_a_size_that_is_not_a_positive_whole_number_is_refused(size):
    with pytest.raises(ValueError, match="comparison_image_raster_limit"):
        trial.raster_bytes(*size)


def test_every_frame_normalize_picture_can_make_fits_at_scale_2_and_within_the_per_frame_charge():
    # the bounds of the two modules: a later change of either fails here, not by holding pictures
    assert visual_child.MAX_EDGE * 2 <= trial.RASTER_EDGE
    assert visual_child.MAX_OUT_PIXELS * 4 <= trial.RASTER_AREA
    assert trial.raster_bytes(2000, 2000) <= trial.RASTER_BYTES
    assert 2000 * 2000 <= visual_child.MAX_OUT_PIXELS and 2000 <= visual_child.MAX_EDGE


def test_sampled_frames_above_the_old_limit_all_get_a_scale_of_at_least_2_and_no_box_can_pass_an_edge():
    rng = random.Random(118)
    sizes = [(rng.randint(1, visual_child.MAX_EDGE), rng.randint(1, visual_child.MAX_EDGE)) for _ in range(3000)]
    sizes += [(visual_child.MAX_EDGE, rng.randint(1, 1953)) for _ in range(300)]
    sizes += [(rng.randint(1, 1953), visual_child.MAX_EDGE) for _ in range(300)]
    checked = 0
    for width, height in sizes:
        if width * height > visual_child.MAX_OUT_PIXELS:
            continue
        milli = trial.ocr_scale_milli(width, height)
        assert 2000 <= milli <= 3000
        trial.raster_bytes(width, height)
        if milli < 3000:
            checked += 1
            assert fits(width, height, milli) and inside(width, height, milli)
        else:
            assert max(width, height) * 3 <= trial.RASTER_EDGE and width * height * 9 <= trial.RASTER_AREA
    assert checked > 500


def test_an_image_that_could_not_be_read_at_scale_2_has_no_ocr_scale():
    with pytest.raises(ValueError, match="comparison_image_raster_limit"):
        trial.ocr_scale_milli(2600, 2600)
