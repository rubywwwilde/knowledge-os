"""SPEC-120: the embed job is held to one upstream and the index says which upstream made its vectors.

The running child on the stub provider (a forwarding proxy on loopback), the real timing constants; every note, key and
value is invented, and no test calls a real provider.
"""

from __future__ import annotations

import re
import sqlite3
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from stub import Stub
from support import content_id, plain_note, stub_models
from test_child_jobs import key_file, wait_state
from test_providers import KEY_NAME, OP, lantern_note, put, rig, until  # noqa: F401  (rig: the fixture)

PINNED = {"provider": {"order": ["DeepInfra"], "allow_fallbacks": False}}
NOTE = "# One\n\nThe lantern hangs by the quay.\n\n# Two\n\nThe lantern is red and the harbour grey.\n"


@pytest.fixture
def stub():
    server = Stub()
    yield server
    server.close()


def lines(text: str, event: str) -> list[str]:
    return [line for line in text.splitlines() if f"[{event}]" in line]


def field(line: str, name: str) -> str:
    return re.search(rf"\b{name}=(\S+)", line).group(1)


def read_meta(directory: Path, key: str):
    connection = sqlite3.connect(f"file:{directory / 'search' / 'index.sqlite3'}?mode=ro", uri=True)
    try:
        row = connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None
    finally:
        connection.close()


def held(directory: Path) -> int:
    connection = sqlite3.connect(f"file:{directory / 'search' / 'index.sqlite3'}?mode=ro", uri=True)
    try:
        return connection.execute("SELECT count(*) FROM vectors").fetchone()[0]
    finally:
        connection.close()


def write_meta(directory: Path, key: str, value: str | None) -> None:
    connection = sqlite3.connect(directory / "search" / "index.sqlite3")
    try:
        if value is None:
            connection.execute("DELETE FROM meta WHERE key = ?", (key,))
        else:
            connection.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                               (key, value))
        connection.commit()
    finally:
        connection.close()


def start(child, tmp_path, stub, request=None, name="models.toml"):
    env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME, embed_request=request, name=name)
    return child(extra_env=env)


def fill(instance):
    instance.put_note(content_id("a"), plain_note("text", NOTE))
    instance.put_note(content_id("b"), plain_note("text", NOTE.replace("lantern", "beacon")))
    return instance.wait_vectors()


# -- AC-1 ---------------------------------------------------------------------------------------------------------------

UNPINNED = [
    (None, "none"),
    ({"provider": {"order": ["Nebius", "DeepInfra"], "allow_fallbacks": False}}, "several_upstreams"),
    ({"provider": {"order": ["DeepInfra"], "allow_fallbacks": True}}, "fallbacks_allowed"),
    ({"provider": {"order": ["DeepInfra"]}}, "fallbacks_allowed"),
]


@pytest.mark.parametrize(("request_table", "routing"), UNPINNED, ids=[u[1] + str(n) for n, u in enumerate(UNPINNED)])
def test_an_unpinned_embed_job_logs_it_once_and_keeps_serving(child, tmp_path, stub, request_table, routing):
    instance = start(child, tmp_path, stub, request_table)
    status = fill(instance)
    answer = instance.search("lantern harbour")
    assert status["vectors"]["upstream_check"] == "unpinned" and status["vectors"]["upstream"] == "unpinned"
    assert status["vectors"]["index_upstream"] == "unpinned"
    assert answer["engines"]["vectors"] == "used" and answer["engines"]["vectorsUpstream"] == "unpinned"
    assert read_meta(tmp_path, "embed_upstream") == "unpinned"
    instance.stop()
    text = instance.stderr()
    found = lines(text, "EMBED_UNPINNED")
    assert len(found) == 1 and field(found[0], "routing") == routing
    assert field(found[0], "provider") == "openrouter" and field(found[0], "model") == "qwen/qwen3-embedding-8b"
    assert lines(text, "EMBED_UPSTREAM_MISMATCH") == []
    assert text.index("[EMBED_UNPINNED]") < text.index("[SERVICE_READY]")
    assert "vectors_upstream=unpinned" in lines(text, "QUERY_ANSWERED")[0]


# -- AC-2 ---------------------------------------------------------------------------------------------------------------


def test_a_pinned_job_over_an_empty_index_is_silent_and_records_its_upstream_before_any_vector(child, tmp_path, stub):
    stub.script = [{"delay": 2.0}]                      # the probe's answer is held: no vector can exist yet
    instance = start(child, tmp_path, stub, PINNED)
    assert read_meta(tmp_path, "embed_upstream") == "deepinfra" and held(tmp_path) == 0
    status = fill(instance)
    answer = instance.search("lantern harbour")
    assert status["vectors"]["upstream_check"] == "pinned" and status["vectors"]["upstream"] == "deepinfra"
    assert answer["engines"]["vectorsUpstream"] == "pinned"
    bodies = [r["body"] for r in stub.of("/embeddings")]
    assert bodies and all(b["provider"] == PINNED["provider"] for b in bodies)
    instance.stop()
    text = instance.stderr()
    assert "[EMBED_UNPINNED]" not in text and "[EMBED_UPSTREAM_MISMATCH]" not in text
    assert "vectors_upstream=pinned" in lines(text, "QUERY_ANSWERED")[0]


def test_a_second_pinned_spelling_is_one_word(child, tmp_path, stub):
    instance = start(child, tmp_path, stub, {"provider": {"order": ["deepinfra/us"], "allow_fallbacks": False}})
    assert wait_state(instance, "vectors", "ready")["vectors"]["upstream"] == "deepinfra_us"
    assert read_meta(tmp_path, "embed_upstream") == "deepinfra_us"
    instance.stop()


def test_a_pinned_hedge_sends_the_same_body_as_its_first_request(rig, stub):
    r = rig(rerank=False, routing=PINNED["provider"])
    put(r.index, "h", lantern_note())
    r.vectors.wake.set()
    r.filled()
    stub.script = [{"delay": 0.5}, {}]
    before = len(stub.of("/embeddings"))
    assert r.ask("lantern")["engines"]["vectors"] == "used"
    first, second = stub.of("/embeddings")[before:before + 2]
    assert first["body"] == second["body"] and first["body"]["provider"] == PINNED["provider"]


# -- AC-3 ---------------------------------------------------------------------------------------------------------------


def built_index(child, tmp_path, stub, recorded):
    """An index with vectors of the job's model and width, whose recorded upstream is as given (None: no key)."""
    first = start(child, tmp_path, stub, None, name="first.toml")
    fill(first)
    first.stop()
    write_meta(tmp_path, "embed_upstream", recorded)
    count = held(tmp_path)
    assert count > 0
    return count


@pytest.mark.parametrize(("recorded", "request_table", "mismatch", "unpinned"), [
    ("nebius", PINNED, ("deepinfra", "nebius"), False),
    (None, PINNED, ("deepinfra", "unknown"), False),
    ("deepinfra", None, ("unpinned", "deepinfra"), True),
    (None, None, None, True),
], ids=["a", "b", "c", "d"])
def test_a_job_over_an_index_from_another_upstream_logs_the_mismatch_and_keeps_serving(
        child, tmp_path, stub, recorded, request_table, mismatch, unpinned):
    count = built_index(child, tmp_path, stub, recorded)
    instance = start(child, tmp_path, stub, request_table, name="second.toml")
    status = wait_state(instance, "vectors", "ready")
    answer = instance.search("lantern harbour")
    expected = "mismatch" if mismatch else "unpinned"
    assert status["vectors"]["upstream_check"] == expected and answer["engines"]["vectorsUpstream"] == expected
    assert answer["engines"]["vectors"] == "used"
    assert status["vectors"]["index_upstream"] == (recorded or "unknown")          # AC-9: the status says what the index says
    assert read_meta(tmp_path, "embed_upstream") == recorded and held(tmp_path) == count
    instance.stop()
    text = instance.stderr()
    found = lines(text, "EMBED_UPSTREAM_MISMATCH")
    if mismatch:
        assert len(found) == 1
        assert (field(found[0], "configured_upstream"), field(found[0], "index_upstream")) == mismatch
        assert field(found[0], "index_vectors") == str(count)
    else:
        assert found == []
    assert len(lines(text, "EMBED_UNPINNED")) == (1 if unpinned else 0)
    assert f"vectors_upstream={expected}" in lines(text, "QUERY_ANSWERED")[0]


# -- AC-4 ---------------------------------------------------------------------------------------------------------------


def test_emptying_the_vectors_for_a_new_width_records_the_configured_upstream(child, tmp_path, stub):
    stub.dims = 4
    first = start(child, tmp_path, stub, None, name="first.toml")
    fill(first)
    first.stop()
    write_meta(tmp_path, "embed_upstream", "nebius")
    stub.dims = 8
    stub.script = [{"delay": 2.0}]                      # the probe's answer is held: the adoption has not happened yet
    instance = start(child, tmp_path, stub, PINNED, name="second.toml")
    before = instance.call("GET", "/v1/status")[1]["vectors"]
    assert (before["index_upstream"], before["upstream_check"]) == ("nebius", "mismatch")       # AC-9
    status = instance.wait_vectors()
    assert status["vectors"]["index_upstream"] == "deepinfra"                                  # AC-9
    answer = instance.search("lantern harbour")
    assert read_meta(tmp_path, "embed_upstream") == "deepinfra"
    assert status["vectors"]["dims"] == 8 and status["vectors"]["upstream_check"] == "pinned"
    assert answer["engines"]["vectorsUpstream"] == "pinned"
    instance.stop()
    text = instance.stderr()
    assert len(lines(text, "EMBED_UPSTREAM_MISMATCH")) == 1
    assert "[MODEL_READY]" in text and "vectors_upstream=pinned" in lines(text, "QUERY_ANSWERED")[0]


# -- AC-5 ---------------------------------------------------------------------------------------------------------------


def test_the_local_embedder_has_no_upstream_line_field_or_key(tmp_path, capsys, monkeypatch):
    from kos_search.cli import configure_jobs
    from kos_search.models import Models
    from kos_search.rank import search
    from kos_search.store import Index

    class Model:
        max_seq_length = 0

        def __init__(self, path, device="cpu"):
            pass

        def get_sentence_embedding_dimension(self):
            return 4

        def encode(self, texts, **kwargs):
            return np.asarray([[1.0, 0.0, 0.0, 0.0] for _ in texts], dtype=np.float32)

    torch = types.ModuleType("torch")
    torch.backends = types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False))
    sentence = types.ModuleType("sentence_transformers")
    sentence.SentenceTransformer = Model
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sentence_transformers", sentence)
    weights = tmp_path / "weights"
    weights.mkdir()
    (weights / "config.json").write_text("{}")
    (weights / "modules.json").write_text("[]")
    (weights / "model.safetensors").write_bytes(b"invented")
    index = Index(tmp_path / "idx").open()
    put(index, "l", lantern_note())
    index.set_meta("model_id", "another")
    index.set_meta("dims", "8")
    index.set_meta("embed_upstream", "deepinfra")
    env = {"SEARCH_EMBEDDING_MODEL": str(weights)}
    vectors, _reranker = configure_jobs(index, env, Models(env))
    try:
        vectors.check_upstream("00000000-0000-0000-0000-000000000002")
        vectors.start()
        until(lambda: vectors.state == "ready")
        until(lambda: index.counts(True)["pending_vectors"] == 0)
        answer = search(index, vectors, {"query": "lantern", "versions": "all"}, OP)
        err = capsys.readouterr().err
        assert "EMBED_UNPINNED" not in err and "EMBED_UPSTREAM_MISMATCH" not in err
        assert not {"upstream", "index_upstream", "upstream_check"} & set(vectors.status())
        assert "vectorsUpstream" not in answer["engines"]
        assert index.meta("embed_upstream") is None
        assert "vectors_upstream=-" in lines(err, "QUERY_ANSWERED")[0]
    finally:
        vectors.stop()
        index.close()


# -- the upstream word -----------------------------------------------------------------------------------------------


def test_the_pin_rule_and_the_upstream_word():
    from kos_search.jobs import unpinned_routing, upstream_word

    assert upstream_word({"order": ["DeepInfra"], "allow_fallbacks": False}) == "deepinfra"
    assert upstream_word({"order": ["deepinfra/us"], "allow_fallbacks": False}) == "deepinfra_us"
    assert upstream_word({"order": ["A" * 40], "allow_fallbacks": False}) == "a" * 32
    assert upstream_word(None) == upstream_word({"order": ["A", "B"]}) == upstream_word({"order": ["A"]}) == "unpinned"
    assert unpinned_routing(None) == unpinned_routing({}) == "none"
    assert unpinned_routing({"order": ["A", "B"], "allow_fallbacks": False}) == "several_upstreams"
    assert unpinned_routing({"order": ["A"]}) == unpinned_routing({"order": ["A"], "allow_fallbacks": True}) == "fallbacks_allowed"
    assert unpinned_routing({"order": ["A"], "allow_fallbacks": False}) is None


# -- AC-10: a fill under another upstream marks the index mixed ---------------------------------------------------------


def wait_requests(stub, count, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if len(stub.of("/embeddings")) >= count:
            return
        time.sleep(0.02)
    raise AssertionError("no request")


@pytest.mark.parametrize("first", [None, {"provider": {"order": ["Nebius"], "allow_fallbacks": False}}, "control"],
                         ids=["unpinned", "nebius", "control"])
def test_a_fill_under_another_upstream_marks_the_index_mixed_and_a_later_pin_logs_the_mismatch(child, tmp_path, stub, first):
    control = first == "control"
    pinned_first = PINNED if control else first
    built = start(child, tmp_path, stub, PINNED, name="built.toml")
    fill(built)
    built.stop()
    assert read_meta(tmp_path, "embed_upstream") == "deepinfra"
    count = held(tmp_path)
    second = start(child, tmp_path, stub, pinned_first, name="first.toml")
    wait_state(second, "vectors", "ready")
    stub.script = [{"delay": 2.0}]                         # the filler's first batch is held
    before = len(stub.of("/embeddings"))
    second.put_note(content_id("c"), plain_note("text", "# Three\n\nA third invented note about the ferry.\n"))
    wait_requests(stub, before + 1)
    during = read_meta(tmp_path, "embed_upstream")
    status = second.call("GET", "/v1/status")[1]["vectors"]
    assert held(tmp_path) == count                         # no new row yet
    second.wait_vectors()
    second.stop()
    assert held(tmp_path) > count
    if control:
        assert during == "deepinfra" and read_meta(tmp_path, "embed_upstream") == "deepinfra"
    else:
        assert during == "unpinned" and status["index_upstream"] == "unpinned"
        assert read_meta(tmp_path, "embed_upstream") == "unpinned"
    third = start(child, tmp_path, stub, PINNED, name="third.toml")
    answer = third.search("lantern harbour")
    third.stop()
    text = third.stderr()
    if control:
        assert "[EMBED_UNPINNED]" not in text and "[EMBED_UPSTREAM_MISMATCH]" not in text
        assert answer["engines"]["vectorsUpstream"] == "pinned" and "[EMBED_UPSTREAM_MISMATCH]" not in second.stderr()
    else:
        found = lines(text, "EMBED_UPSTREAM_MISMATCH")
        assert len(found) == 1 and field(found[0], "configured_upstream") == "deepinfra" and field(found[0], "index_upstream") == "unpinned"
        assert answer["engines"]["vectorsUpstream"] == "mismatch"


# -- AC-11: a direct provider is held to its own name; reserved words read as unpinned ----------------------------------

DIRECT = """version = 1
[instance]
layer = "synthetic"
[providers.{name}]
protocol = ["embeddings", "rerank"]
locality = "cloud"
base_url = "https://embed.invalid/api/v1"
key = {{ file = {key}, var = "{var}" }}
[jobs.embed]
use = ["{name}:qwen/qwen3-embedding-8b"]
[[egress]]
to = "{name}"
layers = ["synthetic"]
material = ["text", "transcripts", "queries"]
sources = "all"
"""


def started(tmp_path, env, capsys, vectors_of=None):
    """The child's own start over an index in `tmp_path`, without any call: (index, vectors), the start's log left in capsys."""
    from kos_search.cli import configure_jobs
    from kos_search.models import Models
    from kos_search.store import Index

    index = Index(tmp_path / "idx").open()
    if vectors_of:
        vectors_of(index)
    vectors, _reranker = configure_jobs(index, env, Models(env))
    vectors.check_upstream("00000000-0000-0000-0000-000000000003")
    return index, vectors


def direct_env(tmp_path, stub, name):
    key = key_file(tmp_path, stub)
    path = tmp_path / f"{name}.toml"
    path.write_text(DIRECT.format(name=name, key=json_string(str(key)), var=KEY_NAME))
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}


def json_string(text):
    import json as _json

    return _json.dumps(text)


def vectors_made(index, upstream, model="cloud:direct_embed:embed.invalid:qwen/qwen3-embedding-8b"):
    put(index, "d", lantern_note())
    index.set_meta("model_id", model)
    index.set_meta("dims", "8")
    _generation, batch = index.pending_vector_batch(100)
    index.store_vectors([(doc, np.zeros(8, dtype=np.float32).tobytes()) for doc, _ in batch])
    if upstream:
        index.set_meta("embed_upstream", upstream)
    return len(batch)


def test_a_direct_provider_is_silent_and_records_its_name(tmp_path, stub, capsys):
    from kos_search.rank import search

    index, vectors = started(tmp_path, direct_env(tmp_path, stub, "direct_embed"), capsys)
    try:
        err = capsys.readouterr().err
        assert "EMBED_UNPINNED" not in err and "EMBED_UPSTREAM_MISMATCH" not in err
        assert index.meta("embed_upstream") == "direct_embed"
        status = vectors.status()
        assert (status["upstream"], status["upstream_check"]) == ("direct_embed", "pinned")
        assert search(index, vectors, {"query": "lantern", "versions": "all"}, OP)["engines"]["vectorsUpstream"] == "pinned"
    finally:
        index.close()


def test_a_direct_provider_over_an_index_of_another_upstream_logs_the_mismatch_alone(tmp_path, stub, capsys):
    holder = {}
    index, vectors = started(tmp_path, direct_env(tmp_path, stub, "direct_embed"), capsys,
                             lambda i: holder.update(count=vectors_made(i, "nebius")))
    try:
        err = capsys.readouterr().err
        found = lines(err, "EMBED_UPSTREAM_MISMATCH")
        assert len(found) == 1 and field(found[0], "configured_upstream") == "direct_embed"
        assert field(found[0], "index_upstream") == "nebius" and field(found[0], "index_vectors") == str(holder["count"])
        assert "EMBED_UNPINNED" not in err and vectors.status()["upstream_check"] == "mismatch"
    finally:
        index.close()


@pytest.mark.parametrize("name", ["unknown", "unpinned"])
def test_a_direct_provider_named_with_a_reserved_word_reads_as_unpinned(tmp_path, stub, capsys, name):
    index, vectors = started(tmp_path, direct_env(tmp_path, stub, name), capsys)
    try:
        err = capsys.readouterr().err
        found = lines(err, "EMBED_UNPINNED")
        assert len(found) == 1 and field(found[0], "routing") == "reserved_name"
        status = vectors.status()
        assert (status["upstream"], status["upstream_check"]) == ("unpinned", "unpinned")
        assert index.meta("embed_upstream") == "unpinned"
    finally:
        index.close()


def test_a_router_pinned_to_a_reserved_word_reads_as_unpinned(tmp_path, stub, capsys):
    env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME,
                      embed_request={"provider": {"order": ["Unpinned"], "allow_fallbacks": False}})
    index, vectors = started(tmp_path, env, capsys)
    try:
        err = capsys.readouterr().err
        assert field(lines(err, "EMBED_UNPINNED")[0], "routing") == "reserved_name"
        assert vectors.status()["upstream"] == "unpinned" and index.meta("embed_upstream") == "unpinned"
    finally:
        index.close()


def test_a_loopback_cloud_job_without_a_provider_table_is_still_unpinned_none(tmp_path, stub, capsys):
    env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME)
    index, vectors = started(tmp_path, env, capsys)
    try:
        assert field(lines(capsys.readouterr().err, "EMBED_UNPINNED")[0], "routing") == "none"
    finally:
        index.close()


# -- the router rule over the hosts, and the absent key at the first fill ---------------------------------------------------


def embed_job_at(base_url, routing=None, provider="some_provider"):
    from kos_search.jobs import Job

    return Job(provider, "embeddings", base_url, "qwen/qwen3-embedding-8b", None, routing, "cloud")


PIN = {"order": ["DeepInfra"], "allow_fallbacks": False}


@pytest.mark.parametrize(("base_url", "router"), [
    ("https://openrouter.ai/api/v1", True),
    ("http://127.0.0.1:8123", True),
    ("https://[::1]:8123/v1", True),
    ("https://embed.invalid/api/v1", False),
    ("https://www.openrouter.ai/api/v1", False),
    ("https://openrouter.ai.invalid/api/v1", False),
])
def test_the_router_rule_reads_the_exact_host_of_the_base_url(base_url, router):
    from kos_search.jobs import job_upstream

    assert job_upstream(embed_job_at(base_url, PIN)) == (("deepinfra", None) if router else ("some_provider", None))
    assert job_upstream(embed_job_at(base_url, None)) == (("unpinned", "none") if router else ("some_provider", None))
    assert job_upstream(embed_job_at(base_url, {"order": ["A", "B"]})) == (
        ("unpinned", "several_upstreams") if router else ("some_provider", None))


def test_a_fill_over_an_index_with_no_recorded_upstream_marks_it_mixed_before_the_first_batch(child, tmp_path, stub):
    built_index(child, tmp_path, stub, None)
    instance = start(child, tmp_path, stub, PINNED, name="pinned.toml")
    wait_state(instance, "vectors", "ready")
    assert read_meta(tmp_path, "embed_upstream") is None
    stub.script = [{"delay": 2.0}]
    before = len(stub.of("/embeddings"))
    instance.put_note(content_id("n"), plain_note("text", "# New\n\nA new invented note about the ferry.\n"))
    wait_requests(stub, before + 1)
    status = instance.call("GET", "/v1/status")[1]["vectors"]
    assert read_meta(tmp_path, "embed_upstream") == "unpinned"
    assert (status["index_upstream"], status["upstream_check"]) == ("unpinned", "mismatch")
    instance.wait_vectors()
    instance.stop()
