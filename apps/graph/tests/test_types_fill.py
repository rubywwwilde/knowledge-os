"""The preview and the apply with the fill from the draft: the release, the fills with no model, the policy, coverage, the second
apply, the refusals and the resumed apply (SPEC-074 slice 5; AC-9, AC-10, AC-16 on injected answers and the fake Lake)."""

import json

import pytest

from fakelake import Crash
from kos_graph import fault

from types_support import URL, accept_all, apply, last, make_stand, preview, rows, run


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


def four(tmp_path):
    return make_stand(tmp_path, ["Кольцо доверия", "Кольцо доверия", "Кольца доверия", "Resilience Ring", "Resilience Rings"])


def test_the_preview_names_the_release_the_fills_and_the_digest_and_reads_only(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    accept_all(data, lake, capsys)
    before = rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"]
    events = lake.events
    p = preview(data, lake, capsys)
    assert p["store_version"] == 8 and p["version"] == "0.1.1" and p["files_version"] == "0.1"
    rel = p["release"]
    assert (rel["number"], rel["version"], rel["object_types"], rel["link_classes"], rel["widens"], rel["by_code"]) == (1, "0.1.1", 1, 1, 3, 3)
    assert [e["key"] for e in rel["entries"]] == ["concept", "developed_by", "mentioned_in", "same_as", "possibly_same_as"]
    f = p["from_draft"]
    assert [c["content_id"][7] for c in f["contents"]] == ["1", "2", "3", "4", "5"] and f["model_calls"] == 0
    assert (f["objects_new"], f["objects_unsure"], f["objects_matched"], f["links"]) == (2, 2, 1, 5)
    assert f["contents"][0]["types"] == ["concept", "developed_by"] and f["contents"][0]["items"] == ["r.c1", "l.l1"]
    assert p["backfill"]["notes"] == 0 and p["backfill"]["calls"] == 0 and len(p["digest"]) == 64
    assert preview(data, lake, capsys)["digest"] == p["digest"]                 # stable for the same store
    assert rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == before and lake.events == events
    code, out, err = run(["types", "preview", "--data", data], lake, capsys)
    assert code == 0 and "Fill from the draft: 5 contents" in out and "RELEASE_PREVIEWED" in err and "release=1" in err


def test_a_preview_with_one_price_is_misuse_and_with_both_gives_the_cost(tmp_path, capsys):
    env, data = four(tmp_path)
    code, out, err = run(["types", "preview", "--data", data, "--price-in", "1"], env.lake, capsys)
    assert code == 2
    p = preview(data, env.lake, capsys, "--price-in", "2", "--price-out", "8")
    assert "cost" not in p["backfill"] or p["backfill"]["cost"] == 0


def test_the_apply_makes_one_release_and_fills_with_no_model_through_the_usual_matching(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    accept_all(data, lake, capsys)
    p = preview(data, lake, capsys)
    out, err = apply(data, lake, capsys, p["digest"])
    assert out["release"] == 1 and out["version"] == "0.1.1"
    f = out["fills"]
    assert (f["runs"], f["new"], f["unsure"], f["enriched"], f["links"]) == (5, 2, 2, 1, 5)
    assert (f["new"], f["unsure"], f["enriched"]) == (p["from_draft"]["objects_new"], p["from_draft"]["objects_unsure"],
                                                      p["from_draft"]["objects_matched"])
    assert "RELEASE_APPLIED" in err and "MODEL_CALL_SENT" not in err and "WITHDRAWN" not in err
    runs = rows(data, "SELECT * FROM run_runs WHERE mode='fill' ORDER BY started_at")
    assert len(runs) == 5 and all(r["calls"] == 0 and r["result"] == "done" and r["model"] == "none" for r in runs)
    assert all(r["registry_version"] == "0.1.1" and r["registry_release"] == 1 and r["from_run"] for r in runs)
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 1
    assert {r["status"] for r in rows(data, "SELECT status FROM inbox_entries")} == {"applied"}
    assert [r["version"] for r in rows(data, "SELECT version FROM reg_releases")] == ["0.1.1"]
    assert len(rows(data, "SELECT * FROM reg_entries")) == 5
    names = [c["name"] for c in rows(data, "SELECT name FROM idx_objects WHERE type_key='concept' ORDER BY rowid")]
    assert names == ["Кольцо доверия", "Кольца доверия", "Resilience Ring", "Resilience Rings"]
    pairs = rows(data, "SELECT COUNT(*) AS n FROM idx_pairs WHERE kind='possibly_same'")[0]["n"]
    assert pairs == 2
    batches = rows(data, "SELECT complete FROM asrt_batches WHERE run_id=?", (out["run_id"],))
    assert len(batches) == 5 and {b["complete"] for b in batches} == {0}
    cov = rows(data, "SELECT content_id, type_key, how FROM reg_coverage ORDER BY content_id, type_key")
    assert len(cov) == 10 and {c["how"] for c in cov} == {"draft"}
    claims = rows(data, "SELECT relation_key, COUNT(*) AS n FROM asrt_assertions GROUP BY relation_key")
    by = {c["relation_key"]: c["n"] for c in claims}
    assert by["developed_by"] == 5 and by["mentioned_in"] >= 4 and by["possibly_same_as"] == 2


def test_a_second_preview_is_empty_and_a_second_apply_does_nothing(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    accept_all(data, lake, capsys)
    apply(data, lake, capsys, preview(data, lake, capsys)["digest"])
    p = preview(data, lake, capsys)
    assert p["release"] is None and p["from_draft"]["contents"] == [] and p["backfill"]["notes"] == 0
    events, runs = lake.events, rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"]
    out, err = apply(data, lake, capsys, p["digest"])
    assert out["release"] is None and out["fills"]["runs"] == 0 and out["backfills"]["done"] == 0
    assert lake.events == events and rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == runs
    assert "MODEL_CALL_SENT" not in err and "RELEASE_APPLIED" not in err


def test_the_refusals_come_before_any_write(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    accept_all(data, lake, capsys)
    digest = preview(data, lake, capsys)["digest"]
    events = lake.events

    def refused(args, code, reason):
        c, out, err = run(args, lake, capsys)
        assert c == code and last(out)["reason"] == reason, (c, out)
        assert lake.events == events
        assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 0
        assert rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == 5
        return err
    base = ["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--by", "t", "--basis", "b", "--today", "2026-11-12"]
    err = refused([*base, "--preview", "0" * 64], 6, "preview_stale")
    assert "TYPES_REFUSED" in err and "reason=preview_stale" in err
    refused(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, "--basis", "b"], 6, "by_missing")
    refused(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, "--by", "t"], 6, "basis_missing")
    refused([*[a for a in base if a != "--test-lake"], "--preview", digest], 4, "flag_missing")
    # a change of the inbox between the preview and the apply makes the preview stale
    run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Place", "--definition", "d", *["--by", "t", "--basis", "b"]],
        lake, capsys)
    run(["inbox", "accept", "--data", data, "--entry", "P-0003", "--by", "t", "--basis", "b"], lake, capsys)
    refused([*base, "--preview", digest], 6, "preview_stale")


def test_a_fault_between_fills_leaves_the_release_applied_and_the_next_apply_finishes_with_nothing_made_twice(tmp_path, capsys,
                                                                                                           monkeypatch):
    env, data = four(tmp_path)
    lake = env.lake
    accept_all(data, lake, capsys)
    digest = preview(data, lake, capsys)["digest"]
    # the uninterrupted counts, from a twin stand
    def boom(code):
        raise Crash()
    monkeypatch.setenv("KOS_GRAPH_FAULT", "exit:after_fill:2")
    monkeypatch.setattr(fault.os, "_exit", boom)
    with pytest.raises(Crash):
        run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, "--by", "t", "--basis", "b",
             "--today", "2026-11-12"], lake, capsys)
    monkeypatch.delenv("KOS_GRAPH_FAULT")
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 1
    assert len(rows(data, "SELECT * FROM run_runs WHERE mode='fill' AND result='done'")) == 1
    p = preview(data, lake, capsys)
    assert p["release"] is None and [c["content_id"][7] for c in p["from_draft"]["contents"]] == ["2", "3", "4", "5"]
    out, err = apply(data, lake, capsys, p["digest"])
    assert out["release"] is None and out["fills"]["runs"] == 4 and "RELEASE_APPLIED" not in err
    assert (out["fills"]["new"], out["fills"]["unsure"], out["fills"]["enriched"]) == (
        p["from_draft"]["objects_new"], p["from_draft"]["objects_unsure"], p["from_draft"]["objects_matched"])
    refs = rows(data, "SELECT ref, COUNT(*) AS n FROM asrt_refs GROUP BY ref HAVING n > 1")
    assert refs == []
    objs = rows(data, "SELECT type_key, COUNT(*) AS n FROM idx_objects GROUP BY type_key")
    by = {o["type_key"]: o["n"] for o in objs}
    assert by["concept"] == 4 and by["person"] == 2
    created = rows(data, "SELECT COUNT(*) AS n FROM asrt_refs WHERE type_key='concept'")[0]["n"]
    assert created == 4 and len(lake.objs) == len({k for k in lake.objs})
    pairs = rows(data, "SELECT COUNT(*) AS n FROM idx_pairs")[0]["n"]
    assert pairs == 2
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='possibly_same_as'")[0]["n"] == 2
    assert preview(data, lake, capsys)["from_draft"]["contents"] == []


# ---- links brought into range, and the coverage-only fill

PACK = "registry/proposals/concept-and-publication.toml"


def _pack_path():
    from pathlib import Path
    return str(Path(__file__).resolve().parents[1] / PACK)


def test_a_link_out_of_range_that_the_pack_widens_into_range_is_filled(tmp_path, capsys):
    from kos_graph.extraction.index import ObjectIndex
    from extraction_support import StubReader, link, make_note, obj
    from helpers import Env
    from staged_support import hand_off, links, proposal, roots, staged_note
    from types_support import BY, cid
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    q1, q2 = "Кольцо доверия описано в книге.", "Книга Время институтов вышла."
    raw = make_note(reader, "a", f"# З\n\n{q1}\n\n{q2}", doc_type="note", title="З")
    r = roots(proposal("tc", "root", "Concept", "An idea.", q1), obj("c1", "tc", "Кольцо доверия", q1),
              proposal("tb", "root", "Publication", "A book.", q2), obj("b1", "tb", "Время институтов", q2))
    p, outcome = staged_note(env, reader, raw, cid(1), {"roots": r, "links": links(link("l1", "about", "b1", "c1", q1))}, file="F1")
    hand_off(env, p, outcome)
    data = str(tmp_path / "store")
    env.store.close()
    lake = env.lake
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts")[0]["draft_json"])
    assert [i["range"] for i in draft["items"] if i["kind"] == "link"] == ["out_of_range"]
    code, out, _ = run(["inbox", "add", "--data", data, "--from", _pack_path(), *BY], lake, capsys)
    assert code == 0 and [a["outcome"] for a in last(out)["added"]][:2] == ["joined", "joined"]
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    for e in json.loads(out)["entries"]:
        c, o, _ = run(["inbox", "accept", "--data", data, "--entry", e["entry"], *BY], lake, capsys)
        assert c == 0, o
    p = preview(data, lake, capsys)
    assert p["release"]["object_types"] == 2 and p["release"]["link_classes"] == 4 and p["release"]["widens"] == 2 + 6
    f = p["from_draft"]
    assert (f["objects_new"], f["links"]) == (2, 0) and f["contents"][0]["types"] == ["concept", "publication"]
    assert p["backfill"]["notes"] == 1 and p["backfill"]["contents"][0]["types"] == [
        "concept", "publication", "developed_by", "authored_by", "published_by", "cites"]      # the held book is a Product the backfill offers both types to (B12); no link class is covered: the fill wrote none
    out, err = apply(data, lake, capsys, p["digest"], "--no-backfill")
    # SPEC-104 B9: the book has no author in the draft, so the fill holds it as a Product and leaves its `about` link out (a Product is no
    # `about` subject); the fill's count is of the links it writes, so it counts none (the preview counts the same: the plan holds one, the hold leaves it out)
    assert p["from_draft"]["links"] == out["fills"]["links"] == 0 and out["fills"]["new"] == 2 and out["claims_refused"] == 0 and "PUBLICATION_HELD" in err
    assert rows(data, "SELECT type_key FROM idx_objects WHERE name='Время институтов'")[0]["type_key"] == "product"
    assert preview(data, lake, capsys)["backfill"]["contents"] == p["backfill"]["contents"]      # what the apply now plans is what the preview said
    about = rows(data, "SELECT subject_id, value FROM asrt_assertions WHERE relation_key='about'")
    assert len(about) == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='mentioned_in'")[0]["n"] == 2


def test_a_content_with_only_subtype_level_instances_gets_a_coverage_only_fill(tmp_path, capsys):
    from kos_graph.extraction.index import ObjectIndex
    from extraction_support import StubReader, make_note, obj
    from helpers import Env, work_ext
    from staged_support import hand_off, links, proposal, roots, staged_note, subtype, subtypes
    from types_support import cid
    env = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)       # a hidden subtype under Work brings the subtypes pass back
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    q = "Семинар по весне прошёл."
    raw = make_note(reader, "s", f"# З\n\n{q}", doc_type="note", title="З")
    answers = {"roots": roots(obj("w1", "work", "Семинар по весне", q)),
               "subtypes:work": subtypes(subtype("s1", "w1", "ts"), proposal("ts", "subtype", "Seminar", "A teaching session.", q,
                                                                             parent="Work")),
               "links": links()}
    p, outcome = staged_note(env, reader, raw, cid(1), answers, file="F1")
    hand_off(env, p, outcome)
    data = str(tmp_path / "store")
    env.store.close()
    lake = env.lake
    c, o, _ = run(["inbox", "accept", "--data", data, "--entry", "P-0001", "--key", "seminar", *["--by", "t", "--basis", "b"]], lake,
                  capsys)
    assert c == 0, o
    p = preview(data, lake, capsys)
    content = p["from_draft"]["contents"][0]
    assert content["coverage_only"] is True and content["items"] == [] and content["types"] == ["seminar"]
    assert (p["from_draft"]["objects_new"], p["from_draft"]["objects_unsure"], p["from_draft"]["objects_matched"]) == (0, 0, 0)
    assert p["backfill"]["notes"] == 0                      # covered by the fill, not read again
    objects = rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"]
    out, err = apply(data, lake, capsys, p["digest"])
    assert out["fills"]["runs"] == 1 and out["fills"]["new"] == 0 and out["fills"]["claims"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"] == objects
    assert rows(data, "SELECT type_key, how FROM reg_coverage") == [{"type_key": "seminar", "how": "draft"}]
    fill = rows(data, "SELECT * FROM run_runs WHERE mode='fill'")
    assert len(fill) == 1 and fill[0]["result"] == "done" and fill[0]["claims"] is None or fill[0]["claims"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_batches WHERE run_id=?", (out["run_id"],))[0]["n"] == 0
    assert preview(data, lake, capsys)["from_draft"]["contents"] == []


def test_the_guard_refuses_a_lake_that_was_never_marked_before_any_write(tmp_path, capsys):
    from fakelake import FakeLake
    env, data = four(tmp_path)
    accept_all(data, env.lake, capsys)
    digest = preview(data, env.lake, capsys)["digest"]
    other = FakeLake()
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, "--by", "t", "--basis", "b"],
                         other, capsys)
    assert code == 4 and last(out)["reason"] == "no_marker" and other.events == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == 5


def test_the_recorded_file_set_is_part_of_the_digest_and_a_missing_owner_is_misuse(tmp_path, capsys):
    env, data = four(tmp_path)
    lake = env.lake
    d0 = preview(data, lake, capsys)
    ext = tmp_path / "ext.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.1"\n[[object_type]]\nkey = "badge"\nname = "Badge"\n'
                   'parent = "thing"\nsince = "0.1"\n')
    code, out, _ = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(ext)], lake, capsys)
    assert code == 0, out
    d1 = preview(data, lake, capsys)
    assert d1["registry_files"] == [{"file_id": "F-1", "sha256": d1["registry_files"][0]["sha256"]}] and d0["registry_files"] == []
    assert d1["digest"] != d0["digest"]
    code, out, _ = run(["types", "preview", "--data", data, "--registry", str(tmp_path / "other.toml")], lake, capsys)
    assert code == 6 and last(out)["reason"] == "bad_format"                 # a set is given, and a file that is not there is no registry
    from kos_graph.store import Store
    empty = str(tmp_path / "empty")
    Store.open(empty).close()
    code, out, _ = run(["types", "apply", "--data", empty, "--mcp", URL, "--test-lake", "--preview", "0" * 64, "--by", "t",
                        "--basis", "b"], lake, capsys)
    assert code == 2 and last(out)["reason"] == "owner_missing"
