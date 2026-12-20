"""Scheduled graph commands on an invented Lake. Every attempted HTTP post goes to a local test double."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import STAND_MODELS, write_stand_models
from kos_graph.extraction import model
from test_amendment34 import CALL, runs_of, stand  # noqa: F401
from test_extraction_cli import CID, last, process
from test_extraction_model import local_models
from test_openrouter import priced
from test_staged_cli import staged_files

BASE = "http://127.0.0.1:9009/v1"


@pytest.fixture
def scheduled(stand, monkeypatch, capsys):
    lake, data, tmp = stand
    lake.files = {"F1": (CID, None)}
    local = local_models(tmp, BASE)
    config = Path(write_stand_models(tmp, local))
    monkeypatch.setenv("KOS_MODELS_CONFIG", str(config))
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    replies = [priced(Path(path).read_text(), cost=0) for path in staged_files(tmp)]
    probe = SimpleNamespace(sent=[], hook=lambda: None, config=config, local=local, lake=lake, data=data)

    def post(self, url, headers, body):
        probe.sent.append(url)
        probe.hook()
        return replies.pop(0)

    def execute(*args):
        code, out, log = process(lake, data, capsys, "--all", "--passes", "staged", "--scheduled-local", *args)
        assert "invented-local-key" not in log + out and str(tmp) not in log + out
        return code, last(out), log

    monkeypatch.setattr(model.HttpTransport, "post", post)
    probe.execute = execute
    return probe


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]"])
def test_recover_on_later_tick_then_manual_and_scheduled_repeats_reuse_existing_result(scheduled, capsys, host):
    p = scheduled
    p.config.write_text(p.local.replace("127.0.0.1", host))

    def outage():
        raise ConnectionError

    p.hook = outage
    code, result, log = p.execute()
    assert code == 7 and result["not_done"] == 1 and len(p.sent) == 1
    p.hook = lambda: None
    code, result, log = p.execute()
    assert code == 0 and result["done"] == 1 and "SCHEDULED_ROUTE_CONFIRMED" in log
    assert p.sent == [f"http://{host}:9009/v1/chat/completions"] * 3
    code, out, log = process(p.lake, p.data, capsys, "--all", "--passes", "staged")
    assert code == 0 and last(out)["unchanged"] == 1 and "SCHEDULED_ROUTE_CONFIRMED" not in log
    assert p.execute()[1]["unchanged"] == 1
    assert len(p.sent) == 3


def test_unauthorized_transcript_stays_local_and_is_skipped(scheduled):
    p = scheduled
    p.lake.files = {"S": (CALL, None)}
    code, result, log = p.execute()
    assert code == 0 and result["skipped"] == 1 and p.sent == []
    assert runs_of(p.data) == [(CALL, "skipped", "transcripts_not_allowed", "transcripts")]
    assert "EGRESS_REFUSED" in log and "material=transcripts" in log


@pytest.mark.parametrize("selection", [
    lambda text: STAND_MODELS,
    lambda text: text.replace('locality = "local"', ''),
    lambda text: text.replace('locality = "local"', 'locality = "cloud"'),
    lambda text: text.replace(BASE, "https://example.invalid/v1"),
    lambda text: text.replace(BASE, "http://localhost:9009/v1"),
    lambda text: text.replace(BASE, "http://127.0.0.2:9009/v1"),
    lambda text: text.replace('locality = "local"', 'locality = "local"\nforwards_to = "remote"'),
    lambda text: text + '[jobs.extract_graph_harness]\nuse = []\napp_spend_cap = 0.1\n',
    lambda text: text.replace('var = "LOCAL_STUB_KEY"', 'var = "MISSING"'),
])
def test_reconfirm_job_before_work_even_if_host_previously_observed_loopback(scheduled, selection):
    p = scheduled
    p.config.write_text(selection(p.local))
    code, result, log = p.execute()
    assert code == 6 and result["outcome"] == "refused" and result["reason"] in ("scheduled_local_required", "key_missing")
    assert log.count("SCHEDULED_ROUTE_REFUSED") == 1 and not p.sent and runs_of(p.data) == []


def test_change_to_cloud_between_passes_stops_without_publishing(scheduled):
    p = scheduled
    p.hook = lambda: p.config.write_text(STAND_MODELS)
    code, result, log = p.execute()
    assert code == 7 and result["not_done"] == 1 and result["done"] == 0
    assert runs_of(p.data) == [(CID, "not_done", "scheduled_local_required", "text")]
    assert p.sent == [BASE + "/chat/completions"]
    assert log.count("SCHEDULED_ROUTE_REFUSED") == 1 and log.count("MODEL_CALL_SENT") == 1


def test_a_configuration_edit_before_transport_retry_stops_the_send(scheduled):
    p = scheduled
    setup = model.configure({model.CONFIG_VARIABLE: str(p.config)}, scheduled=True)

    def retry(self, url, headers, body):
        p.sent.append(url)
        return model.Response(503, {}, b"")

    transport = type("Unavailable", (), {"post": retry})()
    source = model.ModelSource(setup, transport, sleep=lambda delay: p.config.write_text(p.local + "# edited\n"))
    with pytest.raises(model.ScheduledRouteRefused):
        source.get(1, "test", stage="roots")
    assert p.sent == [BASE + "/chat/completions"]


def test_second_look_rechecks_same_recipient(scheduled):
    p = scheduled
    setup = model.configure({model.CONFIG_VARIABLE: str(p.config)}, scheduled=True)
    p.config.write_text(p.local.replace("9009", "9010"))
    with pytest.raises(model.ScheduledRouteRefused):
        model.ask_once(model.ModelSource(setup), 3, "synthetic", stage="second_look", system_line="test")
    assert p.sent == []


@pytest.mark.parametrize("args", [("--again",), ("--route", "harness"), ("--passes", "single"), ("--content-id", CID)])
def test_schedule_cannot_force_or_switch_routes(scheduled, args):
    code, result, _ = scheduled.execute(*args)
    assert code == 2 and result["reason"] == "scheduled_local_required" and not scheduled.sent


@pytest.mark.parametrize("failures,flip", [(1, True), (2, True), (1, False)])
def test_physical_sends_survive_retry_or_refusal(scheduled, monkeypatch, failures, flip):
    from kos_graph.store import Store

    p = scheduled
    good = model.HttpTransport.post

    def post(self, url, headers, body):
        if len(p.sent) >= failures:
            return good(self, url, headers, body)
        p.sent.append(url)
        if flip and len(p.sent) == failures:
            p.config.write_text(STAND_MODELS)
        return model.Response(503, {"Retry-After": "0"}, b"")

    monkeypatch.setattr(model.HttpTransport, "post", post)
    code, result, log = p.execute()
    assert code == (7 if flip else 0)
    assert p.sent == [BASE + "/chat/completions"] * (failures + (0 if flip else 2))
    assert f" calls={len(p.sent)} tokens_in=" in log
    assert result["cost_unknown"] == failures
    assert log.count("SCHEDULED_ROUTE_REFUSED") == int(flip)
    assert log.count("MODEL_CALL_SENT") == len(p.sent)
    db = Store.open(p.data, write=False)
    try:
        assert db.q("SELECT calls FROM run_runs")[0]["calls"] == len(p.sent)
        rows = db.q("SELECT attempt, http_status, rejection FROM draft_calls ORDER BY attempt")
        assert [(r["attempt"], r["http_status"], r["rejection"]) for r in rows] == [
            (i + 1, status, "server_error" if status == 503 else None)
            for i, status in enumerate([503] * failures + ([] if flip else [200, 200]))]
    finally:
        db.close()
