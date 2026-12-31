"""The cut of a long text's note with parts (SPEC-076): a `contents` card per part, the part's title in the context."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from kos_search import store
from kos_search.cut import cut_note
from support import FIXTURES

MODULE = FIXTURES.parent.parent.parent / "mdfy-pipeline"
GOLDEN = MODULE / "tests" / "fixtures" / "pptx_v6" / "parts.md"
TEXT_GOLDEN = MODULE / "tests" / "fixtures" / "text_v6" / "parts.md"


@pytest.fixture(scope="module")
def long_raw(tmp_path_factory):
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not available to generate the long note")
    out = tmp_path_factory.mktemp("long") / "long.md"
    subprocess.run([uv, "run", "--locked", "python", "-B", "tests/parts_cases.py", "long", str(out)],
                   cwd=MODULE, check=True, capture_output=True, timeout=600)
    return out.read_bytes()


def contents_cards(cut):
    return [card for card in cut.cards if card.type == "contents"]


def test_the_cut_version_is_sixteen():
    assert store.CUT_VERSION == 16   # 16: every heading above a unit is in its context; 15: a unit holds at most `semantic.UNIT_BYTES` bytes; 14: a converted note's table reads as plain cells and a described unit's escapes are decoded (SPEC-106); 13: a recording's units hold the spoken words


@pytest.mark.parametrize("path", [GOLDEN, TEXT_GOLDEN], ids=["pptx", "text"])
def test_each_part_gets_one_contents_card_with_title_and_summary(path):
    cut = cut_note(path.read_bytes())
    assert cut.reader == "compact" and cut.refusal is None
    parts = {card.card_id: card for card in contents_cards(cut) if card.card_id.startswith("p")}
    assert sorted(parts) == ["p1", "p2", "p3"]
    assert parts["p1"].text == "Night [watch] crew 1 · What part 1 covers."
    assert parts["p2"].text == 'Berth "A" rules 2'      # the part without a summary: the title alone
    assert all(card.unit_id for card in parts.values())
    assert len([card for card in contents_cards(cut) if card.card_id.startswith("t")]) == 9


def test_a_units_context_names_its_part_between_the_topic_and_its_own_title():
    cut = cut_note(GOLDEN.read_bytes())
    def context(fragment):
        return next(unit.context for unit in cut.units if unit.unit_id.split(".")[0] == f"f{fragment}")

    assert context(5).endswith("Berth \"A\" rules 2 · Ledger — Q1 5")
    assert context(1).endswith("Night [watch] crew 1 · Quay & crane: schedule 1")


def test_the_long_note_has_65_part_cards_and_600_topic_cards(long_raw):
    cut = cut_note(long_raw)
    assert cut.reader == "compact"
    ids = [card.card_id for card in contents_cards(cut)]
    assert sum(i.startswith("p") for i in ids) == 65 and sum(i.startswith("t") for i in ids) == 600


MUTATIONS = {
    "a topic row not indented": ("\n  - Tides", "\n- Tides"),
    "a part row missing": ("- Berth &#34;A&#34; rules 2 [§5](#mdfy-v3-0-f5) <!--mdfy-v3-0-p2-->\n", ""),
    "a part anchor past its topics": ("anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}", "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f5]}"),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_a_malformed_tree_is_cut_by_headings_with_the_refusal_named(name):
    old, new = MUTATIONS[name]
    text = GOLDEN.read_text(encoding="utf-8")
    assert old in text
    cut = cut_note(text.replace(old, new, 1).encode("utf-8"))
    assert cut.reader == "fallback" and cut.attempted == "compact" and cut.refusal
    assert not any(card.card_id.startswith("p") for card in cut.cards)
