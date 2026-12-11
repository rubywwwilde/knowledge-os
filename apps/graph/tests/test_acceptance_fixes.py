"""Fixes after the first acceptance: per-event bytes, the store left untouched, the output line of a refused run, misuse as a log line."""

import hashlib
import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

from fakelake import FakeLake
from kos_graph import cli
from kos_graph.errors import StoreRefused
from kos_graph.store import Store

from helpers import batch, person, role_claim

URL = "http://127.0.0.1:1/mcp"
LOGLINE = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} \[IMP:\d+\]\[[a-z_]+\]\[[A-Z_]+\] run_id=")


def scenario():
    path = Path(__file__).resolve().parents[1] / "scenarios" / "three_months.py"
    spec = importlib.util.spec_from_file_location("three_months", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_per_event_bytes_divide_the_growth_by_the_entrys_events():
    tm = scenario()
    growth = {"sync_sqlite": 1000.0, "lake_dir": 500.0}
    # 100 events in all, 40 of them the schema's: the growth since the schema belongs to the other 60
    assert tm.per_event_bytes(growth, 100 - 40) == {"sync_sqlite": 16.67, "lake_dir": 8.33}
    assert tm.per_event_bytes({"sync_sqlite": 10.0}, 0) == {"sync_sqlite": 10.0}


def test_too_new_store_that_is_not_in_wal_mode_is_left_byte_identical(tmp_path):
    folder = tmp_path / "s"
    folder.mkdir()
    path = folder / "graph.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT INTO meta VALUES ('schema_version','999')")
    conn.commit()
    conn.close()
    assert path.read_bytes()[18:20] == b"\x01\x01"  # rollback journal, not WAL
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(StoreRefused) as e:
        Store.open(folder)
    assert e.value.reason == "too_new"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert not (folder / "graph.sqlite-wal").exists()


def run(args, lake, capsys):
    capsys.readouterr()
    code = cli.main(args, transport=lake)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_a_refused_run_counts_the_lake_calls_it_made(tmp_path, capsys):
    lake = FakeLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    other = FakeLake()
    other.t_create_object("mine")
    claims = tmp_path / "c.jsonl"
    claims.write_text(json.dumps(batch(claims=[role_claim("p1", "x", "Ann is x.")], objects=[person()])) + "\n")
    code, out, err = run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", str(claims)], other, capsys)
    summary = json.loads(out.strip().splitlines()[-1])
    assert code == 4 and "reason=no_marker" in err
    assert summary["lake_calls"] == {"list_types": 1} and summary["lake_ms"] >= 0


def test_mark_without_its_flag_is_a_log_line_and_creates_nothing(tmp_path, capsys):
    lake = FakeLake()
    data = tmp_path / "never"
    code, out, err = run(["lake", "mark-test", "--url", URL, "--data", str(data)], lake, capsys)
    assert code == 2 and lake.events == 0 and not data.exists()
    assert err.strip() and all(LOGLINE.match(l) for l in err.splitlines())
    assert "[RUN_FAILED]" in err and "reason=new_empty_lake_missing" in err and "error_class=UsageError" in err
    assert "kos-graph:" not in err


def test_a_negative_read_slope_gets_no_prediction_and_keeps_its_samples():
    tm = scenario()
    out = {"events": {"assertion": 100, "status": 10, "projection": 5, "identity": 5}, "claims": 10, "assertions": 10,
           "status_changes": 5, "bytes": {"per_event": {"sync_sqlite": 1.0, "lake_dir": 1.0}}}
    falling = {"get_object_x": {"assertions_at_sampling": 10, "p50_ms": 5.0}}
    falling2 = {"get_object_x": {"assertions_at_sampling": 20, "p50_ms": 4.0}}
    rising = {"list_y": {"assertions_at_sampling": 10, "p50_ms": 1.0}}
    rising2 = {"list_y": {"assertions_at_sampling": 20, "p50_ms": 2.0}}
    both1 = {**falling, **rising}
    both2 = {**falling2, **rising2}
    reads = tm._extrapolate(out, [both1, both2])["reads"]
    assert reads["get_object_x"]["not_fitted"] == "slope_negative" and "1000" not in reads["get_object_x"]
    assert reads["get_object_x"]["samples"] == [(10, 0.005), (20, 0.004)]
    assert "not_fitted" not in reads["list_y"] and reads["list_y"]["1000"] > 0


def test_history_gives_each_sources_key(tmp_path):
    import datetime as dt
    from helpers import Env
    from kos_graph import history
    from kos_graph.session import Session
    env = Env(tmp_path)
    res = env.enter([batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    key = res["batches"][0]["claims"][0]["key"]
    S = Session(env.store, None, env.reg, None, None, client=env.client)
    oid = env.store.get_ref(env.store.marker, "p1")["lake_id"]
    out = history.read_history(S, oid, dt.date(2026, 11, 9))
    assert out["classes"][0]["values"][0]["sources"][0]["key"] == key


def test_store_info_and_lake_check_only_open_an_existing_store(tmp_path, capsys):
    lake = FakeLake()
    data = tmp_path / "none"
    for args in (["store", "info", "--data", str(data)],
                 ["lake", "check", "--url", URL, "--data", str(data), "--test-lake"]):
        code, out, err = run(args, lake, capsys)
        assert code == 5 and "reason=unreadable" in err and not data.exists() and lake.calls == []
