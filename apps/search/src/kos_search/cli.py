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
    if kind == "not_run":               # a local rerank job without the rule that names `transcripts` (SPEC-106)
        return "not_configured", value
    return "failed", kind               # malformed_job, job_not_run


def configure_jobs(index, env, models=None) -> tuple:
    """Read the jobs from the models file, through `model_config.py`: (vector engine, reranker). Logs `JOBS_CONFIGURED` once,
    never a value of a secret, a path or a name. A module that cannot be loaded fails both jobs (`model_config_unloadable`)."""
    from kos_search.embed import VectorEngine, stay_offline
    from kos_search.jobs import CloudJob, Secret, parse_job
    from kos_search.models import UNLOADABLE, Models
    from kos_search.rerank import Reranker

    flags = stay_offline()
    models = models or Models(env)
    answers = {"embed": models.answer("embed"), "rerank": models.answer("rerank")}
    if models.loadable:
        (embed_kind, embed_job), (rerank_kind, rerank_job) = (parse_job(answers["embed"], "embeddings"),
                                                              parse_job(answers["rerank"], "rerank"))
    else:
        embed_kind, embed_job = rerank_kind, rerank_job = "failed", UNLOADABLE
    # Each cloud key is resolved once here: `JOBS_CONFIGURED` says its state and the job's first call uses that result; it is
    # read again only when the job is failed (the recovery), as SPEC-063 says.
    def keyed(job) -> bool:             # a cloud job, or a local rerank job on loopback (its key is optional)
        return kind_cloud(job) or (job is not None and not isinstance(job, str) and job.locality == "local" and job.protocol == "rerank")

    def resolved(name: str, job):
        secret, reason = models.resolve(answers[name])
        if secret is None and reason == "key_not_referenced" and job.locality == "local":
            return Secret(""), None      # a local provider may have no key: no header is sent
        return secret, reason

    keys = {name: resolved(name, job) for name, job in (("embed", embed_job if embed_kind == "configured" else None),
                                                       ("rerank", rerank_job if rerank_kind == "configured" else None))
            if keyed(job)}
    if embed_kind == "configured" and embed_job.locality == "cloud":
        vectors = VectorEngine(index, None, cloud=CloudJob("embed", embed_job, lambda: models.resolve(answers["embed"]),
                                                           first_key=keys["embed"]))
    elif embed_kind == "configured":
        vectors = VectorEngine(index, embed_job.weights, local_job=embed_job)
    else:
        vectors = VectorEngine(index, None, start_state=start_state(embed_kind, embed_job))
    if rerank_kind == "configured":
        reranker = Reranker(CloudJob("rerank", rerank_job, lambda: resolved("rerank", rerank_job), first_key=keys["rerank"]))
    else:
        reranker = Reranker(start_state=start_state(rerank_kind, rerank_job))
    embed = embed_job if embed_kind == "configured" else None
    rerank = rerank_job if rerank_kind == "configured" else None

    def word(kind: str, value) -> str:
        """The spec's words: `configured`, `not_configured`, `refused` (any other refusal), `malformed_job`, `job_not_run`,
        `override_provider_mismatch`, `model_config_unloadable`."""
        if kind == "refused":
            return value if value == "override_provider_mismatch" else "not_configured" if value == "model_not_configured" else "refused"
        if kind == "failed":
            return value
        if kind == "not_run":
            return "not_configured"
        return kind

    def origin(job, answer) -> str:
        if job is None:
            return "none"
        value = answer.get("origin") if isinstance(answer, dict) else None
        return value if value in ("file", "env") else "-"

    def key_word(name: str) -> str:
        if name not in keys:
            return "-"
        secret, reason = keys[name]
        return "found" if secret is not None else reason or "key_missing"

    log.event(9, "jobs", "JOBS_CONFIGURED", operation_id=log.new_operation_id(),
              models_config="given" if models.given else "absent", embed=word(embed_kind, embed_job),
              rerank=word(rerank_kind, rerank_job), embed_origin=origin(embed, answers["embed"]),
              rerank_origin=origin(rerank, answers["rerank"]),
              embed_provider=embed.provider if embed else "-", embed_model=embed.model or "-" if embed else "-",
              embed_locality=embed.locality if embed else "-",
              rerank_provider=rerank.provider if rerank else "-", rerank_model=rerank.model if rerank else "-",
              rerank_locality=rerank.locality if rerank else "-",
              embed_key=key_word("embed"), rerank_key=key_word("rerank"), offline_flags=flags)
    return vectors, reranker


def kind_cloud(job) -> bool:
    return job is not None and not isinstance(job, str) and job.locality == "cloud"


def prepare(directory: Path, publisher_id: str | None = None, keep_publisher: bool = False) -> int:
    """Opens the index for the pipeline's stream `publisher_id` (None: the pipeline has none). `keep_publisher` is for a pipeline whose ID
    could not be read: the store's own ID stays, nothing is emptied for it (SPEC-324, C3a)."""
    from kos_search.store import KEEP_PUBLISHER, Index, IndexBusy

    operation = log.new_operation_id()
    try:
        index = Index(directory).open(publisher_id=KEEP_PUBLISHER if keep_publisher else publisher_id)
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
    vectors.check_upstream(operation)        # SPEC-120: record the upstream before any probe can store a vector, and say what is off
    from kos_search.answer import Answerer
    from kos_search.models import Models

    from kos_search.graph import GraphReader

    answerer = Answerer.configure(Models(os.environ), index.directory, graph=GraphReader.from_environment(os.environ),
                                  reranker=reranker)
    service = Service(index, vectors, token, reranker, answerer)
    server = make_server(service, port)
    host_port = server.server_address[1]

    def stop(*_args) -> None:
        service.stopping = True
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if os.environ.get("KOS_SEARCH_EXIT_WITH_HOST") == "1":
        # The host keeps a pipe on this stdin and never writes to it: its end means the host is gone, the same request to
        # stop as SIGTERM. Without the variable nothing is read, so a run from a terminal is not affected.
        def watch_host() -> None:
            # The descriptor, not `sys.stdin.buffer`: a read of the buffered stream holds its lock while it blocks, and at
            # any exit while the host's pipe is open the close of stdin at interpreter shutdown cannot take that lock, so
            # Python aborts with status 134 (T-153).
            try:
                descriptor = sys.stdin.fileno()
                while os.read(descriptor, 4096):
                    pass
            except (OSError, ValueError, AttributeError):
                pass
            log.event(9, "serve", "HOST_GONE", operation_id=operation)
            stop()

        threading.Thread(target=watch_host, name="host-watch", daemon=True).start()
    counts = index.counts(False)
    sys.stdout.write(json.dumps({"ready": True, "url": f"http://127.0.0.1:{host_port}", "pid": os.getpid(),
                                 "contract": "kos-search/1"}, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    log.event(8, "serve", "SERVICE_READY", operation_id=operation, port=host_port, index_notes=counts["notes"],
              index_units=counts["units"], index_version=INDEX_VERSION, cut_version=CUT_VERSION)
    vectors.start()
    reranker.start()
    answerer.start()
    answerer.graph.start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        answerer.stop()
        reranker.stop()
        vectors.stop()
        index.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kos-search")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities")
    for name in ("prepare", "serve"):
        command = commands.add_parser(name)
        command.add_argument("--index", required=True, type=Path)
        if name == "serve":
            command.add_argument("--port", type=int, default=0)
        else:
            command.add_argument("--publisher-id")
            command.add_argument("--keep-publisher", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "capabilities":
        from kos_search.server import capabilities

        print(json.dumps(capabilities(), separators=(",", ":")))
        return 0
    if args.command == "prepare":
        from kos_search.server import PUBLISHER_ID

        if args.publisher_id is not None and not PUBLISHER_ID.fullmatch(args.publisher_id):
            parser.error("invalid publisher identity")
        if args.keep_publisher and args.publisher_id is not None:
            parser.error("--keep-publisher and --publisher-id exclude each other")
        return prepare(args.index, args.publisher_id, args.keep_publisher)
    return serve(args.index, args.port)


if __name__ == "__main__":
    sys.exit(main())
