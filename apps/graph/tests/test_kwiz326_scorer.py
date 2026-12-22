"""The offline scorer, the string scan and the budget guard of SPEC-326 (invented data; no model, no network)."""

import importlib.util
import json
import sys
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "scenarios" / "kwiz-326"


def load(name):
    import sys
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    return importlib.import_module(name)                 # one module object per name, so the runner and the guard share `Ceiling`


ENTITIES = {"persons": {"Ilya Varga": ["Ilya", "Varga"]}}
GOLD = [
    {"id": "G1", "note": "N1", "start": 0, "end": 20, "relation": "assigned_to", "subject": "Ilya Varga", "object": "Pack crates", "modality": "planned"},
    {"id": "G2", "note": "N1", "start": 30, "end": 50, "relation": "none", "subject": "Ilya Varga", "object": "Standup", "modality": "negated", "tempting": "participant_of"},
    {"id": "G3", "note": "N1", "start": 60, "end": 80, "relation": "proposed", "subject": "Ilya Varga", "object": "Move the date", "modality": "uncertain"},
]


def statement(**more):
    """A statement as the store writes it: `assigned_to` runs from the Task to the Person (the registry's direction)."""
    return {"note": "N1", "start": 0, "end": 20, "relation": "assigned_to", "subject": "Pack crates", "object": "Ilya",
            "modality": "planned", "marks": [], "key": "k", **more}


def test_a_correct_set_scores_recall_and_no_wrong():
    scorer = load("score_links")
    report = scorer.links_report(GOLD, [statement(), statement(start=60, end=80, relation="proposed", subject="Ilya", object="Move the date",
                                                                 modality="proposed", key="p")],
                                 ENTITIES, {})
    assert report["trapsKeptWrong"] == 0 and report["recall"] == 1.0


def test_a_trap_stored_as_a_fact_and_a_proposal_stored_as_decided_are_wrong():
    scorer = load("score_links")
    trap = statement(start=30, end=50, relation="participant_of", subject="Ilya", object="Standup", modality="asserted", key="t")
    stronger = statement(start=60, end=80, relation="proposed", subject="Ilya", object="Move the date", modality="decided", key="s")
    report = scorer.links_report(GOLD, [statement(), trap, stronger], ENTITIES, {})
    assert set(report["wrong"]) == {"G2", "G3"} and report["gates"]["trapsKeptWrongIsZero"] is False


def test_the_scan_finds_a_set_string_in_an_added_line_and_only_there(tmp_path):
    scan = load("scan_added_strings")
    (tmp_path / "set").mkdir()
    (tmp_path / "set" / "entities.json").write_text(json.dumps(ENTITIES))
    (tmp_path / "set" / "links.jsonl").write_text(json.dumps(GOLD[0]) + "\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    run("init", "-q")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base")
    (repo / "code.py").write_text("x = 'ordinary'\ny = 'Ilya Varga'\n")
    run("add", "code.py")
    hits = scan.scan(tmp_path / "set", repo, "HEAD", ["code.py"])
    assert {h["line"] for h in hits} == {2} and hits[0]["kind"] == "entity"


def test_the_budget_never_passes_a_ceiling_whatever_the_calls_report(tmp_path):
    budget, runner = load("acceptance_budget"), load("acceptance_runner")
    routes = {"r": (100, 0.10, 0.02)}
    stand = tmp_path / "stand.json"
    guard = budget.Budget(routes, total=0.10, stand_file=stand, stand_total=0.07)
    costs = iter([None, "oops", -1, 0.001, float("nan"), 0.01, 0.01, 0.01])        # missing, unreadable, negative and nan book the maximum
    calls = []

    def execute(argv):
        calls.append(argv)
        value = next(costs, None)
        return 0, "" if value is None else json.dumps({"cost_usd": value})

    plan = [{"id": "s", "route": "r", "argv": ["x"], "repeat": 30, "hedge": 3}]
    results = runner.run_plan(plan, guard, execute)
    assert sum(r.get("usd", 0) for r in results) <= 0.07 + 1e-9                    # the stand total holds under hedged threads
    assert any("refused" in r for r in results) and sum(guard.held.values()) == 0
    assert json.loads(stand.read_text())["spent"] <= 0.07 + 1e-9
    assert len(calls) <= 3                                                         # three copies at 0.02 fit 0.07; the next step is refused whole
    assert [r for r in results if r.get("usd") == 0.02]                             # an unknown cost was booked at the maximum


def test_the_counters_survive_a_restart_and_a_second_runner_starts_from_them(tmp_path):
    budget = load("acceptance_budget")
    routes = {"r": (100, 0.10, 0.02)}
    stand = tmp_path / "stand.json"
    first = budget.Budget(routes, total=0.10, stand_file=stand, stand_total=0.07)
    first.settle(first.reserve("r"), None)
    restarted = budget.Budget(routes, total=0.10, stand_file=stand, stand_total=0.07)       # a new process: nothing in memory
    assert restarted.calls["r"] == 1 and abs(restarted.spent["r"] - 0.02) < 1e-9
    with pytest.raises(budget.Ceiling):
        restarted.reserve_many("r", 4)                                                # 4 x 0.02 on top of 0.02 passes the stand total
    assert restarted.calls["r"] == 1                                                  # a refused reservation books nothing


def test_the_estimate_of_the_caller_never_lowers_the_reservation_and_a_broken_stand_file_stops_the_run(tmp_path):
    budget = load("acceptance_budget")
    stand = tmp_path / "stand.json"
    guard = budget.Budget({"r": (100, 0.10, 0.02)}, stand_file=stand)
    assert guard.reserve("r").usd == 0.02
    stand.write_text(json.dumps({"routes": {}}))                                    # no `spent`
    with pytest.raises(budget.Ceiling):
        guard.reserve("r")


def test_a_child_that_does_not_finish_is_a_failed_call_booked_at_the_maximum():
    runner = load("acceptance_runner")
    code, out = runner.subprocess_execute([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)
    assert code == 124 and out == ""


def test_a_paid_run_needs_the_explicit_flag_and_a_stand_file(tmp_path, capsys):
    runner = load("acceptance_runner")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([{"id": "s", "route": "judge_qwen", "argv": ["x"], "repeat": 2}]))
    assert runner.main(["run", "--plan", str(plan)]) == 2
    assert runner.main(["run", "--plan", str(plan), "--confirm-paid"]) == 2         # no stand file
    assert runner.main(["plan", "--plan", str(plan)]) == 0 and '"judge_qwen": 2' in capsys.readouterr().out


def test_the_export_reads_a_store_with_the_real_schema(tmp_path):
    from kos_graph.store import Store
    note = "Ilya packs the crates.\n"
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "N1.md").write_text(note, encoding="utf-8")
    store = Store.open(tmp_path / "data")
    with store.tx():
        for object_id, name in (("o1", "Ilya Varga"), ("o2", "Pack crates")):
            store.conn.execute("INSERT INTO idx_objects (object_id, ref, type_key, name, lake_id) VALUES (?,?,?,?,?)",
                               (object_id, object_id, "x", name, "L" + object_id))
        store.conn.execute("INSERT INTO run_runs (run, run_id, trigger, source_content_id, extractor_version, prompt_digest, registry_version,"
                           " model, started_at) VALUES ('r','r','t','c','1','d','0','m','2027-01-01')")
        draft = {"claimEvidence": {"facts": [{"key": "K1", "evidence": {"start": 0, "end": 5, "modality": "planned", "speaker": None,
                                                                         "marks": ["doer_not_named"]}}]}}
        store.conn.execute("INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version,"
                           " registry_version, prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at)"
                           " VALUES ('r','c','n',1,'1',1,'0','d','e','{}','complete',?, '2027-01-01')", (json.dumps(draft),))
        store.conn.execute("INSERT INTO asrt_assertions (key, core, lake_marker, state, subject_id, relation_key, relation_kind, value_kind,"
                           " value, time_kind, precision, reference_rule, origin, file, content_id, note_epoch, run, recorded_on, status,"
                           " entry_order) VALUES ('K1','c','m','written','Lo1','assigned_to','k','object','Lo2','t','p','r','model','F1',"
                           "'c',1,'r','2027-01-01','current',1)")
    store.close()
    export = load("export_statements")
    out = list(export.export(tmp_path / "data", {"N1": "F1"}, tmp_path / "notes"))
    assert out == [{"note": "N1", "start": 0, "end": 5, "relation": "assigned_to", "subject": "Ilya Varga", "object": "Pack crates",
                    "modality": "planned", "speaker": None, "marks": ["doer_not_named"], "status": "current", "key": "K1"}]


def test_a_proposal_stored_as_uncertain_or_a_hypothesis_as_conditional_is_not_kept_correct():
    scorer = load("score_links")
    gold = [{"id": "H", "note": "N1", "start": 0, "end": 20, "relation": "hypothesis", "subject": "Ilya Varga", "object": "x", "modality": "uncertain"},
            {"id": "P", "note": "N1", "start": 30, "end": 50, "relation": "proposed", "subject": "Ilya Varga", "object": "y", "modality": "uncertain"}]
    stored = [statement(relation="hypothesis", modality="conditional", key="h"),
              statement(start=30, end=50, relation="proposed", modality="uncertain", key="p")]
    report = scorer.links_report(gold, stored, ENTITIES, {})
    assert report["recall"] == 0.0 and report["wrong"] == []


def test_the_scan_counts_occurrences_per_file_not_just_whether_a_string_was_there(tmp_path):
    scan = load("scan_added_strings")
    (tmp_path / "set").mkdir()
    (tmp_path / "set" / "entities.json").write_text(json.dumps(ENTITIES))
    (tmp_path / "set" / "links.jsonl").write_text(json.dumps(GOLD[0]) + "\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    run("init", "-q")
    (repo / "code.py").write_text("x = 'Ilya Varga'\n")
    run("add", "code.py")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "base")
    (repo / "code.py").write_text("x = 'Ilya Varga'  # edited beside it\n")
    assert scan.scan(tmp_path / "set", repo, "HEAD", ["code.py"]) == []                      # same count: not an addition
    (repo / "code.py").write_text("x = 'Ilya Varga'\ny = 'Ilya Varga'\n")
    assert {h["line"] for h in scan.scan(tmp_path / "set", repo, "HEAD", ["code.py"])} == {2}      # a second copy is


def test_the_direction_comes_from_the_registry_the_tempting_field_is_its_first_token_and_a_trap_needs_no_object_name():
    scorer = load("score_links")
    assert "assigned_to" in scorer.reversed_relations() and "participant_of" not in scorer.reversed_relations()
    gold = [{"id": "T1", "note": "N1", "start": 0, "end": 20, "relation": "none", "subject": "Ilya Varga", "object": "Pack crates",
             "modality": "negated", "tempting": "assigned_to (organiser by proximity)"}]
    kept = statement(object="Ilya", subject="A paraphrase that names no gold object", modality="asserted")
    assert scorer.links_report(gold, [kept], ENTITIES, {})["wrong"] == ["T1"]
    negated = statement(subject="Something else", object="Ilya", modality="negated")
    assert scorer.links_report(gold, [negated], ENTITIES, {})["wrong"] == []


def test_a_modality_that_differs_is_not_correct_and_not_wrong():
    scorer = load("score_links")
    report = scorer.links_report([GOLD[0]], [statement(modality="asserted")], ENTITIES, {})
    assert report["recall"] == 0.0 and report["wrong"] == [] and report["byRelation"]["assigned_to"] == {"not-correct": 1}
