"""SPEC-074 Amendment 2, item 5 (D-3 of the real acceptance): an entry merged into a widen entry fills the widened class's links."""

import json

from fakelake import FakeLake

from kos_graph.inbox import fill as fill_mod
from kos_graph.store import Store

from staged_support import add_entry
from types_support import BY, accept_all, apply, make_stand, preview, rows, run


def four(tmp_path):
    return make_stand(tmp_path, ["Кольцо доверия", "Кольцо доверия", "Кольца доверия", "Resilience Ring", "Resilience Rings"])


def test_an_entry_merged_into_an_accepted_or_applied_widen_entry_is_the_widened_class(tmp_path):
    s = Store.open(tmp_path / "s")
    add_entry(s, "P-0001", "Developed by", "link", status="merged", merged_into="P-0002")
    add_entry(s, "P-0002", "Assigned to", "link", status="accepted")
    with s.tx():
        s.conn.execute("UPDATE inbox_entries SET widens='assigned_to' WHERE entry_id='P-0002'")
    assert fill_mod.entry_target(s, "P-0001", {}) == "assigned_to" and fill_mod.entry_target(s, "P-0002", {}) == "assigned_to"
    with s.tx():
        s.conn.execute("UPDATE inbox_entries SET status='applied' WHERE entry_id='P-0002'")
    assert fill_mod.entry_target(s, "P-0001", {}) == "assigned_to"
    with s.tx():
        s.conn.execute("UPDATE inbox_entries SET status='pending' WHERE entry_id='P-0002'")
    assert fill_mod.entry_target(s, "P-0001", {}) is None                   # a widen entry not accepted is no class yet
    s.close()


def test_the_links_of_an_entry_merged_into_a_widen_entry_are_filled_as_the_widened_class(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    code, out, _ = run(["inbox", "accept", "--data", data, "--entry", "P-0001", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "link_type", "--name", "Assigned to", "--definition",
                        "A task is assigned to a person.", "--widens", "assigned_to", "--domain", "concept", *BY], lake, capsys)
    assert code == 0, out
    entry = json.loads(out.strip().splitlines()[-1])["added"][0]["entry"]
    code, out, _ = run(["inbox", "accept", "--data", data, "--entry", entry, "--domain", "concept", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "merge", "--data", data, "--entry", "P-0002", "--into", entry, *BY], lake, capsys)
    assert code == 0, out
    p = preview(data, lake, capsys)
    assert p["from_draft"]["links"] == 5 and [e["key"] for e in p["release"]["entries"]].count("assigned_to") == 1
    out, err = apply(data, lake, capsys, p["digest"], "--no-backfill")
    assert out["fills"]["links"] == 5 and out["claims_refused"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='assigned_to'")[0]["n"] == 5
