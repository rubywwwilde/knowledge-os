"""A unit reaches the answer writer whole: a note without an Enrich header is cut by its headings into units that each fit
their share of the answer's byte budget, so a fact in a long section is never left beyond the cut. Invented data only."""

from __future__ import annotations

import pytest

from kos_search.answer import MAX_PASSAGES, PASSAGE_BYTES, PASSAGES_BYTES, budget, passages_of
from kos_search.cut import cut_note
from kos_search.rank import unit_answer
from kos_search.store import Index
from support import body_region, check_units, content_id, note_id

BOUND = 2000   # a unit's UTF-8 bytes at most: the answer's 16,000 bytes over its 8 passages, written out so the old code fails here
FACT = "Запасной ключ от ворот семь хранит охранник Ерлан Сапаров в сейфе на втором этаже."


def section(number: int, fact: bool = False) -> str:
    """About 1,900 Cyrillic characters in paragraphs: over one unit's bytes, under the old 2,000-character unit."""
    paragraphs = [f"Смена {number}.{k}: склад принимает паллеты по графику, дежурный записывает номера машин, "
                  f"кладовщик сверяет накладные и ставит отметку в журнале приёмки до конца смены." for k in range(1, 11)]
    if fact:
        paragraphs.append(FACT)
    return f"## Раздел {number}\n\n" + "\n\n".join(paragraphs) + "\n"


def long_note() -> bytes:
    """No YAML header, so the reader falls back to `invalid_header` and cuts the note by its headings."""
    return ("# Журнал склада\n\n" + "\n".join(section(k, fact=k == 5) for k in range(1, 9))).encode()


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def test_a_fact_past_the_old_cut_of_a_long_section_reaches_the_writer_whole(index):
    raw = long_note()
    cut = cut_note(raw)
    assert (cut.reader, cut.refusal) == ("fallback", "invalid_header")
    cid = content_id("long-no-enrich")
    index.replace_note(cid, note_id(raw), 1, len(raw), cut)
    rows = {unit.unit_id: index.unit_rows([(cid, unit.unit_id)])[(cid, unit.unit_id)] for unit in cut.units}
    holder = next(unit_id for unit_id, row in rows.items() if FACT in row["text"])
    text = raw.decode()
    assert text.index(FACT) - text.index("## Раздел 5") > 800          # past the 800 characters a search card shows of its section
    others = [unit_id for unit_id in rows if unit_id != holder][:MAX_PASSAGES - 1]
    ranked = [*others, holder]                                          # the search found the fact's unit, last of the 8
    units = [unit_answer(rows[unit_id], 1.0, {"words"}, {"unit"}, rank) for rank, unit_id in enumerate(ranked, 1)]
    result = {"notes": [{"contentId": cid, "note": {"contentId": cid, "epoch": 1, "bytes": len(raw)}, "fileIds": ["f1"],
                         "kind": None, "topic": None, "units": units}]}
    chosen, _ = passages_of(result, transcripts=False)
    sent, over = budget(chosen, index)
    assert over == 0 and len(sent) == MAX_PASSAGES
    assert all(p["sentWhole"] for p in sent), [p["unitId"] for p in sent if not p["sentWhole"]]
    assert FACT in sent[-1]["_model"]
    assert sum(p["sentBytes"] for p in sent) <= PASSAGES_BYTES


def test_the_unit_bound_fills_the_answer_budget_exactly_at_eight_passages():
    from kos_search import semantic
    assert getattr(semantic, "UNIT_BYTES", None) == BOUND
    assert BOUND * MAX_PASSAGES <= PASSAGES_BYTES and BOUND <= PASSAGE_BYTES


@pytest.mark.parametrize("body", [
    "## Раздел\n\n" + "\n\n".join("Абзац номер %d о приёмке паллет на складе." % k for k in range(200)) + "\n",
    "## 区\n\n" + "仓库收货。" * 900 + "\n",                                 # one line, no white space
    "## Emoji\n\n" + "😀" * 1200 + "\n",
    "## Строка\n\n" + "Кладовщик сверил накладные, отметил приёмку. " * 120 + "\n",   # one long line of sentences
    "## Plain\n\n" + "A short line of plain words.\n" * 300,
])
def test_every_unit_of_a_note_without_enrich_fits_the_byte_bound_and_covers_the_body(body):
    raw = ("---\nkind: markdown\n---\n\n" + body).encode()
    cut = cut_note(raw)
    assert cut.reader == "fallback" and len(cut.units) > 1
    assert all(len(unit.text.encode()) <= BOUND and unit.note_end - unit.note_start <= BOUND for unit in cut.units)
    check_units(raw, cut, [body_region(raw)])


def test_a_long_line_is_cut_after_punctuation_and_a_space_not_inside_a_word():
    line = "Кладовщик сверил накладные, отметил приёмку. " * 120
    cut = cut_note(("## Строка\n\n" + line + "\n").encode())
    pieces = [unit.text for unit in cut.units][1:]                     # the first unit is the heading line
    words = set(line.replace(",", "").replace(".", "").split())
    assert len(pieces) > 2 and "".join(pieces).replace(" ", "") == line.replace(" ", "")
    for text in pieces[:-1]:
        assert text[-1] in ",." and text.split()[-1].strip(",.") in words, text[-20:]
    assert all(text.split()[0].strip(",.") in words for text in pieces)


def test_an_enrich_fragment_is_split_within_the_byte_bound_at_its_paragraphs():
    from kos_search.semantic import split_fragment
    text = "\n\n".join(section(k) for k in range(1, 3))
    ranges = list(split_fragment(text, 2000))
    assert len(ranges) > 2 and ranges[0][0] == 0 and ranges[-1][1] == len(text)
    assert all(len(text[a:b].encode()) <= BOUND for a, b, _ in ranges)
    assert all(text[b - 2:b] == "\n\n" for _, b, _ in ranges[:-1])        # each piece ends at a blank line


def test_a_line_of_a_script_without_spaces_is_cut_just_after_punctuation():
    line = "仓库今天收到三十箱货物，管理员已经签字。" * 60                 # invented; no white space anywhere
    cut = cut_note(("## 仓库\n\n" + line + "\n").encode())
    pieces = [unit.text for unit in cut.units]
    assert len(pieces) > 1 and "".join(pieces).replace("## 仓库", "").replace("\n", "") == line
    assert all(text[-1] in "，。" for text in pieces[:-1]), [text[-3:] for text in pieces]


def test_a_piece_without_spaces_never_ends_just_after_an_ascii_quote_mark():
    from kos_search.semantic import soft_end
    text = "仓库收货" * 30 + '"' + "仓库收货" * 30                           # invented; the only Po is an ASCII quote
    assert soft_end(text, 0, len(text)) == len(text)                     # no break after the quote: the hard cut stands
    text = "仓库收货。" + "仓库收货" * 30 + '"' + "仓库收货" * 30
    assert soft_end(text, 0, len(text)) == len(text)                     # the full stop sits in the first half: hard cut
    text = "仓库收货" * 20 + "。" + "仓库收货" * 10 + "'" + "仓库收货" * 5
    assert text[soft_end(text, 0, len(text)) - 1] == "。"               # the quote is skipped, the next candidate is taken
