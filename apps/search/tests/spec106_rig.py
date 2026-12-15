"""A models file and a running answerer for the tests of SPEC-106: the router, the selection and the answer on one stub provider.

Invented hosts, keys and models only. The stub is declared a cloud forwarding proxy of an invented HTTPS provider (a cloud job)
or a `local` provider on loopback (a model on this Mac), per job.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from kos_search.answer import Answerer
from kos_search.cli import configure_jobs
from kos_search.graph import GraphReader
from kos_search.jobs import Timing
from kos_search.models import Models
from test_providers import FAST, KEY_NAME

FLASH = "deepseek/deepseek-v4.1-flash"
RERANKER = "qwen/qwen3-reranker-8b"
TIMING = dict(FAST, answer_hedge=0.3, answer_deadline=1.0, check_hedge=0.3, check_deadline=0.6, route_deadline=0.6,
              select_deadline=0.6)


def models_file(directory: Path, stub, *, answer: str = "cloud", router: str | None = None, rerank: str | None = None,
                router_request: dict | None = None, rerank_rule: bool = False, layer: str = "synthetic", session: bool = False,
                caps: dict | None = None, router_rule: bool = True, name: str = "models.toml") -> dict:
    """`answer`, `router`, `rerank`: `cloud` (the stub as a forwarding proxy), `local` (loopback, no key) or None. `rerank_rule`:
    a local rerank's rule that names `transcripts`."""
    key = directory / "keys.env"
    key.write_text(f'{KEY_NAME}="{stub.key}"\n')
    key.chmod(0o600)

    def value(item) -> str:
        if isinstance(item, dict):
            return "{ " + ", ".join(f"{k} = {value(v)}" for k, v in item.items()) + " }"
        if isinstance(item, list):
            return "[" + ", ".join(value(v) for v in item) + "]"
        return "true" if item is True else "false" if item is False else json.dumps(item)

    lines = ["version = 1", "[instance]", f'layer = "{layer}"']
    cloud = "cloud" in (answer, router, rerank)
    if cloud:
        lines += ["[providers.upstream]", 'protocol = ["chat-completions", "embeddings", "rerank"]', 'locality = "cloud"',
                  'base_url = "https://upstream.invalid/api/v1"',
                  "[providers.openrouter]", 'protocol = ["chat-completions", "embeddings", "rerank"]', 'locality = "cloud"',
                  f"base_url = {json.dumps(stub.url)}", 'forwards_to = "upstream"',
                  f"key = {{ file = {json.dumps(str(key))}, var = {json.dumps(KEY_NAME)} }}"]
        if session:
            lines.append('session_header = "x-session"')
    if "local" in (answer, router):
        lines += ["[providers.mac_chat]", 'protocol = "chat-completions"', 'locality = "local"', f"base_url = {json.dumps(stub.url)}"]
    if rerank == "local":
        lines += ["[providers.mac_rerank]", 'protocol = "rerank"', 'locality = "local"', f"base_url = {json.dumps(stub.url)}"]

    def job(job_name, where, model, request=None, extra=()):
        provider = "openrouter" if where == "cloud" else "mac_chat"
        out = [f"[jobs.{job_name}]", f'use = [{json.dumps(provider + ":" + model)}]', *extra]
        if request:
            out += [f"[jobs.{job_name}.request]", *[f"{k} = {value(v)}" for k, v in request.items()]]
        return out

    if answer:
        lines += job("answer", answer, FLASH, None, [f"{k} = {value(v)}" for k, v in (caps or {}).items()])
    if router:
        lines += job("route_question", router, FLASH, router_request)
    if rerank == "cloud":
        lines += ["[jobs.rerank]", f'use = ["openrouter:{RERANKER}"]']
    elif rerank == "local":
        lines += ["[jobs.rerank]", f'use = ["mac_rerank:{RERANKER}"]']
    if cloud:
        models = [m for m, where in ((FLASH, answer), (FLASH, router), (RERANKER, rerank)) if where == "cloud"]
        lines += ["[[egress]]", 'to = "upstream"', f'layers = ["{layer}"]', 'material = ["text", "transcripts", "queries"]',
                  f"models = {value(sorted(set(models)))}", 'sources = "all"']
    if rerank == "local" and rerank_rule:
        lines += ["[[egress]]", 'to = "mac_rerank"', f'layers = ["{layer}"]', 'material = ["transcripts"]', 'sources = "all"']
    path = directory / name
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}


def build(tmp_path, index, stub, *, graph=None, timing=None, wait=True, **options):
    """(answerer, reranker) from a models file; the jobs started (the reranker probed and waited for when it is configured)."""
    (tmp_path / "state").mkdir(exist_ok=True)
    env = models_file(tmp_path, stub, **options)
    models = Models(env)
    _vectors, reranker = configure_jobs(index, env, models)
    answerer = Answerer.configure(models, tmp_path / "state", timing=Timing(**(timing or TIMING)),
                                  graph=GraphReader(str(graph)) if graph else None, reranker=reranker)
    answerer.start()
    reranker.start()
    if wait and reranker.job is not None:
        reranker.job.wait_ready(5)
    return answerer, reranker, env


def close(answerer, reranker) -> None:
    answerer.stop()
    reranker.stop()
