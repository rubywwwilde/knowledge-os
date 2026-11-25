"""AC-5 and AC-6: embedded pictures through the shared picture input and a loopback page model."""

import hashlib
import json
import socket
import sys

import pytest
import sheet_fixtures as fixtures

from memory_os import model_roles
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from pptx_support import Loopback, answers_by_picture, normalized_table, slow
from sheet_support import convert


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
    sys.modules.pop("memory_os.visual_input", None)
    result, events, _ = convert(tmp_path, fixtures.picture_workbook(), "xlsx", roles=ModelRoles())
    assert result.reason is None and result.model is None
    assert "memory_os.visual_input" not in sys.modules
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
