"""SPEC-104 part A (AC-1 to AC-5): a recording the Harness described is a transcript to the graph. Invented notes (the pipeline's base
generator with the header kind changed), fake Lakes and fake models modules; no network, no model."""

import hashlib
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "scenarios"))

from spec097_base_generator import make_note as make_format2  # noqa: E402

from kos_graph import log  # noqa: E402
from kos_graph.errors import LakeProtocolError, LakeRefused, LakeServerFault, LakeUnreachable  # noqa: E402
from kos_graph.extraction import egress as egress_mod, material as material_mod, model as model_mod, note as note_mod, persist, run as run_mod  # noqa: E402
from kos_graph.extraction.index import ObjectIndex  # noqa: E402
from kos_graph.store import Store  # noqa: E402

from conftest import write_stand_models  # noqa: E402
from extraction_support import StubReader, answer, make_note as make_compact, obj, params  # noqa: E402
from harness_support import HARNESS_MODELS, good  # noqa: E402
from helpers import Env  # noqa: E402
from test_amendment34 import ALL_TRANSCRIPTS, NOTES as SPEECH_NOTES, TEXT_ONLY, models_env, run_in  # noqa: E402
from test_egress import use_file  # noqa: E402
from test_extraction_cli import ANSWER, CID, NOTE, QUOTE, URL, NoteLake, last, process, run  # noqa: E402
from test_extraction_note import versioned_note  # noqa: E402

SOURCE = 'Kestrel Shelving Ltd (the "Supplier") signed with Brightwater Ltd (the "Client") on a call.\n'
CLIENT = '(the "Client")'
REC_CID = CID                                         # the header's `sha256` of the notes below
TODAY = "2027-02-01"


@pytest.fixture(autouse=True)
def keep_the_log_state():
    saved = dict(log._STATE)
    yield
    log._STATE.clear()
    log._STATE.update(saved)


# ---- invented notes ---------------------------------------------------------------------------------------------------------------------

def format2(kind="media", source=SOURCE, digest=None):
    raw = make_format2(source, cuts=[0], eligible_runs=[(0, len(source.encode()))],
                       mentions=[dict(name="Kestrel Shelving Ltd", type="organization", quotes=["Kestrel Shelving Ltd"])])
    raw = raw.replace(b"\nkind: text", f"\nkind: {kind}".encode(), 1)
    if digest:
        raw = raw.replace(b"\nsha256: " + b"a" * 64, f"\nsha256: {digest}".encode(), 1)
    return raw


def format1(kind="media", source=b"# Workshop\nMarlow.\n"):
    raw = versioned_note(source)
    return raw.replace(b"kind: text\n", f"kind: {kind}\neligible_runs: [[0, {len(source)}]]\n".encode(), 1)


def compact(kind):
    reader = StubReader()
    raw = make_compact(reader, f"c-{kind}", "A call. Kestrel Shelving Ltd sent the plan.", orgs=["Kestrel Shelving Ltd"])
    reader.notes[raw]["header"]["kind"] = kind
    return reader, raw


# ---- AC-1: the material of a note ----------------------------------------------------------------------------------------------------------

def test_ac1_a_format_2_note_of_kind_media_is_a_transcript_and_any_other_kind_is_text():
    reads = {kind: note_mod.read_note_bytes(format2(kind)) for kind in ("media", "text", "pdf", "image")}
    assert {kind: read.material for kind, read in reads.items()} == {"media": "transcripts", "text": "text", "pdf": "text", "image": "text"}
    media, pdf = reads["media"], reads["pdf"]            # nothing else of the reading changes: the same text, digest and seeds as the same note of another kind
    assert (media.eligible.text, media.eligible.sha256, media.seeds.mentions(), media.doc_type) == \
        (pdf.eligible.text, pdf.eligible.sha256, pdf.seeds.mentions(), pdf.doc_type)
    assert media.eligible.text == SOURCE and media.seeds.mentions() == [("Kestrel Shelving Ltd", "organization")]


def test_ac1_a_format_1_note_of_kind_media_is_a_transcript_and_any_other_kind_is_text():
    reads = {kind: note_mod.read_note_bytes(format1(kind)) for kind in ("media", "pdf")}
    assert (reads["media"].material, reads["pdf"].material) == ("transcripts", "text")
    assert note_mod.read_note_bytes(versioned_note(b"# Workshop\nMarlow.\n")).material == "text"          # kind: text
    assert reads["media"].eligible.sha256 == reads["pdf"].eligible.sha256 and reads["media"].seeds.mentions() == reads["pdf"].seeds.mentions()


def test_ac1_a_compact_note_of_kind_media_is_a_transcript_and_a_speech_note_stays_one():
    for kind, material in (("media", "transcripts"), ("text", "text"), ("pdf", "text")):
        reader, raw = compact(kind)
        assert note_mod.read_note_bytes(raw, reader).material == material
    assert note_mod.read_note_bytes(SPEECH_NOTES["call.md"], StubReader()).material == "transcripts"


# ---- AC-2: both routes ask the transcripts question and run only when a rule allows it -------------------------------------------------------

class Rules:
    """A fake models module: each job's answer by the material, and what it was asked (job, material, the sources judged)."""

    def __init__(self, harness="allow", direct="allow"):
        self.by_job, self.seen = {"extract_graph_harness": harness, "extract_graph": direct}, []

    def extract_graph_allows(self, job, digest, environ, material, also, name="extract_graph"):
        self.seen.append((name, material, dict(also)))
        what = self.by_job[name]
        if what == "allow":
            return {"allowed": True, "scope": "all", "also": {d: True for d in also}}
        if what == "rule":
            return {"allowed": False}                       # no `refused` key: the rule does not allow it
        return {"refused": what}                            # a configuration refusal


def setups(rules, same=False):
    harness = model_mod.Setup(job={"provider": "p"}, key=None, model="m-harness", host="h", layer="synthetic", module=rules, environ={})
    direct = model_mod.Setup(job={"provider": "p"}, key=None, model="m-harness" if same else "m-direct", host="h", layer="synthetic",
                             module=rules, environ={})
    return harness, direct


class FakeHarness:
    def __init__(self, setup):
        from kos_graph.harness.sampling import Sampling
        self.setup = setup
        self.sampling = Sampling()          # SPEC-104 C7: the route carries its settings; this fake keeps today's defaults

    def tally(self, run):
        return {"harness_passes": 0, "harness_cost": 0.0}


@pytest.fixture
def reached(monkeypatch):
    """The Harness route reaches its input files only past the egress question: stop there, and say so with `harness_input_limit`."""
    from kos_graph.harness import assemble, inputs

    def stop(*args, **kwargs):
        raise inputs.InputLimit("stop")
    monkeypatch.setattr(assemble, "note_task", stop)


def harness_run(tmp_path, rules, *, same=False, note=None, content_id=REC_CID, store_setup=None):
    e = store_setup or Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Owner Invented", [], run=None, owner=True)
    harness_setup, direct_setup = setups(rules, same)
    p = params(e.store, model_mod.InjectedSource([answer()]), None, setup=direct_setup, passes="staged", harness=FakeHarness(harness_setup))
    out = run_mod.process_note(p, content_id=content_id, note=note or format2(), epoch=1)
    return e, out


@pytest.mark.parametrize("harness,direct,same,expected", [
    ("rule", "allow", True, ("skipped", "transcripts_not_allowed")),          # no rule for the Harness job
    ("allow", "allow", True, ("not_done", "harness_input_limit")),            # allowed: past the egress question, to the input files
    ("customer_layer_cloud", "allow", True, ("not_done", "customer_layer_cloud")),
    ("allow", "rule", False, ("skipped", "transcripts_not_allowed")),         # the second question refuses by the rule
    ("allow", "customer_layer_cloud", False, ("not_done", "customer_layer_cloud")),     # ... by the configuration
    ("allow", "model_not_configured", False, ("not_done", "model_not_configured")),
    ("customer_layer_cloud", "rule", False, ("not_done", "customer_layer_cloud")),      # the first question refuses: the second is not asked
    ("rule", "customer_layer_cloud", False, ("skipped", "transcripts_not_allowed")),
    ("allow", "allow", False, ("not_done", "harness_input_limit")),
])
def test_ac2_the_harness_route_asks_for_a_transcript_and_the_answer_that_refused_decides(tmp_path, reached, capsys, harness, direct, same, expected):
    rules = Rules(harness, direct)
    e, out = harness_run(tmp_path, rules, same=same)
    err = capsys.readouterr().err
    assert (out.result, out.reason) == expected
    assert "harness_material_refused" not in err and "HARNESS_PASS_STARTED" not in err
    assert {material for _, material, _ in rules.seen} == {"transcripts"}
    asked = [name for name, _, _ in rules.seen]
    assert asked == (["extract_graph_harness"] if same or harness != "allow" else ["extract_graph_harness", "extract_graph"])
    assert e.store.one("SELECT material FROM run_runs")["material"] == "transcripts"


def test_ac2_a_text_note_on_the_harness_route_asks_for_text_as_before(tmp_path, reached):
    rules = Rules()
    _, out = harness_run(tmp_path, rules, note=format2("text"), same=True)
    assert (out.reason, [m for _, m, _ in rules.seen]) == ("harness_input_limit", ["text"])


def test_ac2_a_material_that_is_neither_text_nor_transcripts_is_still_refused_on_the_harness_route(tmp_path, reached, capsys, monkeypatch):
    real = note_mod.read_note_bytes

    def pages(*args, **kwargs):
        read = real(*args, **kwargs)
        read.material = "pages"
        return read
    monkeypatch.setattr(note_mod, "read_note_bytes", pages)
    rules = Rules()
    _, out = harness_run(tmp_path, rules)
    assert (out.result, out.reason) == ("not_done", "harness_material_refused") and rules.seen == []
    assert "HARNESS_REFUSED" in capsys.readouterr().err


def test_ac2_a_recording_on_the_direct_route_is_skipped_without_a_transcripts_rule_and_runs_with_it(tmp_path, capsys):
    for text, expected in ((TEXT_ONLY, "skipped"), (ALL_TRANSCRIPTS, "handoff")):
        rules = Rules()
        e = Env(tmp_path / expected, level=4)
        with e.store.tx():
            ObjectIndex(e.store).add_object("person", "Owner Invented", [], run=None, owner=True)
        (tmp_path / expected).mkdir(exist_ok=True)
        setup = model_mod.configure_injected(models_env(tmp_path / expected, text))
        capsys.readouterr()
        _, out = run_in(e, setup, format2(), REC_CID, [ANSWER], None, passes="single")
        err = capsys.readouterr().err
        assert out.result == expected
        assert "material=transcripts" in err and e.store.one("SELECT material FROM run_runs")["material"] == "transcripts"
        if expected == "skipped":
            assert out.reason == "transcripts_not_allowed" and "EGRESS_REFUSED" in err and "MODEL_CALL" not in err
        else:
            assert "[EGRESS_DECIDED]" in err


# the same, end to end through `process` on the Harness route (a checking run) and the direct route

def served_page(data, args, *, state="ready", final=True, claimed=None, epoch=1):
    offset = args.get("offset", 0)
    chunk = data[offset:offset + args["maxBytes"]]
    nxt = offset + len(chunk) if offset + len(chunk) < len(data) else None
    body = {"found": True, "note": {"contentId": claimed or "sha256:" + hashlib.sha256(data).hexdigest(), "bytes": len(data), "epoch": epoch},
            "state": state, "final": final, "page": {"offset": offset, "bytes": len(chunk), "next": nxt}}
    return {"content": [{"type": "text", "text": json.dumps(body)}, {"type": "text", "text": chunk.decode()}]}


class Served:
    """Puts notes on a fake Lake by content ID: bytes (a ready, final note), `("notfinal", bytes)`, `("absent", reason)`, `("digest", bytes)`
    (a note whose digest is not its content ID) or `("raise", error)`. Anything else goes to the Lake's own answer."""

    def __init__(self, lake, notes=None):
        self.lake, self.notes, self.reads = lake, dict(notes or {}), []
        self.inner = getattr(lake, "call_raw", None)
        lake.call_raw = self.call_raw

    def call_raw(self, tool, args):
        content_id = args.get("contentId")
        if tool == "read_note" and content_id in self.notes:
            self.reads.append(content_id)
            self.lake.calls.append((tool, dict(args)))
            what = self.notes[content_id]
            if isinstance(what, bytes):
                return served_page(what, args)
            kind, value = what
            if kind == "raise":
                raise value
            if kind == "absent":
                return {"content": [{"type": "text", "text": json.dumps({"found": False, "reason": value})}]}
            if kind == "notfinal":
                return served_page(value, args, state="pending", final=False)
            return served_page(value, args, claimed="sha256:" + "0" * 64)          # "digest"
        return self.inner(tool, args)


def lake_stand(tmp_path, capsys, monkeypatch, lake, models=None):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    if models:
        use_file(monkeypatch, tmp_path, models)
    answers = tmp_path / "a.json"
    answers.write_text(ANSWER)
    return data, str(answers)


def runs_of(data, where="1=1"):
    s = Store.open(data, write=False)
    try:
        return [(r["source_content_id"], r["result"], r["reason"], r["material"]) for r in
                s.q(f"SELECT * FROM run_runs WHERE {where} ORDER BY started_at, rowid")]
    finally:
        s.close()


def harness_models(openrouter=("text",), openai=None):
    """The stand's Harness models file; with `openai` a second provider carries the direct job, so the two jobs differ."""
    rule = lambda to, materials: f'[[egress]]\nto = "{to}"\nlayers = ["synthetic"]\nmaterial = {json.dumps(list(materials))}\nsources = "all"\n'
    text = HARNESS_MODELS.split("[[egress]]")[0] + rule("openrouter", openrouter)
    if openai is not None:
        text = text.replace('[jobs.extract_graph]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]',
                            '[providers.openai]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://api.openai.com/v1"\n'
                            'key = { env = "INVENTED_KEY_VAR" }\n[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]') + rule("openai", openai)
    return text


def harness_process(lake, data, capsys, tmp_path, *more, content=CID):
    files = []
    for number, text in ((1, good()), (2, json.dumps({"items": [], "changed": False}))):
        path = tmp_path / f"h{number}.json"
        path.write_text(text)
        files += ["--answer-file", f"{number}:{path}"]
    return run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", "0.5", "--content-id", content,
                "--today", TODAY, *files, *more], lake, capsys)


@pytest.mark.parametrize("openrouter,openai,expected", [
    (("text",), None, ("skipped", "transcripts_not_allowed", 0)),
    (("text", "transcripts"), None, ("done", None, 1)),
    (("text", "transcripts"), ("text", "transcripts"), ("done", None, 2)),          # the jobs differ: one question for each
    (("text", "transcripts"), ("text",), ("skipped", "transcripts_not_allowed", 1)),   # the first allows, the second refuses by the rule
    (("text",), ("text", "transcripts"), ("skipped", "transcripts_not_allowed", 0)),
])
def test_ac2_process_on_the_harness_route_sends_a_recording_only_by_a_transcripts_rule(tmp_path, capsys, monkeypatch, openrouter, openai, expected):
    lake = NoteLake()
    Served(lake, {CID: format2()})
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake, harness_models(openrouter, openai))
    code, out, err = harness_process(lake, data, capsys, tmp_path)
    result, reason, decided = expected
    assert [(r[1], r[2], r[3]) for r in runs_of(data)] == [(result, reason, "transcripts")]
    assert "harness_material_refused" not in err
    assert err.count("[EGRESS_DECIDED]") - err.count("material=text") == decided
    assert all("material=transcripts" in line for line in err.splitlines() if "[EGRESS_DECIDED]" in line)
    if result == "skipped":
        assert "material=transcripts reason=egress_not_allowed" in err and "NOTE_RUN_SKIPPED" in err and "HARNESS_PASS_STARTED" not in err
        assert code == 0 and last(out)["skipped"] == 1
    else:
        assert code == 0 and last(out)["done"] == 1 and "HARNESS_PASS_STARTED" in err


def test_ac2_process_on_the_harness_route_runs_a_text_note_as_today(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake, harness_models(("text",)))
    code, out, err = harness_process(lake, data, capsys, tmp_path)
    assert code == 0 and last(out)["done"] == 1 and "material=text" in err and "material=transcripts" not in err


def test_ac2_process_on_the_direct_route_sends_a_recording_only_by_a_transcripts_rule(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    Served(lake, {CID: format2()})
    data, answers = lake_stand(tmp_path, capsys, monkeypatch, lake, TEXT_ONLY)
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    assert code == 0 and last(out)["skipped"] == 1 and "material=transcripts reason=egress_not_allowed" in err
    assert runs_of(data) == [(CID, "skipped", "transcripts_not_allowed", "transcripts")]
    use_file(monkeypatch, tmp_path, ALL_TRANSCRIPTS, "yes.toml")
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    assert code == 0 and last(out)["done"] == 1 and "[EGRESS_DECIDED]" in err and "material=transcripts" in err
    assert runs_of(data)[-1] == (CID, "done", None, "transcripts")


# the backfill

def backfill_stand(tmp_path, capsys, monkeypatch, models_during, models_for_apply):
    from test_types_backfill import BY, prepared
    lake = NoteLake()
    Served(lake, {CID: format2()})
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake, models_during)
    prepared((lake, data, None, tmp_path), capsys)
    use_file(monkeypatch, tmp_path, models_for_apply, "apply.toml")
    return lake, data


def apply_harness(lake, data, capsys, tmp_path, expected):
    from test_types_backfill import GOOD, answers_dir, apply, preview
    digest = preview(lake, data, capsys)["digest"]
    return apply(lake, data, capsys, digest, "--route", "harness", "--spend-cap", "0.5", "--answer-dir", answers_dir(tmp_path, GOOD), expected=expected)


@pytest.mark.parametrize("apply_models,expected", [
    (harness_models(("text",)), ("skipped", "transcripts_not_allowed")),
    (harness_models(("text", "transcripts")), ("done", None)),
    (harness_models(("text", "transcripts"), ("text",)), ("skipped", "transcripts_not_allowed")),
    (harness_models(("text", "transcripts"), ("text", "transcripts")), ("done", None)),
])
def test_ac2_the_backfill_on_the_harness_route_asks_for_a_transcript_as_a_note_run_does(tmp_path, capsys, monkeypatch, apply_models, expected):
    both = harness_models(("text", "transcripts"), ("text", "transcripts"))
    lake, data = backfill_stand(tmp_path, capsys, monkeypatch, both, apply_models)
    capsys.readouterr()
    out, err = apply_harness(lake, data, capsys, tmp_path, 0)
    row = Store.open(data, write=False).one("SELECT result, reason, material FROM run_runs WHERE mode='backfill'")
    assert (row["result"], row["reason"], row["material"]) == (*expected, "transcripts")
    assert "harness_material_refused" not in err
    if expected[0] == "skipped":
        assert "material=transcripts reason=egress_not_allowed" in err and "HARNESS_PASS_STARTED" not in err
    else:
        assert "[EGRESS_DECIDED]" in err and "material=transcripts" in err


def test_ac2_the_backfill_ends_by_the_answer_that_refused_a_configuration_refusal_of_the_second_job_is_not_done(tmp_path, capsys, monkeypatch):
    both = harness_models(("text", "transcripts"), ("text", "transcripts"))
    lake, data = backfill_stand(tmp_path, capsys, monkeypatch, both, both)
    real = model_mod.egress_check
    monkeypatch.setattr(model_mod, "egress_check", lambda setup, *a, **k: ("customer_layer_cloud", {"refused": "customer_layer_cloud"}))
    out, err = apply_harness(lake, data, capsys, tmp_path, 7)
    row = Store.open(data, write=False).one("SELECT result, reason, material FROM run_runs WHERE mode='backfill'")
    assert (row["result"], row["reason"], row["material"]) == ("not_done", "customer_layer_cloud", "transcripts")
    assert "transcripts_not_allowed" not in err
    monkeypatch.setattr(model_mod, "egress_check", real)


# ---- AC-3: the stored runs are relabelled once, from their notes, behind the guard, with no model call ---------------------------------------

def cid(character):
    return "sha256:" + character * 64


S = {name: cid(c) for name, c in dict(rec="1", txt="2", speech="3", trash="4", gone="5", notfinal="6", null="7").items()}
TEXT_NOTE = format2("text", digest="b" * 64)
REC_NOTE = format2("media", digest="b" * 64)


def seed(store, source, *materials):
    """Runs as an earlier build stored them: `done`, with the material it recorded (None: an earlier row or a fill run)."""
    with store.tx():
        for number, material in enumerate(materials):
            run_id = f"{source[7:13]}-{number}-{uuid.uuid4().hex[:8]}"
            persist.start_run(store, run=run_id, run_id="r", trigger="cli", content_id=source, note_content_id=cid("e"), epoch=1,
                              extractor_version="3.12", prompt_digest="d", registry_version="1", model="m", injected=True)
            store.conn.execute("UPDATE run_runs SET result='done', material=? WHERE run=?", (material, run_id))


def seed_all(data):
    store = Store.open(data)
    seed(store, S["rec"], "text", "text")
    seed(store, S["txt"], "text")
    seed(store, S["speech"], "transcripts", "text")
    seed(store, S["trash"], "text")
    seed(store, S["gone"], None)
    seed(store, S["notfinal"], "text")
    seed(store, S["null"], None, None)
    store.close()


def served_notes(lake):
    return Served(lake, {S["rec"]: REC_NOTE, S["txt"]: TEXT_NOTE, S["trash"]: ("absent", "file_trashed"), S["gone"]: ("absent", "no_note"),
                         S["notfinal"]: ("notfinal", TEXT_NOTE), S["null"]: TEXT_NOTE})


def snapshot(data):
    s = Store.open(data, write=False)
    try:
        runs = {}
        for r in s.q("SELECT source_content_id, material FROM run_runs ORDER BY rowid"):
            runs.setdefault(r["source_content_id"], []).append(r["material"])
        return (runs, s.q("SELECT run, source_content_id, from_material, to_material FROM run_material_changes ORDER BY change_id"),
                {r["source_content_id"]: (r["outcome"], r["material"]) for r in s.q("SELECT * FROM run_material_checks")}, s.meta("material_checked"))
    finally:
        s.close()


RELABEL = ["store", "relabel-material", "--url", URL, "--test-lake"]


def test_ac3_the_runs_of_a_recording_are_relabelled_once_from_its_note_and_what_cannot_be_settled_is_read_again(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake)
    seed_all(data)
    served = served_notes(lake)
    writes, args = len(lake.writes()), [*RELABEL, "--data", data]
    code, out, err = run(args, lake, capsys)
    runs, changes, checks, flag = snapshot(data)
    line = last(out)
    assert code == 0 and flag is None and line["material_checked"] is False
    assert line["material_relabel"] == {"sources_read": 6, "sources_transcripts": 1, "sources_text": 2, "sources_unknown": 2, "sources_unsettled": 1,
                                        "runs_relabelled": 5}
    assert runs == {S["rec"]: ["transcripts"] * 2, S["txt"]: ["text"], S["speech"]: ["transcripts", "text"], S["trash"]: ["unknown"],
                    S["gone"]: ["unknown"], S["notfinal"]: ["unknown"], S["null"]: [None, None]}
    assert len(changes) == 5 and {(c["from_material"], c["to_material"]) for c in changes} == {("text", "transcripts"), ("text", "unknown"),
                                                                                              (None, "unknown")}
    assert checks == {S["rec"]: ("read", "transcripts"), S["txt"]: ("read", "text"), S["trash"]: ("gone", None), S["gone"]: ("gone", None),
                      S["null"]: ("read", "text")}                  # not the not-final source; not the speech source, which has a transcripts row
    assert S["speech"] not in served.reads and sorted(served.reads) == sorted(S[k] for k in ("rec", "txt", "trash", "gone", "notfinal", "null"))
    assert "[MATERIAL_RELABEL_STARTED]" in err and "sources=6 again=0" in err and "[MATERIAL_RELABEL_FINISHED]" in err and "runs_relabelled=5" in err
    assert len(lake.writes()) == writes and "EGRESS" not in err and "MODEL_" not in err         # the Lake is read, no model is asked
    assert "TEST_LAKE_CONFIRMED" in err
    # the next command reads only the source not settled; once it is final it is read and the flag is set
    served.reads.clear()
    code, out, err = run(args, lake, capsys)
    assert code == 0 and served.reads == [S["notfinal"]] and last(out)["material_checked"] is False
    assert last(out)["material_relabel"]["sources_unsettled"] == 1 and snapshot(data)[0][S["notfinal"]] == ["unknown"]
    served.notes[S["notfinal"]] = TEXT_NOTE
    served.reads.clear()
    code, out, err = run(args, lake, capsys)
    runs, changes, checks, flag = snapshot(data)
    assert served.reads == [S["notfinal"]] and flag == "1" and last(out)["material_checked"] is True
    assert runs[S["notfinal"]] == ["text"] and checks[S["notfinal"]] == ("read", "text") and len(changes) == 6
    # a second run reads nothing; `--again` reads every source with no transcripts row and changes no row
    served.reads.clear()
    code, out, err = run(args, lake, capsys)
    assert served.reads == [] and last(out)["material_relabel"]["sources_read"] == 0 and last(out)["material_relabel"]["runs_relabelled"] == 0
    before = snapshot(data)
    code, out, err = run([*args, "--again"], lake, capsys)
    after = snapshot(data)
    assert code == 0 and "again=1" in err and last(out)["material_relabel"]["runs_relabelled"] == 0 and last(out)["material_relabel"]["sources_read"] == 5
    assert sorted(served.reads) == sorted(S[k] for k in ("txt", "trash", "gone", "notfinal", "null")) and after[:2] == before[:2] and after[3] == "1"
    assert last(out)["material_relabel"]["sources_unknown"] == 2 and S["rec"] not in served.reads


def test_ac3_process_relabels_before_its_first_note_run_and_not_on_the_next_command(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    data, answers = lake_stand(tmp_path, capsys, monkeypatch, lake, ALL_TRANSCRIPTS)
    seed_all(data)
    served = served_notes(lake)
    served.notes[S["notfinal"]] = TEXT_NOTE
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    lines = err.splitlines()
    first = lambda text: next(n for n, line in enumerate(lines) if text in line)
    assert code == 0 and first("[MATERIAL_RELABEL_FINISHED]") < first("[NOTE_RUN_STARTED]") and "material_relabel" in last(out)
    assert last(out)["material_relabel"]["runs_relabelled"] == 4 and snapshot(data)[3] == "1"
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    assert "MATERIAL_RELABEL" not in err and "material_relabel" not in last(out)


FAILURES = [("unreachable", ("raise", LakeUnreachable(tool="read_note")), "LakeUnreachable"),
            ("server_fault", ("raise", LakeServerFault(tool="read_note")), "LakeServerFault"),
            ("protocol", ("raise", LakeProtocolError("rpc error", tool="read_note")), "LakeProtocolError"),
            ("pipeline_unavailable", ("absent", "pipeline_unavailable"), "-")]


def seed_three(data):
    store = Store.open(data)
    for key in ("rec", "txt", "trash"):
        seed(store, S[key], "text")
    store.close()


@pytest.mark.parametrize("name,failure,error_class", FAILURES, ids=[f[0] for f in FAILURES])
def test_ac3_a_source_that_cannot_be_read_for_now_stops_process_with_exit_5_and_the_next_command_reads_the_rest(tmp_path, capsys, monkeypatch,
                                                                                                           name, failure, error_class):
    lake = NoteLake()
    data, answers = lake_stand(tmp_path, capsys, monkeypatch, lake, ALL_TRANSCRIPTS)
    seed_three(data)                                       # sorted by ID: txt-like first, the failing one second, the last third
    served = Served(lake, {S["rec"]: TEXT_NOTE, S["txt"]: failure, S["trash"]: REC_NOTE})
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    line = last(out)
    runs, changes, checks, flag = snapshot(data)
    assert code == 5 and line["reason"] == "material_check_failed" and "stopped" not in line and line["outcome"] == "not_done"
    assert "[NOTE_RUN_STARTED]" not in err and "[EGRESS_DECIDED]" not in err and "[MATERIAL_RELABEL_FAILED]" in err
    assert f"sources_read=1 reason=material_check_failed error_class={error_class}" in err
    assert flag is None and set(checks) == {S["rec"]} and changes == []                 # what the first source wrote stays; nothing of the failed one
    assert runs[S["txt"]] == ["text"] and runs[S["trash"]] == ["text"] and not [r for r in runs_of(data) if r[0] == CID]
    served.notes[S["txt"]] = TEXT_NOTE
    served.reads.clear()
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    runs, changes, checks, flag = snapshot(data)
    assert code == 0 and sorted(served.reads) == [S["txt"], S["trash"]] and flag == "1" and runs[S["trash"]] == ["transcripts"]


def test_ac3_the_relabel_command_and_types_apply_exit_5_the_same_way(tmp_path, capsys, monkeypatch):
    from test_types_backfill import BY, prepared, preview
    lake = NoteLake()
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake)
    prepared((lake, data, None, tmp_path), capsys)                      # a note run first: it sets the flag
    store = Store.open(data)
    store.conn.execute("DELETE FROM meta WHERE key='material_checked'")
    store.close()
    seed_three(data)
    served = Served(lake, {S["rec"]: TEXT_NOTE, S["txt"]: ("absent", "pipeline_unavailable"), S["trash"]: TEXT_NOTE})
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    assert code == 5 and last(out)["reason"] == "material_check_failed" and "stopped" not in last(out) and snapshot(data)[3] is None
    digest = preview(lake, data, capsys)["digest"]
    apply_args = ["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", TODAY, "--no-backfill"]
    code, out, err = run(apply_args, lake, capsys)
    assert code == 5 and last(out)["reason"] == "material_check_failed" and "[MATERIAL_RELABEL_FAILED]" in err and "BACKFILL_SELECTED" not in err
    served.notes[S["txt"]] = TEXT_NOTE
    code, out, err = run(apply_args, lake, capsys)
    assert code == 0 and last(out)["material_relabel"]["sources_read"] == 2 and snapshot(data)[3] == "1"


@pytest.mark.parametrize("refusal", [("raise", LakeRefused("refused", tool="read_note")), ("digest", TEXT_NOTE)], ids=["refused", "digest"])
def test_ac3_a_note_refused_for_good_leaves_its_source_unknown_and_unchecked_and_the_relabel_goes_on(tmp_path, capsys, monkeypatch, refusal):
    lake = NoteLake()
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake)
    seed_three(data)
    Served(lake, {S["rec"]: TEXT_NOTE, S["txt"]: refusal, S["trash"]: REC_NOTE})
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    runs, changes, checks, flag = snapshot(data)
    assert code == 0 and flag is None and last(out)["material_relabel"]["sources_unsettled"] == 1
    assert runs[S["txt"]] == ["unknown"] and S["txt"] not in checks and runs[S["trash"]] == ["transcripts"] and set(checks) == {S["rec"], S["trash"]}


def test_ac3_a_note_run_that_read_a_note_writes_its_check_row_and_the_next_relabel_does_not_read_that_source(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    data, answers = lake_stand(tmp_path, capsys, monkeypatch, lake)
    assert process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)[0] == 0
    store = Store.open(data)
    store.conn.execute("DELETE FROM meta WHERE key='material_checked'")
    store.close()
    assert snapshot(data)[2] == {CID: ("read", "text")}
    reads = len([c for c in lake.calls if c[0] == "read_note"])
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    assert code == 0 and len([c for c in lake.calls if c[0] == "read_note"]) == reads and last(out)["material_relabel"]["sources_read"] == 0


def test_ac3_a_store_whose_marker_does_not_match_the_lake_is_refused_by_the_guard_and_nothing_is_written(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    data, _ = lake_stand(tmp_path, capsys, monkeypatch, lake)
    seed_all(data)
    served = served_notes(lake)
    store = Store.open(data)
    store.set_meta("test_lake_marker", str(uuid.uuid4()))
    store.close()
    before = snapshot(data)
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    assert code == 4 and "TEST_LAKE_REFUSED" in err and "MATERIAL_RELABEL" not in err and served.reads == [] and snapshot(data) == before
    code, out, err = run(["store", "relabel-material", "--url", URL, "--data", data], lake, capsys)          # no `--test-lake`
    assert code == 4 and snapshot(data) == before and served.reads == []


# ---- AC-4: a relabelled recording filters other notes' blocks unless a rule names transcripts; `unknown` clears only by a reading ------------------

RECORDING_NAME = "Kestrel Shelving Ltd"
TEXT_CID = "sha256:" + "7" * 64


def text_note():
    reader = StubReader()
    raw = make_compact(reader, "t", f"Planning call. {RECORDING_NAME} sent the plan.", orgs=[RECORDING_NAME])
    return reader, raw


def recorded_stand(tmp_path, name):
    """A store as an earlier build left it: the recording's object came only from the recording, whose run is stored `text`."""
    base = tmp_path / name
    e = Env(base, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Owner Invented", [], run=None, owner=True)
    (base / "yes").mkdir()
    yes = model_mod.configure_injected(models_env(base / "yes", ALL_TRANSCRIPTS))
    _, made = run_in(e, yes, format2(), REC_CID, [answer(obj("o", "organization", RECORDING_NAME, QUOTE))], None)
    assert made.result == "handoff" and e.store.one("SELECT material FROM run_runs")["material"] == "transcripts"
    e.store.conn.execute("UPDATE run_runs SET material='text'")
    e.store.conn.execute("DELETE FROM run_material_checks")
    return e, yes, (base / "narrow").mkdir() or model_mod.configure_injected(models_env(base / "narrow", TEXT_ONLY))


def candidates_of(e, outcome):
    return e.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (outcome.run,))["text"]


def lake_objects(e):
    return sorted(o["name"] for o in e.lake.objs.values() if not o.get("trashed")), len(e.lake.writes())


def test_ac4_a_relabelled_recording_filters_other_notes_blocks_unless_a_rule_names_transcripts(tmp_path, capsys):
    e, yes, narrow = recorded_stand(tmp_path, "a")
    known = e.store.one("SELECT object_id FROM idx_objects WHERE name=?", (RECORDING_NAME,))["object_id"]
    Served(e.lake, {REC_CID: format2()})
    counts = material_mod.relabel(e.store, e.client)
    assert counts["sources_transcripts"] == 1 and e.store.one("SELECT material FROM run_runs")["material"] == "transcripts"
    lake_before = lake_objects(e)
    reader, raw = text_note()
    capsys.readouterr()
    _, outcome = run_in(e, narrow, raw, TEXT_CID, [answer(obj("p", "organization", RECORDING_NAME, RECORDING_NAME))], reader)
    err = capsys.readouterr().err
    filtered = next(line for line in err.splitlines() if "[BLOCKS_FILTERED]" in line)
    assert "scope=all" in filtered and "objects_withheld=1" in filtered
    assert RECORDING_NAME not in candidates_of(e, outcome)                              # the model is not shown the name ...
    item = next(i for i in json.loads(e.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])["items"] if i["kind"] == "object")
    assert item["object_id"] == known and item["decision"] in ("matched", "enriched")      # ... and code's matching still joins the item to the object
    assert lake_objects(e) == lake_before                                                  # no object, claim or type of the Lake changes
    # a rule that names transcripts for the provider and model: the name is shown, nothing is withheld
    e2, yes2, _ = recorded_stand(tmp_path, "b")
    Served(e2.lake, {REC_CID: format2()})
    material_mod.relabel(e2.store, e2.client)
    capsys.readouterr()
    _, shown = run_in(e2, yes2, raw, TEXT_CID, [answer(obj("p", "organization", RECORDING_NAME, RECORDING_NAME))], reader)
    err = capsys.readouterr().err
    assert RECORDING_NAME in candidates_of(e2, shown) and ("BLOCKS_FILTERED" not in err or "objects_withheld=0" in err)


class Spy:
    def __init__(self, real):
        self.real, self.seen = real, []

    def extract_graph_allows(self, job, digest, environ, material, also=()):
        self.seen.append((digest, material, dict(also)))
        return self.real.extract_graph_allows(job, digest, environ, material, also)

    def __getattr__(self, name):
        return getattr(self.real, name)


@pytest.mark.parametrize("rule", [TEXT_ONLY, ALL_TRANSCRIPTS], ids=["text_rule", "transcripts_rule"])
def test_ac4_an_unknown_source_is_never_sent_in_also_and_its_forms_are_withheld_under_either_rule(tmp_path, capsys, rule):
    e, yes, _ = recorded_stand(tmp_path, "u")
    e.store.conn.execute("UPDATE run_runs SET material='unknown'")
    (tmp_path / "u" / "rule").mkdir()
    setup = model_mod.configure_injected(models_env(tmp_path / "u" / "rule", rule))
    spy = Spy(setup.module)
    setup.module = spy
    reader, raw = text_note()
    capsys.readouterr()
    _, outcome = run_in(e, setup, raw, TEXT_CID, [answer(obj("p", "organization", RECORDING_NAME, RECORDING_NAME))], reader)
    err = capsys.readouterr().err
    assert REC_CID.split(":")[1] not in spy.seen[-1][2]                                  # never asked about
    assert "objects_withheld=1" in next(line for line in err.splitlines() if "[BLOCKS_FILTERED]" in line)
    assert RECORDING_NAME not in candidates_of(e, outcome)


def test_ac4_an_unknown_source_is_judged_not_allowed_in_the_first_question_and_in_the_second_looks_when_the_jobs_differ(tmp_path, reached, monkeypatch):
    e = Env(tmp_path, level=4)
    seed(e.store, cid("9"), "unknown")
    seed(e.store, cid("8"), "text")
    judged = []
    real = egress_mod.filtering
    monkeypatch.setattr(egress_mod, "filtering", lambda listed, answered: judged.append((listed, dict(answered))) or real(listed, answered))
    rules = Rules()
    harness_run(tmp_path / "x", rules, store_setup=e)
    own = REC_CID.split(":")[1]
    assert [sorted(also) for _, _, also in rules.seen] == [sorted([cid("8").split(":")[1], own])] * 2        # the unknown source is in neither question
    nine = cid("9").split(":")[1]
    assert len(judged) == 2 and all(answered[nine] is False and answered[cid("8").split(":")[1]] is True for _, answered in judged)
    assert all(real(listed, answered) for listed, answered in judged)                           # so the blocks are filtered under either scope


def test_ac4_the_label_of_a_source_follows_the_order_and_only_a_reading_clears_unknown(tmp_path, capsys):
    e = Env(tmp_path, level=4)
    for key, rows in (("1", ("transcripts", "unknown", "text")), ("2", ("text", "unknown")), ("3", ("unknown", None)), ("4", (None,)),
                      ("5", ("unknown",))):
        seed(e.store, cid(key), *rows)
    labels = {digest[0]: label for digest, label in egress_mod.source_labels(e.store).items()}
    assert labels == {"1": "transcripts", "2": "text", "3": "unknown", "4": "text", "5": "unknown"}      # a fill run's NULL row does not clear it
    assert egress_mod.unknown_sources(e.store) == [cid("3").split(":")[1], cid("5").split(":")[1]]
    assert (cid("3").split(":")[1], "text") not in egress_mod.other_sources(e.store) and all(m != "unknown" for _, m in egress_mod.other_sources(e.store))
    # a later run that reads the note as text records `text` and clears it
    for table in ("run_material_checks",):
        e.store.conn.execute(f"DELETE FROM {table}")
    recorded_stand_run = e
    (tmp_path / "m").mkdir()
    setup = model_mod.configure_injected(models_env(tmp_path / "m", TEXT_ONLY))
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Owner Invented", [], run=None, owner=True)
    reader, raw = text_note()
    e.store.conn.execute("DELETE FROM run_runs WHERE source_content_id=?", (TEXT_CID,))
    seed(e.store, TEXT_CID, "unknown")
    assert egress_mod.source_labels(recorded_stand_run.store)[TEXT_CID.split(":")[1]] == "unknown"
    run_in(e, setup, raw, TEXT_CID, [answer(obj("p", "organization", RECORDING_NAME, RECORDING_NAME))], reader)
    assert egress_mod.source_labels(e.store)[TEXT_CID.split(":")[1]] == "text"


def test_ac4_an_unknown_text_source_shown_again_after_a_run_reads_its_note_as_text(tmp_path, capsys):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Owner Invented", [], run=None, owner=True)
    (tmp_path / "n").mkdir()
    setup = model_mod.configure_injected(models_env(tmp_path / "n", ALL_TRANSCRIPTS))
    reader = StubReader()
    first = make_compact(reader, "first", f"Call. {RECORDING_NAME} sent the plan.", orgs=[RECORDING_NAME])
    first_cid = "sha256:" + "5" * 64
    run_in(e, setup, first, first_cid, [answer(obj("p", "organization", RECORDING_NAME, RECORDING_NAME))], reader)
    e.store.conn.execute("UPDATE run_runs SET material='unknown'")
    second = make_compact(reader, "second", f"Another call. {RECORDING_NAME} sent the plan.", orgs=[RECORDING_NAME])
    capsys.readouterr()
    _, hidden = run_in(e, setup, second, TEXT_CID, [answer()], reader)
    assert RECORDING_NAME not in candidates_of(e, hidden) and "objects_withheld=1" in capsys.readouterr().err
    run_mod.process_note(params(e.store, model_mod.InjectedSource([answer()]), reader, setup=setup, passes="single"), content_id=first_cid,
                         note=first, epoch=1, again=True)                                       # a run reads the unknown source's note as text
    capsys.readouterr()
    _, shown = run_in(e, setup, second, TEXT_CID, [answer()], reader)
    assert RECORDING_NAME in candidates_of(e, shown) and "objects_withheld=1" not in capsys.readouterr().err


# ---- AC-5: objects are kept, and a store whose rule names transcripts behaves as before ---------------------------------------------------------

def test_ac5_a_store_whose_rule_names_transcripts_keeps_its_objects_and_behaves_as_before(tmp_path, capsys, monkeypatch):
    lake = NoteLake()
    other = cid("b")
    served = Served(lake, {CID: format2(), other: NOTE})
    lake.files["F2"] = (other, "2027-01-15T09:30:00.000Z")
    data, answers = lake_stand(tmp_path, capsys, monkeypatch, lake, ALL_TRANSCRIPTS)
    assert process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)[0] == 0
    store = Store.open(data)                                                    # as an earlier build stored it
    store.conn.execute("UPDATE run_runs SET material='text'")
    store.conn.execute("DELETE FROM run_material_checks")
    store.conn.execute("DELETE FROM meta WHERE key='material_checked'")
    store.close()
    state = lambda: ({o["id"]: (o["name"], o.get("typeIds")) for o in lake.objs.values()}, lake.events, sorted(
        (r["key"], r["status"]) for r in Store.open(data, write=False).q("SELECT key, status FROM asrt_assertions")))
    before = state()
    code, out, err = run([*RELABEL, "--data", data], lake, capsys)
    assert code == 0 and runs_of(data) == [(CID, "done", None, "transcripts")] and state() == before          # the label changes only what later requests may carry
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", TODAY)
    assert code == 0 and last(out)["unchanged"] == 1 and "[EGRESS_" not in err and state() == before
    code, out, err = process(lake, data, capsys, "--content-id", other, "--answer-file", answers, "--today", TODAY)
    decided = [line for line in err.splitlines() if "[EGRESS_DECIDED]" in line]
    assert code == 0 and len(decided) == 1 and "material=text" in decided[0] and "also_refused=0" in decided[0]
    assert all("objects_withheld=0 " in line and "forms_withheld=0" in line for line in err.splitlines() if "[BLOCKS_FILTERED]" in line)
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--again", "--answer-file", answers, "--today", TODAY)
    assert code == 0 and last(out)["done"] == 1 and "[EGRESS_DECIDED]" in err and "material=transcripts" in err


# ---- the relabel module alone (a fake read of the note) ---------------------------------------------------------------------------------

def relabel_store(tmp_path, monkeypatch, fetch, read=None):
    from kos_graph.extraction import source as source_mod
    store = Store.open(tmp_path / "unit")
    seed(store, S["rec"], "text", "text")
    monkeypatch.setattr(source_mod, "fetch_note", lambda client, content_id: fetch(content_id))
    if read is not None:
        monkeypatch.setattr(note_mod, "read_note_bytes", read)
    return store


def fetched(**more):
    from kos_graph.extraction.source import Fetched
    return Fetched(S["rec"], True, None, "ready", True, S["rec"], 1, b"x", 1) if not more else Fetched(S["rec"], **more)


def test_ac3_again_on_a_source_left_unsettled_loses_its_check_row_and_clears_the_flag(tmp_path, monkeypatch):
    pending = fetched(found=True, state="pending", final=False, data=b"x")
    answers = iter([fetched(), pending, pending])
    store = relabel_store(tmp_path, monkeypatch, lambda content_id: next(answers), lambda raw, reader: SimpleNamespace(material="text"))
    material_mod.relabel(store, None)
    assert store.meta("material_checked") == "1" and store.one("SELECT outcome FROM run_material_checks")["outcome"] == "read"
    counts = material_mod.relabel(store, None, again=True)                  # the note is being described again
    assert counts["sources_unsettled"] == 1 and [r["material"] for r in store.q("SELECT material FROM run_runs")] == ["unknown"] * 2
    assert store.q("SELECT * FROM run_material_checks") == [] and not material_mod.checked(store)
    assert material_mod.ensure(store, None) is not None                    # so the next command reads the source again


def test_ac3_a_malformed_answer_of_the_lake_is_material_check_failed_and_a_reader_refusal_is_final(tmp_path, monkeypatch):
    from kos_graph.errors import MaterialCheckFailed
    def malformed(content_id):
        raise KeyError("note")
    store = relabel_store(tmp_path, monkeypatch, malformed)
    with pytest.raises(MaterialCheckFailed) as caught:
        material_mod.relabel(store, None)
    assert caught.value.reason == "material_check_failed" and caught.value.exit_code == 5 and not material_mod.checked(store)
    for error in (note_mod.ReaderRefused("reader"), ValueError("malformed compact note"), KeyError("header")):
        def refuse(raw, reader, error=error):
            raise error
        store = relabel_store(tmp_path / type(error).__name__, monkeypatch, lambda content_id: fetched(), refuse)
        counts = material_mod.relabel(store, None)
        assert counts["sources_unknown"] == 1 and counts["sources_unsettled"] == 0 and material_mod.checked(store)
        assert store.one("SELECT outcome, material FROM run_material_checks")["outcome"] == "refused"
        assert {r["material"] for r in store.q("SELECT material FROM run_runs")} == {"unknown"}
