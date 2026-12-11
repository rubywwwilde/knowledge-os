"""SPEC-096 Amendment (c), D3 and AC-15: a backfill drops, as `type_conflict`, an item of a new root's type that names a known object of another root.
Checking runs (`types apply --answer-dir`) on the direct and the Harness route with the live case's mix of known objects. Invented data only."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import answer, link, obj
from harness_support import HARNESS_MODELS, items
from staged_support import links, roots
from test_extraction_cli import CID, QUOTE, URL, NoteLake, last, process, run
from test_types_backfill import BY, CLIENT, HEX, rows

from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store

MIX = [("person", 10), ("organization", 8), ("product", 18), ("task", 19), ("work", 13), ("project", 1)]
EXTRA = [("person", "Extra Person"), ("organization", "Extra Organization"), ("task", "Extra Task")]
RANGES = ["organization", "person", "product", "task", "work", "project"]


def build(tmp_path, capsys, name):
    """A stand with the note extracted, an approved root `Customs document` and link `Supplies` (to every root of the mix), and the live case's index."""
    lake, data, tmp = NoteLake(), str(tmp_path / name), tmp_path / name
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    (tmp / "r.json").write_text(roots(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", CLIENT)))
    (tmp / "l.json").write_text(links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", "2027-02-01")
    assert code == 0, out
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Supplier", "--definition",
                        "A party that supplies goods.", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "link_type", "--name", "Supplies", "--definition", "A supplier supplies a party.",
                        "--domain", "supplier", *[x for r in RANGES for x in ("--range", r)], "--key", "supplies", *BY], lake, capsys)
    assert code == 0, out
    for entry, key in (("P-0001", "supplier"), ("P-0002", "supplies")):
        assert run(["inbox", "accept", "--data", data, "--entry", entry, "--key", key, *BY], lake, capsys)[0] == 0
    store = Store.open(data)
    index = ObjectIndex(store)
    with store.tx():
        for type_, count in MIX:
            for n in range(count):
                index.add_object(type_, f"{type_.title()} Known {n:02d}", [], run=None)
        for type_, name_ in EXTRA:
            index.add_object(type_, name_, [], run=None)
    store.close()
    return lake, data, tmp


def preview(lake, data, capsys):
    code, out, _ = run(["types", "preview", "--data", data, "--json"], lake, capsys)
    assert code == 0, out
    return json.loads(out)


def apply(lake, data, capsys, tmp, digest, *more, expected=0):
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01", *more],
                         lake, capsys)
    assert code == expected, (code, out, err[-1500:])
    return err


def objects_named(data):
    return {r["name"]: r["object_id"] for r in rows(data, "SELECT object_id, name FROM idx_objects")}


def labels_of(tmp, lake, data, capsys, harness):
    """Name -> label as the Harness route's KNOWN.tsv gives them; its base labels are the direct block's, so one answer serves both routes."""
    probe = tmp / "probe"
    ans = tmp / "empty"
    ans.mkdir()
    apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--route", "harness", "--spend-cap", "0.5", "--answer-dir", str(ans),
          "--bundle-dir", str(probe), expected=7)
    known = (next(probe.iterdir()) / "backfill" / "1" / "KNOWN.tsv").read_text().splitlines()[1:]
    return {row.split("\t")[2]: row.split("\t")[0] for row in known}


def the_answer(labels, direct=False):
    """All 69 known objects by label; the direct route's known block holds 59 objects and the owner (`IN_ALL`), so its answer names those only."""
    picks = [name for type_, count in MIX for name in (f"{type_.title()} Known {n:02d}" for n in range(count))]
    assert len(picks) == 69
    if direct:
        picks = [n for n in picks if int(labels[n][2:]) < 60]
    objects = [obj(f"o{n}", "supplier", name, QUOTE, match=labels[name]) for n, name in enumerate(picks, 1)]
    objects += [obj("o70", "supplier", "Extra Person", QUOTE), obj("o71", "supplier", "Extra Organization", QUOTE),
                obj("o72", "supplier", "Extra Task", QUOTE),
                obj("o73", "supplier", "Harbour Permit", QUOTE), obj("o74", "supplier", "Quarantine Waiver", QUOTE)]
    return objects, [link("l1", "supplies", "o73", "K-0000", CLIENT), link("l2", "supplies", "o1", "K-0000", CLIENT)]


def run_route(tmp_path, capsys, monkeypatch, route, labels, direct=False):
    lake, data, tmp = build(tmp_path, capsys, route)
    before = len(rows(data, "SELECT * FROM idx_objects"))
    pairs_before = len(rows(data, "SELECT * FROM idx_pairs"))
    objects, link_items = the_answer(labels, direct)
    ans = tmp / "ans"
    ans.mkdir()
    if route == "direct":
        (ans / f"{HEX}.backfill.1.json").write_text(answer(*objects, *link_items))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--answer-dir", str(ans))
    else:
        monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
        (ans / f"{HEX}.backfill.1.json").write_text(items(*objects, *link_items))
        (ans / f"{HEX}.backfill.2.json").write_text(items(changed=False))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--route", "harness", "--spend-cap", "0.5",
                    "--answer-dir", str(ans))
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    return dict(data=data, err=err, draft=draft, before=before, after=len(rows(data, "SELECT * FROM idx_objects")),
                made=len(rows(data, "SELECT * FROM idx_objects WHERE type_key='supplier'")), pairs=len(rows(data, "SELECT * FROM idx_pairs")) - pairs_before,
                finished=next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "trigger=backfill" in l or "NOTE_RUN_FINISHED" in l))


@pytest.fixture
def labels(tmp_path_factory, capsys, monkeypatch):
    path = tmp_path_factory.mktemp("probe")
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(path, HARNESS_MODELS, "harness-models.toml"))
    lake, data, tmp = build(path, capsys, "probe")
    return labels_of(tmp, lake, data, capsys, True)


def scrub(draft):
    return [(i["id"], i["kind"], i.get("dropped"), i.get("decision"), i.get("range"), i.get("match")) for i in draft["items"]]


@pytest.mark.parametrize("route", ["direct", "harness"])
def test_i_a_backfill_of_74_objects_of_a_new_root_keeps_only_the_two_that_name_no_known_object(tmp_path, capsys, monkeypatch, labels, route):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    got = run_route(tmp_path, capsys, monkeypatch, route, labels, route == "direct")
    dropped = [i for i in got["draft"]["items"] if i.get("dropped") == "type_conflict"]
    n = len(the_answer(labels, route == "direct")[0]) - 2          # 72 on the harness route; fewer on the direct one, whose block is capped
    assert (len(dropped), got["made"], got["pairs"], got["after"] - got["before"]) == (n, 2, 0, 2)
    assert f"type_conflict={n}" in got["err"] and "created=2" in got["finished"] and "possibly_same=0" in got["finished"]
    by_id = {i["id"]: i for i in got["draft"]["items"]}
    assert (by_id["o73"]["decision"], by_id["o74"]["decision"]) == ("new", "new")
    assert (by_id["l1"]["range"], by_id["l2"]["range"]) == ("ok", "endpoint_unknown")
    names = objects_named(got["data"])
    assert all(f"{t.title()} Known 00" in names for t, _ in MIX)                  # every known object keeps its name; none was retyped
    assert {r["type_key"] for r in rows(got["data"], "SELECT type_key FROM idx_objects WHERE name LIKE '% Known %'")} == {t for t, _ in MIX}


def test_i_the_two_routes_give_equal_drafts_after_the_scrub(tmp_path_factory, capsys, monkeypatch, labels):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    one = run_route(tmp_path_factory.mktemp("d"), capsys, monkeypatch, "direct", labels, True)
    two = run_route(tmp_path_factory.mktemp("h"), capsys, monkeypatch, "harness", labels, True)
    assert scrub(one["draft"]) == scrub(two["draft"])


def add_subtype(lake, data, capsys, name, key, parent, entry):
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--level", "subtype", "--parent", parent, "--name", name,
                        "--definition", f"A {key}.", "--key", key, *BY], lake, capsys)
    assert code == 0, out
    assert run(["inbox", "accept", "--data", data, "--entry", entry, *BY], lake, capsys)[0] == 0


def test_ii_one_object_picking_the_owner_is_a_type_conflict(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = build(tmp_path, capsys, "owner")
    (tmp / "ans").mkdir()
    (tmp / "ans" / f"{HEX}.backfill.1.json").write_text(answer(obj("o1", "supplier", "Owner Invented", QUOTE, match="K-0000"),
                                                               obj("o2", "supplier", "Harbour Permit", QUOTE)))
    err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--answer-dir", str(tmp / "ans"))
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert by["o1"]["dropped"] == "type_conflict" and by["o2"]["decision"] == "new" and "type_conflict=1" in err
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE type_key='supplier'")[0]["n"] == 1


def test_iii_a_new_subtype_of_work_is_never_a_type_conflict_within_its_root(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data, tmp = build(tmp_path, capsys, "work")
    add_subtype(lake, data, capsys, "Permit", "permit", "work", "P-0003")        # the build accepted Supplier and Supplies (P-0001, P-0002)
    add_subtype(lake, data, capsys, "Licence", "licence", "work", "P-0004")
    store = Store.open(data)
    with store.tx():
        index = ObjectIndex(store)
        index.add_object("licence", "Import Licence", [], run=None)         # a known object of a sibling subtype
        index.add_object("work", "the Supplier", [], run=None)                  # words the note holds, so that a quote can name them
        index.add_object("work", "the Client", [], run=None)
    store.close()
    labels = labels_of(tmp, lake, data, capsys, True)
    text = items(obj("a", "permit", "the Supplier", 'the "Supplier"', match=labels["the Supplier"]),
                 obj("b", "permit", "Import Licence", CLIENT, match=labels["Import Licence"]),
                 obj("c", "permit", "the Client", CLIENT))
    (tmp / "ans").mkdir(exist_ok=True)
    (tmp / "ans" / f"{HEX}.backfill.1.json").write_text(text)
    (tmp / "ans" / f"{HEX}.backfill.2.json").write_text(items(changed=False))
    err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--route", "harness", "--spend-cap", "0.5",
                "--answer-dir", str(tmp / "ans"))
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE draft_id=(SELECT MAX(draft_id) FROM draft_drafts)")[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert not [i for i in by.values() if i.get("dropped") == "type_conflict"] and "type_conflict=0" in err
    assert by["a"]["decision"] == "enriched" and by["c"]["decision"] == "enriched"
    assert by["b"]["decision"] == "unsure" and len(by["b"]["pairs"]) == 1


OLD = {"backfill_templates": ["842bf4127205f98b13b67b1e01879d78eca570079c32f8ad4c0478d950ad7017",
                              "2e2e7bacbb09cfa9ff546969449d32f83a771ca2097cdea2c24b3b4b3d743031"],
       "extract_templates": ["784266f416e784119e204131cd86e0ca2f10c961d1a6fa3e0024d47a369d9e13",
                             "8ac4329abe0d2023f2ea8e498104c905925e22141b38e45d516d87ebda33d319"],
       "passes_digest": "5fdc8d497470edd86c665207f1a64ab40f7b78e800a0532fd77dbdf8102878cc",
       "backfill_digest": "a0d8db8d7e020144f19317e9ba66c164b95d93eb5cc634ef2b5af8f9e8a36f7d",
       "direct_full_digest": "03960df1a69de1b84da5d302dba8494f9b776ce6d6d0f4af0d9b912d44a33694",
       "staged_digest": "0c314d30b317353e3e55782de1f8bd9b16da6907d958de9b97cc290a48f54c44"}      # the values before Amendment (c)


def test_iv_the_sentence_is_in_the_direct_prompt_and_both_harness_backfill_templates_and_the_digests_move():
    from kos_graph.extraction import prompt as prompt_mod
    from kos_graph.harness import passes
    from kos_graph.inbox import backfill
    sentence = "Never give an object the known list holds under another type (not a new type and not the parent of one) as an object of a new type"
    assert sentence in prompt_mod.BACKFILL_PROMPT
    assert all(sentence in passes.template(review=r, backfill=True) for r in (False, True))
    assert all(sentence not in passes.template(review=r, backfill=False) for r in (False, True))
    new = passes.template_digests()
    assert not set(new) & (set(OLD["extract_templates"]) | set(OLD["backfill_templates"]))         # every template moved under Amendment (f): the sentences about reading are gone
    assert passes.passes_digest() != OLD["passes_digest"] and backfill.backfill_digest() != OLD["backfill_digest"]
    # SPEC-069 amendments 37 and 38 change the direct prompts too (task names, deadlines, `given`); test_amendment29 pins them
    assert prompt_mod.digest() != OLD["direct_full_digest"] and prompt_mod.staged_digest() != OLD["staged_digest"]
