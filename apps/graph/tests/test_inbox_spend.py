"""SPEC-101 part 1, AC-1: a listed entry carries `merged_into`, and `types preview` prices re-reading from what the store already spent:
the `spend` block (no model call, not part of the digest). Invented stores only."""

import json

from kos_graph.extraction import extractor_version, persist
from kos_graph.extraction import prompt as prompt_mod
from kos_graph.store import Store

from staged_support import add_entry
from test_inbox_commands import cmd
from test_inbox_commands import data as data  # noqa: F401  (the fixture)
from test_types_backfill import prepared, preview, rows  # noqa: F401
from test_extraction_cli import stand  # noqa: F401  (the fixture)


def put_run(data, name, *, content, mode, cost=None, unknown=0, seconds=10.0, route="direct", injected=False, result="done",
            version=None, digest=None, attempts=()):
    """A recorded run of a store: what a real one leaves in `run_runs` (and `run_harness_attempts` on the Harness route)."""
    s = Store.open(data)
    try:
        with s.tx():
            persist.start_run(s, run=name, run_id="r", trigger="cli", content_id=content, note_content_id="sha256:n", epoch=1,
                              extractor_version=version or extractor_version(True, route),
                              prompt_digest=digest or prompt_mod.staged_digest(), registry_version="0.1", model="m",
                              injected=injected, mode=mode, route=route)
            stages = None if cost is None else json.dumps({"passes": {}, "total": {"cost": cost, "cost_unknown": unknown}})
            s.conn.execute("UPDATE run_runs SET result=?, finished_at='t', seconds=?, stages_json=? WHERE run=?", (result, seconds, stages, name))
            for n, c in enumerate(attempts, 1):
                s.conn.execute("INSERT INTO run_harness_attempts (run, stage, attempt, kind, outcome, reason, findings, quotes, quotes_not_found,"
                               " requests, delegations, tool_calls, tokens_in, tokens_out, cost, providers, seconds) "
                               "VALUES (?,?,?,?,?,NULL,0,0,0,1,0,'',0,0,?,'',1)", (name, "backfill", n, "draft", "described", c))
    finally:
        s.close()


def test_a_listed_entry_gives_merged_into_a_registry_key_an_entry_or_null(data, capsys):  # noqa: F811
    s = Store.open(data)
    add_entry(s, "P-0001", "Идея", "root")
    add_entry(s, "P-0002", "Тема", "root", status="merged", merged_into="person")
    add_entry(s, "P-0003", "Слог", "root", status="merged", merged_into="P-0001")
    s.close()
    code, out, _ = cmd(capsys, data, "list", "--status", "pending", "--status", "merged", "--json")
    assert code == 0
    assert {e["entry"]: e["merged_into"] for e in out["entries"]} == {"P-0001": None, "P-0002": "person", "P-0003": "P-0001"}
    code, out, _ = cmd(capsys, data, "show", "--entry", "P-0002", "--json")
    assert out["entry"]["merged_into"] == "person"


def test_the_spend_prices_the_backfill_from_the_last_backfill_runs_then_the_full_runs_then_nothing(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    before = preview(lake, data, capsys)
    assert before["backfill"]["notes"] == 1
    assert before["spend"]["backfill"] == {"notes": 1, "calls": 1, "cost_usd": None, "from": "none", "sample": 0,
                                          "minutes": before["backfill"]["minutes"]}
    assert before["spend"]["route"] == "direct"
    put_run(data, "f1", content="sha256:" + "5" * 64, mode="staged", cost=0.5, seconds=60)
    p = preview(lake, data, capsys)
    assert p["spend"]["backfill"]["from"] == "last_full_runs" and p["spend"]["backfill"]["cost_usd"] == 0.5 and p["spend"]["backfill"]["sample"] == 1
    for n, c in enumerate((0.01, 0.02, 0.03), 1):
        put_run(data, f"b{n}", content="sha256:" + str(n) * 64, mode="backfill", cost=c)
    p = preview(lake, data, capsys)
    assert p["spend"]["backfill"]["from"] == "last_backfill_runs" and p["spend"]["backfill"]["sample"] == 3
    assert p["spend"]["backfill"]["cost_usd"] == 0.02                         # one note at the mean of 0.01, 0.02 and 0.03


def test_two_notes_to_backfill_cost_twice_the_mean():
    from kos_graph.inbox.preview import _mean_cost
    assert _mean_cost(2, [(0.01, 1.0), (0.02, 1.0), (0.03, 1.0)]) == 0.04 and _mean_cost(2, []) is None


def test_a_checking_run_and_a_run_with_an_unknown_cost_are_not_drawn_from(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    put_run(data, "inj", content="sha256:" + "1" * 64, mode="backfill", cost=0.0, injected=True)       # a checking run records 0
    put_run(data, "unk", content="sha256:" + "2" * 64, mode="backfill", cost=0.0, unknown=2)
    put_run(data, "ok", content="sha256:" + "3" * 64, mode="backfill", cost=0.04)
    b = preview(lake, data, capsys)["spend"]["backfill"]
    assert b["sample"] == 1 and b["cost_usd"] == 0.04


def test_the_harness_route_prices_from_its_attempts_and_ignores_direct_runs(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    put_run(data, "d", content="sha256:" + "1" * 64, mode="backfill", cost=0.5)
    p = preview(lake, data, capsys, "--route", "harness")
    assert p["spend"]["route"] == "harness" and p["spend"]["backfill"]["from"] == "none" and p["spend"]["backfill"]["cost_usd"] is None
    assert p["spend"]["min_left_usd"] == 0.10                                  # the pins' MIN_PASS_USD + BUDGET_MARGIN_USD; the direct route has none
    assert preview(lake, data, capsys, "--route", "direct")["spend"]["min_left_usd"] is None
    put_run(data, "h", content="sha256:" + "2" * 64, mode="backfill", route="harness", cost=None, attempts=(0.01, 0.02))
    p = preview(lake, data, capsys, "--route", "harness")
    assert p["spend"]["backfill"]["from"] == "last_backfill_runs" and p["spend"]["backfill"]["cost_usd"] == 0.03


def test_a_harness_run_with_a_pass_that_made_no_request_is_still_drawn_from(stand, capsys):  # noqa: F811
    """A review pass refused before its first request has no cost: its run's total counts `cost_unknown`, but the pass spent nothing, so the
    run's cost is the sum of its attempts and the run stays in the sample (REVIEW-3 S2). The filter is for the direct route only."""
    lake, data, tmp = prepared(stand, capsys)
    put_run(data, "h-nopass", content="sha256:" + "1" * 64, mode="backfill", route="harness", cost=0.0, unknown=1, attempts=(0.04,))
    put_run(data, "h-ok", content="sha256:" + "2" * 64, mode="backfill", route="harness", cost=0.0, attempts=(0.02,))
    b = preview(lake, data, capsys, "--route", "harness")["spend"]["backfill"]
    assert b["sample"] == 2 and b["cost_usd"] == 0.03


def test_without_a_route_the_preview_takes_the_route_of_the_latest_done_full_run_and_direct_when_there_is_none(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    assert preview(lake, data, capsys)["spend"]["route"] == "direct"                                   # no runs
    put_run(data, "d", content="sha256:" + "1" * 64, mode="staged", cost=0.5, seconds=60)
    put_run(data, "h", content="sha256:" + "2" * 64, mode="backfill", route="harness", cost=None, attempts=(0.01,))   # a backfill run is not a full run
    assert preview(lake, data, capsys)["spend"]["route"] == "direct"
    put_run(data, "h-full", content="sha256:" + "3" * 64, mode="staged", route="harness", cost=None, seconds=60, attempts=(0.2,))
    auto = preview(lake, data, capsys)["spend"]
    assert auto["route"] == "harness" and auto["press"]["from"] == "last_full_runs" and auto["press"]["cost_usd"] is not None
    assert preview(lake, data, capsys, "--route", "auto")["spend"]["route"] == "harness"
    assert preview(lake, data, capsys, "--route", "direct")["spend"]["route"] == "direct"


def test_the_press_counts_the_contents_read_under_another_version_and_what_the_backfill_covers(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    from test_extraction_cli import CID
    now = extractor_version(True, "direct")
    put_run(data, "old", content="sha256:" + "7" * 64, mode="staged", version="3.0", cost=0.1, seconds=120)          # an older extractor
    put_run(data, "cur", content="sha256:" + "8" * 64, mode="staged", cost=0.1, seconds=120)                         # the current version and digest
    put_run(data, "dig", content="sha256:" + "9" * 64, mode="staged", digest="0" * 64, cost=0.3, seconds=60)         # another prompt digest
    p = preview(lake, data, capsys)["spend"]["press"]
    assert p["notes"] >= 2 and p["from"] == "last_full_runs"
    contents = {r["source_content_id"] for r in rows(data, "SELECT source_content_id FROM run_runs WHERE mode='staged'")}
    assert CID in contents
    # the note the backfill reads is under the version of the stand's own run: when that is not the current one it is covered
    stand_run = persist.latest_done(Store.open(data, write=False), CID)
    differs = stand_run["extractor_version"] != now or stand_run["prompt_digest"] != prompt_mod.staged_digest()
    assert p["covers"] == (1 if differs else 0)
    h = preview(lake, data, capsys, "--route", "harness")["spend"]["press"]
    assert h["notes"] >= p["notes"] and h["from"] == "none"                  # every direct-route read is another version than the Harness one


def test_the_digest_is_the_same_with_and_without_a_route_and_a_preview_changes_no_count(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    a = preview(lake, data, capsys)
    b = preview(lake, data, capsys, "--route", "harness")
    assert a["digest"] == b["digest"]
    count = lambda: (rows(data, "SELECT COUNT(*) AS n FROM draft_calls")[0]["n"], rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"])  # noqa: E731
    before = count()
    preview(lake, data, capsys, "--route", "harness")
    preview(lake, data, capsys)
    assert count() == before


def test_the_preview_in_words_names_the_spend_and_the_event_names_the_press(stand, capsys):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    code, out, err = __import__("test_extraction_cli").run(["types", "preview", "--data", data, "--log-level", "8"], lake, capsys)
    assert code == 0 and "Spend, re-reading the backfill on the direct route" in out
    assert "RELEASE_PREVIEWED" in err and "press_notes=" in err and "press_covers=" in err
