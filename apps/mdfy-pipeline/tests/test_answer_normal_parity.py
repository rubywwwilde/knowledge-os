"""The search child's normalisation `n` equals the Harness's `_needle` on the parity samples (SPEC-091, "The check").

The child cannot import this package, so its `normal.py` is loaded by its path. The entity step is included. The child's check
then applies NFC and case folding to both sides, which `_needle` does not; that is tested in the child's own suite.
"""

import importlib.util
from pathlib import Path

import pytest

from memory_os.harness_validation import _needle

NORMAL = Path(__file__).resolve().parents[2] / "search" / "src" / "kos_search" / "normal.py"
SAMPLES = [
    "plain words", "  leading and trailing  ", "a&#39;b &#34;c&#34; &#183; &#46;", "&#9999; &amp; &#x27;", "‘one’ “two” „three‟ «four»",
    "range 1–2 − 3 — 4 ‐ 5", "wait… what…", "**bold** and __also__ and *single* and _single_", "tab\tand\nnewline\r\nand   spaces",
    "бассейн «10:30» — среда", "′prime″ and ‛one‚", "&#65; &#12345; &#; &# 39;", "", "   ", "**", "&#39;&#39;**x**",
    "fi­ nbsp em", "中文 «引用»", "a  &#39;  b",
]


@pytest.fixture(scope="module")
def child_normal():
    spec = importlib.util.spec_from_file_location("kos_search_normal_for_parity", NORMAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("sample", SAMPLES)
def test_the_childs_n_equals_the_harness_needle(child_normal, sample):
    assert child_normal.n(sample) == _needle(sample)


def test_the_child_adds_nfc_and_case_folding_to_both_sides(child_normal):
    assert child_normal.check_form("ÉCOLE") == child_normal.check_form("école")
    assert _needle("ÉCOLE") != _needle("école")
