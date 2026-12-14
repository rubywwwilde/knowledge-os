"""SPEC-096 part 8 and AC-3's backfill half: `types apply --route harness`, as a checking run with `--answer-dir` (`<content hex>.backfill.<N>.json`
is pass N's answer) and `--bundle-dir`. Offline."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import link, obj
from harness_support import HARNESS_MODELS, items
from test_extraction_cli import CID, QUOTE, URL, last, run, stand  # noqa: F401
from test_types_backfill import BY, CLIENT, HEX, preview, prepared, rows

from kos_graph.extraction.index import ObjectIndex
from kos_graph.harness import passes
from kos_graph.store import Store


@pytest.fixture
def models(tmp_path, monkeypatch):
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))


def answers(tmp, **by_pass):
    folder = tmp / "ans"
    folder.mkdir(exist_ok=True)
    for number, text in by_pass.items():
        (folder / f"{HEX}.backfill.{number[1:]}.json").write_text(text)
    return str(folder)


def apply(lake, data, capsys, digest, *more, expected=0):
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01",
                          "--route", "harness", "--spend-cap", "0.5", *more], lake, capsys)
    assert code == expected, (code, out, err[-2000:])
    return last(out), err


DRAFT = items(obj("o1", "supplier", "Kestrel Supply Desk", QUOTE), obj("o2", "person", "Wen Okafor", "Wen Okafor"),
              link("l1", "supplies", "o1", "K-0002", CLIENT), link("l2", "supplies", "o2", "K-0002", CLIENT),
              link("l3", "member_of", "o1", "K-0002", CLIENT))


def test_a_harness_backfill_runs_two_passes_and_ends_as_the_direct_one_does(stand, capsys, models):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    bundles = tmp / "bundles"
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers(tmp, p1=DRAFT, p2=items(changed=False)),
                     "--bundle-dir", str(bundles))
    assert out["backfills"]["done"] == 1 and out["claims_refused"] == 0
    assert "type_not_new=1" in err and "link_type_not_shown=1" in err and "endpoint_unknown=1" in err
    row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    assert row["route"] == "harness" and row["extractor_version"] == "3.12.8" and row["prompt_digest"] == passes.passes_digest()
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (row["run"],))[0]["draft_json"])
    assert set(draft["prompt_digests"]) == {"harness_passes", "harness_runtime"}
    by_id = {i["id"]: i for i in draft["items"]}
    assert by_id["o2"]["dropped"] == "type_not_new" and by_id["l3"]["dropped"] == "link_type_not_shown" and by_id["o1"]["decision"] == "new"
    attempts = rows(data, "SELECT stage, attempt, kind, outcome FROM run_harness_attempts WHERE run=? ORDER BY attempt", (row["run"],))
    assert [(a["stage"], a["attempt"], a["kind"], a["outcome"]) for a in attempts] == [
        ("backfill", 1, "draft", "described"), ("backfill", 2, "review", "unchanged")]
    folder = next(bundles.iterdir()) / "backfill"
    assert (folder / "2" / "PREVIOUS.json").exists() and (folder / "2" / "REMARKS.json").exists() and not (folder / "1" / "PREVIOUS.json").exists()
    # the host's remarks are those of H3 to H10; the backfill's own drops (`type_not_new`, `link_type_not_shown`) are decided later, as before
    assert json.loads((folder / "2" / "REMARKS.json").read_text()) == []
    # no model request: a checking run reads its answers from files
    assert "HARNESS_MODEL_REQUEST" not in err and "MODEL_CALL_SENT" not in err


def test_a_known_object_of_the_index_named_by_label_is_kept_by_a_harness_backfill(stand, capsys, models):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    store = Store.open(data)
    with store.tx():
        ObjectIndex(store).add_object("organization", "Zephyr Holdings", [], run=None)
    store.close()
    p = preview(lake, data, capsys)
    probe = tmp / "probe"
    apply(lake, data, capsys, p["digest"], "--answer-dir", answers(tmp), "--bundle-dir", str(probe), expected=7)
    known = (next(probe.iterdir()) / "backfill" / "1" / "KNOWN.tsv").read_text().splitlines()
    label = next(row.split("\t")[0] for row in known[1:] if row.split("\t")[2] == "Zephyr Holdings")
    text = items(obj("o1", "supplier", "Kestrel Supply Desk", QUOTE), link("l1", "supplies", "o1", label, CLIENT))
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers(tmp, p1=text, p2=items(changed=False)))
    assert out["backfills"]["done"] == 1 and "check_failed" not in err
    assert "HARNESS_PASS_CHECKED" in err and "quotes_found=2" in err         # the object and the link are kept, the label is not refused
    row = rows(data, "SELECT run FROM run_runs WHERE mode='backfill' AND result='done'")[-1]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (row["run"],))[0]["draft_json"])
    assert label in draft["given"]["labels"]


def test_apply_on_the_harness_route_needs_a_spend_cap_and_checking_mode(stand, capsys, models, monkeypatch):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    code, out, _ = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--route", "harness"],
                       lake, capsys)
    assert code == 2 and last(out)["reason"] == "spend_cap_missing"
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    for extra in (["--answer-dir", str(tmp)], ["--bundle-dir", str(tmp / "b")]):
        code, out, _ = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--route", "harness",
                            "--spend-cap", "0.5", *extra], lake, capsys)
        assert code == 2 and last(out)["reason"] == "checking_off"


def test_a_customer_layer_models_file_is_refused_by_a_harness_backfill_before_any_pass(stand, capsys, monkeypatch, tmp_path):   # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    text = HARNESS_MODELS.replace('layer = "synthetic"', 'layer = "customer"').replace(
        'layers = ["synthetic"]', 'layers = ["customer"]\nmodels = ["deepseek/deepseek-v4.1-flash"]\nrecorded = "an invented note"')
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, text, "customer.toml"))
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--route", "harness",
                          "--spend-cap", "0.5", "--answer-dir", answers(tmp, p1=DRAFT)], lake, capsys)
    assert "customer_layer_cloud" in err and "HARNESS_PASS_STARTED" not in err and "HARNESS_CONFIGURED" not in err
    assert last(out).get("backfills", {}).get("done", 0) == 0


def test_a_backfill_answer_of_200_objects_and_150_links_keeps_300_in_all_and_drops_the_rest_over_limit(stand, capsys, models):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    many = [obj(f"o{n}", "supplier", f"Company {n}", QUOTE) for n in range(200)] + [link(f"l{n}", "supplies", "o0", "K-0002", CLIENT) for n in range(150)]
    bundles = tmp / "bundles"
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers(tmp, p1=items(*many), p2=items(changed=False)),
                     "--bundle-dir", str(bundles))
    assert "check_failed" not in err
    folder = next(bundles.iterdir()) / "backfill" / "2"
    remarks = json.loads((folder / "REMARKS.json").read_text())
    assert [r["reason"] for r in remarks] == ["over_limit"] * 50
    assert len(json.loads((folder / "PREVIOUS.json").read_text())["items"]) == 300


def test_the_backfills_egress_counts_include_an_index_object_from_an_unlisted_source_and_come_after_known_tsv(stand, capsys, tmp_path, monkeypatch):  # noqa: F811
    listed = HARNESS_MODELS.replace('sources = "all"\n', f'sources = "listed"\n[[egress.listed]]\nsha256 = "{HEX}"\n')
    assert listed != HARNESS_MODELS
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, listed, "listed-models.toml"))
    lake, data, tmp = prepared(stand, capsys)
    store = Store.open(data)
    with store.tx():                     # an object whose name came from a note the rule does not list
        row = dict(store.one("SELECT * FROM run_runs ORDER BY rowid LIMIT 1"))
        row["run"], row["source_content_id"] = "run-of-an-unlisted-note", "sha256:" + "e" * 64
        store.conn.execute(f"INSERT INTO run_runs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        ObjectIndex(store).add_object("organization", "Hidden Source Holdings", [], run="run-of-an-unlisted-note")
    store.close()
    p = preview(lake, data, capsys)
    bundles = tmp / "bundles"
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers(tmp, p1=DRAFT, p2=items(changed=False)), "--bundle-dir", str(bundles))
    lines = err.splitlines()
    filtered = [n for n, l in enumerate(lines) if "BLOCKS_FILTERED" in l]
    started = [n for n, l in enumerate(lines) if "HARNESS_PASS_STARTED" in l]
    assert len(filtered) == 1 and filtered[0] < started[0]
    assert int(next(w for w in lines[filtered[0]].split() if w.startswith("objects_withheld=")).split("=")[1]) >= 1
    known = (next(bundles.iterdir()) / "backfill" / "1" / "KNOWN.tsv").read_text()
    assert "Hidden Source Holdings" not in known
