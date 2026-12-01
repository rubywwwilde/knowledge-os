"""The running child with jobs in its environment (the stub provider; the real timing constants)."""

from __future__ import annotations

import json
import os
import time

from stub import Stub
from support import content_id, plain_note
from test_providers import KEY_NAME, job_text


def key_file(tmp_path, stub):
    path = tmp_path / "child-keys.env"
    path.write_text(f"OTHER=first-line-is-not-the-key\n{KEY_NAME}=\"{stub.key}\"\n")
    os.chmod(path, 0o600)
    return str(path)


def wait_state(instance, field, state, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        status = instance.call("GET", "/v1/status")[1]
        if status[field]["state"] == state:
            return status
        time.sleep(0.1)
    raise AssertionError(status)


def test_the_child_probes_both_jobs_after_ready_fills_and_answers_with_the_reranker(child, tmp_path):
    stub = Stub()
    try:
        env = {"SEARCH_EMBED_JOB": job_text("embed", stub), "SEARCH_RERANK_JOB": job_text("rerank", stub),
               "SEARCH_KEY_FILE": key_file(tmp_path, stub), "SEARCH_KEY_NAME": KEY_NAME}
        instance = child(extra_env=env)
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
        jobs = next(line for line in text.splitlines() if "JOBS_CONFIGURED" in line)
        for part in ("embed=configured", "rerank=configured", "embed_locality=cloud", "key_file=named", "key_name=named",
                     "key_readable=true", "key_reason=-"):
            assert part in jobs, part
        assert text.index("SERVICE_READY") < text.index("MODEL_READY")
        for secret in (stub.key, "first-line-is-not-the-key", str(tmp_path), KEY_NAME, "lantern harbour"):
            assert secret not in text, secret
        assert all(r["auth_ok"] for r in stub.requests)
    finally:
        stub.close()


def status_of(instance):
    return instance.call("GET", "/v1/status")[1]


def test_only_model_not_configured_or_no_description_is_not_configured_and_each_logs_its_event(child, tmp_path):
    for n, (embed, rerank) in enumerate(((None, None), ('{"refused":"model_not_configured"}', '{"refused":"model_not_configured"}'))):
        env = {k: v for k, v in (("SEARCH_EMBED_JOB", embed), ("SEARCH_RERANK_JOB", rerank)) if v}
        instance = child(extra_env=env)
        status = status_of(instance)
        reason = {"reason": "model_not_configured"} if embed else {}
        assert status["vectors"] == {"state": "not_configured", **reason} and status["reranker"] == {"state": "not_configured", **reason}
        assert instance.search("x y")["engines"]["vectors"] == "not_configured"
        instance.stop()
        err = instance.stderr()
        assert err.count("MODEL_NOT_CONFIGURED") == 1 and err.count("RERANKER_NOT_CONFIGURED") == 1
        assert "PROVIDER_CALL" not in err and "MODEL_LOADING" not in err
        (tmp_path / "search").rename(tmp_path / f"s-nc{n}")


def test_every_other_refusal_a_malformed_description_and_a_job_not_run_are_failed_with_purpose_config(child, tmp_path):
    local_rerank = json.dumps({"provider": "r", "protocol": "sentence-transformers", "weights": "/invented/r", "locality": "local",
                               "origin": "file"})
    cases = (('{"refused":"layer_not_synthetic"}', "layer_not_synthetic", "refused"), ('{"provider":"openrouter"}', "malformed_job", "malformed_job"),
             ('not json', "malformed_job", "malformed_job"))
    for n, (text, reason, word) in enumerate(cases):
        # the override beside a refusal or a malformed description is ignored: it never brings in the local model
        instance = child(extra_env={"SEARCH_EMBED_JOB": text, "SEARCH_RERANK_JOB": text, "SEARCH_EMBEDDING_MODEL": str(tmp_path / "missing-weights")})
        status = status_of(instance)
        assert status["vectors"] == {"state": "failed", "reason": reason} and status["reranker"] == {"state": "failed", "reason": reason}
        assert instance.search("x y")["engines"]["vectors"] == "failed"
        instance.stop()
        err = instance.stderr()
        assert err.count("MODEL_FAILED") == 1 and err.count("RERANKER_FAILED") == 1 and err.count("purpose=config") == 2
        assert f"embed={word} " in err and f"rerank={word} " in err
        assert "MODEL_LOADING" not in err and "PROVIDER_CALL" not in err and "NOT_CONFIGURED" not in err and "missing-weights" not in err
        (tmp_path / "search").rename(tmp_path / f"s-{n}")
    instance = child(extra_env={"SEARCH_RERANK_JOB": local_rerank})              # a local reranker: valid, not run
    assert status_of(instance)["reranker"] == {"state": "failed", "reason": "job_not_run"}
    instance.stop()
    assert instance.stderr().count("RERANKER_FAILED") == 1


def test_a_job_failed_by_its_description_stays_failed_without_a_probe(child, tmp_path):
    stub = Stub()
    try:
        http_local = json.dumps({"provider": "mac", "protocol": "embeddings", "base_url": stub.url, "model": "m", "request": None,
                                 "locality": "local", "origin": "file"})
        instance = child(extra_env={"SEARCH_EMBED_JOB": http_local, "SEARCH_KEY_FILE": key_file(tmp_path, stub), "SEARCH_KEY_NAME": KEY_NAME})
        time.sleep(1.5)
        assert status_of(instance)["vectors"] == {"state": "failed", "reason": "job_not_run"} and stub.requests == []
        instance.stop()
        assert instance.stderr().count("MODEL_FAILED") == 1
    finally:
        stub.close()


def test_the_override_beside_an_http_job_fails_both_jobs_and_calls_nothing(child, tmp_path):
    stub = Stub()
    try:
        env = {"SEARCH_EMBED_JOB": job_text("embed", stub), "SEARCH_RERANK_JOB": job_text("rerank", stub),
               "SEARCH_KEY_FILE": key_file(tmp_path, stub), "SEARCH_KEY_NAME": KEY_NAME, "SEARCH_EMBEDDING_MODEL": str(tmp_path / "weights")}
        instance = child(extra_env=env)
        status = status_of(instance)
        for part in ("vectors", "reranker"):
            assert status[part] == {"state": "failed", "reason": "override_provider_mismatch"}
        time.sleep(1.0)
        instance.stop()
        err = instance.stderr()
        assert stub.requests == [] and "MODEL_LOADING" not in err and err.count("purpose=config") == 2
    finally:
        stub.close()


def test_a_local_job_with_a_relative_or_unreadable_weights_path_is_model_unreadable(child, tmp_path):
    (tmp_path / "rel").mkdir()
    for n, weights in enumerate(("rel", str(tmp_path / "absent"))):
        local = {"provider": "mac_embed", "protocol": "sentence-transformers", "weights": weights, "locality": "local", "origin": "file"}
        instance = child(extra_env={"SEARCH_EMBED_JOB": json.dumps(local)})
        cid = content_id(f"w{n}")
        instance.put_note(cid, plain_note("text", "# A\n\nThe quay crane lifts containers.\n"))
        status = instance.wait_vectors(30)["vectors"]
        assert (status["state"], status["reason"], status["locality"], status["provider"]) == ("failed", "model_unreadable", "local", "mac_embed")
        assert instance.search("quay crane")["notes"][0]["contentId"] == cid
        instance.stop()
        err = instance.stderr()
        assert err.count("MODEL_FAILED") == 1 and weights not in err
        (tmp_path / "search").rename(tmp_path / f"s-{n}")


def test_the_override_beside_a_local_job_replaces_its_weights(child, tmp_path):
    local = {"provider": "mac_embed", "protocol": "sentence-transformers", "weights": "/invented/never-used", "locality": "local",
             "origin": "file"}
    instance = child(extra_env={"SEARCH_EMBED_JOB": json.dumps(local), "SEARCH_EMBEDDING_MODEL": str(tmp_path / "absent")})
    status = instance.wait_vectors(30)["vectors"]
    assert status["reason"] == "model_unreadable"
    instance.stop()
    err = instance.stderr()
    assert "never-used" not in err and "MODEL_LOADING" in err


def test_an_unreadable_key_fails_both_jobs_with_the_reason_and_no_call(child, tmp_path):
    stub = Stub()
    try:
        path = tmp_path / "loose.env"
        path.write_text(f"{KEY_NAME}={stub.key}\n")
        os.chmod(path, 0o644)
        instance = child(extra_env={"SEARCH_EMBED_JOB": job_text("embed", stub), "SEARCH_RERANK_JOB": job_text("rerank", stub),
                                    "SEARCH_KEY_FILE": str(path), "SEARCH_KEY_NAME": KEY_NAME})
        status = wait_state(instance, "vectors", "failed")
        assert status["vectors"]["reason"] == "key_file_unsafe" and wait_state(instance, "reranker", "failed")["reranker"]["reason"] == "key_file_unsafe"
        assert instance.search("a b")["engines"]["vectors"] == "failed"
        instance.stop()
        text = instance.stderr()
        assert "key_readable=false" in text and "key_reason=key_file_unsafe" in text and "PROVIDER_CALL" not in text
        assert stub.requests == [] and stub.key not in text
    finally:
        stub.close()


def test_a_child_with_only_cloud_jobs_never_imports_the_model_libraries():
    import subprocess
    import sys

    code = ("import sys, kos_search.cli, kos_search.server, kos_search.rank, kos_search.embed, kos_search.rerank\n"
            "assert 'torch' not in sys.modules and 'sentence_transformers' not in sys.modules")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0
