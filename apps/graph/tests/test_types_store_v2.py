"""`types preview` on a store below version 3 answers as if the new tables were empty and leaves the file as it was (SPEC-074)."""

import hashlib
import json
import sqlite3

from fakelake import FakeLake

from kos_graph import log, store as store_mod
from kos_graph.store import Store

from test_cli import run


def make_v2(tmp_path):
    d = tmp_path / "v2"
    d.mkdir()
    conn = sqlite3.connect(d / "graph.sqlite", isolation_level=None)
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    for _name, sql in store_mod.MIGRATIONS[:2]:
        for statement in store_mod._statements(sql):
            conn.execute(statement)
    conn.execute("INSERT INTO meta VALUES ('schema_version', '2')")
    conn.close()
    return str(d)


def test_a_version_two_store_gives_an_empty_preview_with_its_version_and_is_not_changed(tmp_path, capsys):
    d = make_v2(tmp_path)
    before = hashlib.sha256((tmp_path / "v2" / "graph.sqlite").read_bytes()).hexdigest()
    code, out, _ = run(["types", "preview", "--data", d, "--json"], FakeLake(), capsys)
    p = json.loads(out)
    assert code == 0 and p["store_version"] == 2 and p["release"] is None
    assert p["from_draft"]["contents"] == [] and p["backfill"]["notes"] == 0
    assert hashlib.sha256((tmp_path / "v2" / "graph.sqlite").read_bytes()).hexdigest() == before
