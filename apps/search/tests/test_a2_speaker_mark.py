"""SPEC-338 part 1, search: a statement whose final citations include a recording's passage gets `speaker_not_marked`, after the
check's request is built, so no request to a model changes. Invented passages."""

from __future__ import annotations

import json

from test_answer import fake_search, rig, statement, unit  # noqa: F401  (the `rig` fixture)

SPOKEN = "The launch plan moves to March after the review."
WRITTEN = "The budget review is set for Friday morning."
THREE = {"answerable": True, "missing": "", "statements": [
    statement("The plan moves to March.", 1), statement("The review is on Friday.", 2), statement("Both are set.", 1, 2)]}


def result():
    made = fake_search([unit(1, SPOKEN, family="fragment")], [unit(2, WRITTEN)])
    made["notes"][0]["kind"], made["notes"][1]["kind"] = "media", "docx"
    return made


def marks(got):
    return [s["marks"] for s in got["answer"]["statements"]]


def test_the_final_citations_decide_the_mark_and_no_request_names_it(rig, capfd):  # noqa: F811
    made, stub = rig(lambda body: THREE, result=result())
    assert marks(made.ask()) == [["speaker_not_marked"], [], ["speaker_not_marked"]]
    traced = [line for line in capfd.readouterr().err.splitlines() if "[ANSWER_MARKED]" in line]
    assert len(traced) == 2 and all(line.endswith("marks=speaker_not_marked") for line in traced)
    assert all("speaker_not_marked" not in json.dumps(call["body"]) for call in stub.of("/chat/completions"))
    # the check adds the recording to the second statement and drops it from the third
    stub.check_fn = lambda body: {"verdicts": [
        {"item": "S1", "verdict": "supported", "reason": "matches", "absence": False, "support": [1]},
        {"item": "S2", "verdict": "supported", "reason": "matches", "absence": False, "support": [1, 2]},
        {"item": "S3", "verdict": "supported", "reason": "matches", "absence": False, "support": [2]}]}
    assert marks(made.ask(op="00000000-0000-0000-0000-0000000000a2")) == [
        ["speaker_not_marked"], ["recited", "speaker_not_marked"], []]


def test_a_statement_removed_for_the_speaker_goes_to_the_server_only_when_it_cites_a_recording(rig):  # noqa: F811
    made, stub = rig(lambda body: THREE, result=result())
    stub.check_fn = lambda body: {"verdicts": [
        {"item": "S1", "verdict": "unsupported", "reason": "different_speaker", "absence": False, "support": []},
        {"item": "S2", "verdict": "unsupported", "reason": "different_speaker", "absence": False, "support": []},
        {"item": "S3", "verdict": "unsupported", "reason": "different_person", "absence": False, "support": []}]}
    answer = made.ask()["answer"]
    assert answer["statements"] == [] and answer["doubted"] == [{"text": "The plan moves to March.", "cites": [1]}]
    assert "doubted" not in answer["meaningCheck"]
