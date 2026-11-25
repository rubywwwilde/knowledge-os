"""SPEC-015 stage A2: embedded pictures read through the real picture input and a loopback page-model stub."""

import json
import logging

import pytest
import yaml

from docx_support import PageStub, closed_port_endpoint, digest, fixtures, read, reading_answer, run_scenario, split
from memory_os.converters.docx import reverify_docx
from memory_os.model_roles import ModelRoles, Role

ANSWERS = {1: "The bar chart labels its tallest bar 4172 kg.", 2: "A cottage under a red roof.",
           3: "A box labelled Intake joined to a box labelled Archive."}


def page_stub():
    return PageStub(lambda number, body: reading_answer(ANSWERS[number]))


def read_pictures(stub, name="pictures.docx"):
    return read(name, roles=stub.roles())


def test_three_pictures_are_read_once_and_placed_as_non_eligible_blocks(caplog):
    _, listener, _ = fixtures()
    stub = page_stub()
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        result = read_pictures(stub)
    assert result.outcome == "done" and result.reason is None
    assert len(stub.requests) == 3
    assert [(p["picture"], p["read"], p["reason"]) for p in result.pictures] == [
        (1, True, None), (2, True, None), (3, True, None), (4, False, "picture_decorative"),
        (5, False, "picture_unsupported")]
    header, body = split(result.markdown)
    meta = yaml.safe_load(header)
    census = meta["docx_census"]
    assert (census["pictures"], census["pictures_read"], census["pictures_unread"]) == (5, 3, 2)
    assert (census["pictures_remote"], census["pictures_missing"]) == (2, 1)
    assert body.count("**Picture 1 · model reading**") == 1 and "4172" in body
    assert body.index("[Picture 1: Invented chart of orchard yields]") < body.index("**Picture 1 · model reading**")
    raw = body.encode()
    spans = result.spans
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(raw)
    for before, after in zip(spans, spans[1:]):
        assert before["end_byte"] == after["start_byte"]
    eligible = "".join(raw[s["start_byte"]:s["end_byte"]].decode() for s in spans if s["eligible"])
    assert "4172" not in eligible and "Invented chart" not in eligible and "[Picture" not in eligible

    def inside(start, end):
        return any(not s["eligible"] and s["start_byte"] <= start and end <= s["end_byte"] for s in spans)

    assert len(meta["picture_readings"]) == 3 and all(inside(s, e) for _, s, e in meta["picture_readings"])
    assert listener.connections == 0
    messages = [r.getMessage() for r in caplog.records]
    blocks = lambda name: [m for m in messages if f"[{name}]" in m]  # noqa: E731
    assert len(blocks("PICTURE_FOUND")) == 5 and len(blocks("PICTURE_UNREAD")) == 2
    assert len(blocks("PICTURE_PLACED")) == 3
    started = blocks("PAGE_MODEL_STARTED")
    assert len(started) == 3 and all("mode=mixed" in m for m in started)
    assert {f"picture={n}" in " ".join(started) for n in (1, 2, 3)} == {True}


def test_an_unreachable_model_leaves_the_readable_pictures_unread_and_the_note_local():
    roles = ModelRoles(page_role=Role("stub-model", closed_port_endpoint(), ""))
    result = read("pictures.docx", roles=roles)
    assert result.outcome == "done"
    reasons = [p["reason"] for p in result.pictures]
    assert reasons[:3] == ["model_unreachable"] * 3 and reasons[3:] == ["picture_decorative", "picture_unsupported"]
    assert "model reading" not in result.markdown and "[Picture 1: " in result.markdown


def test_a_restricted_run_reads_only_the_listed_pictures():
    stub = page_stub()
    _, _, _ = fixtures()
    path = fixtures()[0] / "pictures.docx"
    roles = stub.roles(allowed_digest=digest(path), allowed_pages=frozenset({1}), allowed_model="stub-model")
    result = read("pictures.docx", roles=roles)
    reasons = [p["reason"] for p in result.pictures]
    assert reasons[0] is None and reasons[1:3] == ["visual_unit_not_authorized"] * 2
    assert len(stub.requests) == 1


def saved(result):
    return json.loads(json.dumps(result.to_json()))


def reverify(data, sha=None, name="pictures.docx"):
    path = fixtures()[0] / name
    return reverify_docx(str(path), sha or digest(path), data)


def test_the_stored_note_is_rederived_with_no_request_and_tampering_is_caught():
    stub = page_stub()
    result = read_pictures(stub)
    count = len(stub.requests)
    data = saved(result)
    again = reverify(data)
    assert again.outcome == "done" and again.markdown == result.markdown and again.spans == result.spans
    assert again.reading_ranges == result.reading_ranges
    cases = {
        "note": lambda s: s["provenance"]["visual_answers"].update({"1": "A different reading."}),
        "ordinal": lambda s: s["provenance"]["visual_answers"].update({"9": "x"}),
        "census": lambda s: s.update(markdown=s["markdown"].replace("pictures_read: 3", "pictures_read: 2")),
        "converter": lambda s: s.update(markdown=s["markdown"].replace("mdfy-docx 2", "mdfy-docx 1")),
    }
    for check, mutate in cases.items():
        copy = json.loads(json.dumps(data))
        mutate(copy)
        outcome = reverify(copy)
        assert (outcome.reason, outcome.check) == ("docx_note_invalid", check), check
    assert reverify(data, sha="0" * 64).reason == "source_changed"
    assert len(stub.requests) == count


def test_the_scenario_reads_with_roles_from_the_environment_and_reverifies(tmp_path, monkeypatch):
    stub = page_stub()
    monkeypatch.setenv("MEMORY_OS_PAGE_MODEL", "stub-model")
    monkeypatch.setenv("MEMORY_OS_PAGE_ENDPOINT", stub.endpoint)
    target = fixtures()[0]
    code, output, stderr = run_scenario(target / "pictures.docx")
    assert code == 0 and output["outcome"] == "done" and len(stub.requests) == 3
    assert "PAGE_MODEL_STARTED" in stderr and "4172" not in stderr
    saved_path = tmp_path / "saved.json"
    saved_path.write_text(json.dumps(output), encoding="utf-8")
    code, again, stderr = run_scenario(target / "pictures.docx", "--reverify", str(saved_path))
    assert code == 0 and again["markdown"] == output["markdown"] and len(stub.requests) == 3
    assert "PAGE_MODEL_STARTED" not in stderr


@pytest.mark.parametrize("bad", ["", "  \r\n "])
def test_an_empty_text_answer_is_an_unread_picture(bad):
    stub = PageStub(lambda number, body: reading_answer(bad))
    result = read_pictures(stub)
    assert not any(p["read"] for p in result.pictures[:3])


def test_without_a_page_role_no_decoder_is_started(monkeypatch):
    from memory_os import visual_input

    def forbidden(*args, **kwargs):
        raise AssertionError("a decoder child was started")

    monkeypatch.setattr(visual_input, "_run_child", forbidden)
    result = read("pictures.docx")
    assert result.outcome == "done"
    assert [p["reason"] for p in result.pictures] == ["model_not_configured"] * 5
