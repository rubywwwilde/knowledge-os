"""SPEC-069 amendment 27 (AC-19): a note is sent only when the models file's egress rule allows its source. A scripted transport stands
in for the network; the module's real request code and the pipeline's real `extract_graph_allows` run. Invented notes only."""

import json

import pytest

from kos_graph.extraction import model as model_mod
from kos_graph.store import Store

from test_amendment4 import CIDS, stand3  # noqa: F401  (three contents that hold the one invented note)
from test_extraction_cli import ANSWER, CID, last, process, run, stand  # noqa: F401
from test_extraction_model import HEAD, JOB, OPENAI, PROMPT, env
from test_openrouter import Stub, priced
from test_types_backfill import apply, preview, prepared

N1, N2 = CIDS[0].split(":")[1], CIDS[1].split(":")[1]


def rule(sources, layers='["synthetic"]', extra="", pages=""):
    body = f'[[egress]]\nto = "openai"\nlayers = {layers}\nmaterial = ["text"]\nsources = "{sources}"\n{extra}'
    if sources == "listed":
        body += f'[[egress.listed]]\nsha256 = "{N1}"\n{pages}'
    return body


OWNER = 'models = ["gpt-6.1-terra"]\nrecorded = "an invented note"\n'


@pytest.fixture
def scripted(monkeypatch):
    monkeypatch.setattr(model_mod, "HttpTransport", Stub)
    Stub.replies, Stub.posted = [], []
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key-value")
    return Stub


def use_file(monkeypatch, tmp_path, text, name="models.toml"):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    monkeypatch.setenv("KOS_MODELS_CONFIG", str(path))
    return path


def two(lake, data, capsys):
    return process(lake, data, capsys, "--content-id", CIDS[0], "--content-id", CIDS[1], "--today", "2027-02-01")


def runs(data):
    s = Store.open(data, write=False)
    try:
        return [(r["source_content_id"], r["result"], r["reason"]) for r in s.q("SELECT * FROM run_runs ORDER BY started_at, rowid")]
    finally:
        s.close()


def test_a_listed_rule_sends_the_listed_note_and_refuses_the_other_before_any_request(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"))
    scripted.replies = [priced(ANSWER, cost=0.001), priced(ANSWER, cost=0.001)]
    code, out, err = two(lake, data, capsys)
    summary = last(out)
    assert code == 7 and (summary["done"], summary["not_done"]) == (1, 1) and len(scripted.posted) == 1
    assert runs(data) == [(CIDS[0], "done", None), (CIDS[1], "not_done", "egress_not_allowed")]
    assert err.count("MODEL_CALL_SENT") == 1 and err.count("EGRESS_REFUSED") == 1
    line = next(l for l in err.splitlines() if "EGRESS_REFUSED" in l)
    started = next(l for l in err.splitlines() if "NOTE_RUN_STARTED" in l and f"content_id={CIDS[1]}" in l)
    run_id = started.split(" run=")[1].split()[0]
    assert f" run={run_id} " in line + " "                                                 # the line carries its note run
    assert "reason=egress_not_allowed" in line and "provider=openai" in line and "model=gpt-6.1-terra" in line and "[IMP:9]" in line
    assert N1 not in line and N2 not in line
    finished = [l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l][-1]
    assert "result=not_done" in finished and "reason=egress_not_allowed" in finished
    writes = len(lake.writes())
    scripted.posted.clear()
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[1], "--again", "--today", "2027-02-01")      # again: still refused
    assert code == 7 and scripted.posted == [] and len(lake.writes()) == writes               # no request, no Lake event


def test_sources_all_sends_both(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("all"))
    scripted.replies = [priced(ANSWER), priced(ANSWER)]
    code, out, err = two(lake, data, capsys)
    assert code == 0 and last(out)["done"] == 2 and len(scripted.posted) == 2 and "EGRESS_REFUSED" not in err


def test_the_owners_layer_gives_the_same_two_results(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    head = HEAD.replace("synthetic", "owner")
    use_file(monkeypatch, tmp, head + OPENAI + JOB + rule("listed", '["owner"]', OWNER))
    scripted.replies = [priced(ANSWER)]
    code, out, err = two(lake, data, capsys)
    assert code == 7 and runs(data) == [(CIDS[0], "done", None), (CIDS[1], "not_done", "egress_not_allowed")] and len(scripted.posted) == 1
    use_file(monkeypatch, tmp, head + OPENAI + JOB + rule("all", '["owner"]', OWNER), "all.toml")
    scripted.replies = [priced(ANSWER), priced(ANSWER)]
    scripted.posted.clear()
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--content-id", CIDS[1], "--again", "--today", "2027-02-01")
    assert code == 0 and last(out)["done"] == 2 and len(scripted.posted) == 2


def test_a_page_limited_entry_does_not_cover_a_note_sent_whole(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed", pages="pages = [1]\n"))
    code, out, err = two(lake, data, capsys)
    assert code == 7 and last(out)["not_done"] == 2 and scripted.posted == []
    assert [r[2] for r in runs(data)] == ["egress_not_allowed", "egress_not_allowed"]


def test_a_staged_run_is_asked_too(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CIDS[1], "--today", "2027-02-01")
    assert code == 7 and scripted.posted == [] and runs(data) == [(CIDS[1], "not_done", "egress_not_allowed")]


def test_a_checking_run_with_an_answer_file_asks_the_question_as_a_real_run_does(stand, capsys, monkeypatch, tmp_path):
    """SPEC-069 amendment 28, revision 2 ("Every run asks, an injected one included"): this test said the checking run skips the question."""
    lake, data, answers, _ = stand
    use_file(monkeypatch, tmp_path, HEAD + OPENAI + JOB + rule("listed"))                 # lists N1 only, never this note
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", "2027-02-01")
    assert code == 7 and "EGRESS_REFUSED" in err and "reason=egress_not_allowed" in err and "ANSWER_INJECTED" not in err
    assert runs(data) == [(CID, "not_done", "egress_not_allowed")] and "EGRESS_DECIDED" not in err
    use_file(monkeypatch, tmp_path, HEAD + OPENAI + JOB + rule("all"), "all.toml")
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", "2027-02-01")
    line = next(l for l in err.splitlines() if "EGRESS_DECIDED" in l)
    assert code == 0 and "scope=all" in line and "injected=1" in line and "also_allowed=" in line and "also_refused=" in line
    assert "EGRESS_REFUSED" not in err and "MODEL_CONFIGURED" in err and "injected=1" in err
    configured = next(l for l in err.splitlines() if "MODEL_CONFIGURED" in l)
    assert "host=" not in configured and "key=" not in configured


def test_the_backfill_of_a_note_the_rule_does_not_list_ends_not_done_with_no_request(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = prepared(stand, capsys)
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"))              # lists only N1, never this note
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], expected=7)
    row = Store.open(data, write=False).one("SELECT result, reason FROM run_runs WHERE mode='backfill'")
    assert (row["result"], row["reason"]) == ("not_done", "egress_not_allowed") and scripted.posted == []
    assert "EGRESS_REFUSED" in err and out["backfills"]["not_done"] == 1


def test_the_backfill_of_a_listed_note_sends_its_request(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = prepared(stand, capsys)
    listed = HEAD + OPENAI + JOB + rule("listed").replace(N1, CID.split(":")[1])
    use_file(monkeypatch, tmp, listed)
    scripted.replies = [priced('{"items": []}')]
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"])
    assert out["backfills"]["done"] == 1 and len(scripted.posted) == 1 and "EGRESS_REFUSED" not in err


def test_a_file_that_broke_after_the_job_was_read_refuses_with_the_files_reason_and_never_raises(tmp_path, capsys, monkeypatch):
    environ = env(tmp_path, HEAD + OPENAI + JOB + rule("all"))
    setup = model_mod.configure(environ, prompt=PROMPT)
    assert model_mod.egress_decision(setup, "sha256:" + N1) is None
    (tmp_path / "models.toml").write_text("version = 99\n")
    reason = model_mod.egress_decision(setup, "sha256:" + N1)
    assert reason not in (None, "egress_not_allowed")
    (tmp_path / "models.toml").write_text(HEAD + OPENAI + '[jobs.extract_graph]\nuse = ["openai:another"]\n' + rule("all"))
    assert model_mod.egress_decision(setup, "sha256:" + N1) == "model_not_configured"

    class Raises:
        def extract_graph_allows(self, *args):
            raise RuntimeError("boom")
    setup.module = Raises()
    assert model_mod.egress_decision(setup, "sha256:" + N1) == "config_unreadable"
    assert "EGRESS_REFUSED" in capsys.readouterr().err


def test_the_loader_requires_the_new_function(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("def extract_graph_job(e):\n    return {}\n\ndef resolve_key(j, e):\n    return {}\n")
    assert model_mod.load_module(module) is None
    module.write_text(module.read_text() + "\ndef extract_graph_allows(j, d, e):\n    return {}\n")
    assert model_mod.load_module(module) is not None


# ---- the leak case: what a request carries of other notes under `scope: listed` ------------------------------------------------------

from kos_graph.extraction.index import ObjectIndex  # noqa: E402
from kos_graph.inbox import read  # noqa: E402

from extraction_support import obj  # noqa: E402
from staged_support import links, proposal, roots  # noqa: E402
from test_extraction_cli import QUOTE  # noqa: E402

LEAK = json.dumps({"items": [{"id": "o1", "kind": "object", "type": "organization", "name": "Kestrel Shelving Ltd",
                              "aliases": ["Zorblax Holdings"], "match": "new", "quote": QUOTE}]})
AGAIN = json.dumps({"items": [{"id": "o1", "kind": "object", "type": "organization", "name": "Kestrel Shelving Ltd",
                               "aliases": [], "match": "new", "quote": QUOTE}]})


def test_the_leak_case_a_narrowed_file_keeps_what_came_from_another_note_out_of_the_request(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    scripted.bodies = []
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("all"))
    scripted.replies = [priced(LEAK)]
    assert process(lake, data, capsys, "--content-id", CIDS[1], "--today", "2027-02-01")[0] == 0          # N2 under `all`
    # SPEC-326: a model alias the note does not hold is dropped, so N2's form is put in the store as an earlier run of N2 left it
    store = Store.open(data)
    index = ObjectIndex(store)
    kestrel = next(k for k in index.all("organization") if k.name == "Kestrel Shelving Ltd")
    run_n2 = store.one("SELECT run FROM run_runs WHERE source_content_id=? ORDER BY started_at DESC, rowid DESC", (CIDS[1],))["run"]
    with store.tx():
        index.add_alias(kestrel.object_id, "Zorblax Holdings", run_n2)
    store.close()
    scripted.replies, scripted.bodies = [priced(AGAIN)], []
    assert process(lake, data, capsys, "--content-id", CIDS[0], "--again", "--today", "2027-02-01")[0] == 0   # control: still `all`
    assert "Zorblax Holdings" in scripted.bodies[0].decode()                  # the form of N2 does reach the request when all is allowed
    persons = Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM idx_objects")[0]["n"]
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"), "narrow.toml")                           # the file narrowed to N1
    scripted.replies, scripted.bodies = [priced(AGAIN)], []
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--again", "--today", "2027-02-01")
    assert code == 0 and len(scripted.bodies) == 1
    body = scripted.bodies[0].decode()
    assert "Zorblax" not in body                                               # no form of N2 in the request
    s = Store.open(data, write=False)
    run_id = s.one("SELECT run FROM run_runs WHERE source_content_id=? ORDER BY started_at DESC, rowid DESC", (CIDS[0],))["run"]
    stored = " ".join(r["text"] for r in s.q("SELECT text FROM draft_blocks WHERE run=?", (run_id,)))
    assert "Zorblax" not in stored and "Kestrel Shelving Ltd |" not in stored       # N1's stored candidate block shows neither the object nor its alias
    line = next(l for l in err.splitlines() if "BLOCKS_FILTERED" in l)
    assert "scope=listed" in line and "objects_withheld=1" in line and "[IMP:7]" in line
    item = next(i for i in json.loads(s.one("SELECT draft_json FROM draft_drafts WHERE run=?", (run_id,))["draft_json"])["items"]
                if i["id"] == "o1")
    assert (item["decision"], item["layer"]) == ("enriched", "rule")           # code's matching after the call still uses the whole index
    assert s.q("SELECT COUNT(*) AS n FROM idx_objects")[0]["n"] == persons
    s.close()


def test_a_scope_all_file_filters_nothing_and_logs_nothing(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("all"))
    scripted.replies = [priced(LEAK), priced(AGAIN)]
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[1], "--content-id", CIDS[0], "--today", "2027-02-01")
    assert code == 0 and "BLOCKS_FILTERED" not in err


def test_the_inbox_blocks_are_filtered_by_the_origin_of_their_entries_and_forms(stand3, scripted, capsys, monkeypatch):
    lake, data, tmp = stand3
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("all"))
    answer = roots(proposal("gp", "root", "Gadget", "A device.", QUOTE), proposal("wp", "root", "Widget", "A tool.", QUOTE),
                   obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE),
                   obj("o2", "gp", "Gadget one", QUOTE), obj("o3", "wp", "Widget one", QUOTE))     # each proposal is used (SPEC-104 C10.3)
    scripted.replies = [priced(answer), priced(links())]
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CIDS[1], "--today", "2027-02-01")   # N2, under all
    assert code == 0, (out, err[-600:])
    pack = tmp / "pack.toml"
    pack.write_text('format = "kos-graph.inbox-pack/1"\n\n[[entry]]\nkind = "object_type"\nlevel = "root"\nkey = "concept"\n'
                    'name = "Concept"\ndefinition = "An idea."\n')
    assert run(["inbox", "add", "--data", data, "--from", str(pack), "--by", "t", "--basis", "b"], lake, capsys)[0] == 0
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    ids = {e["name"]: e["entry"] for e in json.loads(out)["entries"]}
    assert run(["inbox", "reject", "--data", data, "--entry", ids["Widget"], "--by", "t", "--basis", "b"], lake, capsys)[0] == 0
    s = Store.open(data, write=False)
    assert "Gadget" in read.pending_block(s, "root") and "Widget" in read.do_not_propose_block(s, "root")      # unfiltered, they show
    s.close()
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule("listed"), "narrow.toml")                               # narrowed to N1
    scripted.replies, scripted.bodies = [priced(roots(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE))), priced(links())], []
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CIDS[0], "--today", "2027-02-01")
    assert code == 0, (out, err[-600:])
    first = scripted.bodies[0].decode()
    assert "Gadget" not in first and "Widget" not in first and "Concept" in first         # the pack's entry is present, N2's are not
    line = [l for l in err.splitlines() if "BLOCKS_FILTERED" in l][-1]
    assert "scope=listed" in line and int(line.split("entries_withheld=")[1].split()[0]) >= 2


def test_the_backfills_known_block_shows_only_what_an_allowed_source_gave(tmp_path):
    from kos_graph import registry
    from kos_graph.extraction import egress, persist
    from kos_graph.inbox import backfill as backfill_mod
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    with s.tx():
        for run, cid in (("rn1", CIDS[0]), ("rn2", CIDS[1])):
            persist.start_run(s, run=run, run_id="r", trigger="cli", content_id=cid, note_content_id="n", epoch=1,
                              extractor_version="3.3", prompt_digest="d", registry_version="0.1", model="m", injected=False)
        ix.add_object("person", "Owner Invented", ["I"], run="owner-run", owner=True)          # no note run: allowed
        ix.add_object("organization", "Own Source Org", ["Own Alias"], run="rn1")
        mixed = ix.add_object("organization", "Mixed Org", [], run="rn1")
        ix.add_alias(mixed.object_id, "Alias From Other", "rn2")
        ix.add_object("organization", "Other Source Org", ["Other Alias"], run="rn2")
    allowance = egress.Allowance(s, CIDS[0], {N1: True, N2: False})
    item = backfill_mod.BackfillItem("c", "n", 1, "none", {"items": []}, "0.1", ("d",), ["organization"], [], frozenset(["organization"]), 1)
    lines, labels, cut = backfill_mod.known_block(s, ix, registry.load_with_base([]), item, "text", None, allowance=allowance)
    text = "\n".join(lines)
    assert "Own Source Org" in text and "Own Alias" in text and "Owner Invented" in text and "Mixed Org" in text
    assert "Other Source Org" not in text and "Other Alias" not in text and "Alias From Other" not in text
    assert allowance.objects_withheld == 1 and allowance.forms_withheld == 3          # the object's two forms, and the other note's alias
    s.close()


def test_a_speech_note_under_a_file_with_no_transcripts_rule_ends_skipped_with_the_refusal_logged_and_no_request(tmp_path, monkeypatch, capsys):
    """SPEC-069 amendment 34 (AC-19's speech case): this test said a speech note ends `reader_not_supported` before any egress call; the
    note is now read, the question is asked with `transcripts`, and a file whose rule names `text` only refuses it."""
    from kos_graph.extraction import run as run_mod
    from extraction_support import StubReader, params
    from helpers import Env
    from test_amendment34 import CALL, NOTES
    environ = env(tmp_path, HEAD + OPENAI + JOB + rule("all"))
    setup = model_mod.configure(environ, prompt=PROMPT)
    calls = []
    real = setup.module

    class Spy:
        def extract_graph_allows(self, *args, **kwargs):
            calls.append(args)
            return real.extract_graph_allows(*args, **kwargs)
    setup.module = Spy()
    e = Env(tmp_path / "e", level=4)
    capsys.readouterr()
    p = params(e.store, model_mod.ModelSource(setup, None), StubReader(), setup=setup)
    outcome = run_mod.process_note(p, content_id=CALL, note=NOTES["call.md"], epoch=1, file="F", modified_at="2027-01-15T09:30:00Z")
    err = capsys.readouterr().err
    assert (outcome.result, outcome.reason) == ("skipped", "transcripts_not_allowed")
    assert [c[3] for c in calls] == ["transcripts"]                                  # asked once, with the transcript material
    assert "EGRESS_REFUSED" in err and "material=transcripts" in err and "reason=egress_not_allowed" in err
    assert "NOTE_RUN_SKIPPED" in err and "reason=transcripts_not_allowed" in err and "MODEL_CALL_SENT" not in err


def test_the_graph_asks_for_text_and_judges_its_other_sources_as_text(tmp_path):
    environ = env(tmp_path, HEAD + OPENAI + JOB + rule("all"))
    setup = model_mod.configure(environ, prompt=PROMPT)
    seen = []

    class Spy:
        def extract_graph_allows(self, job, digest, environ, material, also=()):
            seen.append((digest, material, dict(also)))
            return {"allowed": True, "scope": "all", "also": {}}
    setup.module = Spy()
    assert model_mod.egress_check(setup, CIDS[0], [N2])[0] is None
    assert seen == [(N1, "text", {N2: "text"})]
