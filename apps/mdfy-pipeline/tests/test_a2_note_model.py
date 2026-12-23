"""SPEC-327 B4 D8: the note and the store name the model of the configured recipient, not the constant of the cloud route. Invented rows only."""

import copy

import pytest

from memory_os import harness_enrich
from test_harness_spec095 import BASE, KEYS, Run, clean, good  # noqa: F401  (clean: autouse)


def described(monkeypatch, recipient):
    keys = harness_enrich.Keys(("k1", "k2"))
    keys.recipient, keys.egress = recipient, KEYS.egress if hasattr(KEYS, "egress") else "listed"
    run = Run(monkeypatch, BASE, [good(), {**good(), "changed": False}])
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    return harness_enrich.run(BASE, spans, dict(run.header), keys, lambda i, n, **f: None, run.deadline, None, lambda: None, reader="text")


def test_a_local_recipients_model_is_the_one_the_note_names(monkeypatch):
    recipient = {**copy.deepcopy(KEYS.recipient), "model": "qwen4-35b-a3b", "free": True}
    markdown = str(described(monkeypatch, recipient))
    assert "qwen4-35b-a3b" in markdown and harness_enrich.MODEL not in markdown


def test_the_model_of_a_recipient_is_read_by_one_function_and_a_missing_one_falls_back_to_the_cloud_route():
    keys = harness_enrich.Keys(("k",))
    keys.recipient = {"model": "qwen4-35b-a3b"}
    assert harness_enrich.model_of(keys) == "qwen4-35b-a3b"
    keys.recipient = {}
    assert harness_enrich.model_of(keys) == harness_enrich.MODEL
    assert harness_enrich.model_of(harness_enrich.Keys(("k",))) == harness_enrich.MODEL
