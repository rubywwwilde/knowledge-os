"""SPEC-096: the Harness route of the extraction step, offline (checking runs with recorded answers, no container, no key).

AC-4 (the passes and how they end), AC-2 (the files of each pass), AC-5 (what goes on is today's code), AC-8 (the log), the options of the
command (part 10) and the refusals of step 1 (part 9)."""

import json
from pathlib import Path

import pytest

from conftest import write_stand_models
from extraction_support import link, obj
from harness_support import HARNESS_MODELS, Q2, events, good, items, process, stand, write  # noqa: F401  (stand: the fixture)
from test_extraction_cli import ANSWER, CID, QUOTE, URL, NoteLake, last, run

from kos_graph.extraction import extractor_version
from kos_graph.harness import passes, pins
from kos_graph.store import Store


def decided(err):
    return events(err, "HARNESS_PASSES_DECIDED")[-1]


# ---- AC-4: the passes -----------------------------------------------------------------------------------------------------

def test_a_review_that_changes_nothing_ends_the_note_with_pass_1_published(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 0 and last(out)["done"] == 1
    row = decided(err)
    assert (row["passes"], row["published"], row["reason"]) == ("2", "1", "unchanged")
    assert [e["outcome"] for e in events(err, "HARNESS_PASS_ENDED")] == ["described", "unchanged"]


def test_a_changed_review_is_followed_by_a_third_pass_that_changes_nothing(stand, capsys):
    lake, data, tmp = stand
    review = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: review, 3: items(changed=False)})
    row = decided(err)
    assert (row["passes"], row["published"], row["reason"]) == ("3", "2", "unchanged")
    assert last(out)["done"] == 1
    store = Store.open(data, write=False)
    assert sorted(r["name"] for r in store.q("SELECT name FROM draft_items WHERE kind='object'")) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]      # A4: o1 replaced, o2 carried


def test_two_changed_reviews_publish_the_third_pass_three_passes(stand, capsys):
    lake, data, tmp = stand
    third = items(obj("o2", "organization", "Brightwater Ltd", Q2), changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), changed=True),
                                                      3: third})
    row = decided(err)
    assert (row["passes"], row["published"], row["reason"]) == ("3", "3", "three_passes")
    store = Store.open(data, write=False)
    assert sorted(r["name"] for r in store.q("SELECT name FROM draft_items WHERE kind='object'")) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]


def test_a_review_with_no_answer_is_followed_by_a_review_of_the_first_pass(stand, capsys):
    lake, data, tmp = stand
    bundles = tmp / "bundles"
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 3: items(changed=False)}, "--bundle-dir", str(bundles))
    ended = events(err, "HARNESS_PASS_ENDED")
    assert [(e["outcome"], e["reason"]) for e in ended] == [("described", "-"), ("no_output", "no_answer"), ("unchanged", "-")]
    assert decided(err)["published"] == "1" and decided(err)["reason"] == "unchanged"
    run_dir = next(bundles.iterdir()) / "extract"
    first = json.loads((run_dir / "1" / "note" / "FACTS.json").read_text())
    assert json.loads((run_dir / "3" / "PREVIOUS.json").read_text())["items"] == json.loads(good())["items"]
    assert first["chars"] > 0 and not (run_dir / "1" / "PREVIOUS.json").exists()


def test_when_pass_1_has_no_output_pass_2_is_a_draft_and_pass_3_its_review(stand, capsys):
    lake, data, tmp = stand
    bundles = tmp / "bundles"
    code, out, err = process(lake, data, capsys, tmp, {2: good(), 3: items(changed=False)}, "--bundle-dir", str(bundles))
    kinds = [e["mode"] for e in events(err, "HARNESS_PASS_STARTED")]
    assert kinds == ["draft", "draft", "review"]
    run_dir = next(bundles.iterdir()) / "extract"
    assert not (run_dir / "2" / "PREVIOUS.json").exists() and (run_dir / "3" / "PREVIOUS.json").exists()
    assert decided(err)["published"] == "2" and last(out)["done"] == 1


def test_no_pass_keeps_an_answer_the_note_is_not_done_and_its_draft_is_schema_failed(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {})
    assert code == 7 and last(out)["not_done"] == 1
    assert [e["reason"] for e in events(err, "HARNESS_PASS_ENDED")] == ["no_answer"] * 3
    assert decided(err)["reason"] == "none_kept"
    store = Store.open(data, write=False)
    assert store.one("SELECT status FROM draft_drafts")["status"] == "schema_failed"
    assert store.one("SELECT reason FROM run_runs WHERE trigger='cli'")["reason"] == "harness_failed"
    assert len(store.q("SELECT * FROM run_harness_attempts")) == 3
    assert not store.q("SELECT * FROM idx_objects WHERE owner=0")


def test_an_answer_that_is_not_json_is_a_pass_without_output(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: "not json", 2: "{}", 3: items()})
    assert [e["reason"] for e in events(err, "HARNESS_PASS_ENDED")][:2] == ["harness_answer_invalid", "harness_answer_invalid"]
    assert decided(err)["published"] == "3"          # an empty list of items is an answer


def test_an_upstream_fault_ends_the_note_model_unavailable_after_every_pass(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setenv("KOS_GRAPH_FAULT", "harness_upstream")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and "reason=model_unavailable route=harness" in err
    assert len(Store.open(data, write=False).q("SELECT * FROM run_harness_attempts")) == 3


def test_a_quota_fault_ends_the_note_and_the_command(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setenv("KOS_GRAPH_FAULT", "harness_quota")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert code == 8 and last(out)["stopped"] == "quota_exhausted" and "MODEL_QUOTA_EXHAUSTED" in err
    assert decided(err)["reason"] == "quota_exhausted" and decided(err)["published"] == "0"      # the note's passes are decided on this path too


def test_the_same_note_again_under_the_same_version_and_digest_is_unchanged_with_no_pass(stand, capsys):
    lake, data, tmp = stand
    process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert last(out)["unchanged"] == 1 and "HARNESS_PASS_STARTED" not in err
    rows = [(r["route"], r["result"]) for r in Store.open(data, write=False).q("SELECT route, result FROM run_runs WHERE trigger='cli' ORDER BY rowid")]
    assert rows == [("harness", "done"), ("harness", "unchanged")]


def test_a_note_last_run_on_the_direct_route_is_run_again(stand, capsys):
    lake, data, tmp = stand
    answers = write(tmp, "direct.json", ANSWER)
    run(["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--content-id", CID, "--answer-file", answers,
         "--today", "2027-02-01"], lake, capsys)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert last(out)["done"] == 1 and "HARNESS_PASS_STARTED" in err


# ---- AC-4: the records of a done run ---------------------------------------------------------------------------------------

def test_a_done_run_carries_its_version_digests_route_and_one_row_per_pass(stand, capsys):
    lake, data, tmp = stand
    bad = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o9", "organization", "Nowhere Ltd", "words that are not in the note"),
                changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: bad, 3: items(changed=False)})
    store = Store.open(data, write=False)
    row = store.one("SELECT * FROM run_runs WHERE trigger='cli'")
    assert row["route"] == "harness" and row["extractor_version"] == "3.14.9" == extractor_version(True, "harness")
    assert row["prompt_digest"] == passes.passes_digest() and row["mode"] == "staged"
    draft = json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    assert set(draft["prompt_digests"]) == {"harness_passes", "harness_runtime"} and draft["prompt_digests"]["harness_passes"] == passes.passes_digest()
    rows = store.q("SELECT * FROM run_harness_attempts ORDER BY attempt")
    assert [(r["stage"], r["attempt"], r["kind"], r["outcome"]) for r in rows] == [
        ("extract", 1, "draft", "described"), ("extract", 2, "review", "described"), ("extract", 3, "review", "unchanged")]
    assert [r["findings"] for r in rows] == [0, 1, 0] and rows[1]["quotes_not_found"] == 1
    checked = events(err, "HARNESS_ITEM_REMARK")
    assert [(e["reason"], e["kind"]) for e in checked] == [("quote_not_found", "object")]


def test_a_review_gets_the_previous_pass_and_every_remark_of_it(stand, capsys):
    lake, data, tmp = stand
    bundles = tmp / "bundles"
    first = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", "nowhere in the note"),
                  {"id": "x1", "kind": "nothing"})
    process(lake, data, capsys, tmp, {1: first, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    folder = next(bundles.iterdir()) / "extract" / "2"
    previous = json.loads((folder / "PREVIOUS.json").read_text())
    remarks = json.loads((folder / "REMARKS.json").read_text())
    assert [i["id"] for i in previous["items"]] == ["o1"]
    assert sorted(r["reason"] for r in remarks) == ["quote_not_found", "unknown_kind"]
    assert all(set(r) == {"item", "kind", "reason", "kept", "as_written"} for r in remarks)


# ---- AC-2: the files of each pass ------------------------------------------------------------------------------------------

def test_each_pass_folder_holds_exactly_the_files_of_part_2(stand, capsys):
    lake, data, tmp = stand
    bundles = tmp / "bundles"
    process(lake, data, capsys, tmp, {1: good(), 2: items(obj("o3", "organization", "Alder Co", QUOTE), changed=True), 3: items(changed=False)}, "--bundle-dir", str(bundles))
    base = {"note/SOURCE.md", "note/FACTS.json", "note/HEADER_DRAFT.json", "REGISTRY.md", "CANDIDATES.md", "KNOWN.tsv"}
    folder = next(bundles.iterdir()) / "extract"
    names = {n: {str(p.relative_to(folder / n)) for p in (folder / n).rglob("*") if p.is_file()} for n in "123"}
    assert names["1"] == base and names["3"] == base | {"PREVIOUS.json", "REMARKS.json"}
    assert names["2"] == names["3"] | {"merged.json"}          # A4: a review that wrote changes also leaves the merged answer
    source = (folder / "1" / "note" / "SOURCE.md").read_bytes()
    assert source.startswith(b"Harbour Works Agreement") or b"Kestrel Shelving Ltd" in source
    assert (folder / "1" / "KNOWN.tsv").read_bytes() == (folder / "3" / "KNOWN.tsv").read_bytes()
    assert (folder / "1" / "note" / "SOURCE.md").read_bytes() == (folder / "2" / "note" / "SOURCE.md").read_bytes()
    facts = json.loads((folder / "1" / "note" / "FACTS.json").read_text())
    assert facts["known_rows"] == 1 and facts["known_total"] == 1 and facts["known_cut"] == 0 and facts["header_from"] == "compact"
    draft = json.loads((folder / "1" / "note" / "HEADER_DRAFT.json").read_text())
    assert draft["from"] == "compact" and draft["rows"] and draft["recorded_meeting"] is None


def test_the_pass_start_event_names_files_and_counts_and_no_text(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    start = events(err, "HARNESS_PASS_STARTED")[0]
    assert {"files", "known_rows", "known_cut", "header_rows", "header_cut", "header_from", "candidates", "budget_usd", "seconds_left", "mode", "pass",
            "note_left_usd", "command_left_usd", "source_chars", "source_bytes", "read_bytes", "runs", "prompt_sha256"} <= set(start)
    assert start["note_left_usd"] == "0.50000000" and start["command_left_usd"] == "0.50000000" and len(start["prompt_sha256"]) == 16
    # `seconds_left` is the pass's deadline less the wall-clock time the run has taken, so a slow machine sees 1769 or less: a range, not a pin.
    assert start["budget_usd"] == "0.49000000" and 1740 <= int(start["seconds_left"]) <= 1770 and start["known_cut"] == "0"     # SPEC-096 (h): the caps' L
    assert start["share_usd"] == "0.17000000"                                                                         # and the share apart
    config = events(err, "HARNESS_CONFIGURED")[0]
    assert (config["design"], config["note_cap"], config["pass_seconds"]) == ("passes", "0.50", "600")


# ---- AC-5, AC-8: the log holds no text; what goes on is today's code ----------------------------------------------------------

def test_the_log_of_a_harness_run_holds_no_note_text_no_quote_and_no_item_id(stand, capsys):
    lake, data, tmp = stand
    odd = items(obj("secret_id_7", "organization", "Kestrel Shelving Ltd", QUOTE),
                obj("secret_id_8", "organization", "Brightwater Ltd", "not in the note anywhere"), changed=None)
    code, out, err = process(lake, data, capsys, tmp, {1: odd, 2: items(changed=False)})
    assert "HARNESS_ITEM_REMARK" in err and "quote_not_found" in err
    for text in ("Kestrel", "Brightwater", "Supplier", "owner_secret", "front-matter-only", "secret_id_7", "secret_id_8", "not in the note"):
        assert text not in err, text


def test_the_draft_holds_the_kept_the_unfound_and_the_dropped_items_as_a_direct_run_does(stand, capsys):
    lake, data, tmp = stand
    answer = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", "words not in the note"),
                   link("l1", "mentioned_in", "o2", "C-NOTE", QUOTE), obj("o3", "spaceship", "Nautilus", QUOTE))
    code, out, err = process(lake, data, capsys, tmp, {1: answer, 2: items(changed=False)})
    store = Store.open(data, write=False)
    rows = {r["item_id"]: r for r in store.q("SELECT * FROM draft_items")}
    assert rows["r.o1"]["quote_found"] == 1 and rows["r.o2"]["quote_found"] == 0
    draft = json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    by_id = {i["id"]: i for i in draft["items"]}
    assert by_id["o3"]["dropped"] == "unknown_type" and by_id["o2"]["decision"] == "quote_not_found"
    assert "l1" in by_id and by_id["o1"]["key"] == "r.o1" and by_id["l1"]["key"] == "l.l1"
    assert not [r for r in store.q("SELECT name FROM idx_objects WHERE owner=0") if r["name"] == "Brightwater Ltd"]


# ---- the options of the command (part 10) ---------------------------------------------------------------------------------------

def test_the_route_answers_the_staged_run_only(stand, capsys):
    lake, data, tmp = stand
    code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--route", "harness", "--spend-cap", "0.5",
                        "--content-id", CID, "--answer-file", f"1:{write(tmp, 'a.json', good())}"], lake, capsys)
    assert code == 2 and last(out)["reason"] == "harness_staged_only"


def test_an_answer_file_of_the_harness_route_names_its_pass(stand, capsys):
    lake, data, tmp = stand
    path = write(tmp, "a.json", good())
    for spec in (path, f"4:{path}", f"roots:{path}", f"0:{path}"):
        code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5",
                            "--content-id", CID, "--answer-file", spec], lake, capsys)
        assert code == 2 and last(out)["reason"] == "answer_file_stage_unknown", spec


def test_the_bundle_dir_and_the_answer_files_need_checking_mode(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    path = write(tmp, "a.json", good())
    for extra in (["--bundle-dir", str(tmp / "b")], ["--answer-file", f"1:{path}"]):
        code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5",
                            "--content-id", CID, *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == "checking_off", extra


def test_the_route_needs_a_spend_cap_in_range(stand, capsys):
    lake, data, tmp = stand
    path = f"1:{write(tmp, 'a.json', good())}"
    for cap, reason in (("0", "spend_cap_invalid"), ("1.5", "spend_cap_invalid")):
        code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", cap, "--content-id", CID,
                            "--answer-file", path], lake, capsys)
        assert code == 2 and last(out)["reason"] == reason
    code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--content-id", CID, "--answer-file", path],
                       lake, capsys)
    assert code == 2 and last(out)["reason"] == "spend_cap_missing"


def test_harness_options_on_the_direct_route_are_refused(stand, capsys):
    lake, data, tmp = stand
    for extra in (["--spend-cap", "0.5"], ["--bundle-dir", str(tmp / "b")]):
        code, out, _ = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--content-id", CID, *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == "harness_option_on_direct_route"


def test_pins_hold_the_numbers_of_part_7():
    assert (pins.NOTE_USD, pins.MIN_PASS_USD, pins.PASS_SECONDS, pins.NOTE_SECONDS, pins.HORIZON_MARGIN, pins.MIN_PASS_SECONDS,
            pins.PASS_REQUESTS) == (0.50, 0.09, 600, 1800, 30, 180, 4000)
    assert pins.REQUEST_MAX_BYTES == 16 * 1024 * 1024 and pins.INPUT_LAYOUT == "harness-passes-3" and pins.MODEL == "deepseek/deepseek-v4.1-flash"


def test_the_two_routes_have_their_own_extractor_versions():
    assert extractor_version(True, "direct") == "3.14" and extractor_version(True, "harness") == "3.14.9"
    assert extractor_version(False, "direct") == "2.14"


# ---- the refusals of step 1 and the layers ----------------------------------------------------------------------------------------

def models_with(tmp_path, monkeypatch, text, name="m.toml"):
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, text, name))


def test_a_models_file_without_the_harness_job_refuses_every_note_run(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    text = HARNESS_MODELS.split("[jobs.extract_graph_harness]")[0] + HARNESS_MODELS[HARNESS_MODELS.index("[[egress]]"):]
    models_with(tmp, monkeypatch, text, "nojob.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and "HARNESS_REFUSED" in err and "HARNESS_CONFIGURED" not in err and "NOTE_RUN_FINISHED" in err


def test_a_models_file_without_the_direct_job_or_an_egress_rule_for_the_note_refuses_the_note_run(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    no_direct = HARNESS_MODELS.replace('[jobs.extract_graph]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n', "")
    assert no_direct != HARNESS_MODELS
    models_with(tmp, monkeypatch, no_direct, "nodirect.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and "HARNESS_PASS_STARTED" not in err and "HARNESS_MODEL_REQUEST" not in err
    listed = HARNESS_MODELS.replace('sources = "all"', 'sources = [{ sha256 = "' + "0" * 64 + '" }]')
    models_with(tmp, monkeypatch, listed, "listed.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and "HARNESS_PASS_STARTED" not in err and "NOTE_RUN_FINISHED" in err


def test_a_route_that_is_not_the_pinned_one_is_refused(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    models_with(tmp, monkeypatch, HARNESS_MODELS.replace("allow_fallbacks = false", "allow_fallbacks = true"), "route.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and "harness_route_refused" in err


def owner_models(layer):
    return HARNESS_MODELS.replace('layer = "synthetic"', f'layer = "{layer}"').replace(
        'layers = ["synthetic"]', f'layers = ["{layer}"]\nmodels = ["deepseek/deepseek-v4.1-flash"]\nrecorded = "an invented note"')


@pytest.mark.parametrize("layer", ["synthetic", "owner"])
def test_each_allowed_layer_is_accepted_by_the_harness_route(stand, capsys, monkeypatch, layer):
    lake, data, tmp = stand
    models_with(tmp, monkeypatch, owner_models(layer), f"{layer}.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 0 and last(out)["done"] == 1 and "harness_profile_refused" not in err and "HARNESS_PASS_STARTED" in err


@pytest.mark.parametrize("layer, reason", [("customer", "customer_layer_cloud"), (None, "field_missing")])   # the models module refuses a customer's cloud job first
def test_a_layer_other_than_synthetic_and_owner_is_refused_before_any_pass(stand, capsys, monkeypatch, layer, reason):
    lake, data, tmp = stand
    text = owner_models(layer) if layer else HARNESS_MODELS.replace('layer = "synthetic"\n', "")
    models_with(tmp, monkeypatch, text, "other.toml")
    code, out, err = process(lake, data, capsys, tmp, {1: good()})
    assert last(out)["done"] == 0 and f"reason={reason}" in err and "HARNESS_CONFIGURED" not in err and "HARNESS_PASS_STARTED" not in err


def test_layer_guards_cover_both_harness_checks_and_the_scheduled_route():
    source = (Path(pins.__file__).parent / "config.py").read_text()
    assert source.count('job.get("layer") not in ("synthetic", "owner")') == 1 and 'job.get("layer") != "synthetic"' not in source
    server = (Path(pins.__file__).parents[4] / "server" / "src" / "GraphRun.ts").read_text()
    gate = 'row.layer !== "synthetic" && row.layer !== "owner"'
    assert server.count(gate) == 2
    harness = server.split("const judgeHarness =", 1)[1].split("const cap =", 1)[0]
    assert harness.count(f'if ({gate}) return "harness_profile_refused"') == 1
    scheduled = server.split('if (trigger === "scheduled" && (judged.route !== "direct"', 1)[1].split("const route:", 1)[0]
    assert scheduled.count(f'({gate}) || row.key !== "found"') == 1
    assert scheduled.count('return yield* refuse("scheduled_local_required")') == 1


def test_a_bundle_over_16_mib_ends_the_note_run_harness_input_limit_before_any_pass(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    monkeypatch.setattr(pins, "BUNDLE_MAX_BYTES", 2048)             # a test's bound in place of 16 MiB
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: items(changed=False)})
    assert code == 7 and last(out)["not_done"] == 1 and "reason=harness_input_limit" in err
    assert "HARNESS_PASS_STARTED" not in err and "HARNESS_MODEL_REQUEST" not in err
    assert not Store.open(data, write=False).q("SELECT * FROM run_harness_attempts")
