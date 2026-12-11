"""SPEC-096 AC-5: everything after the answer is today's code. The same items as a Harness checking run (one answer) and as a direct staged
checking run (a roots answer and a links answer): the drafts are equal but for what part 10 names, and the stores agree."""

import json

from conftest import write_stand_models
from extraction_support import link, obj
from harness_support import HARNESS_MODELS, Q2, items, process, write
from staged_support import roots, links
from test_extraction_cli import CID, QUOTE, URL, NoteLake, last, run

from kos_graph.store import Store

NOT_FOUND = "words that are not in the note at all"
ROOTS = [obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", Q2),
         obj("o5", "organization", "Nowhere Ltd", NOT_FOUND), obj("o4", "spaceship", "Nautilus", QUOTE)]
LINKS = [link("l1", "mentioned_in", "o1", "C-NOTE", QUOTE), link("l2", "mentioned_in", "o5", "C-NOTE", QUOTE)]


def fresh(tmp, capsys, name):
    lake, data = NoteLake(), str(tmp / name)
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data


def only_draft(data):
    store = Store.open(data, write=False)
    return json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"]), store


def test_a_harness_run_and_a_direct_staged_run_of_the_same_items_leave_the_same_draft_and_the_same_objects(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, direct = fresh(tmp_path, capsys, "direct")
    code, out, err = run(["process", "--data", direct, "--mcp", URL, "--test-lake", "--passes", "staged", "--content-id", CID, "--today", "2027-02-01",
                          "--answer-file", f"roots:{write(tmp_path, 'r.json', roots(*ROOTS))}",
                          "--answer-file", f"links:{write(tmp_path, 'l.json', links(*LINKS))}"], lake, capsys)
    assert code == 0 and last(out)["done"] == 1, err[-1500:]
    direct_draft, direct_store = only_draft(direct)
    direct_decided = [l.split("MATCHES_DECIDED")[1].split(" ms=")[0] for l in err.splitlines() if "MATCHES_DECIDED" in l]
    lake2, harness = fresh(tmp_path, capsys, "harness")
    code, out, err = process(lake2, harness, capsys, tmp_path, {1: items(*ROOTS, *LINKS), 2: items(changed=False)})
    assert code == 0 and last(out)["done"] == 1, err[-1500:]
    harness_draft, harness_store = only_draft(harness)
    harness_decided = [l.split("MATCHES_DECIDED")[1].split(" ms=")[0] for l in err.splitlines() if "MATCHES_DECIDED" in l]
    for name in ("extractor_version", "prompt_digest", "prompt_digests", "run", "failures"):
        direct_draft.pop(name, None), harness_draft.pop(name, None)
    import re
    uuid = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
    direct_draft = json.loads(uuid.sub("<id>", json.dumps(direct_draft)))            # the two stands make their own object IDs
    harness_draft = json.loads(uuid.sub("<id>", json.dumps(harness_draft)))
    for a, b in zip(direct_draft["items"], harness_draft["items"]):
        assert a == b, (a, b)
    assert direct_draft == harness_draft
    by_id = {i["id"]: i for i in harness_draft["items"]}
    assert by_id["o5"]["decision"] == "quote_not_found" and by_id["o4"]["dropped"] == "unknown_type" and by_id["l2"]["id"] == "l2"
    strip = lambda rows: [re.sub(r"(run_id|run)=\S+ ", "", row) for row in rows]
    assert direct_decided and strip(direct_decided) == strip(harness_decided)

    def objects(store):
        return sorted((r["type_key"], r["name"]) for r in store.q("SELECT type_key, name FROM idx_objects WHERE owner=0"))

    def assertions(store):
        return sorted((r["relation_key"], r["status"]) for r in store.q("SELECT relation_key, status FROM asrt_assertions"))
    assert objects(direct_store) == objects(harness_store) and assertions(direct_store) == assertions(harness_store)
    assert [n for t, n in objects(harness_store)] == ["Brightwater Ltd", "Kestrel Shelving Ltd"]
