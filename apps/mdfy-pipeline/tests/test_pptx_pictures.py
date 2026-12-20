"""AC-3 to AC-5 and AC-7 deck 11: embedded pictures through the shared picture input and a loopback page model."""

import hashlib
import io
import json
import socket
import sys
import zipfile
from dataclasses import asdict

import pytest

import memory_os
import pptx_fixtures as fixtures
from memory_os import model_roles
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from pptx_support import Loopback, answers_by_picture, convert, normalized_table, reading, slow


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
    """Count the child processes the picture input starts, by what they were asked to do."""
    import importlib
    module = importlib.import_module("memory_os.visual_input")  # the no-role test removes it from sys.modules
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
        result, events, _ = convert(tmp_path, fixtures.picture_deck(), roles=ModelRoles())
        assert "memory_os.visual_input" not in sys.modules
        assert not hasattr(memory_os, "visual_input")
    assert result.reason is None and result.model is None
    decided = [e.facts for e in events if e.block == "PPTX_PICTURE_DECIDED"]
    unread = [d for d in decided if d["decision"] == "unread"]
    assert [d["picture"] for d in unread] == ["1", "4", "5", "6"]
    assert {d["reason"] for d in unread} == {"model_not_configured"}
    assert result.slides["visual_unread"] == 4 and result.slides["model_read"] == 0
    assert "*Picture 6 (slide 2) — not read*" in result.markdown
    assert "Alt text: Tide gauge at the north pier" in result.markdown
    assert not any(e.block.startswith("PAGE_MODEL") for e in events)


def test_two_pictures_are_read_labelled_and_kept_out_of_eligible_text(tmp_path, loopback, decoded):
    server = loopback(answers_by_picture(gauge_table()))
    del decoded[:]
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(0.3)
    data = fixtures.picture_deck(port=listener.getsockname()[1])
    result, events, _ = convert(tmp_path, data, roles=server.roles())
    assert result.reason is None and result.model == "stub-model"
    assert {k: result.slides[k] for k in fixtures.PICTURE_EXPECTED} == fixtures.PICTURE_EXPECTED
    assert len(server.requests) == 2 and decoded.count("normalize") == 2
    body = split_note(result.markdown)[1]
    assert ("### Picture 1 (slide 1)\n\n<!--mdfy-pptx-0-picture-1-->\nGauge shows 4271\n"
            "<!--mdfy-pptx-0-picture-1-end-->\n\nAlt text: Tide gauge at the north pier") in body
    assert "<!--mdfy-pptx-0-picture-4-->\nGauge shows 9035\n<!--mdfy-pptx-0-picture-4-end-->" in body
    assert "*Picture 5 (slide 2) — same picture as Picture 1 (slide 1)*" in body
    assert "*Picture 6 (slide 2) — not read*" in body and "*Linked picture (slide 2) — not fetched*" in body
    assert "*Video (slide 2) — not read*" in body
    raw = body.encode()
    for text in ("Gauge shows 4271", "Gauge shows 9035"):
        start = raw.index(text.encode())
        span = next(s for s in result.spans if s["start_byte"] <= start < s["end_byte"])
        assert not span["eligible"] and span["end_byte"] >= start + len(text)
    eligible = "".join(raw[s["start_byte"]:s["end_byte"]].decode() for s in result.spans if s["eligible"])
    assert "Gauge shows" not in eligible and "Alt text: Tide gauge at the north pier" in eligible
    blocks = [e.block for e in events]
    first = blocks.index("PPTX_PICTURE_DECIDED")
    assert blocks[first:].index("PAGE_MODEL_STARTED") > 0
    tail = [b for b in blocks if b.startswith("PAGE_") or b == "PPTX_PICTURE_READ"]
    assert tail == ["PAGE_MODEL_STARTED", "PAGE_MODEL_ACCEPTED", "PAGE_EVIDENCE_VALIDATED", "PPTX_PICTURE_READ"] * 2
    unreadable = [e.facts for e in events if e.block == "PPTX_PICTURE_DECIDED" and e.facts["decision"] == "unread"]
    assert [(u["picture"], u["reason"]) for u in unreadable] == [("6", "picture_unsupported")]
    # the request excludes the slide text from the picture: it asks for the figure only
    assert "Describe only" in server.requests[0]["messages"][1]["content"][0]["text"]
    with pytest.raises(socket.timeout):
        listener.accept()  # the linked target never received a connection
    listener.close()


def test_the_same_bytes_in_two_parts_cost_one_request(tmp_path, loopback):
    server = loopback(answers_by_picture(gauge_table()))
    deck = fixtures.DeckBuilder()
    png = fixtures.digits_png(fixtures.PICTURE_DIGITS[0])
    for index in (1, 2):
        deck.part(f"ppt/media/image{index}.png", png)
        deck.slide(fixtures.title(2, f"S{index}") + fixtures.picture(3, "rId1"),
                   relationships=[("rId1", f"{fixtures.REL}/image", f"../media/image{index}.png", False)], layout=False)
    result, events, _ = convert(tmp_path, deck.build(), roles=server.roles())
    assert len(server.requests) == 1 and result.slides["model_read"] == 2
    assert [e.facts["reused"] for e in events if e.block == "PAGE_MODEL_ACCEPTED"] == ["0", "1"]


def test_the_saved_readings_rederive_the_same_note(tmp_path, loopback):
    server = loopback(answers_by_picture(gauge_table()))
    data = fixtures.picture_deck()
    original, _, _ = convert(tmp_path, data, roles=server.roles())
    saved = json.loads(json.dumps(asdict(original)))
    again, _, _ = convert(tmp_path, data, roles=ModelRoles(), saved=saved)
    assert again.reason is None and again.markdown == original.markdown and again.spans == original.spans
    assert len(server.requests) == 2
    saved["provenance"]["readings"]["4"] = "Gauge shows 0000"
    assert convert(tmp_path, data, roles=ModelRoles(), saved=saved)[0].reason == "pptx_note_invalid"
    saved = json.loads(json.dumps(asdict(original)))
    del saved["provenance"]["unread"]["6"]
    assert convert(tmp_path, data, roles=ModelRoles(), saved=saved)[0].reason == "pptx_note_invalid"


def test_restricted_mode_lists_slides_not_pictures(tmp_path, loopback, decoded):
    data = fixtures.picture_deck()
    digest = hashlib.sha256(data).hexdigest()
    server = loopback(answers_by_picture(gauge_table()))
    base = dict(allowed_digest=digest, allowed_model="stub-model")
    del decoded[:]
    result, events, _ = convert(tmp_path, data, roles=server.roles(allowed_pages=frozenset({3}), **base))
    assert result.reason is None and server.requests == [] and decoded == []
    reasons = {e.facts["picture"]: e.facts.get("reason") for e in events
               if e.block == "PPTX_PICTURE_DECIDED" and e.facts["decision"] == "unread"}
    assert reasons == {"1": "visual_unit_not_authorized", "4": "visual_unit_not_authorized",
                       "5": "visual_unit_not_authorized", "6": "picture_unsupported"}
    assert not any(e.block == "PAGE_MODEL_STARTED" for e in events)
    result, events, _ = convert(tmp_path, data, roles=server.roles(allowed_pages=frozenset({1}), **base))
    assert len(server.requests) == 1 and result.slides["model_read"] == 1 and result.slides["duplicate"] == 1
    other, _, _ = convert(tmp_path, data, roles=server.roles(allowed_pages=frozenset({1}),
                                                              allowed_digest="0" * 64, allowed_model="stub-model"))
    assert other.slides["model_read"] == 0 and len(server.requests) == 1


def free_port():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


@pytest.mark.parametrize("kind,reason", [("refused", "model_unreachable"), ("silent", "model_timeout"),
                                         ("invalid", "model_answer_invalid")])
def test_a_failing_model_leaves_the_native_note_intact(tmp_path, loopback, monkeypatch, kind, reason):
    data = fixtures.picture_deck()
    plain, _, _ = convert(tmp_path, data, roles=ModelRoles())
    if kind == "refused":
        roles = ModelRoles(page_role=Role("stub-model", f"http://127.0.0.1:{free_port()}/v1", ""))
    elif kind == "invalid":
        roles = loopback(lambda body: ("this is not json", 200)).roles()
    else:
        monkeypatch.setattr(model_roles, "CALL_SECONDS", 1)
        roles = loopback(slow(4)).roles()
    result, events, _ = convert(tmp_path, data, roles=roles)
    assert result.reason is None and result.model is None
    assert result.slides["model_read"] == 0 and result.slides["duplicate"] == 0
    refused = [e.facts["reason"] for e in events if e.block == "PAGE_MODEL_REFUSED"]
    assert refused == [reason] * 3  # pictures 1 and 4, then 5 on its own
    native = lambda text: [line for line in split_note(text)[1].splitlines() if not line.startswith("*Picture")]
    assert native(result.markdown) == native(plain.markdown)
    assert events[-1].facts["outcome"] == "success"


def test_the_seventeenth_picture_is_unread_for_budget_without_decoding(tmp_path, loopback, decoded):
    table = normalized_table({fixtures.digits_png(f"{1000 + i * 37:04d}"): f"Reads {i}" for i in range(18)})
    server = loopback(answers_by_picture(table))
    del decoded[:]
    result, events, _ = convert(tmp_path, fixtures.picture_deck(many=18), roles=server.roles())
    assert result.reason is None and len(server.requests) == 16 and decoded.count("normalize") == 16
    late = {e.facts["picture"]: e.facts["reason"] for e in events
            if e.block == "PPTX_PICTURE_DECIDED" and e.facts["decision"] == "unread"}
    assert late == {"17": "model_budget", "18": "model_budget"}
    assert result.slides["model_read"] == 16 and result.slides["visual_unread"] == 2
    assert events[-1].facts["outcome"] == "success"


def test_a_media_part_over_its_ratio_is_unread_without_inflating(tmp_path, loopback, decoded, monkeypatch):
    server = loopback(answers_by_picture({}))
    data = fixtures.media_ratio_deck()
    opened = []
    original = zipfile.ZipFile.open
    monkeypatch.setattr(zipfile.ZipFile, "open",
                        lambda self, name, *a, **k: (opened.append(getattr(name, "filename", name)),
                                                      original(self, name, *a, **k))[1])
    del decoded[:]
    result, events, _ = convert(tmp_path, data, roles=server.roles())
    assert result.reason is None and server.requests == [] and decoded == []
    assert "ppt/media/image1.png" not in opened
    assert [e.facts.get("reason") for e in events if e.block == "PPTX_PICTURE_DECIDED"] == ["picture_limit"]


def test_a_placeholder_picture_takes_its_size_from_the_layout(tmp_path):
    parts = []
    with zipfile.ZipFile(io.BytesIO(fixtures.picture_deck())) as archive:
        for info in archive.infolist():
            content = archive.read(info)
            if info.filename == "ppt/slideLayouts/slideLayout1.xml":
                content = content.replace(b'cx="4000000" cy="3000000"', b'cx="100000" cy="100000"')
            parts.append((info.filename, content))
    result, events, _ = convert(tmp_path, fixtures.zip_bytes(parts), roles=ModelRoles())
    assert result.slides["decorative"] == 3
    decided = {e.facts["picture"]: e.facts["decision"] for e in events if e.block == "PPTX_PICTURE_DECIDED"}
    assert decided["4"] == "decorative"


def test_a_failed_decode_spends_its_share_of_the_budget(tmp_path, loopback, decoded):
    """Sixteen pictures that pass step 1 but cannot be decoded use up the session's 16 decodes."""
    deck = fixtures.DeckBuilder()
    good = fixtures.digits_png(fixtures.PICTURE_DIGITS[0])
    for index in range(17):
        deck.part(f"ppt/media/image{index + 1}.png", b"this is not a picture" if index < 16 else good)
        deck.slide(fixtures.title(2, f"S{index + 1}") + fixtures.picture(3, "rId1"),
                   relationships=[("rId1", f"{fixtures.REL}/image", f"../media/image{index + 1}.png", False)],
                   layout=False)
    server = loopback(answers_by_picture(gauge_table()))
    del decoded[:]
    result, events, _ = convert(tmp_path, deck.build(), roles=server.roles())
    assert result.reason is None and server.requests == [] and decoded.count("normalize") == 16
    reasons = {e.facts["picture"]: e.facts["reason"] for e in events
               if e.block == "PPTX_PICTURE_DECIDED" and e.facts["decision"] == "unread"}
    assert {reasons[str(n)] for n in range(1, 17)} == {"picture_unsupported"}
    assert reasons["17"] == "model_budget" and result.slides["visual_unread"] == 17


def test_a_rederivation_reports_the_model_of_the_saved_result(tmp_path, loopback, monkeypatch):
    server = loopback(answers_by_picture(gauge_table()))
    data = fixtures.picture_deck()
    original, _, _ = convert(tmp_path, data, roles=server.roles())
    assert original.model == "stub-model"
    saved = json.loads(json.dumps(asdict(original)))
    # no role configured: the saved model is kept, the object is the same one
    again, _, _ = convert(tmp_path, data, roles=ModelRoles(), saved=saved)
    assert again.model == "stub-model" and {**asdict(again), "operation_id": None} == {**saved, "operation_id": None}
    # another model configured: still the saved one, and no request is made
    other = ModelRoles(page_role=Role("other-model", server.endpoint, ""))
    before = len(server.requests)
    again, _, _ = convert(tmp_path, data, roles=other, saved=saved)
    assert again.model == "stub-model" and len(server.requests) == before
    # a model that does not fit the readings is a mismatch, both ways
    for bad in (None, 7):
        assert convert(tmp_path, data, roles=ModelRoles(), saved={**saved, "model": bad})[0].reason == "pptx_note_invalid"
    plain, _, _ = convert(tmp_path, data, roles=ModelRoles())
    saved_plain = json.loads(json.dumps(asdict(plain)))
    assert convert(tmp_path, data, roles=other, saved=saved_plain)[0].model is None
    result = convert(tmp_path, data, roles=ModelRoles(), saved={**saved_plain, "model": "stub-model"})[0]
    assert result.reason == "pptx_note_invalid"
