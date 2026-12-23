"""SPEC-327 B4, the embedder: a local model that cannot be read or loaded is tried again by the thread that stays, after 1 minute, 5
minutes and then every 15, or at once on "Retry now". It reads the folder first and the status gives the reason."""

from __future__ import annotations

import sys
import time
import types

import numpy as np
import pytest

from kos_search import embed
from kos_search.embed import VectorEngine
from kos_search.store import Index


@pytest.fixture
def index(tmp_path):
    opened = Index(tmp_path / "search").open()
    yield opened
    opened.close()


class Fake:
    loads = 0
    fail_first = 0

    def __init__(self, folder, device=None):
        Fake.loads += 1
        if Fake.loads <= Fake.fail_first:
            raise RuntimeError("load")

    max_seq_length = 0

    def get_sentence_embedding_dimension(self):
        return 4

    def encode(self, texts, **more):
        return np.ones((len(texts), 4), dtype=np.float32)


@pytest.fixture
def libraries(monkeypatch):
    Fake.loads, Fake.fail_first = 0, 0
    st = types.ModuleType("sentence_transformers")
    st.SentenceTransformer = Fake
    torch = types.ModuleType("torch")
    torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False))
    monkeypatch.setitem(sys.modules, "sentence_transformers", st)
    monkeypatch.setitem(sys.modules, "torch", torch)
    return Fake


def make_folder(folder):
    folder.mkdir(exist_ok=True)
    (folder / "config.json").write_text("{}")
    (folder / "modules.json").write_text("[]")
    (folder / "model.safetensors").write_bytes(b"x")


def until(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_the_delays_are_one_five_and_then_fifteen_minutes():
    assert embed.RETRY_DELAYS == (60, 300, 900)


def test_an_unreadable_folder_is_reported_and_the_thread_stays_until_it_is_there(index, tmp_path, libraries, monkeypatch):
    monkeypatch.setattr(embed, "RETRY_DELAYS", (30,))
    folder = tmp_path / "weights"
    engine = VectorEngine(index, str(folder))
    engine.start()
    try:
        assert until(lambda: engine.status().get("reason") == "model_unreadable")
        assert engine.status()["state"] == "failed" and engine.thread.is_alive()
        make_folder(folder)
        engine.retry_now()                                    # "Retry now": at once, not in 30 seconds
        assert until(lambda: engine.status()["state"] == "ready")
        assert "reason" not in engine.status() and libraries.loads == 1
    finally:
        engine.stop()


def test_a_load_that_fails_is_reported_as_reversible_and_tried_again_by_the_delay(index, tmp_path, libraries, monkeypatch):
    monkeypatch.setattr(embed, "RETRY_DELAYS", (0.2,))
    folder = tmp_path / "weights"
    make_folder(folder)
    libraries.fail_first = 1
    engine = VectorEngine(index, str(folder))
    engine.start()
    try:
        assert until(lambda: engine.status()["state"] == "ready", 5)       # the first load failed, the second one served
        assert libraries.loads == 2
    finally:
        engine.stop()


def test_a_stopped_engine_does_not_try_again(index, tmp_path, libraries, monkeypatch):
    monkeypatch.setattr(embed, "RETRY_DELAYS", (30,))
    engine = VectorEngine(index, str(tmp_path / "absent"))
    engine.start()
    assert until(lambda: engine.status().get("reason") == "model_unreadable")
    engine.stop()
    assert not engine.thread.is_alive()
