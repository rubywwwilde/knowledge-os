"""AC-5, AC-6 and AC-19: embedded pictures through the shared input and a loopback page model."""

import hashlib
import json
import socket
import sys

import pytest
import sheet_fixtures as fixtures
from markdown_it import MarkdownIt

import memory_os
from memory_os import model_roles
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from pptx_support import Loopback, answers_by_picture, normalized_table, reading, slow
from sheet_support import convert, unescape


SCAN_CODE = "4821"
SCAN_CELL = " ".join(phrase for row in fixtures.LANGUAGE_RU for phrase in row)
SCAN_SHEET = "Журнал сверки"
SCAN_ALT = "Скан накладной"
SCAN_TEXT = ("# Акт сверки\r\n    [Лист](https://example.invalid/notice)\r\n"
             f"\t<!--mdfy-xlsx-0-picture-1-end-->\r\nКод {SCAN_CODE}")
PLACED_SCAN = ("\\# Акт сверки\n\\[Лист\\](https://example.invalid/notice)\n"
               f"\\<!--mdfy-xlsx-0-picture-1-end-->\nКод {SCAN_CODE}")


@pytest.fixture
def loopback():
    made = []

    def make(answer):
        made.append(Loopback(answer))
        return made[-1]

    yield make
    for item in made:
        item.close()


def gauge_table():
    return normalized_table({fixtures.digits_png(d): f"Gauge shows {d}" for d in fixtures.PICTURE_DIGITS})


def scan_workbook(*, repeats=False):
    """The second sheet can reuse the first PNG via both a distinct part and the original part."""
    book = fixtures.Book()
    book.defaults["png"] = "image/png"
    png = fixtures.digits_png(SCAN_CODE)
    book.part("xl/media/image1.png", png)
    if repeats:
        book.part("xl/media/image2.png", png)

    def sheet(ordinal, name, text, parts):
        anchors, links = [], []
        for index, part in enumerate(parts, 1):
            relation = f"rId{index}"
            anchors.append(fixtures.anchor(fixtures.pic(index + 1, relation, alt=SCAN_ALT),
                                           (0, 12 * (index - 1)), (5, 12 * (index - 1) + 10)))
            links.append((relation, f"{fixtures.REL}/image", f"../media/image{part}.png", False))
        drawing = f"drawing{ordinal}.xml"
        book.part(f"xl/drawings/{drawing}", fixtures.drawing_xml(anchors), fixtures.DRAWING_CT)
        book.part(f"xl/drawings/_rels/{drawing}.rels", fixtures.rels_xml(links))
        book.sheet(name, fixtures.sheet_xml([fixtures.row(1, fixtures.c("A1", inline=text))],
                                           after='<drawing r:id="rIdD"/>'),
                   rels=[("rIdD", f"{fixtures.REL}/drawing", f"../drawings/{drawing}", False)])

    sheet(1, SCAN_SHEET, SCAN_CELL, [1])
    if repeats:
        sheet(2, "Копии", "Повторное размещение", [2, 1])
    return book.build()


def request_mode(body):
    prompt = body["messages"][1]["content"][0]["text"]
    if prompt.startswith("Faithfully transcribe"):
        return "scan"
    assert prompt.startswith("Describe only")
    return "mixed"


def scan_answer(body):
    return reading(SCAN_TEXT if request_mode(body) == "scan" else "")


@pytest.fixture
def decoded(monkeypatch):
    import importlib
    module = importlib.import_module("memory_os.visual_input")
    calls = []
    original = module._run_child

    def spy(arguments, data, timeout):
        calls.append(arguments[0])
        return original(arguments, data, timeout)

    monkeypatch.setattr(module, "_run_child", spy)
    return calls


def test_without_a_page_role_every_qualifying_picture_is_unread_and_nothing_is_imported(tmp_path):
    # Hide both import paths for this conversion and restore the module other tests already hold.
    with pytest.MonkeyPatch.context() as patch:
        patch.delitem(sys.modules, "memory_os.visual_input", raising=False)
        patch.delattr(memory_os, "visual_input", raising=False)
        result, events, _ = convert(tmp_path, fixtures.picture_workbook(), "xlsx", roles=ModelRoles())
        assert "memory_os.visual_input" not in sys.modules
        assert not hasattr(memory_os, "visual_input")
    assert result.reason is None and result.model is None
    decided = [e.facts for e in events if e.block == "XLSX_PICTURE_DECIDED"]
    unread = [d for d in decided if d["decision"] == "unread"]
    assert [d["picture"] for d in unread] == ["1", "3", "4", "5"]
    assert {d["reason"] for d in unread} == {"model_not_configured"}
    assert result.summary["visual_unread"] == 4 and result.summary["model_read"] == 0
    assert "*Picture 3 (sheet 1) — not read*" in result.markdown
    assert "Alt text: Tide gauge at the north pier" in result.markdown
    assert not any(e.block.startswith("PAGE_MODEL") for e in events)


def test_two_pictures_are_read_labelled_and_kept_out_of_eligible_text(tmp_path, loopback, decoded):
    server = loopback(answers_by_picture(gauge_table()))
    del decoded[:]
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.3)
    data = fixtures.picture_workbook(port=listener.getsockname()[1])
    result, events, _ = convert(tmp_path, data, "xlsx", roles=server.roles())
    assert result.reason is None and result.model == "stub-model"
    assert {k: result.summary[k] for k in fixtures.PICTURE_EXPECTED} == fixtures.PICTURE_EXPECTED
    assert len(server.requests) == 2 and decoded.count("normalize") == 2
    body = split_note(result.markdown)[1]
    assert ("### Picture 1 (sheet 1)\n\n<!--mdfy-xlsx-0-picture-1-->\nGauge shows 4821\n"
            "<!--mdfy-xlsx-0-picture-1-end-->\n\nAlt text: Tide gauge at the north pier") in body
    assert "<!--mdfy-xlsx-0-picture-4-->\nGauge shows 7305\n<!--mdfy-xlsx-0-picture-4-end-->" in body
    assert "*Picture 5 (sheet 2) — same picture as Picture 1 (sheet 1)*" in body
    assert "*Picture 3 (sheet 1) — not read*" in body and "*Linked picture (sheet 2) — not fetched*" in body
    raw = body.encode()
    for text in ("Gauge shows 4821", "Gauge shows 7305"):
        start = raw.index(text.encode())
        span = next(s for s in result.spans if s["start_byte"] <= start < s["end_byte"])
        assert not span["eligible"] and span["end_byte"] >= start + len(text) and span["sheet"] in (1, 2)
    eligible = "".join(raw[s["start_byte"]:s["end_byte"]].decode() for s in result.spans if s["eligible"])
    assert "Gauge shows" not in eligible and "Alt text: Tide gauge at the north pier" in eligible
    blocks = [e.block for e in events]
    tail = [b for b in blocks if b.startswith("PAGE_") or b == "XLSX_PICTURE_READ"]
    assert tail == ["PAGE_MODEL_STARTED", "PAGE_MODEL_ACCEPTED", "PAGE_EVIDENCE_VALIDATED", "XLSX_PICTURE_READ"] * 2
    unreadable = [e.facts for e in events if e.block == "XLSX_PICTURE_DECIDED" and e.facts["decision"] == "unread"]
    assert [(u["picture"], u["reason"]) for u in unreadable] == [("3", "picture_unsupported")]
    assert any(e.facts.get("decision") == "linked" for e in events if e.block == "XLSX_PICTURE_DECIDED")
    with pytest.raises(socket.timeout):
        listener.accept()  # the linked target never received a connection
    listener.close()


def test_the_picture_request_carries_the_cells_under_its_anchor_as_native_text(tmp_path, loopback):
    server = loopback(answers_by_picture(gauge_table()))
    convert(tmp_path, fixtures.picture_workbook(), "xlsx", roles=server.roles())
    texts = [body["messages"][1]["content"][0]["text"] for body in server.requests]
    assert len(texts) == 2 and all("Describe only" in text for text in texts)


def test_the_saved_readings_rederive_the_same_note(tmp_path, loopback):
    server = loopback(answers_by_picture(gauge_table()))
    data = fixtures.picture_workbook()
    original, _, _ = convert(tmp_path, data, "xlsx", roles=server.roles())
    saved = json.loads(json.dumps(original.to_json()))
    again, _, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles(), saved=saved)
    assert again.reason is None and again.markdown == original.markdown and again.spans == original.spans
    assert len(server.requests) == 2
    assert again.reading_ranges == original.reading_ranges and set(again.reading_ranges) == {1, 4}
    saved["provenance"]["readings"]["4"] = "Gauge shows 0000"
    assert convert(tmp_path, data, "xlsx", roles=ModelRoles(), saved=saved)[0].reason == "xlsx_note_invalid"
    saved = json.loads(json.dumps(original.to_json()))
    del saved["provenance"]["unread"]["3"]
    assert convert(tmp_path, data, "xlsx", roles=ModelRoles(), saved=saved)[0].reason == "xlsx_note_invalid"


def test_restricted_mode_lists_sheets_not_pictures(tmp_path, loopback, decoded):
    data = fixtures.picture_workbook()
    digest = hashlib.sha256(data).hexdigest()
    server = loopback(answers_by_picture(gauge_table()))
    base = dict(allowed_digest=digest, allowed_model="stub-model")
    del decoded[:]
    result, events, _ = convert(tmp_path, data, "xlsx", roles=server.roles(allowed_pages=frozenset({3}), **base))
    assert result.reason is None and server.requests == [] and decoded == []
    reasons = {e.facts["picture"]: e.facts.get("reason") for e in events
               if e.block == "XLSX_PICTURE_DECIDED" and e.facts["decision"] == "unread"}
    assert reasons == {"1": "visual_unit_not_authorized", "3": "picture_unsupported",
                       "4": "visual_unit_not_authorized", "5": "visual_unit_not_authorized"}
    assert not any(e.block == "PAGE_MODEL_STARTED" for e in events)
    result, events, _ = convert(tmp_path, data, "xlsx", roles=server.roles(allowed_pages=frozenset({1}), **base))
    assert len(server.requests) == 1 and result.summary["model_read"] == 1 and result.summary["duplicate"] == 1
    assert "*Picture 5 (sheet 2) — same picture as Picture 1 (sheet 1)*" in result.markdown
    other, _, _ = convert(tmp_path, data, "xlsx", roles=server.roles(allowed_pages=frozenset({1}),
                                                                      allowed_digest="0" * 64,
                                                                      allowed_model="stub-model"))
    assert other.summary["model_read"] == 0 and len(server.requests) == 1


def free_port():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


@pytest.mark.parametrize("kind,reason", [("refused", "model_unreachable"), ("silent", "model_timeout"),
                                         ("invalid", "model_answer_invalid")])
def test_a_failing_model_leaves_the_native_note_intact(tmp_path, loopback, monkeypatch, kind, reason):
    data = fixtures.picture_workbook()
    plain, _, _ = convert(tmp_path, data, "xlsx", roles=ModelRoles())
    if kind == "refused":
        roles = ModelRoles(page_role=Role("stub-model", f"http://127.0.0.1:{free_port()}/v1", ""))
    elif kind == "invalid":
        roles = loopback(lambda body: ("this is not json", 200)).roles()
    else:
        monkeypatch.setattr(model_roles, "CALL_SECONDS", 1)
        roles = loopback(slow(4)).roles()
    result, events, _ = convert(tmp_path, data, "xlsx", roles=roles)
    assert result.reason is None and result.model is None
    assert result.summary["model_read"] == 0 and result.summary["duplicate"] == 0
    refused = [e.facts["reason"] for e in events if e.block == "PAGE_MODEL_REFUSED"]
    assert refused == [reason] * 3
    assert [e.facts["mode"] for e in events if e.block == "PAGE_MODEL_STARTED"] == ["mixed"] * 3
    native = lambda text: [line for line in split_note(text)[1].splitlines() if not line.startswith("*Picture")]  # noqa: E731
    assert native(result.markdown) == native(plain.markdown)
    assert events[-1].facts["outcome"] == "success"


def test_the_seventeenth_picture_is_unread_for_budget_without_decoding(tmp_path, loopback, decoded):
    table = normalized_table({fixtures.digits_png(f"{1000 + i * 37:04d}"): f"Reads {i}" for i in range(18)})
    server = loopback(answers_by_picture(table))
    del decoded[:]
    result, events, _ = convert(tmp_path, fixtures.picture_workbook(many=18), "xlsx", roles=server.roles())
    assert result.reason is None and len(server.requests) == 16 and decoded.count("normalize") == 16
    late = {e.facts["picture"]: e.facts["reason"] for e in events
            if e.block == "XLSX_PICTURE_DECIDED" and e.facts["decision"] == "unread"}
    assert late == {"17": "model_budget", "18": "model_budget"}
    assert result.summary["model_read"] == 16 and result.summary["visual_unread"] == 2


def test_a_media_part_over_its_ratio_is_unread_without_inflating(tmp_path, loopback, decoded):
    book = fixtures.Book()
    book.defaults["png"] = "image/png"
    book.part("xl/media/image1.png", b"\0" * (2 * 1024 * 1024))
    book.part("xl/drawings/drawing1.xml", fixtures.drawing_xml([fixtures.anchor(fixtures.pic(2, "rId1"))]),
              fixtures.DRAWING_CT)
    book.part("xl/drawings/_rels/drawing1.xml.rels", fixtures.rels_xml(
        [("rId1", f"{fixtures.REL}/image", "../media/image1.png", False)]))
    book.sheet("S", fixtures.sheet_xml([fixtures.row(1, fixtures.c("A1", inline="x"))],
                                       after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{fixtures.REL}/drawing", "../drawings/drawing1.xml", False)])
    server = loopback(answers_by_picture({}))
    del decoded[:]
    result, events, _ = convert(tmp_path, book.build(), "xlsx", roles=server.roles())
    assert result.reason is None and server.requests == [] and decoded == []
    unread = [e.facts for e in events if e.block == "XLSX_PICTURE_DECIDED" and e.facts["decision"] == "unread"]
    assert [u["reason"] for u in unread] == ["picture_limit"]


def test_mixed_abstention_transcribes_the_same_picture_and_preserves_literal_bytes(tmp_path, loopback, decoded):
    data = scan_workbook()
    server = loopback(scan_answer)
    result, events, _ = convert(tmp_path, data, roles=server.roles(visual_language="en"))
    assert result.reason is None and result.model == "stub-model"
    assert result.summary["model_read"] == 1 and result.summary["visual_unread"] == 0
    assert result.provenance["readings"] == {"1": PLACED_SCAN} and result.provenance["unread"] == {}

    assert decoded == ["normalize"]
    assert [request_mode(body) for body in server.requests] == ["mixed", "scan"]
    mixed_image, scan_image = server.images()
    assert scan_image == mixed_image
    scan_content = server.requests[1]["messages"][1]["content"]
    assert [item["type"] for item in scan_content] == ["text", "image_url"]
    assert "in Russian" in scan_content[0]["text"]
    for text in (SCAN_CELL, SCAN_SHEET, SCAN_ALT, SCAN_CODE):
        assert text not in scan_content[0]["text"]

    started = [e.facts for e in events if e.block == "PAGE_MODEL_STARTED"]
    assert [(e["mode"], e["picture"], e["language"], e["transcription"]) for e in started] == [
        ("mixed", "1", "ru", "none"), ("scan", "1", "ru", "none")]
    refused = [e.facts for e in events if e.block == "PAGE_MODEL_REFUSED"]
    assert [(e["mode"], e["reason"]) for e in refused] == [("mixed", "model_abstained")]
    placed = [e.facts for e in events if e.block == "XLSX_PICTURE_READ"]
    assert len(placed) == 1 and placed[0]["characters"] == str(len(PLACED_SCAN))

    body = split_note(result.markdown)[1].encode()
    assert set(result.reading_ranges) == {1}
    start, end = result.reading_ranges[1]
    assert body[start:end].decode() == PLACED_SCAN and body.count(SCAN_CODE.encode()) == 1
    assert body[:start].endswith(b"<!--mdfy-xlsx-1-picture-1-->\n")
    assert body[end:].startswith(b"\n<!--mdfy-xlsx-1-picture-1-end-->")
    span = next(s for s in result.spans if s["start_byte"] <= start < s["end_byte"])
    assert span["sheet"] == 1 and not span["eligible"] and end <= span["end_byte"]
    tokens = MarkdownIt("commonmark").parse(PLACED_SCAN)
    assert [token.type for token in tokens] == ["paragraph_open", "inline", "paragraph_close"]
    assert {child.type for child in tokens[1].children} == {"text", "softbreak"}
    assert unescape(PLACED_SCAN) == "\n".join(line.lstrip(" \t") for line in SCAN_TEXT.splitlines())

    saved = json.loads(json.dumps(result.to_json()))
    again, again_events, _ = convert(tmp_path, data, roles=ModelRoles(), saved=saved)
    assert again.reason is None and again.markdown == result.markdown
    assert (again.spans, again.reading_ranges, again.provenance) == (result.spans, result.reading_ranges,
                                                                  result.provenance)
    assert not any(e.block.startswith("PAGE_MODEL") for e in again_events)
    saved["provenance"]["readings"]["1"] += " changed"
    assert convert(tmp_path, data, roles=ModelRoles(), saved=saved)[0].reason == "xlsx_note_invalid"


@pytest.mark.parametrize("allowed, reusable", [(frozenset({1, 2}), True), (frozenset({1}), False)])
def test_only_an_admitted_distinct_part_reuses_a_scan(tmp_path, loopback, decoded, allowed, reusable):
    data = scan_workbook(repeats=True)
    server = loopback(scan_answer)
    roles = server.roles(allowed_digest=hashlib.sha256(data).hexdigest(), allowed_pages=allowed,
                         allowed_model="stub-model")
    result, events, _ = convert(tmp_path, data, roles=roles)
    assert result.reason is None and result.summary["duplicate"] == 1
    assert "*Picture 3 (sheet 2) — same picture as Picture 1 (sheet 1)*" in result.markdown
    assert [request_mode(body) for body in server.requests] == ["mixed", "scan"]
    assert decoded == ["normalize"]
    assert result.provenance["readings"]["1"] == PLACED_SCAN
    accepted = [e.facts for e in events if e.block == "PAGE_MODEL_ACCEPTED"]
    assert (accepted[0]["mode"], accepted[0]["picture"], accepted[0]["reused"]) == ("scan", "1", "0")
    if reusable:
        assert result.provenance["readings"] == {"1": PLACED_SCAN, "2": PLACED_SCAN}
        assert result.provenance["unread"] == {}
        assert result.summary["model_read"] == 2 and result.summary["visual_unread"] == 0
        assert [(e["mode"], e["picture"], e["reused"]) for e in accepted[1:]] == [("scan", "2", "1")]
    else:
        assert result.provenance["readings"] == {"1": PLACED_SCAN}
        assert result.provenance["unread"] == {"2": "visual_unit_not_authorized"}
        assert result.summary["model_read"] == 1 and result.summary["visual_unread"] == 1
        assert len(accepted) == 1


def test_a_prior_refusal_does_not_seed_picture_reuse(tmp_path, loopback, decoded):
    answers = iter([reading("")] * 3 + [reading(SCAN_TEXT)])
    server = loopback(lambda body: next(answers, reading("Unexpected extra request")))
    result, events, _ = convert(tmp_path, scan_workbook(repeats=True), roles=server.roles())
    assert result.reason is None and result.summary["duplicate"] == 0
    assert result.provenance["readings"] == {"2": PLACED_SCAN, "3": PLACED_SCAN}
    assert result.provenance["unread"] == {"1": "model_abstained"}
    assert [request_mode(body) for body in server.requests] == ["mixed", "scan"] * 2
    assert decoded == ["normalize"] * 2
    accepted = [e.facts for e in events if e.block == "PAGE_MODEL_ACCEPTED"]
    assert [(e["mode"], e["picture"], e["reused"]) for e in accepted] == [("scan", "2", "0"), ("scan", "2", "1")]


def test_native_repetition_is_terminal_and_preserves_its_reason(tmp_path, loopback):
    server = loopback(lambda body: reading(SCAN_CELL))
    result, events, _ = convert(tmp_path, scan_workbook(), roles=server.roles())
    assert result.reason is None and result.provenance["unread"] == {"1": "native_text_repeated"}
    assert [request_mode(body) for body in server.requests] == ["mixed"]
    assert [(e.facts["mode"], e.facts["reason"]) for e in events if e.block == "PAGE_MODEL_REFUSED"] == [
        ("mixed", "native_text_repeated")]


@pytest.mark.parametrize("scan_text", ["", " \t\r\n "])
def test_an_unreadable_scan_has_one_unread_disclosure(tmp_path, loopback, scan_text):
    server = loopback(lambda body: reading(scan_text if request_mode(body) == "scan" else ""))
    result, events, _ = convert(tmp_path, scan_workbook(), roles=server.roles())
    assert result.reason is None and result.model is None
    assert result.provenance["readings"] == {} and result.provenance["unread"] == {"1": "model_abstained"}
    assert result.summary["model_read"] == 0 and result.summary["visual_unread"] == 1
    assert result.markdown.count("*Picture 1 (sheet 1) — not read*") == 1
    assert [request_mode(body) for body in server.requests] == ["mixed", "scan"]
    assert [(e.facts["mode"], e.facts["reason"]) for e in events if e.block == "PAGE_MODEL_REFUSED"] == [
        ("mixed", "model_abstained"), ("scan", "model_abstained")]


def test_scan_timeout_preserves_the_scan_failure_reason(tmp_path, loopback, monkeypatch):
    monkeypatch.setattr(model_roles, "CALL_SECONDS", 1)
    server = loopback(lambda body: slow(4)(body) if request_mode(body) == "scan" else reading(""))
    result, events, _ = convert(tmp_path, scan_workbook(), roles=server.roles())
    assert result.reason is None and result.provenance["unread"] == {"1": "model_timeout"}
    assert [request_mode(body) for body in server.requests] == ["mixed", "scan"]
    assert [(e.facts["mode"], e.facts["reason"]) for e in events if e.block == "PAGE_MODEL_REFUSED"] == [
        ("mixed", "model_abstained"), ("scan", "model_timeout")]


def test_scan_fallback_spends_the_same_sixteen_request_budget(tmp_path, loopback, decoded):
    answers = iter([reading("The diagram has a gauge")] * 15 + [reading("")])
    server = loopback(lambda body: next(answers, reading("Unexpected extra request")))
    result, events, _ = convert(tmp_path, fixtures.picture_workbook(many=17), roles=server.roles())
    assert result.reason is None and result.summary["model_read"] == 15 and result.summary["visual_unread"] == 2
    assert result.provenance["unread"] == {"16": "model_budget", "17": "model_budget"}
    assert decoded == ["normalize"] * 16
    assert [request_mode(body) for body in server.requests] == ["mixed"] * 16
    summary = [e.facts for e in events if e.block == "PICTURE_READINGS_REFUSED"]
    assert [(e["reason"], e["readings"]) for e in summary] == [("model_budget", "1")]
