"""The running child with its jobs from a models file (the stub provider as a loopback forwarding proxy; the real timing
constants). Every file, key and value here is invented."""

from __future__ import annotations

import json
import os
import re
import time

from stub import Stub
from support import content_id, plain_note, stub_models
from test_providers import KEY_NAME

HEAD = 'version = 1\n[instance]\nlayer = "synthetic"\n'


def key_file(tmp_path, stub, mode=0o600):
    path = tmp_path / "child-keys.env"
    path.write_text(f"OTHER=first-line-is-not-the-key\n{KEY_NAME}=\"{stub.key}\"\n")
    os.chmod(path, mode)
    return path


def local_file(tmp_path, embed_weights=None, rerank_weights=None, name="local.toml"):
    text = HEAD
    if embed_weights:
        text += (f'[providers.mac_embed]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = {json.dumps(embed_weights)}\n'
                 '[jobs.embed]\nuse = ["mac_embed"]\n')
    if rerank_weights:
        text += (f'[providers.mac_rerank]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = {json.dumps(rerank_weights)}\n'
                 '[jobs.rerank]\nuse = ["mac_rerank"]\n')
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}


def wait_state(instance, field, state, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        status = instance.call("GET", "/v1/status")[1]
        if status[field]["state"] == state:
            return status
        time.sleep(0.1)
    raise AssertionError(status)


def status_of(instance):
    return instance.call("GET", "/v1/status")[1]


def jobs_line(text):
    return next(line for line in text.splitlines() if "JOBS_CONFIGURED" in line)


def test_the_child_takes_both_jobs_and_the_key_from_the_file_probes_fills_and_answers_with_the_reranker(child, tmp_path):
    stub = Stub()
    try:
        path = key_file(tmp_path, stub)
        env = stub_models(tmp_path, stub.url, path, KEY_NAME, embed_request={"provider": {"order": ["StubA", "StubB"]}})
        instance = child(extra_env={**env, "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1", "MEMORY_OS_TEXT_MODEL": "x"})
        cid = content_id("jobs")
        instance.put_note(cid, plain_note("text", "# One\n\nThe lantern hangs by the quay.\n\n# Two\n\nThe lantern is red and the harbour grey.\n"))
        status = wait_state(instance, "vectors", "ready")
        wait_state(instance, "reranker", "ready")
        assert status["vectors"]["provider"] == "openrouter" and status["vectors"]["locality"] == "cloud" and status["vectors"]["dims"] == 8
        assert instance.wait_vectors()["index"]["pending_vectors"] == 0
        answer = instance.search("lantern harbour")
        assert answer["engines"]["vectors"] == "used" and answer["engines"]["reranker"] == "used"
        assert all("rank" in u and "relevance" in u for n in answer["notes"] for u in n["units"])
        instance.stop()
        text = instance.stderr()
        for event in ("JOBS_CONFIGURED", "MODEL_LOADING", "MODEL_READY", "RERANKER_LOADING", "RERANKER_READY", "PROVIDER_CALL", "VECTORS_FILLED"):
            assert event in text, event
        for part in ("models_config=given", "embed=configured", "rerank=configured", "embed_origin=file", "rerank_origin=file",
                     "embed_provider=openrouter", "embed_locality=cloud", "embed_key=found", "rerank_key=found"):
            assert part in jobs_line(text), part
        for gone in ("key_file=", "key_name=", "key_readable=", "key_reason="):
            assert gone not in jobs_line(text), gone
        assert text.index("SERVICE_READY") < text.index("MODEL_READY")
        for secret in (stub.key, "first-line-is-not-the-key", str(tmp_path), KEY_NAME, "lantern harbour", "models.toml"):
            assert secret not in text, secret
        assert all(r["auth_ok"] for r in stub.requests)
        sent = [r["body"] for r in stub.requests if r["path"].endswith("/embeddings") and r["body"].get("input") != ["probe"]]
        assert sent and all(b.get("provider") == {"order": ["StubA", "StubB"]} for b in sent)         # the routing is on every request
        assert all("dimensions" not in b for b in sent)
        assert any(b["input"][0].startswith("Instruct: ") for b in sent)                      # the instruction, on queries
    finally:
        stub.close()


def test_no_file_and_a_file_without_the_jobs_are_not_configured_with_one_reason_and_one_event_each(child, tmp_path):
    (tmp_path / "empty.toml").write_text(HEAD)
    (tmp_path / "empty.toml").chmod(0o600)
    for n, (env, given) in enumerate((({}, "absent"), ({"KOS_MODELS_CONFIG": str(tmp_path / "empty.toml")}, "given"))):
        instance = child(extra_env=env)
        status = status_of(instance)
        assert status["vectors"] == {"state": "not_configured", "reason": "model_not_configured"}
        assert status["reranker"] == {"state": "not_configured", "reason": "model_not_configured"}
        assert instance.search("x y")["engines"]["vectors"] == "not_configured"
        instance.stop()
        err = instance.stderr()
        assert len(re.findall(r"\[MODEL_NOT_CONFIGURED\] operation_id=\S+ reason=model_not_configured$", err, re.M)) == 1
        assert len(re.findall(r"\[RERANKER_NOT_CONFIGURED\] operation_id=\S+ reason=model_not_configured$", err, re.M)) == 1
        line = jobs_line(err)
        for part in (f"models_config={given}", "embed=not_configured", "rerank=not_configured", "embed_origin=none",
                     "rerank_origin=none", "embed_key=-", "rerank_key=-"):
            assert part in line, part
        assert "PROVIDER_CALL" not in err and "MODEL_LOADING" not in err
        (tmp_path / "search").rename(tmp_path / f"s-nc{n}")


def test_a_file_that_does_not_allow_the_jobs_fails_both_with_its_reason_and_calls_nothing(child, tmp_path):
    stub = Stub()
    try:
        path = key_file(tmp_path, stub)
        bad = tmp_path / "unparsable.toml"
        bad.write_text("version = \n")
        bad.chmod(0o600)
        loose = tmp_path / "loose.toml"
        loose.write_text(HEAD)
        loose.chmod(0o664)
        # an owner-layer file whose search rule names only the synthetic layer: no declared consent (SPEC-064, third
        # amendment of 2026-12-02), so both jobs stay refused
        cases = ((stub_models(tmp_path, stub.url, path, KEY_NAME, layer="owner", rule_layer="synthetic", name="owner.toml"),
                  "job_layer_not_allowed", "refused"),
                 (stub_models(tmp_path, stub.url, path, KEY_NAME, rule=False, name="norule.toml"), "job_without_egress", "refused"),
                 ({"KOS_MODELS_CONFIG": str(bad)}, "config_unparsable", "refused"),
                 ({"KOS_MODELS_CONFIG": str(loose)}, "config_file_unsafe", "refused"))
        for n, (env, reason, word) in enumerate(cases):
            instance = child(extra_env=env)
            status = status_of(instance)
            assert status["vectors"] == {"state": "failed", "reason": reason} and status["reranker"] == {"state": "failed", "reason": reason}
            assert instance.search("x y")["engines"]["vectors"] == "failed"
            instance.stop()
            err = instance.stderr()
            assert err.count("MODEL_FAILED") == 1 and err.count("RERANKER_FAILED") == 1 and err.count("purpose=config") == 2
            assert f"embed={word} " in err and f"rerank={word} " in err and "embed_key=- rerank_key=-" in err
            assert "MODEL_LOADING" not in err and "PROVIDER_CALL" not in err and "NOT_CONFIGURED" not in err
            (tmp_path / "search").rename(tmp_path / f"s-{n}")
        assert stub.requests == []
    finally:
        stub.close()


def test_a_local_reranker_is_not_run_and_a_local_embed_job_with_unreadable_weights_is_model_unreadable(child, tmp_path):
    (tmp_path / "rel").mkdir()
    for n, weights in enumerate((str(tmp_path / "absent"), str(tmp_path / "rel"))):
        instance = child(extra_env=local_file(tmp_path, weights, "/invented/r", f"l{n}.toml"))
        assert status_of(instance)["reranker"] == {"state": "failed", "reason": "job_not_run"}
        cid = content_id(f"w{n}")
        instance.put_note(cid, plain_note("text", "# A\n\nThe quay crane lifts containers.\n"))
        status = instance.wait_vectors(30)["vectors"]
        assert (status["state"], status["reason"], status["locality"], status["provider"]) == ("failed", "model_unreadable", "local", "mac_embed")
        assert instance.search("quay crane")["notes"][0]["contentId"] == cid
        instance.stop()
        err = instance.stderr()
        assert err.count("MODEL_FAILED") == 1 and weights not in err and err.count("RERANKER_FAILED") == 1 and "reason=job_not_run purpose=config" in err
        assert "embed_origin=file" in err and "embed_locality=local" in err
        (tmp_path / "search").rename(tmp_path / f"s-{n}")


def test_the_override_alone_stands_for_the_local_job_and_beside_a_file_job_replaces_its_weights(child, tmp_path):
    instance = child(model=str(tmp_path / "absent"))
    assert instance.wait_vectors(30)["vectors"]["reason"] == "model_unreadable"
    instance.stop()
    err = instance.stderr()
    assert "embed_provider=env_embed" in err and "embed_origin=env" in err and "models_config=absent" in err
    (tmp_path / "search").rename(tmp_path / "s-0")
    instance = child(model=str(tmp_path / "absent"), extra_env=local_file(tmp_path, "/invented/never-used"))
    assert instance.wait_vectors(30)["vectors"]["reason"] == "model_unreadable"
    instance.stop()
    err = instance.stderr()
    assert "never-used" not in err and "MODEL_LOADING" in err and "embed_origin=env" in err and "embed_provider=mac_embed" in err


def test_the_override_beside_the_cloud_jobs_fails_both_and_calls_nothing(child, tmp_path):
    stub = Stub()
    try:
        env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME)
        instance = child(model=str(tmp_path / "weights"), extra_env=env)
        status = status_of(instance)
        for part in ("vectors", "reranker"):
            assert status[part] == {"state": "failed", "reason": "override_provider_mismatch"}
        time.sleep(1.0)
        instance.stop()
        err = instance.stderr()
        assert stub.requests == [] and "MODEL_LOADING" not in err and err.count("purpose=config") == 2
        assert "embed=override_provider_mismatch rerank=override_provider_mismatch" in err
    finally:
        stub.close()


def test_a_key_that_cannot_be_obtained_fails_both_jobs_with_the_reason_and_no_call(child, tmp_path):
    stub = Stub()
    try:
        path = key_file(tmp_path, stub, mode=0o644)
        env = stub_models(tmp_path, stub.url, path, KEY_NAME)
        instance = child(extra_env=env)
        status = wait_state(instance, "vectors", "failed")
        assert status["vectors"]["reason"] == "key_file_unsafe"
        assert wait_state(instance, "reranker", "failed")["reranker"]["reason"] == "key_file_unsafe"
        assert instance.search("a b")["engines"]["vectors"] == "failed"
        assert stub.requests == []
        text = instance.stderr()
        assert "embed_key=key_file_unsafe" in text and "rerank_key=key_file_unsafe" in text and "PROVIDER_CALL" not in text
        assert "purpose=key" in text and stub.key not in text
        instance.stop()
    finally:
        stub.close()


def test_a_module_that_cannot_be_loaded_fails_both_jobs_before_any_probe(tmp_path, capsys):
    from kos_search.cli import configure_jobs
    from kos_search.models import Models, load_module
    from kos_search.store import Index

    broken = tmp_path / "model_config.py"
    broken.write_text("raise RuntimeError('invented')\n")
    partial = tmp_path / "partial.py"
    partial.write_text("def embed_job(environ):\n    return {}\n")
    assert load_module(tmp_path / "absent.py") is None and load_module(broken) is None and load_module(partial) is None
    for n, path in enumerate((tmp_path / "absent.py", broken, partial)):
        index = Index(tmp_path / f"i{n}").open()
        try:
            env = {"SEARCH_EMBEDDING_MODEL": "/invented/w"}      # even the override cannot be applied without the module
            vectors, reranker = configure_jobs(index, env, Models(env, path=path))
            vectors.start()                                     # the start events of a job failed by its description
            reranker.start()
            reranker.stop()
            vectors.stop()
            err = capsys.readouterr().err
            assert (vectors.state, vectors.reason) == ("failed", "model_config_unloadable")
            assert (reranker.state, reranker.reason) == ("failed", "model_config_unloadable")
            assert vectors.cloud is None and vectors.model is None
            assert "embed=model_config_unloadable rerank=model_config_unloadable" in err and "embed_key=-" in err
            assert len(re.findall(r"\[MODEL_FAILED\] operation_id=\S+ reason=model_config_unloadable purpose=config$", err, re.M)) == 1
            assert len(re.findall(r"\[RERANKER_FAILED\] operation_id=\S+ reason=model_config_unloadable purpose=config$", err, re.M)) == 1
            assert "PROVIDER_CALL" not in err and "MODEL_LOADING" not in err
            assert "models_config=absent" in err and "embed_origin=none" in err
        finally:
            index.close()


def test_the_real_serve_with_an_unloadable_module_answers_by_words_with_both_jobs_failed(tmp_path):
    """`kos-search serve` itself (no injected `Models`), with the module's path made unloadable in its own process."""
    import subprocess
    import sys
    import urllib.request

    from support import TOKEN

    code = ("import sys, pathlib\nimport kos_search.models as m\n"
            "m.module_path = lambda: pathlib.Path(sys.argv[1]) / 'absent.py'\n"
            "from kos_search.cli import main\nsys.exit(main(['serve', '--index', sys.argv[2], '--port', '0']))")
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "KOS_SEARCH_TOKEN": TOKEN, "PYTHONDONTWRITEBYTECODE": "1",
           "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "SEARCH_EMBEDDING_MODEL": "/invented/weights",
           "KOS_SEARCH_EXIT_WITH_HOST": "1"}
    process = subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(tmp_path / "idx")], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
    try:
        url = json.loads(process.stdout.readline())["url"]
        request = urllib.request.Request(url + "/v1/status", headers={"Authorization": f"Bearer {TOKEN}"})
        status = json.load(urllib.request.urlopen(request, timeout=30))
        assert status["vectors"] == {"state": "failed", "reason": "model_config_unloadable"}
        assert status["reranker"] == {"state": "failed", "reason": "model_config_unloadable"}
    finally:
        process.terminate()
        err = process.communicate(timeout=30)[1]
    assert len(re.findall(r"\[MODEL_FAILED\] operation_id=\S+ reason=model_config_unloadable purpose=config$", err, re.M)) == 1
    assert len(re.findall(r"\[RERANKER_FAILED\] operation_id=\S+ reason=model_config_unloadable purpose=config$", err, re.M)) == 1
    assert "PROVIDER_CALL" not in err and "MODEL_LOADING" not in err and "/invented/weights" not in err


def test_the_start_resolves_each_cloud_key_once_and_the_first_probe_uses_it_and_recovery_reads_again(tmp_path, capsys):
    from kos_search.cli import configure_jobs
    from kos_search.models import Models
    from kos_search.store import Index
    from test_providers import until

    stub = Stub()
    calls = []

    class Counting(Models):
        def resolve(self, answer):
            calls.append(answer["protocol"])
            return super().resolve(answer)

    index = Index(tmp_path / "idx").open()
    try:
        path = key_file(tmp_path, stub, mode=0o644)             # unsafe at the start: both jobs refuse at the first probe
        env = stub_models(tmp_path, stub.url, path, KEY_NAME)
        vectors, reranker = configure_jobs(index, env, Counting(env))
        assert sorted(calls) == ["embeddings", "rerank"]        # once each, for `JOBS_CONFIGURED`
        vectors.start()
        reranker.start()
        until(lambda: vectors.state == "failed" and reranker.state == "failed")
        assert vectors.reason == reranker.reason == "key_file_unsafe"
        assert len(calls) == 2                                  # the refusal at the first probe was the start's: no second read
        os.chmod(path, 0o600)
        for job in (vectors.cloud, reranker.job):                # the next probe is due now (it is about 60 s away)
            with job.cond:
                job.next_probe_at = 0.0
                job.cond.notify_all()
        until(lambda: vectors.state == "ready" and reranker.state == "ready", 15)   # the recovery read the key again
        assert len(calls) == 4
    finally:
        reranker.stop()
        vectors.stop()
        index.close()
        stub.close()


def test_a_child_with_only_cloud_jobs_never_imports_the_model_libraries():
    import subprocess
    import sys

    code = ("import sys, kos_search.cli, kos_search.models, kos_search.server, kos_search.rank, kos_search.embed, kos_search.rerank\n"
            "assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0
