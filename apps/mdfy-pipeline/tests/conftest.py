"""Shared fixtures: the host-vocabulary collector every in-process trace line must pass, the invented
pictures of SPEC-014 and a loopback page-model stub."""

import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import image_fixtures
from host_vocabulary import EVENT, check_line, load, reasons_of
from memory_os.model_roles import ModelRoles, Role
from service_env import clean_environment


class Collector(logging.Handler):
    def __init__(self, keys, forms, reasons):
        super().__init__(logging.DEBUG)
        self.keys, self.forms, self.reasons = keys, forms, reasons
        self.seen = set()
        self.problems = []

    def emit(self, record):
        try:
            message = record.getMessage()
        except Exception:
            return
        if EVENT.match(message) is None:
            return
        for problem in check_line(message, self.keys, self.forms, labels=True):
            self.problems.append((record.name, message.split("]")[2][1:], *problem))
        for reason in reasons_of(message):
            if reason not in self.reasons and reason != "-":
                self.problems.append((record.name, message.split("]")[2][1:], "unlisted_reason", "reason", reason))
        self.seen.add(message)


@pytest.fixture(scope="session", autouse=True)
def host_vocabulary_collector():
    data, forms = load()
    collector = Collector(data["keys"], forms, {*data["reasons"], *data["trace_only_reasons"]})
    logger = logging.getLogger("memory_os")
    logger.addHandler(collector)
    yield collector
    logger.removeHandler(collector)
    unique = sorted({row for row in collector.problems})
    assert not unique, (
        "the module emitted trace keys, values or reasons the host does not know (add them to "
        "tests/fixtures/host_vocabulary.json and the host's sets, or stop emitting them):\n"
        + "\n".join(map(str, unique[:40]))
    )


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    """Every test starts without the developer's module settings, model keys and models file (T-155), as
    `scenarios/service_env.py` already gives the services a test starts. The service reads its settings from the
    environment, so an in-process door would otherwise take, for example, the Docling route from an acceptance
    run's `MEMORY_OS_DOCLING_PYTHON`. A test that needs a setting sets it with `monkeypatch.setenv`; the tests that
    use the pinned Docling runtime read `MEMORY_OS_T325_*` when their module is imported, before this runs.

    It is function-scoped, so a module- or session-scoped fixture runs before it with the developer's environment:
    such a fixture must not start a door or read a setting. The rule of what is removed is `clean_environment`'s."""
    kept = clean_environment()
    for name in [name for name in os.environ if name not in kept]:
        monkeypatch.delenv(name)


INVENTED_ENDPOINT = "unix:///invented/docker.sock"

from memory_os.harness_worker import sweep_leftovers as REAL_SWEEP_LEFTOVERS  # noqa: E402


@pytest.fixture(autouse=True)
def sandbox_verified(monkeypatch):
    """SPEC-081 amendment 11, part 4: the container check answers `verified` with an invented endpoint, so no test of the
    Harness depends on Docker. A test of the check itself sets `harness_worker.SANDBOX_ENDPOINT` to None."""
    from memory_os import harness_worker
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", INVENTED_ENDPOINT)
    monkeypatch.setattr(harness_worker, "PILOT_DAY", None)
    monkeypatch.setattr(harness_worker, "PILOT_DEAREST", 0.)
    monkeypatch.setattr(harness_worker, "PILOT_COUNT", None)      # a door under `owner` sets it; the next test keeps its count in memory
    # SPEC-109, C2: the container labels are set once per service process; a test's door must not leave them to the next test.
    monkeypatch.setattr(harness_worker, "LABELS", None)
    # and a door started under the profile in a test runs no sweep against a real Docker (the sweep's own tests call
    # `REAL_SWEEP_LEFTOVERS`).
    monkeypatch.setattr(harness_worker, "sweep_leftovers", lambda trace, layer="-": None)


@pytest.fixture
def no_section_map(monkeypatch):
    """The recorded replays of SPEC-081 (amendments 7 and 9) pin what the code gave before the section map: a source with
    Markdown headings keeps today's starts and windows in them. SPEC-093's own tests do not use this."""
    from memory_os import harness_sections
    monkeypatch.setattr(harness_sections, "headings_map", lambda units, source: None)


@pytest.fixture(scope="session")
def pictures(tmp_path_factory):
    root = tmp_path_factory.mktemp("pictures")
    expect = image_fixtures.build(root)
    return root, expect


class Stub:
    """A loopback Chat Completions server that counts requests and answers through a callable."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append(body)
                content, status = stub.answer(body)
                data = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/v1"

    def roles(self, **restrictions):
        return ModelRoles(page_role=Role("stub-model", self.endpoint, ""), **restrictions)

    def close(self):
        self.server.shutdown()


def reading(text, claims=()):
    return json.dumps({"text": text, "claims": list(claims), "credits": []}), 200


def is_description(body):
    """A `describe` request: its prompt part is `DESCRIBE_PROMPT`, not the `scan` or `mixed` prompt."""
    return body["messages"][1]["content"][0]["text"].startswith("Classify the picture")


def described(prose="A scene.", kind="scene", **fields):
    """A `describe` answer in the closed schema, as the stub's reply."""
    answer = {"kind": kind, "summary": "", "prose": prose, "nodes": [], "edges": [], "callouts": [],
              "chart": {"unit": "", "categories": [], "series": []}, **fields}
    return json.dumps(answer), 200


@pytest.fixture
def stub():
    made = []

    def make(answer):
        made.append(Stub(answer))
        return made[-1]

    yield make
    for item in made:
        item.close()


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    """SPEC-324: the retry delays are settings; tests use milliseconds, not the minutes of the defaults."""
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "20")
    monkeypatch.setenv("KWIZ_RETRY_SECOND_MS", "20")
    monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "100")
