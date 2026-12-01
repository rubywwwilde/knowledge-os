"""One test with the real model; skipped unless SEARCH_EMBEDDING_MODEL names the folder."""

from __future__ import annotations

import pytest

from support import content_id, model_path, plain_note

pytestmark = pytest.mark.skipif(not model_path(), reason="SEARCH_EMBEDDING_MODEL is not set")


def test_vectors_fill_after_ready_and_a_question_in_another_language_finds_the_unit(child):
    instance = child(model=model_path())
    assert instance.ready["ready"] is True
    readme = plain_note("text", "# Setup\n\nInstall the dependencies, then start the server and open the browser.\n\n"
                                "# Licence\n\nThe code is released under an open licence.\n")
    other = plain_note("text", "# Cooking\n\nBoil the potatoes for twenty minutes and add salt.\n")
    cid = content_id("readme")
    instance.put_note(cid, readme)
    instance.put_note(content_id("other"), other)
    status = instance.wait_vectors()
    assert status["vectors"]["state"] == "ready" and status["vectors"]["dims"] == 1024 and status["index"]["pending_vectors"] == 0
    answer = instance.search("Как установить и запустить сервер?", limit=3)
    assert answer["engines"]["vectors"] == "used"
    assert answer["notes"][0]["contentId"] == cid
    assert "vector" in answer["notes"][0]["units"][0]["matched"]
    instance.stop()
    text = instance.stderr()
    assert "MODEL_READY" in text and "VECTORS_FILLED" in text and model_path() not in text
    assert text.index("SERVICE_READY") < text.index("MODEL_READY")


def test_an_empty_model_folder_leaves_vectors_failed_and_words_answering(child, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    instance = child(model=str(empty))
    cid = content_id("w")
    instance.put_note(cid, plain_note("text", "# A\n\nThe quay crane lifts containers.\n"))
    status = instance.wait_vectors(30)
    vectors = status["vectors"]
    assert (vectors["state"], vectors["reason"], vectors.get("locality")) == ("failed", "model_unreadable", "local")
    answer = instance.search("quay crane")
    assert answer["engines"]["vectors"] == "failed" and answer["notes"][0]["contentId"] == cid
    instance.stop()
    assert instance.stderr().count("MODEL_FAILED") == 1 and str(empty) not in instance.stderr()
