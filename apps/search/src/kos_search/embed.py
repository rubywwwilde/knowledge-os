"""The vector engine: bge-m3 through sentence-transformers, in this process, from a local folder only.

The model is loaded after the child has said it is ready. Vectors are filled in batches sized by their characters to take
about half a second, and the filler steps aside while a query waits, so a query waits for the model at most about one batch. The path of the weights is read from `SEARCH_EMBEDDING_MODEL`, never logged or stored.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from kos_search import log, trace
from kos_search.jobs import INSTRUCTION, CloudJob, Job, embeddings_validator, format_cost, job_upstream
from kos_search.store import Index

BATCH = 8            # the most documents encoded at once
BATCH_SECONDS = 0.5  # a batch is sized by its characters to take about this long: a query waits for the model about this
DEPTH = 50
MAX_SEQUENCE = 2048
POLL_SECONDS = 1.0
CLOUD_BATCH = 16      # documents a request
CLOUD_INFLIGHT = 4    # requests in flight
REJECTED_LIMIT = 6    # one batch refused as a bad answer this many times in a row (each refusal fails the job; the batch is retried after each recovery)


@dataclass
class QueryVector:
    """What a query's embedding gave: a vector, or the status the answer states instead (`timed_out`, `unavailable`, ...)."""
    vector: np.ndarray | None = None
    status: str | None = None
    embed_ms: int = 0
    requests: int = 0
    costs: list[float] = field(default_factory=list)


def stack_blobs(blobs: list[bytes]) -> np.ndarray:
    """Stored float32 vectors as one matrix; vectors of different widths are an error, never a silent misalignment."""
    if len({len(blob) for blob in blobs}) != 1:
        raise ValueError("width")
    return np.frombuffer(b"".join(blobs), dtype=np.float32).reshape(len(blobs), -1)


def cloud_model_id(job: Job) -> str:
    return f"cloud:{job.provider}:{job.host}:{job.model}"


def stay_offline() -> str:
    """Set the offline flags a missing one needs, before any model library is imported. Returns `given` or `set_by_child`."""
    given = True
    for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY"):
        if os.environ.get(name) != "1":
            os.environ[name] = "1"
            given = False
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    return "given" if given else "set_by_child"


def model_identity(folder: Path) -> str:
    """The first 16 hex digits of the SHA-256 of `config.json`, `modules.json` and the names and sizes of the weight files."""
    digest = hashlib.sha256()
    for name in ("config.json", "modules.json"):
        digest.update(hashlib.sha256((folder / name).read_bytes()).digest())
    weights = sorted((path.name, path.stat().st_size) for path in folder.iterdir()
                     if path.is_file() and path.suffix in (".safetensors", ".bin"))
    for name, size in weights:
        digest.update(f"{name}\0{size}\n".encode())
    return digest.hexdigest()[:16]


RETRY_DELAYS = (60, 300, 900)      # a local model that failed is tried again after 1 minute, 5 minutes, then every 15 (SPEC-327 B4)


class VectorEngine:
    def __init__(self, index: Index, model_path: str | None, cloud: CloudJob | None = None, local_job: Job | None = None,
                 start_state: tuple[str, str | None] | None = None) -> None:
        """`model_path`: the local provider's weights. `cloud`: a cloud embed job. `local_job`: the description of a local job.
        `start_state`: (state, reason) of an embed job that is absent, refused, malformed or failed before any call."""
        self.index = index
        self.model_path = model_path
        self.cloud = cloud
        self.local_job = local_job
        self._state = "not_configured" if not model_path else "loading"
        self._reason: str | None = None
        if start_state:
            self._state, self._reason = start_state
        self.model_id: str | None = None
        self.dims: int | None = None
        self.device: str | None = None
        self.model = None
        self.model_lock = threading.Lock()
        self.queries_waiting = 0               # queries that want the model; the filler lets them go first
        self.queries_lock = threading.Lock()
        self.queries_done = threading.Condition(self.queries_lock)
        self.seconds_per_char: float | None = None   # learnt while filling; sizes the batches
        self.wake = threading.Event()
        self.retry = threading.Event()
        self.stopping = threading.Event()
        self.adopt_lock = threading.Lock()
        self.cache_lock = threading.Lock()
        self.cache_generation = -1
        self.docs = np.zeros(0, dtype=np.int64)
        self.nids = np.zeros(0, dtype=np.int64)
        self.matrix = np.zeros((0, 0), dtype=np.float32)
        self.cache_count = 0
        self.thread: threading.Thread | None = None
        self.attempt_reset = False                # set when a load succeeded: the next failure starts the delays over
        self.filler_stopped = threading.Event()   # set when the cloud filler has ended, however it ended
        self.upstream_word, self.unpinned_why = job_upstream(cloud.job) if cloud else ("unpinned", None)
        self.upstream_check: str | None = None    # SPEC-120: `pinned`, `unpinned` or `mismatch`; None for a local job or before the start check
        self.index_upstream: str | None = None    # the index's recorded upstream word, `unknown` when absent

    @property
    def state(self) -> str:
        return self.cloud.state if self.cloud else self._state

    @state.setter
    def state(self, value: str) -> None:
        self._state = value

    @property
    def reason(self) -> str | None:
        return self.cloud.reason if self.cloud else self._reason

    @reason.setter
    def reason(self, value: str | None) -> None:
        self._reason = value

    @property
    def pending_counts(self) -> bool:
        """Whether documents without a vector are counted as pending (the job may still fill them)."""
        return self.state in ("loading", "ready", "unavailable")

    # -- lifecycle ---------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self.cloud:
            self._start_cloud()
            return
        if self._state == "failed" and not self.model_path:       # failed by its description: no probe, no load, until a restart
            log.event(10, "model_state", "MODEL_FAILED", operation_id=log.new_operation_id(), reason=self._reason, purpose="config")
            return
        if not self.model_path:
            fields = {"reason": self._reason} if self._reason else {}
            log.event(8, "model_state", "MODEL_NOT_CONFIGURED", operation_id=log.new_operation_id(), **fields)
            return
        self.thread = threading.Thread(target=self._supervise, name="vectors", daemon=True)
        self.thread.start()

    def _supervise(self) -> None:
        """The thread stays: after a failure of the folder, the load or the filling it waits (the delays above, or `retry_now`) and
        reads the folder again before loading anything. A success starts the delays over."""
        attempt = 0
        while not self.stopping.is_set():
            self._run()
            if self.stopping.is_set():
                return
            delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
            attempt += 1
            log.event(8, "model_load", "MODEL_RETRY_SCHEDULED", operation_id=log.new_operation_id(), reason=self._reason or "-",
                      delay_seconds=int(delay))
            self.retry.clear()
            self.retry.wait(delay)          # only "Retry now" and the stop end it early: new notes do not
            if self.attempt_reset:
                attempt, self.attempt_reset = 0, False

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()
        self.retry.set()
        if self.cloud:
            self.cloud.shutdown()
        if self.thread:
            self.thread.join(timeout=10)

    def retry_now(self) -> bool:
        """The vector job's next probe is now (SPEC-324, A5): the filler goes on at once with what is pending."""
        changed = self.cloud.probe_now() if self.cloud else False
        self.wake.set()
        self.retry.set()
        return changed

    def status(self) -> dict:
        if self.cloud:
            out = self.cloud.status()
            if self.upstream_check:
                out.update(upstream=self.upstream_word, index_upstream=self.index_upstream,
                           upstream_check=self.upstream_check)
            return out
        out: dict = {"state": self.state}
        if self.reason:
            out["reason"] = self.reason
        if self.local_job is not None or self.model_path:
            out["provider"], out["locality"] = (self.local_job.provider if self.local_job is not None else "local"), "local"
        if self.model_id:
            out["model_id"] = self.model_id
        if self.dims:
            out["dims"] = self.dims
        if self.device:
            out["device"] = self.device
        return out

    def _run(self) -> None:
        operation = log.new_operation_id()
        folder = Path(self.model_path)
        log.event(8, "model_load", "MODEL_LOADING", operation_id=operation)
        started = time.monotonic()
        try:
            if not folder.is_absolute():
                raise ValueError("weights")
            identity = model_identity(folder)
        except (OSError, ValueError) as error:
            self._fail(operation, "model_unreadable", error)
            return
        try:
            from sentence_transformers import SentenceTransformer
            import torch

            device = "mps" if torch.backends.mps.is_available() else "cpu"
            try:
                model = SentenceTransformer(str(folder), device=device)
            except Exception:
                if device == "cpu":
                    raise
                device = "cpu"
                model = SentenceTransformer(str(folder), device=device)
            model.max_seq_length = MAX_SEQUENCE
            dims = int(model.get_sentence_embedding_dimension())
            warm = model.encode_query(["warm"], normalize_embeddings=True, show_progress_bar=False) \
                if hasattr(model, "encode_query") else model.encode(["warm"], normalize_embeddings=True)
            if len(warm[0]) != dims:
                raise ValueError("dimension")
        except Exception as error:
            self._fail(operation, "model_load_failed", error)
            return
        if self.index.meta("model_id") != identity or self.index.meta("dims") != str(dims):
            self.index.adopt_model(identity, dims)      # the name, the width and the emptying in one transaction
        self.model, self.model_id, self.dims, self.device = model, identity, dims, device
        self.state, self.reason, self.attempt_reset = "ready", None, True
        log.event(9, "model_load", "MODEL_READY", operation_id=operation,
                  provider=self.local_job.provider if self.local_job is not None else "local", locality="local",
                  model_id=identity, dims=dims, device=device, load_ms=int((time.monotonic() - started) * 1000))
        self._fill()

    def _fail(self, operation: str, reason: str, error: BaseException) -> None:
        self.state, self.reason = "failed", reason
        log.event(10, "model_load", "MODEL_FAILED", operation_id=operation, reason=reason, error_class=type(error).__name__)

    # -- filling -----------------------------------------------------------------------------------------------

    def _fill(self) -> None:
        while not self.stopping.is_set():
            generation, pending = self.index.pending_vector_batch(BATCH)
            batch = self._sized(pending)
            if not batch:
                self.wake.wait(POLL_SECONDS)
                self.wake.clear()
                continue
            operation = log.new_operation_id()
            started = time.monotonic()
            filled = 0
            reported = started
            while batch and not self.stopping.is_set():
                try:
                    self._yield_to_queries()
                    with self.model_lock:
                        encoding = time.monotonic()
                        vectors = self._encode_documents([text for _, text in batch])
                        self._learn(batch, time.monotonic() - encoding)
                    filled += self.index.store_vectors([(doc, np.asarray(vector, dtype=np.float32).tobytes())
                                                        for (doc, _), vector in zip(batch, vectors)], generation=generation)
                except Exception as error:
                    self.state, self.reason = "failed", "model_load_failed"
                    log.event(10, "fill_vectors", "MODEL_FAILED", operation_id=operation, reason="model_load_failed",
                              error_class=type(error).__name__)
                    return
                now = time.monotonic()
                if now - reported >= 10:
                    reported = now
                    self._report(operation, filled, started)
                generation, pending = self.index.pending_vector_batch(BATCH)
                batch = self._sized(pending)
            self._report(operation, filled, started)

    def _yield_to_queries(self) -> None:
        """Wait while a query wants the model (bounded, so a stream of queries cannot stop the filling)."""
        with self.queries_lock:
            if self.queries_waiting:
                self.queries_done.wait_for(lambda: self.queries_waiting == 0 or self.stopping.is_set(), timeout=BATCH_SECONDS * 4)

    def _sized(self, pending: list[tuple[int, str]]) -> list[tuple[int, str]]:
        """The first pending documents whose text is expected to encode in about BATCH_SECONDS (at least one): a batch is
        sized by its characters, since a long unit takes many times longer than a short card."""
        if self.seconds_per_char is None:
            return pending[:1]          # the first batch measures the rate
        batch: list[tuple[int, str]] = []
        chars = 0
        for item in pending:
            chars += len(item[1])
            if batch and chars * self.seconds_per_char > BATCH_SECONDS:
                break
            batch.append(item)
        return batch

    def _learn(self, batch: list[tuple[int, str]], seconds: float) -> None:
        """Keep a running estimate of the encoding time per character (a batch costs a little even when empty)."""
        rate = seconds / max(sum(len(text) for _, text in batch), 1)
        self.seconds_per_char = rate if self.seconds_per_char is None else 0.7 * self.seconds_per_char + 0.3 * rate

    def _report(self, operation: str, filled: int, started: float) -> None:
        elapsed = max(time.monotonic() - started, 1e-6)
        log.event(8, "fill_vectors", "VECTORS_FILLED", operation_id=operation, count=filled,
                  pending=self.index.counts(True)["pending_vectors"], elapsed_ms=int(elapsed * 1000),
                  per_second=filled / elapsed)

    def _encode_documents(self, texts: list[str]):
        encode = getattr(self.model, "encode_document", None) or self.model.encode
        return encode(texts, normalize_embeddings=True, show_progress_bar=False, batch_size=len(texts))


    # -- the cloud job -------------------------------------------------------------------------------------------

    def check_upstream(self, operation_id: str) -> None:
        """SPEC-120, at start, for a cloud embed job: record the configured upstream when the index holds no vector, then
        compare it with the index's and log `EMBED_UNPINNED` and `EMBED_UPSTREAM_MISMATCH`. It never refuses to serve; a local
        job (and an absent one) is left alone. It is safe without a lock because `serve` calls it before `start()`: no probe
        and no filler exists yet to store a vector between the count and the write."""
        if not self.cloud:
            return
        job = self.cloud.job
        configured = self.upstream_word
        held = self.index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0]
        if held == 0:
            self.index.set_meta("embed_upstream", configured)
        recorded = self.index.meta("embed_upstream") or "unknown"
        self._set_check(configured, recorded)
        if self.unpinned_why:
            log.event(9, "embed_upstream", "EMBED_UNPINNED", operation_id=operation_id, provider=job.provider, model=job.model,
                      routing=self.unpinned_why)
        if self.upstream_check == "mismatch":
            log.event(9, "embed_upstream", "EMBED_UPSTREAM_MISMATCH", operation_id=operation_id, provider=job.provider,
                      model=job.model, configured_upstream=configured, index_upstream=recorded, index_vectors=held)

    def _set_check(self, configured: str, recorded: str) -> None:
        """The one rule of a mismatch: the index's upstream (`unknown` read as `unpinned`) is not the configured one."""
        mismatch = (recorded if recorded != "unknown" else "unpinned") != configured
        self.index_upstream = recorded
        self.upstream_check = "mismatch" if mismatch else "unpinned" if configured == "unpinned" else "pinned"

    def _mark_mixed(self) -> None:
        """SPEC-120 Amendment 1: before the filler sends a batch under an upstream other than the index's, record `unpinned`
        ("not one upstream"), so the index never reads as pinned over vectors of two upstreams. A plain write: a batch that
        fails leaves the index marked mixed, the safe direction."""
        with self.adopt_lock:
            recorded = self.index.meta("embed_upstream")
            if recorded != self.upstream_word and recorded != "unpinned":      # an absent key included
                self.index.set_meta("embed_upstream", "unpinned")
                recorded = "unpinned"
            self._set_check(self.upstream_word, recorded or "unknown")

    def _start_cloud(self) -> None:
        job = self.cloud
        self.filler_stopped = threading.Event()
        job.adopt_hook = self._adopt
        job.batch_pending = self._has_batch
        payload = {"model": job.job.model, "input": ["probe"]}
        if job.job.dimensions:
            payload["dimensions"] = job.job.dimensions
        if job.job.routing:
            payload["provider"] = job.job.routing
        job.start(payload, embeddings_validator(1, job.job.dimensions))
        self.thread = threading.Thread(target=self._fill_cloud, name="vectors", daemon=True)
        self.thread.start()

    def _has_batch(self) -> bool:
        """Whether the filler has a batch to retry: it has started (the job has been ready) and documents wait."""
        return self.cloud.was_ready and not self.filler_stopped.is_set() and bool(self.index.pending_batch(1))

    def _adopt(self, matrix: np.ndarray) -> None:
        """The first valid embedding answer of any purpose (probe, filler batch or query): learn the dimension and empty the
        vectors when the model or the dimension is not the index's. It runs before the job turns ready, so no vector of the
        new model is stored or compared before the old ones are gone."""
        dims = int(matrix.shape[1])
        identity = cloud_model_id(self.cloud.job)
        with self.adopt_lock:
            if self.dims == dims and self.model_id == identity:
                return
            if self.index.meta("model_id") != identity or self.index.meta("dims") != str(dims):
                # One transaction; the new width is in place before any vector is stored, so a late batch of the old width is
                # refused by the store.
                configured = self.upstream_word
                self.index.adopt_model(identity, dims, configured)
                self._set_check(configured, configured)      # the vectors are gone: the index now says the configured upstream
            self.cloud.dims = dims
            self.dims, self.model_id = dims, identity

    def _payload(self, texts: list[str], dimensions: int | None) -> dict:
        payload = {"model": self.cloud.job.model, "input": texts}
        if dimensions:
            payload["dimensions"] = dimensions
        if self.cloud.job.routing:
            payload["provider"] = self.cloud.job.routing
        return payload

    def _fill_cloud(self) -> None:
        try:
            self._fill_cloud_batches()
        finally:
            # However the filler ends (FILL_STOPPED, stopping, an error), no batch is left for the job's probes to wait for.
            self.filler_stopped.set()

    def _fill_cloud_batches(self) -> None:
        job = self.cloud
        pool = ThreadPoolExecutor(max_workers=CLOUD_INFLIGHT, thread_name_prefix="fill")
        run = {"filled": 0, "requests": 0, "retries": 0, "costs": [], "started": None, "reported": 0.0, "op": None}
        batch_number = 0
        failed: dict[tuple, str] = {}
        rejected: dict = {"docs": None, "count": 0}      # the batch the provider keeps answering with a bad answer
        try:
            while not self.stopping.is_set():
                state = job.state
                if not job.was_ready or state not in ("ready", "unavailable"):
                    self._cloud_report(run)
                    job.wait_ready(1.0)
                    continue
                retrying = state == "unavailable"
                # Ready: four batches in flight. Unavailable: the one batch again, on the schedule of the probes (1, 2, 4 ... 60 s).
                generation, batch = self.index.pending_vector_batch(CLOUD_BATCH if retrying else CLOUD_BATCH * CLOUD_INFLIGHT)
                if not batch:
                    self._cloud_report(run)
                    self.wake.wait(POLL_SECONDS)
                    self.wake.clear()
                    continue
                if retrying:
                    due = job.probe_due_in()
                    if due > 0:
                        job.wait_ready(min(due, 0.5))
                        continue
                if run["started"] is None:
                    run["started"], run["reported"], run["op"] = time.monotonic(), time.monotonic(), log.new_operation_id()
                self._mark_mixed()      # before the first batch under another upstream than the index's (Amendment 1)
                chunks = [batch[k:k + CLOUD_BATCH] for k in range(0, len(batch), CLOUD_BATCH)]
                futures = []
                for chunk in chunks:
                    batch_number += 1
                    prior = failed.get((generation, tuple(doc for doc, _ in chunk)))
                    futures.append(pool.submit(self._observed_fill, chunk, run["op"], batch_number, prior))
                for chunk, future in zip(chunks, futures):
                    docs = tuple(doc for doc, _ in chunk)
                    try:
                        outcome = future.result()
                    except Exception as error:
                        log.event(10, "fill_vectors", "FILL_FAILED", operation_id=run["op"], error_class=type(error).__name__)
                        run["retries"] += 1
                        continue
                    run["requests"] += outcome.requests
                    if not outcome.ok:
                        if outcome.attempt_id:
                            # At most one pending window of retry parents. A changed batch is a fresh request.
                            if len(failed) >= CLOUD_INFLIGHT and (generation, docs) not in failed:
                                failed.pop(next(iter(failed)))
                            failed[generation, docs] = outcome.attempt_id
                        run["retries"] += 1
                        if outcome.kind == "bad_answer":
                            rejected["docs"], rejected["count"] = docs, (rejected["count"] + 1 if rejected["docs"] == docs else 1)
                        continue
                    failed.pop((generation, docs), None)
                    if rejected["docs"] == docs:
                        rejected["docs"], rejected["count"] = None, 0
                    if outcome.cost is not None:
                        run["costs"].append(outcome.cost)
                    run["filled"] += self.index.store_vectors(
                        [(doc, vector.tobytes()) for (doc, _), vector in zip(chunk, outcome.data)], generation=generation)
                if rejected["count"] >= REJECTED_LIMIT:
                    # The backoff reached its ceiling with one batch refused as a bad answer every time: the table's states
                    # would flip the job between ready and failed for ever. The filler stops, and says so once.
                    log.event(10, "fill_vectors", "FILL_STOPPED", operation_id=run["op"], reason="batch_rejected",
                              documents=len(rejected["docs"]), attempts=rejected["count"])
                    self.filler_stopped.set()       # no batch is left to retry: the job's own probes take over
                    self._cloud_report(run)
                    return
                if time.monotonic() - run["reported"] >= 10:
                    self._cloud_report(run, final=False)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _observed_fill(self, chunk, op, number, prior):
        with trace.caller(fill_batch=number, retry_of=prior):
            return self._fill_batch(chunk, op)

    def _fill_batch(self, chunk: list[tuple[int, str]], op: str):
        job = self.cloud
        texts = [text or " " for _, text in chunk]
        return job.call(op, "fill", "/embeddings", self._payload(texts, job.job.dimensions),
                        embeddings_validator(len(texts), self.dims or job.job.dimensions), len(texts),
                        hedge_after=None, deadline=job.timing.batch_deadline)

    def _cloud_report(self, run: dict, final: bool = True) -> None:
        if run["started"] is None:
            return
        elapsed = max(time.monotonic() - run["started"], 1e-6)
        log.event(8, "fill_vectors", "VECTORS_FILLED", operation_id=run["op"], count=run["filled"],
                  pending=self.index.counts(True)["pending_vectors"], elapsed_ms=int(elapsed * 1000),
                  per_second=run["filled"] / elapsed, requests=run["requests"], retries=run["retries"],
                  cost=format_cost(run["costs"]))
        if final:
            run.update(filled=0, requests=0, retries=0, costs=[], started=None, op=None)
        else:
            run["reported"] = time.monotonic()

    # -- what a query asks ---------------------------------------------------------------------------------------

    def precheck(self) -> str | None:
        """None when a query may use the embed job; else the status the answer states."""
        if self.cloud:
            return self.cloud.gate()
        return {"not_configured": "not_configured", "failed": "failed", "loading": "loading"}.get(self.state)

    def query_vector(self, text: str, operation_id: str) -> QueryVector:
        started = time.monotonic()
        if not self.cloud:
            vector = self.embed_query(text)
            return QueryVector(vector=vector, embed_ms=int((time.monotonic() - started) * 1000))
        job = self.cloud
        prefixed = INSTRUCTION + text if "qwen3-embedding" in job.job.model.casefold() else text
        outcome = job.call(operation_id, "query", "/embeddings", self._payload([prefixed], job.job.dimensions),
                           embeddings_validator(1, self.dims or job.job.dimensions), 1,
                           hedge_after=job.timing.embed_hedge, deadline=job.timing.embed_deadline)
        result = QueryVector(embed_ms=int((time.monotonic() - started) * 1000), requests=outcome.requests,
                             costs=[outcome.cost] if outcome.cost is not None else [])
        if outcome.ok:
            result.vector = np.asarray(outcome.data[0], dtype=np.float32)
        else:
            result.status = outcome.engine_status
        return result

    # -- queries -----------------------------------------------------------------------------------------------

    def embed_query(self, text: str) -> np.ndarray:
        encode = getattr(self.model, "encode_query", None) or self.model.encode
        with self.queries_lock:
            self.queries_waiting += 1
        try:
            with self.model_lock:
                vector = encode([text], normalize_embeddings=True, show_progress_bar=False)[0]
        finally:
            with self.queries_lock:
                self.queries_waiting -= 1
                self.queries_done.notify_all()
        return np.asarray(vector, dtype=np.float32)

    # The cache holds the vectors of the index in arrays with room to grow: an add writes into the free rows (amortised
    # growth), and a reader takes views of the rows in use, which a later add never touches.

    def _rows(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        n = self.cache_count
        return self.docs[:n], self.nids[:n], self.matrix[:n]

    def _append(self, docs: list[int], owners: list[int], block: np.ndarray) -> None:
        n, extra = self.cache_count, len(docs)
        if n + extra > self.docs.shape[0] or self.matrix.shape[1] != block.shape[1]:
            capacity = max(2 * self.docs.shape[0], n + extra, 64)
            width = block.shape[1]
            matrix = np.empty((capacity, width), dtype=np.float32)
            if n and self.matrix.shape[1] == width:
                matrix[:n] = self.matrix[:n]
            else:
                n = 0
            docs_all = np.empty(capacity, dtype=np.int64)
            nids_all = np.empty(capacity, dtype=np.int64)
            docs_all[:n], nids_all[:n] = self.docs[:n], self.nids[:n]
            self.docs, self.nids, self.matrix, self.cache_count = docs_all, nids_all, matrix, n
        self.docs[n:n + extra] = docs
        self.nids[n:n + extra] = owners
        self.matrix[n:n + extra] = block
        self.cache_count = n + extra

    def _refresh(self) -> None:
        with self.cache_lock:
            index = self.index
            if self.cache_generation != index.generation:
                with index.wlock:   # only the bookkeeping is under the writer's lock; the vectors are read on a reader connection
                    generation = index.generation
                    index.vector_adds = []
                    index.cache_built = True
                rows = index.reader().execute("SELECT v.doc, d.nid, v.vector FROM vectors v JOIN docs d ON d.doc = v.doc").fetchall()
                self.docs = np.zeros(0, dtype=np.int64)
                self.nids = np.zeros(0, dtype=np.int64)
                self.matrix = np.zeros((0, self.dims or 0), dtype=np.float32)
                self.cache_count = 0
                if rows:
                    block = stack_blobs([r[2] for r in rows])
                    self._append([r[0] for r in rows], [r[1] for r in rows], block)
                self.cache_generation = generation
                return
            with index.wlock:
                adds, index.vector_adds = index.vector_adds, []
            if adds:
                # One set for the whole batch: rebuilding it per vector made a long backlog quadratic.
                seen = set(self.docs[:self.cache_count].tolist())
                fresh = []
                for a in adds:
                    if a[0] not in seen:
                        seen.add(a[0])
                        fresh.append(a)
                adds = fresh
            if adds:
                block = stack_blobs([a[2] for a in adds])
                self._append([a[0] for a in adds], [a[1] for a in adds], block)

    def rank(self, query_vector: np.ndarray, nids: list[int] | None,
             stable_keys: Callable[[list[int]], dict[int, tuple[str, str, str]]]) -> list[tuple[int, float]]:
        """The DEPTH nearest documents. Equal scores are ordered by the documents' stable keys, not by their place in the
        cache, which a rebuild changes (AC-7); every document tied with the last one kept is weighed before the cut.
        The whole cached matrix is scored and the notes not allowed are masked out of the scores: the matrix is never copied."""
        self._refresh()
        with self.cache_lock:
            docs, owners, matrix = self._rows()
        if matrix.shape[0] == 0:
            return []
        if matrix.shape[1] != query_vector.shape[0]:
            raise ValueError("width")
        scores = matrix @ query_vector
        if nids is not None:
            keep = np.flatnonzero(np.isin(owners, np.asarray(nids, dtype=np.int64)))
            if keep.shape[0] == 0:
                return []
            docs, scores = docs[keep], scores[keep]
        if scores.shape[0] > DEPTH:
            floor = np.partition(scores, scores.shape[0] - DEPTH)[scores.shape[0] - DEPTH]
            near = np.flatnonzero(scores >= floor)
        else:
            near = np.arange(scores.shape[0])
        keys = stable_keys([int(docs[i]) for i in near])
        chosen = sorted(((float(scores[i]), int(docs[i])) for i in near),
                        key=lambda item: (-item[0], keys.get(item[1], ("", "", "")), item[1]))
        return [(doc, score) for score, doc in chosen[:DEPTH]]
