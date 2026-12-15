"""T-146 (SPEC-115): the Granite route on the service side, with the worker stubbed.

Nothing here calls a model, the network or the Granite runtime, except the tests marked `needs_granite`, which run the
real worker in its sandbox on an invented page and skip when `MEMORY_OS_GRANITE_PYTHON` and `MEMORY_OS_GRANITE_WEIGHTS`
are unset. The pages are invented; no real name, path or word of a document reaches a log line.
"""

import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

import pytest
from PIL import Image

from memory_os import harness_structured
from memory_os.door import UNIT_IDENTIFIERS
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import granite_child as child
from memory_os.converters import granite_route as route

PYTHON = os.environ.get("MEMORY_OS_GRANITE_PYTHON", "")
WEIGHTS = os.environ.get("MEMORY_OS_GRANITE_WEIGHTS", "")
SANDBOX = "/usr/bin/sandbox-exec"
needs_granite = pytest.mark.skipif(
    not (PYTHON and WEIGHTS and Path(PYTHON).is_file() and Path(WEIGHTS).is_dir() and Path(SANDBOX).is_file()),
    reason="the Granite runtime (MEMORY_OS_GRANITE_PYTHON, MEMORY_OS_GRANITE_WEIGHTS) is not configured")


class Trace:
    """A unit trace as the door builds it (`Door._run_step`): the identifiers of `door.UNIT_IDENTIFIERS` go with every
    line, so a fact of the same name is a duplicate keyword, a TypeError. The lines are kept without them."""

    def __init__(self):
        self.lines = []

    def __call__(self, importance, block, /, **facts):
        identifiers = dict.fromkeys(UNIT_IDENTIFIERS, "x")
        self._record(importance, block, **identifiers, **facts)

    def _record(self, importance, block, **facts):
        self.lines.append((importance, block, {k: v for k, v in facts.items() if k not in UNIT_IDENTIFIERS}))

    def of(self, block):
        return [facts for _, name, facts in self.lines if name == block]

    def blocks(self):
        return [name for _, name, _ in self.lines]


@pytest.fixture(autouse=True)
def clean_state():
    route.reset()
    yield
    route.reset()


@pytest.fixture
def on():
    state = route.State("/granite/python", "/granite/weights", "available", "-")
    route.install(state)
    return state


def png(width=40, height=60):
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


def box(left=10, top=10, right=100, bottom=20):
    return [left, top, right, bottom]


def paragraph(n, text, **extra):
    return {"n": n, "kind": "paragraph", "text": text, "box": box()} | extra


def heading(n, text, level=1):
    return {"n": n, "kind": "heading", "text": text, "level": level, "box": box()}


def table(n, rows):
    return {"n": n, "kind": "table", "box": box(),
            "rows": [[{"text": t, "rowspan": 1, "colspan": 1, "header": False} for t in row] for row in rows]}


def listing(n, lines):
    return {"n": n, "kind": "list", "text": "\n".join(lines), "box": box(),
            "members": [{"id": f"{n}:{i}", "marker": f"{i}.", "ordered": True, "box": box(10, 30 + i, 90, 40 + i)}
                        for i in range(1, len(lines) + 1)]}


def low(item, unit, ordinal, word, p):
    return {"item": item, "unit": unit, "ord": ordinal, "word": word, "p": p}


def candidate(ocr_texts=("Протокол собрания",), page=1, size=(40, 60)):
    data = png(*size)
    ocr = [{"id": f"#/texts/{i}", "kind": "paragraph", "text": text, "location": {"page": page}}
           for i, text in enumerate(ocr_texts)]
    return route.Candidate(key=f"p{page}", unit="page", ordinal=page, png=data, size=size, ocr_items=ocr,
                           prefix=f"granite:{page}:", locate=route._pdf_locator(page, 612.0, 792.0),
                           note_location={"page": page, "page_width": 612.0, "page_height": 792.0},
                           subject=f"page {page}")


def worker_row(blocks, words=(), outcome="read", **extra):
    return {"outcome": outcome, "items": blocks, "words": list(words), "tokens": 120, "scaled": 0, "duration_ms": 900,
            "aligned": 10, "unaligned": 0} | extra


def stub_worker(monkeypatch, rows, **reply):
    """The worker answers each page it is sent with the row for its key; `calls` records what was sent."""
    calls = []

    def call_worker(state, pages, budget):
        calls.append({"keys": [key for key, _, _ in pages], "budget": budget})
        return {"manifest_sha256": child.MANIFEST_SHA256, "versions": {"mlx-vlm": "0.8.4"}, "peak_mib": 1900,
                "pages": [{"key": key, "sha256": digest} | rows[key] for key, digest, _ in pages]} | reply

    monkeypatch.setattr(route, "call_worker", call_worker)
    return calls


def read_one(monkeypatch, blocks, words=(), ocr=("Протокол собрания",), **extra):
    stub_worker(monkeypatch, {"p1": worker_row(blocks, words, **extra)})
    cand = candidate(ocr)
    trace = Trace()
    result = route.read("pdf", "d" * 64, [cand], 1, None, trace)
    return result, result.pages["p1"], trace


# ---- the Kazakh rule, part 3 step 2 (AC-8) ----

def test_the_kazakh_rule_counts_each_occurrence_of_a_word_with_a_kazakh_only_letter():
    assert route.kazakh_counts("Сағат сағат қала. Рус слов нет") == (3, 6)
    assert route.kazakh_counts("Қала") == (1, 1)
    assert route.kazakh_counts("A Latin API with no Cyrillic") == (0, 0)


def test_the_thresholds_sit_at_their_edges():
    russian = "слово " * 98
    assert not route.is_kazakh_bearing("сағат қала " + russian)            # 2 words: under the floor of three
    assert route.is_kazakh_bearing("сағат қала өте " + "слово " * 147)     # 3 of 150: 2.0 %
    assert not route.is_kazakh_bearing("сағат қала өте " + "слово " * 150)  # 3 of 153: 1.96 %
    assert route.is_kazakh_bearing("қала " * 3)                            # a repeated word counts each time


def test_a_letter_found_in_ukrainian_or_a_latin_word_never_classes_a_page_and_a_mixed_token_counts_as_cyrillic():
    assert not route.is_kazakh_bearing("і " * 50 + "іі ііі")
    assert not route.is_kazakh_bearing("API таіn АРІ " * 20)
    assert route.kazakh_counts("қалаa қалаb қалаc") == (3, 3)   # Latin and Cyrillic letters in one token
    assert not route.is_kazakh_bearing("")                       # a page whose OCR found no text cannot be classed


def test_a_kazakh_bearing_page_is_kept_on_its_ocr_and_not_sent_unless_the_constant_says_so(on, monkeypatch):
    calls = stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "Қала сағат өте")])})
    cand = candidate(("Қала сағат өте", "қала"))
    trace = Trace()
    result = route.read("pdf", "d" * 64, [cand], 1, None, trace)
    assert calls == [] and result.kept_ocr == 1 and result.pages == {} and result.read() == {}
    assert trace.of("GRANITE_READ_STARTED") == [{"kind": "pdf", "pages": 0, "kept_ocr": 1, "budget_ms": pytest.approx(
        trace.of("GRANITE_READ_STARTED")[0]["budget_ms"])}]
    result.finish(trace)
    assert trace.blocks() == ["GRANITE_READ_STARTED"]
    monkeypatch.setattr(route, "GRANITE_KAZAKH", True)
    result = route.read("pdf", "d" * 64, [cand], 1, None, Trace())
    assert calls and result.kept_ocr == 0 and set(result.pages) == {"p1"}


# ---- the cross-check, part 5 point 3 (AC-6) ----

@pytest.mark.parametrize("granite, ocr", [
    ("Knowledge base", "Кnоwlеdgе base"),            # look-alike letters of the OCR are folded
    ("API", "АРІ"),
    ("1200 тенге", "1 200 тенге"),                    # a space inside a span
    ("поставке", "пост авке"),                        # a word split in two
    ("Ёлка", "елка"),                                 # ё and е, case
    ("Один два три четыре", "Пять шесть семь восемь девять"),   # a longer span is a layout difference
])
def test_these_are_not_disagreements(granite, ocr):
    assert route.disagreements(granite.split(), ocr.split()) == {}


def test_a_look_alike_the_list_does_not_hold_is_a_disagreement_and_the_text_stays_granites():
    # Cyrillic п against the Latin n is not one of the 14 folded letters (Amendment 2, ruling 1)
    assert "\u043f" not in "аеорсухкмтвніј"
    assert route.disagreements(["Knowledge"], ["К\u043f\u043e" + "wl\u0435dg\u0435"]) == {0: ["К\u043f\u043e" + "wl\u0435dg\u0435"]}


def test_a_substituted_word_is_a_disagreement_with_the_ocr_word_beside_it():
    found = route.disagreements("Оплата при подрядке товара".split(), "Оплата при поставке товара".split())
    assert found == {2: ["поставке"]}


# ---- the reading of a page (AC-4, AC-6) ----

def test_a_page_with_every_kind_renders_with_kinds_of_the_route_only_and_a_label_first(on, monkeypatch):
    blocks = [heading(1, "Протокол собрания", 2), paragraph(2, "Место: село Ажар"),
              listing(3, ["Слушали отчёт", "Решили открыть кружок"]),
              table(4, [["Статья", "Сумма"], ["Полки", "85 000"]]),
              paragraph(5, "Таблица 1", caption_for=4),
              {"n": 6, "kind": "code", "text": "x = 1", "box": box()},
              paragraph(7, "E = mc2")]
    result, reading, trace = read_one(monkeypatch, blocks, [low(2, "t", 2, "Ажар", 0.69)],
                                      ocr=("Протокол собрания", "Место: село Акжар", "Слушали отчёт Решили открыть кружок",
                                           "Статья Сумма Полки 85 000", "Таблица 1", "x = 1", "E = mc2"))
    assert reading.outcome == "read"
    kinds = {item["kind"] for item in reading.items}
    assert kinds <= cmp.ITEM_KINDS and "picture" not in kinds
    label, *items, uncertain = reading.items
    assert label["id"] == "granite:1:label" and label["supplement"] is True
    assert label["location"]["granite_note"] == "label" and label["location"]["origin"] == "generated"
    assert "local model" in label["text"] and "Granite" in label["text"] and "page 1" in label["text"]
    assert [item["id"] for item in items] == [f"granite:1:{n}" for n in range(1, 8)] == reading.ids
    assert uncertain["id"] == "granite:1:uncertain" and uncertain["location"]["granite_note"] == "uncertain"
    assert "Ажар" in uncertain["text"] and "Акжар" in uncertain["text"] and "0.69" in uncertain["text"]
    caption = items[4]
    assert caption["kind"] == "paragraph" and caption["location"]["caption_for"] == "granite:1:4"
    member = items[2]["location"]["members"][1]
    assert member["id"] == "granite:1:3:2" and member["marker"] == "2." and member["ordered"] is True
    for item in items:
        place = item["location"]
        assert place["origin"] == "granite" and place["page"] == 1 and place["bbox"]["coord_origin"] == "TOPLEFT"
        assert 0 <= place["bbox"]["l"] < place["bbox"]["r"] <= 612 and 0 <= place["bbox"]["t"] < place["bbox"]["b"] <= 792
    assert items[0]["location"]["bbox"] == {"l": 10 * 612 / 512, "t": 10 * 792 / 512, "r": 100 * 612 / 512,
                                            "b": 20 * 792 / 512, "coord_origin": "TOPLEFT"}
    # the items go through the route's own renderer
    body, records, _ = cmp.render(reading.items, "assets")
    assert "<table>" in body and "Ажар" in body and body.index("Granite") < body.index("Протокол")
    assert (reading.uncertain, reading.disagreed) == (1, 1)
    [line] = trace.of("GRANITE_PAGE_READ")
    assert line == {"page": 1, "outcome": "read", "items": 7, "tokens": 120, "uncertain": 1, "disagreed": 1,
                    "dropped": 0, "unaligned": 0, "scaled": 0, "class": "-", "duration_ms": 900}


def test_the_ocrs_word_is_in_the_body_so_a_search_for_it_finds_the_page(on, monkeypatch):
    _, reading, _ = read_one(monkeypatch, [paragraph(1, "Оплата при подрядке товара")],
                             ocr=("Оплата при поставке товара",))
    body, _, _ = cmp.render(reading.items, "assets")
    assert "поставке" in body and "подрядке" in body


def test_a_page_with_no_uncertain_word_has_no_list_item(on, monkeypatch):
    _, reading, _ = read_one(monkeypatch, [paragraph(1, "Протокол собрания")])
    assert [item["id"] for item in reading.items] == ["granite:1:label", "granite:1:1"]


def test_granites_own_text_is_unchanged_by_the_guard(on, monkeypatch):
    blocks = [paragraph(1, "Оплата при подрядке товара")]
    _, reading, _ = read_one(monkeypatch, blocks, [low(1, "t", 2, "подрядке", 0.5)],
                             ocr=("Оплата при поставке товара",))
    assert reading.items[1]["text"] == "Оплата при подрядке товара"


def test_a_list_over_a_hundred_entries_ends_with_the_count_of_the_rest(on, monkeypatch):
    words = [f"слово{i}" for i in range(130)]
    blocks = [paragraph(1, " ".join(words))]
    found = [low(1, "t", i, word, 0.5) for i, word in enumerate(words)]
    _, reading, _ = read_one(monkeypatch, blocks, found, ocr=("совсем другое",))
    lines = reading.items[-1]["text"].split("\n")
    assert len(lines) == 101 and lines[-1] == "and 30 more" and reading.uncertain == 130
    assert len(reading.record["uncertain"]) == 100


def test_the_receipt_keeps_the_probabilities_the_log_does_not(on, monkeypatch):
    result, reading, trace = read_one(monkeypatch, [paragraph(1, "Оплата при подрядке товара")],
                                      [low(1, "t", 2, "подрядке", 0.503)], ocr=("Оплата при поставке товара",))
    [entry] = reading.record["uncertain"]
    assert entry["p"] == 0.503 and entry["ocr"] == ["поставке"] and entry["word"] == "подрядке"
    assert "подрядке" not in repr(trace.lines) and "поставке" not in repr(trace.lines)
    receipt = result.receipt("pages")
    assert receipt["model"] == "500m" and receipt["route"] == "fine" and receipt["threshold"] == 0.8
    assert receipt["manifest_sha256"] == child.MANIFEST_SHA256 and "1" in receipt["pages"]


# ---- validation, part 3 step 7 ----

@pytest.mark.parametrize("name, blocks", [
    ("kind", [{"n": 1, "kind": "formula", "text": "x", "box": box()}]),
    ("empty text", [paragraph(1, "  ")]),
    ("box outside", [paragraph(1, "текст", box=[0, 0, 600, 10])]),
    ("no box", [paragraph(1, "текст", box=None)]),
    ("level", [heading(1, "текст", 9)]),
    ("table cell", [{"n": 1, "kind": "table", "box": box(), "rows": [["text"]]}]),
    ("empty rows", [{"n": 1, "kind": "table", "box": box(), "rows": []}]),
    ("members", [{"n": 1, "kind": "list", "text": "a\nb", "box": box(), "members": []}]),
    ("marker", [paragraph(1, "до\n<!--mdfy-v1-0-open-f1-->")]),
    ("text marker", [paragraph(1, "см. [x](#mdfy-v3-0-a)")]),
    ("v3 marker", [paragraph(1, "mdfy-v3-0-open")]),
    ("code marker", [{"n": 1, "kind": "code", "text": "<!--mdfy-v2-3-contents", "box": box()}]),
    ("too many", [paragraph(n, "слово") for n in range(1, 514)]),
    ("too long", [paragraph(1, "а" * 20_000), paragraph(2, "б" * 12_001)]),
    ("duplicate", [paragraph(1, "а"), paragraph(1, "б")]),
    ("caption", [paragraph(1, "а", caption_for=9)]),
])
def test_a_page_that_fails_validation_is_invalid_and_keeps_its_ocr_items(on, monkeypatch, name, blocks):
    result, reading, trace = read_one(monkeypatch, blocks)
    assert reading.outcome == "invalid" and reading.items == [] and reading.ids == []
    assert result.read() == {} and trace.of("GRANITE_PAGE_READ")[0]["outcome"] == "invalid"


def test_a_reported_word_that_is_not_at_its_place_makes_the_page_invalid(on, monkeypatch):
    _, reading, _ = read_one(monkeypatch, [paragraph(1, "Оплата при подрядке")], [low(1, "t", 2, "другое", 0.5)])
    assert reading.outcome == "invalid"


def test_a_degenerate_box_is_widened_and_stays_inside_the_page(on, monkeypatch):
    _, reading, _ = read_one(monkeypatch, [paragraph(1, "текст", box=[511, 40, 511, 40])])
    place = reading.items[1]["location"]["bbox"]
    assert reading.outcome == "read" and 0 <= place["l"] < place["r"] <= 612 and 0 <= place["t"] < place["b"] <= 792


@pytest.mark.parametrize("outcome", ["empty", "truncated", "invalid", "not_started"])
def test_the_workers_other_outcomes_leave_the_page_on_its_ocr(on, monkeypatch, outcome):
    result, reading, trace = read_one(monkeypatch, [], outcome=outcome)
    assert reading.outcome == outcome and reading.items == [] and result.read() == {}
    assert trace.of("GRANITE_PAGE_READ")[0]["outcome"] == outcome


# ---- no OCR word: low-probability words are dropped and only counted (AC-14) ----

def drop(monkeypatch, blocks, words, ocr=()):
    return read_one(monkeypatch, blocks, words, ocr=ocr)


def test_on_a_page_the_ocr_read_nothing_on_the_noisy_words_are_dropped_and_the_page_is_empty(on, monkeypatch):
    blocks = [paragraph(1, "الدخل 2021/2022")]
    result, reading, trace = drop(monkeypatch, blocks, [low(1, "t", 0, "الدخل", 0.02), low(1, "t", 1, "2021", 0.04),
                                                        low(1, "t", 2, "2022", 0.43)])
    assert reading.outcome == "empty" and reading.dropped == 3 and reading.items == []
    assert result.read() == {}
    assert trace.of("GRANITE_PAGE_READ")[0]["dropped"] == 3 and "الدخل" not in repr(trace.lines)


def test_a_dropped_word_leaves_punctuation_and_one_space_and_the_threshold_is_a_strict_under(on, monkeypatch):
    blocks = [paragraph(1, "один два три"), paragraph(2, "а — б")]
    _, reading, _ = drop(monkeypatch, blocks, [low(1, "t", 1, "два", 0.79), low(1, "t", 2, "три", 0.80),
                                               low(2, "t", 0, "а", 0.1)])
    texts = [item["text"] for item in reading.items if item["id"].endswith((":1", ":2"))]
    assert texts == ["один три", "— б"] and reading.dropped == 2


def test_a_word_twice_in_a_unit_loses_only_its_low_occurrence(on, monkeypatch):
    _, reading, _ = drop(monkeypatch, [paragraph(1, "налог налог сумма")],
                         [low(1, "t", 0, "налог", 0.5), low(1, "t", 1, "налог", 0.9)])
    assert reading.items[1]["text"] == "налог сумма"


def test_an_item_a_member_and_a_row_with_no_word_left_are_removed_and_ids_are_not_renumbered(on, monkeypatch):
    blocks = [paragraph(1, "шум"), paragraph(2, "слово остаётся"), listing(3, ["шум", "пункт"]),
              table(4, [["шум", "шум"], ["ячейка", "ещё"]])]
    words = [low(1, "t", 0, "шум", 0.1), low(3, "m0", 0, "шум", 0.1), low(4, "c0.0", 0, "шум", 0.1),
             low(4, "c0.1", 0, "шум", 0.1)]
    _, reading, _ = drop(monkeypatch, blocks, words)
    ids = [item["id"] for item in reading.items]
    assert ids == ["granite:1:label", "granite:1:2", "granite:1:3", "granite:1:4"]
    listed = reading.items[2]
    assert listed["text"] == "пункт" and [m["id"] for m in listed["location"]["members"]] == ["granite:1:3:2"]
    assert [[c["text"] for c in row] for row in reading.items[3]["rows"]] == [["ячейка", "ещё"]]


def test_a_table_with_no_word_left_goes_with_its_caption(on, monkeypatch):
    blocks = [paragraph(1, "слово"), table(2, [["шум"]]), paragraph(3, "подпись", caption_for=2)]
    _, reading, _ = drop(monkeypatch, blocks, [low(2, "c0.0", 0, "шум", 0.1)])
    assert [item["id"] for item in reading.items] == ["granite:1:label", "granite:1:1"]


def test_a_page_whose_ocr_holds_one_word_drops_nothing_and_symbols_alone_count_as_no_word(on, monkeypatch):
    blocks = [paragraph(1, "оплата при подрядке")]
    _, kept, _ = read_one(monkeypatch, blocks, [low(1, "t", 2, "подрядке", 0.3)], ocr=("слово",))
    assert kept.dropped == 0 and kept.items[1]["text"] == "оплата при подрядке"
    _, symbols, _ = read_one(monkeypatch, blocks, [low(1, "t", 2, "подрядке", 0.3)], ocr=("— / |", "№ ."))
    assert symbols.dropped == 1 and symbols.items[1]["text"] == "оплата при"
    assert route.ocr_words([]) == []


# ---- the call, its budget and its failures (AC-5, AC-7) ----

def test_the_budget_is_the_deadline_less_twenty_seconds_and_a_kill_comes_ten_seconds_before_the_deadline(monkeypatch):
    monkeypatch.setattr(route.docling_route, "timeout_seconds", lambda: 240)
    deadline = time.monotonic() + 100
    budget = route.budget_seconds(deadline)
    assert 79 < budget <= 80
    assert deadline - (time.monotonic() + budget + route.GRANITE_KILL_GRACE) >= 9.9
    assert route.budget_seconds(None) == 240
    monkeypatch.setattr(route.docling_route, "timeout_seconds", lambda: 30)
    assert route.budget_seconds(time.monotonic() + 1000) == 30


def test_with_under_fifteen_seconds_of_budget_no_worker_starts(on, monkeypatch):
    calls = stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст")])})
    trace = Trace()
    result = route.read("image", "d" * 64, [candidate()], 1, time.monotonic() + 34, trace)
    result.finish(trace)
    assert calls == [] and result.outcome == "timeout" and result.reason == "granite_no_time"
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["outcome"] == "timeout" and done["granite_reason"] == "granite_no_time" and done["count"] == 0
    assert route.active() is on                         # a timeout turns nothing off


@pytest.mark.parametrize("reason, outcome, off", [
    ("granite_metal_unavailable", "unavailable", True), ("granite_weights_unavailable", "unavailable", True),
    ("granite_weights_mismatch", "unavailable", True), ("granite_runtime_unavailable", "unavailable", True),
    ("granite_worker_timeout", "timeout", False), ("granite_worker_failed", "failed", False),
    ("granite_reply_invalid", "failed", False), ("granite_binding_invalid", "failed", False),
])
def test_a_failed_call_leaves_the_pages_on_their_ocr_and_only_a_missing_runtime_turns_granite_off(
        on, monkeypatch, reason, outcome, off):
    def call_worker(state, pages, budget):
        raise route.GraniteFailure(reason)

    monkeypatch.setattr(route, "call_worker", call_worker)
    trace = Trace()
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, trace)
    result.finish(trace)
    result.finish(trace)   # once
    assert result.read() == {}
    # every candidate page has its one line: the call's outcome for a call that started
    page = "timeout" if reason == "granite_worker_timeout" else "failed"
    assert [line["outcome"] for line in trace.of("GRANITE_PAGE_READ")] == [page]
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["outcome"] == outcome and done["granite_reason"] == reason and done["count"] == 0
    assert (route.active() is None) == off
    if off:
        assert trace.of("GRANITE_RUNTIME_CHECKED") == [{"outcome": "unavailable", "reason": "runtime_unavailable"}]
        assert route.read("pdf", "d" * 64, [candidate()], 1, None, Trace()) is None
    else:
        assert trace.of("GRANITE_RUNTIME_CHECKED") == []


def test_a_reply_whose_digest_is_not_the_one_sent_is_a_binding_failure(on, monkeypatch):
    def call_worker(state, pages, budget):
        return {"manifest_sha256": child.MANIFEST_SHA256, "versions": {}, "pages": [
            {"key": key, "sha256": "0" * 64} | worker_row([paragraph(1, "текст")]) for key, _, _ in pages]}

    monkeypatch.setattr(route, "call_worker", call_worker)
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, Trace())
    assert result.reason == "granite_binding_invalid" and result.read() == {}


@pytest.mark.parametrize("reply", [None, [], {"pages": []}, {"manifest_sha256": "x", "versions": {}, "pages": []}])
def test_a_reply_of_the_wrong_shape_is_invalid(on, monkeypatch, reply):
    monkeypatch.setattr(route, "call_worker", lambda state, pages, budget: reply)
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, Trace())
    assert result.reason == "granite_reply_invalid" and result.outcome == "failed"


def test_a_png_that_does_not_match_its_page_is_not_sent_and_is_invalid(on, monkeypatch):
    calls = stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст")])})
    wrong = candidate(size=(40, 60))
    wrong.size = (41, 60)
    trace = Trace()
    result = route.read("pdf", "d" * 64, [wrong], 1, None, trace)
    assert calls == [] and result.pages["p1"].outcome == "invalid"
    assert trace.of("GRANITE_PAGE_READ")[0]["outcome"] == "invalid"


def test_the_fault_of_the_environment_under_the_doors_unit_trace_gives_the_trace_of_ac_7(monkeypatch):
    digest = "d" * 64
    route.install(route.State("/p", "/w", "available", "-", frozenset({digest})))
    calls = stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст")]), "p2": worker_row([paragraph(1, "текст")])})
    inner = Trace()
    result = route.read("pdf", digest, [candidate(), candidate(page=2)], 2, None, inner)
    result.finish(inner)
    assert calls == [] and result.reason == "granite_metal_unavailable"
    fired = inner.of("FAULT_FIRED")
    assert len(fired) == 1 and fired[0]["step"] == "granite" and fired[0]["mode"] == "raise"
    [finished] = inner.of("GRANITE_READ_FINISHED")
    assert finished["outcome"] == "unavailable" and finished["granite_reason"] == "granite_metal_unavailable"
    assert [line["outcome"] for line in inner.of("GRANITE_PAGE_READ")] == ["not_started", "not_started"]
    [checked] = inner.of("GRANITE_RUNTIME_CHECKED")
    assert checked["outcome"] == "unavailable" and checked["reason"] == "runtime_unavailable"
    assert inner.blocks().index("FAULT_FIRED") < inner.blocks().index("GRANITE_READ_FINISHED") < inner.blocks().index("GRANITE_RUNTIME_CHECKED")
    assert route.read("pdf", "e" * 64, [candidate()], 1, None, Trace()) is None   # off


def test_a_worker_that_never_returns_is_killed_at_the_budget_plus_the_grace(tmp_path, monkeypatch):
    sleeper = tmp_path / "python"
    sleeper.write_text("#!/bin/sh\nsleep 30\n")
    sleeper.chmod(sleeper.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(route, "GRANITE_KILL_GRACE", 1)
    state = route.State(str(sleeper), str(tmp_path), "available", "-")
    started = time.monotonic()
    with pytest.raises(route.GraniteFailure) as caught:
        route.call_worker(state, [("p1", "0" * 64, png())], 1)
    assert caught.value.reason == "granite_worker_timeout" and 1.5 < time.monotonic() - started < 8


@pytest.mark.parametrize("script, reason", [
    ("echo granite-child:metal-unavailable >&2; exit 1", "granite_metal_unavailable"),
    ("echo granite-child:weights-mismatch >&2; exit 1", "granite_weights_mismatch"),
    ("echo granite-child:worker-ValueError >&2; exit 1", "granite_worker_failed"),
    ("echo ModuleNotFoundError >&2; exit 1", "granite_runtime_unavailable"),
    ("echo not json; exit 0", "granite_reply_invalid"),
    ("kill -9 $$", "granite_worker_failed"),
])
def test_the_workers_last_stderr_line_names_the_reason(tmp_path, script, reason):
    fake = tmp_path / "python"
    fake.write_text(f"#!/bin/sh\n{script}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    state = route.State(str(fake), str(tmp_path), "available", "-")
    with pytest.raises(route.GraniteFailure) as caught:
        route.call_worker(state, [("p1", "0" * 64, png())], 20)
    assert caught.value.reason == reason


# ---- the start check, part 4 (AC-3) ----

def fake_python(tmp_path, code):
    path = tmp_path / f"python{code}"
    path.write_text(f"#!/bin/sh\nexit {code}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def weights_folder(tmp_path, complete=True):
    folder = tmp_path / "weights"
    folder.mkdir(exist_ok=True)
    for name in child.WEIGHTS:
        if complete or name != "model.safetensors":
            (folder / name).write_bytes(b"x")
    return str(folder)


def check(environ, **options):
    trace = Trace()
    state = route.start_check(trace, environ=environ, **options)
    [line] = trace.of("GRANITE_RUNTIME_CHECKED")
    assert trace.lines[0][0] == 9 and set(line) == {"outcome", "reason", "swept"}
    return state, line


def test_the_route_is_off_until_the_start_check_has_run():
    assert route.active() is None and route.read("pdf", "d" * 64, [candidate()], 1, None, Trace()) is None


def test_the_start_check_names_the_first_reason_granite_is_off(tmp_path):
    folder = weights_folder(tmp_path)
    good = fake_python(tmp_path, 0)
    cases = [
        ({}, {"reason": "not_configured"}),
        ({route.PYTHON_SETTING: good}, {"reason": "not_configured"}),
        ({route.PYTHON_SETTING: good, route.WEIGHTS_SETTING: folder}, {"docling_available": False,
                                                                       "reason": "docling_unavailable"}),
        ({route.PYTHON_SETTING: "relative/python", route.WEIGHTS_SETTING: folder}, {"reason": "interpreter_missing"}),
        ({route.PYTHON_SETTING: str(tmp_path / "none"), route.WEIGHTS_SETTING: folder}, {"reason": "interpreter_missing"}),
        ({route.PYTHON_SETTING: good, route.WEIGHTS_SETTING: weights_folder(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, False)},
         {"reason": "weights_missing"}),
        ({route.PYTHON_SETTING: good, route.WEIGHTS_SETTING: "relative"}, {"reason": "weights_missing"}),
        ({route.PYTHON_SETTING: fake_python(tmp_path, 1), route.WEIGHTS_SETTING: folder}, {"reason": "interpreter_broken"}),
        ({route.PYTHON_SETTING: fake_python(tmp_path, 4), route.WEIGHTS_SETTING: folder}, {"reason": "interpreter_broken"}),
        ({route.PYTHON_SETTING: fake_python(tmp_path, 3), route.WEIGHTS_SETTING: folder}, {"reason": "metal_unavailable"}),
    ]
    for environ, expected in cases:
        options = {"docling_available": expected.get("docling_available", True)}
        state, line = check(environ, **options)
        assert line == {"outcome": "unavailable", "reason": expected["reason"], "swept": 0}
        assert route.active() is None and state.outcome == "unavailable"


@pytest.mark.skipif(not Path(SANDBOX).is_file(), reason="the macOS sandbox is not here")
def test_a_probe_that_exits_zero_makes_granite_available_and_the_state_is_installed(tmp_path):
    state, line = check({route.PYTHON_SETTING: fake_python(tmp_path, 0), route.WEIGHTS_SETTING: weights_folder(tmp_path)},
                        docling_available=True, fault_digests=["a" * 64])
    assert line == {"outcome": "available", "reason": "-", "swept": 0} and route.active() is state
    assert state.fault_digests == frozenset({"a" * 64})


def test_the_sandbox_missing_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(route, "SANDBOX", str(tmp_path / "no-sandbox"))
    _, line = check({route.PYTHON_SETTING: fake_python(tmp_path, 0), route.WEIGHTS_SETTING: weights_folder(tmp_path)},
                    docling_available=True)
    assert line["reason"] == "sandbox_missing"


@needs_granite
def test_with_the_real_runtime_the_start_check_proves_metal_in_the_sandbox_in_a_second_at_most():
    started = time.monotonic()
    state, line = check({route.PYTHON_SETTING: PYTHON, route.WEIGHTS_SETTING: WEIGHTS}, docling_available=True)
    assert line == {"outcome": "available", "reason": "-", "swept": 0} and route.active() is state
    assert time.monotonic() - started < 5
    assert PYTHON not in repr(line) and WEIGHTS not in repr(line)


@needs_granite
def test_the_probe_imports_neither_mlx_vlm_nor_docling_core():
    tail = "\nimport sys\nprint('mlx_vlm' in sys.modules, 'docling_core' in sys.modules, 'mlx.core' in sys.modules)\n"
    result = subprocess.run([PYTHON, "-I", "-B", "-c", route.PROBE_CODE + tail], capture_output=True, timeout=30)
    assert result.returncode == 0 and result.stdout.decode().split() == ["False", "False", "True"]


# ---- the Harness (AC-12) ----

def test_the_harness_masks_the_label_and_the_list_on_every_kind_and_the_granite_items_of_a_scan_read_picture():
    pdf = {"kind": "pdf", "items": [
        {"id": "full-page-scan:1", "kind": "picture", "location": {"page": 1, "picture": 1}},
        {"id": "granite:1:label", "kind": "paragraph", "location": {"page": 1, "granite_note": "label"}},
        {"id": "granite:1:1", "kind": "paragraph", "location": {"page": 1, "origin": "granite"}},
        {"id": "granite:1:uncertain", "kind": "list", "location": {"page": 1, "granite_note": "uncertain"}},
        {"id": "#/texts/9", "kind": "paragraph", "location": {"page": 2}}], "office": {"slots": []}}
    assert harness_structured._duplicate_readings(pdf) == {"granite:1:label", "granite:1:uncertain"}
    image = {"kind": "image", "items": [
        {"id": "picture-1/granite/label", "kind": "paragraph", "location": {"picture": 1, "granite_note": "label"}},
        {"id": "picture-1/granite/1", "kind": "paragraph", "location": {"picture": 1, "origin": "granite"}},
        {"id": "picture-1/#/texts/0", "kind": "paragraph", "location": {"picture": 1, "docling_ref": "#/texts/0"}},
        {"id": "picture-1/scan", "kind": "paragraph", "location": {"picture": 1, "origin": "page_model", "mode": "scan"}},
        {"id": "picture-2/granite/1", "kind": "paragraph", "location": {"picture": 2, "origin": "granite"}}]}
    assert harness_structured._duplicate_readings(image) == {"picture-1/granite/label", "picture-1/granite/1",
                                                              "picture-1/#/texts/0"}
    other = {"kind": "docx", "items": [{"id": "x", "kind": "paragraph", "location": {"granite_note": "label"}}]}
    assert harness_structured._duplicate_readings(other) == {"x"}


# ---- chunk proposals, part 3 step 8 ----

def test_a_proposal_names_the_pages_granite_items_in_place_of_its_ocr_items_once():
    class Reading:
        ids = ["granite:2:1", "granite:2:2"]

    page_of = {"#/a": 1, "#/b": 2, "#/c": 2, "#/d": 3, "granite:2:1": 2, "granite:2:2": 2}
    replaced = {"#/b": list(Reading.ids), "#/c": list(Reading.ids)}
    assert route.rewrite_proposals([["#/a"], ["#/b", "#/c"], ["#/d"]], replaced, {2: Reading}, page_of) == [
        ["#/a"], ["granite:2:1", "granite:2:2"], ["#/d"]]


def test_a_page_no_proposal_named_gets_one_before_the_first_proposal_of_a_later_page():
    class Reading:
        def __init__(self, *ids):
            self.ids = list(ids)

    page_of = {"#/a": 1, "#/d": 3, "g2": 2, "g4": 4}
    out = route.rewrite_proposals([["#/a"], ["#/d"]], {}, {2: Reading("g2"), 4: Reading("g4")}, page_of)
    assert out == [["#/a"], ["g2"], ["#/d"], ["g4"]]


# ---- the review's corrections (T-146) ----

@pytest.mark.parametrize("damage", [
    {"tokens": "many"}, {"tokens": True}, {"scaled": 1.5}, {"duration_ms": float("nan")}, {"tokens": -1},
])
def test_a_malformed_number_in_a_page_row_makes_the_reply_invalid_and_the_page_keeps_its_ocr(on, monkeypatch, damage):
    result, _, _ = None, None, None
    stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст страницы")], **damage)})
    trace = Trace()
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, trace)
    result.finish(trace)
    assert result.reason == "granite_reply_invalid" and result.read() == {}
    assert trace.of("GRANITE_READ_FINISHED")[0]["granite_reason"] == "granite_reply_invalid"


@pytest.mark.parametrize("word, extra", [
    (low(1, "t", 0, "текст", float("nan")), {}), (low(1, "t", 0, "текст", "high"), {}),
    (low(1, "t", 0, "текст", 0.5), {"peak_mib": float("inf")}), (low(1, "t", 0, "текст", 0.5), {"peak_mib": "big"}),
])
def test_a_non_finite_probability_or_peak_never_reaches_the_receipt(on, monkeypatch, word, extra):
    stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст страницы")], [word])}, **extra)
    trace = Trace()
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, trace)
    assert result.reason == "granite_reply_invalid" and result.read() == {}
    import json
    json.dumps(result.receipt("pages"), allow_nan=False)


def test_an_unforeseen_error_in_the_reply_handling_is_an_invalid_reply_not_a_failed_file(on, monkeypatch):
    stub_worker(monkeypatch, {"p1": worker_row([paragraph(1, "текст")])})
    monkeypatch.setattr(route, "build_reading", lambda *a: 1 / 0)
    result = route.read("pdf", "d" * 64, [candidate()], 1, None, Trace())
    assert result.reason == "granite_reply_invalid" and result.read() == {}


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_a_reply_with_a_json_constant_that_is_not_a_number_is_invalid(tmp_path, constant):
    fake = tmp_path / "python"
    fake.write_text(f'#!/bin/sh\necho \'{{"peak_mib": {constant}}}\'\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    with pytest.raises(route.GraniteFailure) as caught:
        route.call_worker(route.State(str(fake), str(tmp_path), "available", "-"), [("p1", "0" * 64, png())], 30)
    assert caught.value.reason == "granite_reply_invalid"


def test_dropping_a_word_collapses_only_the_whitespace_left_where_it_stood(on, monkeypatch):
    code = {"n": 1, "kind": "code", "text": "def f(x):\n    return  x  +  1\n\n    pass", "box": box()}
    text = {"n": 2, "kind": "paragraph", "text": "первая строка\nвторая  шум  строка\nшум третья", "box": box()}
    words = [low(1, "t", 3, "return", 0.1), low(2, "t", 3, "шум", 0.1), low(2, "t", 5, "шум", 0.1)]
    _, reading, _ = drop(monkeypatch, [code, text], words)
    kept = {item["id"]: item["text"] for item in reading.items if item["id"].endswith((":1", ":2"))}
    assert kept["granite:1:1"] == "def f(x):\n    x  +  1\n\n    pass"
    assert kept["granite:1:2"] == "первая строка\nвторая строка\nтретья"


def test_a_unit_no_word_was_dropped_from_is_unchanged_to_the_byte(on, monkeypatch):
    original = "  строка  с   пробелами \n\n  и  отступом"
    _, reading, _ = drop(monkeypatch, [paragraph(1, original), paragraph(2, "шум текст")], [low(2, "t", 0, "шум", 0.1)])
    assert reading.items[1]["text"] == original


def test_the_picture_boxes_map_to_the_frame_and_the_digest_bound_is_the_frames_not_the_scaled_one(on, monkeypatch):
    from memory_os.converters import docling_image_trial as image
    locate = image.picture_locator(1, (1654, 2339), (827, 1169.5), "f" * 64)
    corner = locate([0, 0, 1, 1])
    assert (corner["bbox"]["l"], corner["bbox"]["t"]) == (0, 0)
    middle = locate([256, 256, 300, 300])
    assert (middle["bbox"]["l"], middle["bbox"]["t"]) == (827, 1169.5)
    assert middle["pixel_sha256"] == "f" * 64 and middle["page"] == 1
    # The worker scales to about 2 MP and says so; the host binds the digest of the PNG it sent and accepts the reply.
    import hashlib
    cand = candidate()
    sent = []

    def call_worker(state, pages, budget):
        sent.extend(pages)
        return {"manifest_sha256": child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1, "pages": [
            {"key": key, "sha256": digest} | worker_row([paragraph(1, "текст страницы")], scaled=1,
                                                         dimensions=[1219, 1722]) for key, digest, _ in pages]}

    monkeypatch.setattr(route, "call_worker", call_worker)
    result = route.read("pdf", "d" * 64, [cand], 1, None, Trace())
    assert [digest for _, digest, _ in sent] == [hashlib.sha256(cand.png).hexdigest()]
    assert result.pages["p1"].outcome == "read" and result.pages["p1"].scaled == 1

    def other(state, pages, budget):
        return {"manifest_sha256": child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1, "pages": [
            {"key": key, "sha256": "1" * 64} | worker_row([paragraph(1, "текст")]) for key, _, _ in pages]}

    monkeypatch.setattr(route, "call_worker", other)
    assert route.read("pdf", "d" * 64, [candidate()], 1, None, Trace()).reason == "granite_binding_invalid"


def test_a_killed_worker_leaves_no_orphan_and_no_work_folder(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    sleeper = tmp_path / "python"
    sleeper.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {pid_file}\nwait\n")
    sleeper.chmod(sleeper.stat().st_mode | stat.S_IXUSR)
    made = []
    real = route.tempfile.mkdtemp
    monkeypatch.setattr(route.tempfile, "mkdtemp", lambda **kw: made.append(real(**kw)) or made[-1])
    monkeypatch.setattr(route, "GRANITE_KILL_GRACE", 1)
    with pytest.raises(route.GraniteFailure):
        route.call_worker(route.State(str(sleeper), str(tmp_path), "available", "-"), [("p1", "0" * 64, png())], 1)
    time.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert made and not Path(made[0]).exists()


# ---- Amendment 2 (SPEC-115): calls, the file's time, page failures, unaligned words, the interpreter ----

class Clock:
    """A clock the stubbed worker advances: `monotonic` of the route."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def many(count):
    return [candidate(page=n) for n in range(1, count + 1)]


def rows_for(keys, **extra):
    return {key: worker_row([paragraph(1, "текст страницы")], **extra) for key in keys}


def call_log(monkeypatch, behaviour=None, clock=None, cost=0):
    """A stubbed worker. `behaviour(index, pages)` may raise or return rows by key; `cost` seconds pass per call."""
    calls = []

    def call_worker(state, pages, budget):
        calls.append({"keys": [key for key, _, _ in pages], "budget": budget})
        if clock is not None:
            clock.now += cost
        rows = behaviour(len(calls), pages) if behaviour else rows_for([key for key, _, _ in pages])
        return {"manifest_sha256": child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1000 + 100 * len(calls),
                "pages": [{"key": key, "sha256": digest} | rows[key] for key, digest, _ in pages]}

    monkeypatch.setattr(route, "call_worker", call_worker)
    return calls


def test_a_file_of_130_pages_goes_in_calls_of_64_in_page_order_with_one_started_and_one_finished_line(on, monkeypatch):
    calls = call_log(monkeypatch)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(130), 130, None, trace)
    result.finish(trace)
    assert [len(c["keys"]) for c in calls] == [64, 64, 2]
    assert [c["keys"][0] for c in calls] == ["p1", "p65", "p129"]
    assert len(trace.of("GRANITE_READ_STARTED")) == 1 and len(trace.of("GRANITE_PAGE_READ")) == 130
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["count"] == 130 and done["outcome"] == "done" and done["peak_mib"] == 1300


def test_the_files_time_is_fixed_once_and_a_call_with_under_15_seconds_left_is_not_made(on, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(route, "monotonic", clock)
    monkeypatch.setattr(route.docling_route, "timeout_seconds", lambda: 100)
    calls = call_log(monkeypatch, clock=clock, cost=90)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(130), 130, None, trace)
    result.finish(trace)
    assert len(calls) == 1 and calls[0]["budget"] == 100
    assert trace.of("GRANITE_READ_STARTED")[0]["budget_ms"] == 100_000
    outcomes = [line["outcome"] for line in trace.of("GRANITE_PAGE_READ")]
    assert outcomes == ["read"] * 64 + ["not_started"] * 66
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["outcome"] == "done" and done["granite_reason"] == "-" and done["count"] == 64


def test_a_second_call_gets_what_is_left_of_the_files_time(on, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(route, "monotonic", clock)
    monkeypatch.setattr(route.docling_route, "timeout_seconds", lambda: 100)
    calls = call_log(monkeypatch, clock=clock, cost=40)
    route.read("pdf", "d" * 64, many(70), 70, None, Trace())
    assert [c["budget"] for c in calls] == [100, 60]


def test_a_call_that_failed_ends_the_files_calls_and_earlier_calls_keep_granite(on, monkeypatch):
    def behaviour(index, pages):
        if index == 2:
            raise route.GraniteFailure("granite_worker_timeout")
        return rows_for([key for key, _, _ in pages])

    calls = call_log(monkeypatch, behaviour)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(150), 150, None, trace)
    result.finish(trace)
    assert len(calls) == 2
    outcomes = [line["outcome"] for line in trace.of("GRANITE_PAGE_READ")]
    assert outcomes == ["read"] * 64 + ["timeout"] * 64 + ["not_started"] * 22
    assert sorted(result.read()) == list(range(1, 65))
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["outcome"] == "timeout" and done["granite_reason"] == "granite_worker_timeout" and done["count"] == 64


def test_a_page_the_worker_did_not_start_ends_the_files_calls(on, monkeypatch):
    def behaviour(index, pages):
        rows = rows_for([key for key, _, _ in pages])
        rows[pages[-1][0]] = worker_row([], outcome="not_started")
        return rows

    calls = call_log(monkeypatch, behaviour)
    trace = Trace()
    route.read("pdf", "d" * 64, many(70), 70, None, trace)
    assert len(calls) == 1
    outcomes = [line["outcome"] for line in trace.of("GRANITE_PAGE_READ")]
    assert outcomes.count("not_started") == 7 and outcomes[63] == "not_started"


def test_the_metal_fault_makes_no_call_so_its_pages_are_not_started_and_a_started_call_that_is_gone_is_failed(on, monkeypatch):
    route.install(route.State("/p", "/w", "available", "-", frozenset({"d" * 64})))
    calls = call_log(monkeypatch)
    trace = Trace()
    route.read("pdf", "d" * 64, many(2), 2, None, trace)
    assert calls == [] and [l["outcome"] for l in trace.of("GRANITE_PAGE_READ")] == ["not_started"] * 2
    route.install(route.State("/p", "/w", "available", "-"))
    call_log(monkeypatch, lambda i, p: (_ for _ in ()).throw(route.GraniteFailure("granite_weights_mismatch")))
    trace = Trace()
    result = route.read("pdf", "e" * 64, many(2), 2, None, trace)
    result.finish(trace)
    assert [l["outcome"] for l in trace.of("GRANITE_PAGE_READ")] == ["failed"] * 2
    assert trace.of("GRANITE_READ_FINISHED")[0]["outcome"] == "unavailable"


def test_a_page_whose_reading_raised_is_invalid_with_its_class_and_its_neighbour_is_read(on, monkeypatch):
    def behaviour(index, pages):
        return {"p1": worker_row([], outcome="invalid", **{"class": "worker_ValueError", "tokens": 0}),
                "p2": worker_row([paragraph(1, "текст страницы")])}

    call_log(monkeypatch, behaviour)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(2), 2, None, trace)
    lines = trace.of("GRANITE_PAGE_READ")
    assert [(l["outcome"], l["class"]) for l in lines] == [("invalid", "worker_ValueError"), ("read", "-")]
    assert sorted(result.read()) == [2]


@pytest.mark.parametrize("bad", ["", "a b", "x" * 31, 5])
def test_a_class_that_does_not_fit_the_relay_makes_the_reply_invalid(on, monkeypatch, bad):
    call_log(monkeypatch, lambda i, p: {"p1": worker_row([], outcome="invalid", **{"class": bad})})
    result = route.read("pdf", "d" * 64, many(1), 1, None, Trace())
    assert result.reason == "granite_reply_invalid"


def test_unaligned_words_are_dropped_where_the_ocr_holds_no_word_and_counted_on_every_page(on, monkeypatch):
    blocks = [paragraph(1, "один два три")]
    unplaced = [{"item": 1, "unit": "t", "ord": 1, "word": "два"}]
    result, reading, trace = read_one(monkeypatch, blocks, [], ocr=(), unaligned=1, unaligned_words=unplaced)
    assert reading.items[1]["text"] == "один три" and reading.dropped == 1
    assert trace.of("GRANITE_PAGE_READ")[0]["dropped"] == 1 and trace.of("GRANITE_PAGE_READ")[0]["unaligned"] == 1
    # with a witness the word stays and is not listed
    result, reading, trace = read_one(monkeypatch, blocks, [], ocr=("один два три",), unaligned=1,
                                      unaligned_words=unplaced)
    assert reading.dropped == 0 and reading.items[1]["text"] == "один два три" and reading.uncertain == 0
    assert trace.of("GRANITE_PAGE_READ")[0]["unaligned"] == 1


def test_an_unaligned_word_at_a_place_that_does_not_hold_it_makes_the_page_invalid(on, monkeypatch):
    _, reading, _ = read_one(monkeypatch, [paragraph(1, "один два")], [], unaligned=1,
                             unaligned_words=[{"item": 1, "unit": "t", "ord": 1, "word": "три"}])
    assert reading.outcome == "invalid"


def run_fake(tmp_path, script, *, sandbox=None, monkeypatch=None):
    fake = tmp_path / "python"
    fake.write_text(f"#!/bin/sh\n{script}\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    if sandbox is not None:
        box_ = tmp_path / "sandbox"
        box_.write_text(f"#!/bin/sh\n{sandbox}\n")
        box_.chmod(box_.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setattr(route, "SANDBOX", str(box_))
    with pytest.raises(route.GraniteFailure) as caught:
        route.call_worker(route.State(str(fake), str(tmp_path), "available", "-"), [("p1", "0" * 64, png())], 30)
    return caught.value


@pytest.mark.parametrize("line, reason, cls", [
    ("load-failed", "granite_worker_failed", "load_failed"),
    ("input-invalid", "granite_worker_failed", "input_invalid"),
    ("no-logprobs", "granite_worker_failed", "no_logprobs"),
    ("worker-ValueError", "granite_worker_failed", "worker_ValueError"),
    ("module-missing", "granite_runtime_unavailable", "-"),
])
def test_the_workers_failure_classes_reach_the_failure_as_class(tmp_path, line, reason, cls):
    failure = run_fake(tmp_path, f"echo granite-child:{line} >&2; exit 1")
    assert (failure.reason, failure.cls) == (reason, cls)


def test_sandbox_exec_failing_to_run_the_interpreter_is_runtime_unavailable_and_started(tmp_path, monkeypatch):
    failure = run_fake(tmp_path, "exit 0", sandbox="echo 'sandbox-exec: execvp() of x failed: No such file' >&2; exit 71",
                       monkeypatch=monkeypatch)
    assert failure.reason == "granite_runtime_unavailable" and failure.started is True


def test_an_interpreter_that_is_gone_after_the_start_check_makes_no_call_and_turns_granite_off(tmp_path, monkeypatch):
    route.install(route.State(str(tmp_path / "gone"), str(tmp_path), "available", "-"))
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(2), 2, None, trace)
    result.finish(trace)
    assert [l["outcome"] for l in trace.of("GRANITE_PAGE_READ")] == ["not_started"] * 2
    assert trace.of("GRANITE_READ_FINISHED")[0]["granite_reason"] == "granite_runtime_unavailable"
    assert route.active() is None


def test_another_os_error_on_the_call_is_a_worker_failure_of_class_os_error_and_turns_nothing_off(tmp_path, monkeypatch):
    fake = tmp_path / "python"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    route.install(route.State(str(fake), str(tmp_path), "available", "-"))

    def popen(*args, **kwargs):
        raise PermissionError("no")

    monkeypatch.setattr(route.subprocess, "Popen", popen)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(1), 1, None, trace)
    result.finish(trace)
    [done] = trace.of("GRANITE_READ_FINISHED")
    assert done["granite_reason"] == "granite_worker_failed" and done["class"] == "os_error"
    assert route.active() is not None


def test_the_workers_environment_is_exactly_the_listed_variables():
    assert route.worker_env("/w") == {"PATH": os.defpath, "GRANITE_WEIGHTS": "/w", "HF_HUB_OFFLINE": "1",
                                      "HF_HUB_DISABLE_TELEMETRY": "1", "TRANSFORMERS_OFFLINE": "1",
                                      "DO_NOT_TRACK": "1", "TOKENIZERS_PARALLELISM": "false"}


def test_the_work_folder_is_made_under_the_docling_folder_and_passed_in_the_request_not_the_environment(tmp_path, monkeypatch):
    seen = {}
    fake = tmp_path / "python"
    fake.write_text("#!/bin/sh\ncat > /dev/null\necho granite-child:load-failed >&2; exit 1\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    folder = tmp_path / "docling"
    folder.mkdir()
    monkeypatch.setattr(route.docling_route, "directory", lambda: folder)
    real = route.subprocess.Popen

    def popen(command, **kwargs):
        seen["env"] = kwargs["env"]
        seen["work"] = [oct(p.stat().st_mode & 0o777) for p in folder.iterdir()]
        return real(command, **kwargs)

    monkeypatch.setattr(route.subprocess, "Popen", popen)
    with pytest.raises(route.GraniteFailure):
        route.call_worker(route.State(str(fake), str(tmp_path), "available", "-"), [("p1", "0" * 64, png())], 30)
    assert "GRANITE_WORK" not in seen["env"] and len(seen["work"]) == 1
    assert seen["work"] == ["0o700"]
    assert list(folder.iterdir()) == []


def test_a_work_folder_that_cannot_be_made_is_an_os_error_failure(tmp_path, monkeypatch):
    fake = tmp_path / "python"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(route.tempfile, "mkdtemp", lambda **kw: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(route.GraniteFailure) as caught:
        route.call_worker(route.State(str(fake), str(tmp_path), "available", "-"), [("p1", "0" * 64, png())], 30)
    assert (caught.value.reason, caught.value.cls) == ("granite_worker_failed", "os_error")


def test_a_reply_that_breaks_half_way_leaves_every_page_of_the_call_failed_with_nothing_kept(on, monkeypatch):
    real = route.build_reading
    seen = []

    def build(candidate, row):
        seen.append(row["key"])
        if len(seen) == 2:
            raise RuntimeError("boom")
        return real(candidate, row)

    monkeypatch.setattr(route, "build_reading", build)
    call_log(monkeypatch)
    trace = Trace()
    result = route.read("pdf", "d" * 64, many(3), 3, None, trace)
    assert [line["outcome"] for line in trace.of("GRANITE_PAGE_READ")] == ["failed"] * 3 and result.read() == {}
    assert result.reason == "granite_reply_invalid"


@pytest.mark.skipif(not Path(SANDBOX).is_file(), reason="no sandbox-exec")
def test_the_real_worker_under_the_sandbox_with_an_interpreter_without_mlx_says_module_missing_and_no_traceback(tmp_path):
    import base64, hashlib, json
    data = png()
    request = json.dumps({"budget_seconds": 30, "pages": [{"key": "p1", "sha256": hashlib.sha256(data).hexdigest(),
                                                           "png": base64.b64encode(data).decode()}]}).encode()
    done = subprocess.run([SANDBOX, "-p", route.NO_NETWORK, sys.executable, "-I", "-B", child.__file__],
                          input=request, capture_output=True, env={"PATH": os.defpath, "GRANITE_WEIGHTS": str(tmp_path)})
    lines = done.stderr.decode().strip().splitlines()
    assert done.returncode == 1 and lines[-1] == "granite-child:module-missing" and "Traceback" not in done.stderr.decode()


def test_the_start_line_counts_the_stale_work_folders_it_swept(tmp_path, monkeypatch):
    folder = tmp_path / "docling"
    folder.mkdir()
    monkeypatch.setattr(route.docling_route, "directory", lambda: folder)
    (folder / "granite-abc").mkdir()
    (folder / "receipt-1").mkdir()
    trace = Trace()
    route.start_check(trace, environ={}, docling_available=True)
    assert trace.of("GRANITE_RUNTIME_CHECKED")[0]["swept"] == 1 and not (folder / "granite-abc").exists()
    assert (folder / "receipt-1").is_dir()
    again = Trace()
    route.start_check(again, environ={}, docling_available=True)
    assert again.of("GRANITE_RUNTIME_CHECKED")[0]["swept"] == 0
