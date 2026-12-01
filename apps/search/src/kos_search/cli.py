"""`kos-search prepare` and `kos-search serve` (docs/child-interface.md)."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import threading
from pathlib import Path

from kos_search import log

TOKEN = re.compile(r"[\x21-\x7e]{32,256}")


def start_state(kind: str, value) -> tuple[str, str | None]:
    """The state a job has before any call when its description alone decides: only `model_not_configured` (or no description)
    is `not_configured`; every other refusal, a malformed description, a job not run and an override mismatch is `failed`."""
    if kind == "not_configured":
        return "not_configured", None
    if kind == "refused":
        return ("not_configured", value) if value == "model_not_configured" else ("failed", value)
    if kind == "failed":
        return "failed", value
    return "failed", kind               # malformed_job, job_not_run


def configure_jobs(index, env) -> tuple:
    """Read the jobs from the environment: (vector engine, reranker). Logs `JOBS_CONFIGURED` once, never a value of a secret."""
    from kos_search.embed import VectorEngine, stay_offline
    from kos_search.jobs import CloudJob, describe, read_key
    from kos_search.rerank import Reranker

    flags = stay_offline()
    key_file, key_name = env.get("SEARCH_KEY_FILE") or None, env.get("SEARCH_KEY_NAME") or None
    (embed_kind, embed_job), (rerank_kind, rerank_job) = describe(env)
    if embed_kind == "configured" and embed_job.locality == "cloud":
        vectors = VectorEngine(index, None, cloud=CloudJob("embed", embed_job, key_file, key_name))
    elif embed_kind == "configured":
        vectors = VectorEngine(index, embed_job.weights, local_job=embed_job)
    else:
        vectors = VectorEngine(index, None, start_state=start_state(embed_kind, embed_job))
    if rerank_kind == "configured":
        reranker = Reranker(CloudJob("rerank", rerank_job, key_file, key_name))
    else:
        reranker = Reranker(start_state=start_state(rerank_kind, rerank_job))
    embed = embed_job if embed_kind == "configured" else None
    rerank = rerank_job if rerank_kind == "configured" else None
    readable = reason = "-"
    if any(kind_cloud(j) for j in (embed, rerank)):
        key, why = read_key(key_file, key_name)
        readable, reason = key is not None, why or "-"

    def word(kind: str, value) -> str:
        """The spec's words: `configured`, `not_configured`, `refused` (any other refusal), `malformed_job`, `job_not_run`,
        `override_provider_mismatch`."""
        if kind == "refused":
            return "not_configured" if value == "model_not_configured" else "refused"
        if kind == "failed":
            return value if value == "override_provider_mismatch" else "failed"
        return kind

    log.event(9, "jobs", "JOBS_CONFIGURED", operation_id=log.new_operation_id(), embed=word(embed_kind, embed_job),
              rerank=word(rerank_kind, rerank_job),
              embed_provider=embed.provider if embed else "-", embed_model=embed.model or "-" if embed else "-",
              embed_locality=embed.locality if embed else "-",
              rerank_provider=rerank.provider if rerank else "-", rerank_model=rerank.model if rerank else "-",
              rerank_locality=rerank.locality if rerank else "-",
              key_file="named" if key_file else "absent", key_name="named" if key_name else "absent",
              key_readable=readable, key_reason=reason, offline_flags=flags)
    return vectors, reranker


def kind_cloud(job) -> bool:
    return job is not None and not isinstance(job, str) and job.locality == "cloud"


def prepare(directory: Path) -> int:
    from kos_search.store import Index, IndexBusy

    operation = log.new_operation_id()
    try:
        index = Index(directory).open()
    except IndexBusy:
        log.event(10, "prepare", "INDEX_BUSY", operation_id=operation)
        return 3
    except Exception as error:
        log.event(10, "prepare", "PREPARE_FAILED", operation_id=operation, error_class=type(error).__name__)
        return 5
    try:
        fields = {"action": index.action}
        if index.reason:
            fields["reason"] = index.reason
        log.event(8, "prepare", "INDEX_PREPARED", operation_id=operation, **fields)
    finally:
        index.close()
    return 0


def serve(directory: Path, port: int) -> int:
    token = os.environ.get("KOS_SEARCH_TOKEN", "")
    if not TOKEN.fullmatch(token):
        log.event(10, "serve", "TOKEN_MISSING", operation_id=log.new_operation_id())
        return 2
    from kos_search.server import Service, make_server
    from kos_search.store import CUT_VERSION, INDEX_VERSION, Index, IndexBusy

    operation = log.new_operation_id()
    try:
        index = Index(directory).open()
    except IndexBusy:
        log.event(10, "serve", "INDEX_BUSY", operation_id=operation)
        return 3
    except Exception as error:
        log.event(10, "serve", "SERVE_FAILED", operation_id=operation, error_class=type(error).__name__)
        return 5
    if index.action == "emptied":
        log.event(8, "serve", "INDEX_PREPARED", operation_id=operation, action="emptied", reason=index.reason)
    vectors, reranker = configure_jobs(index, os.environ)
    service = Service(index, vectors, token, reranker)
    server = make_server(service, port)
    host_port = server.server_address[1]

    def stop(*_args) -> None:
        service.stopping = True
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    counts = index.counts(False)
    sys.stdout.write(json.dumps({"ready": True, "url": f"http://127.0.0.1:{host_port}", "pid": os.getpid(),
                                 "contract": "kos-search/1"}, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    log.event(8, "serve", "SERVICE_READY", operation_id=operation, port=host_port, index_notes=counts["notes"],
              index_units=counts["units"], index_version=INDEX_VERSION, cut_version=CUT_VERSION)
    vectors.start()
    reranker.start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        reranker.stop()
        vectors.stop()
        index.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kos-search")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--index", required=True, type=Path)
        if name == "serve":
            command.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare(args.index)
    return serve(args.index, args.port)


if __name__ == "__main__":
    sys.exit(main())
