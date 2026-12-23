"""SPEC-069 amendment 34 (AC-27 (i)): the graph reads speech notes. Invented notes of `scenarios/speech_persona.py` (the persona
Dauren Alzhanov), the pipeline's own invented earlier-version notes, injected answers and fixture models files; no network, no model."""

import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest

from kos_graph import store as store_mod
from kos_graph.extraction import egress as egress_mod, model as model_mod, note as note_mod, persist, quotes, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store
from helpers import forbidden_strings

from extraction_support import StubReader, answer, make_note, obj, params
from helpers import Env
from test_egress import scripted, use_file  # noqa: F401
from test_extraction_cli import ANSWER, NoteLake, URL, last, process, run
from test_openrouter import priced
from test_extraction_model import HEAD, JOB, OPENAI, PROMPT, env as models_env

APPS = Path(__file__).resolve().parents[2]
SCRIPT = APPS / "graph" / "scenarios" / "speech_persona.py"
FIXTURES = APPS / "mdfy-pipeline" / "tests" / "fixtures"


def _load_script():
    spec = importlib.util.spec_from_file_location("speech_persona_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PERSONA = _load_script()
NOTES = PERSONA.make_notes()
READER = PERSONA.load_by_path("reader_under_test", "speech_note_reader.py")
TODAY = "2027-02-01"


def cid_of(name: str) -> str:
    return "sha256:" + READER.read_speech_note(NOTES[name])["header"]["sha256"]


def digest_of(name: str) -> str:
    return cid_of(name).split(":")[1]


CALL, ASNOTE, VOICE, BASE, LONG = (cid_of(n) for n in ("call.md", "call-as-note.md", "voice.md", "call-base.md", "long.md"))
BYCID = {cid_of(n): NOTES[n] for n in NOTES}


class SpeechLake(NoteLake):
    """The fake Lake that serves the five invented speech notes beside the text note of `NoteLake`."""

    def __init__(self):
        super().__init__()
        for n, cid in enumerate(BYCID, 1):
            self.files[f"S{n}"] = (cid, "2027-01-15T09:30:00.000Z")

    def call_raw(self, tool, args):
        if tool == "read_note" and args["contentId"] in BYCID:
            data = BYCID[args["contentId"]]
            offset = args.get("offset", 0)
            page = data[offset:offset + args["maxBytes"]]
            nxt = offset + len(page) if offset + len(page) < len(data) else None
            body = {"found": True, "note": {"contentId": "sha256:" + hashlib.sha256(data).hexdigest(), "bytes": len(data), "epoch": 1},
                    "state": "ready", "final": True, "page": {"offset": offset, "bytes": len(page), "next": nxt}}
            self.calls.append((tool, dict(args)))
            return {"content": [{"type": "text", "text": json.dumps(body)}, {"type": "text", "text": page.decode()}]}
        return super().call_raw(tool, args)


@pytest.fixture
def stand(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = SpeechLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Даурен Альжанов", "--alias", "я"], lake, capsys)[0] == 0
    return lake, data, tmp_path


def rule(materials, sources="all", listed=(), to="openai", pages=""):
    body = f'[[egress]]\nto = "{to}"\nlayers = ["synthetic"]\nmaterial = {json.dumps(list(materials))}\nsources = "{sources}"\n'
    for digest in listed:
        body += f'[[egress.listed]]\nsha256 = "{digest}"\n{pages}'
    return body


TEXT_ONLY = HEAD + OPENAI + JOB + rule(["text"])
ALL_TRANSCRIPTS = HEAD + OPENAI + JOB + rule(["text", "transcripts"])
LOCAL = (HEAD + '[providers.local_stub]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9009/v1"\n'
         '[jobs.extract_graph]\nuse = ["local_stub:invented-model"]\n')

CALL_ANSWER = answer(obj("p1", "person", "Тимур Касенов", "Тимур Касенов"), obj("p2", "person", "Ильяс Галиев", "Ильяс Галиев"),
                     obj("m", "meeting", "Созвон", "Созвон по раунду Qadam AI", match="M-REC"))
VOICE_ANSWER = answer(obj("p1", "person", "Алия Нурланова", "Алия Нурланова"))


def answers_file(tmp, text, name="a.json"):
    path = tmp / name
    path.write_text(text)
    return str(path)


def runs_of(data):
    s = Store.open(data, write=False)
    try:
        return [(r["source_content_id"], r["result"], r["reason"], r["material"]) for r in
                s.q("SELECT * FROM run_runs ORDER BY started_at, rowid")]
    finally:
        s.close()


def drafts_of(data, cid):
    s = Store.open(data, write=False)
    try:
        row = s.one("SELECT draft_json FROM draft_drafts d JOIN run_runs r ON r.run=d.run WHERE r.source_content_id=? "
                    "ORDER BY d.draft_id DESC", (cid,))
        return json.loads(row["draft_json"])
    finally:
        s.close()


def transcript_of(name):
    return READER.read_speech_note(NOTES[name])["transcript"]


# ---- reading ------------------------------------------------------------------------------------------------------------------------

def test_the_call_is_read_as_its_transcript_with_seeds_from_the_header_and_passages_in_the_transcript():
    read = note_mod.read_note_bytes(NOTES["call.md"], StubReader())             # a speech note goes to the speech reader whatever reader is given
    parsed = READER.read_speech_note(NOTES["call.md"])
    assert (read.material, read.doc_type, read.records_meeting) == ("transcripts", "meeting_notes", True)
    assert read.eligible.sha256 == parsed["header"]["transcript_sha256"]
    assert read.eligible.text.encode() == parsed["transcript"] == transcript_of("call.md")
    seeds = read.seeds
    assert seeds.people == ["Даурен Альжанов", "Ильяс Галиев", "Тимур Касенов"] and seeds.organizations == ["Qadam AI"]
    assert (seeds.title.value, seeds.date.value) == ("Созвон по раунду Qadam AI", "14 января 2027 года")
    assert [(p.value, p.role) for p in seeds.parties] == [("Даурен Альжанов", "ведущий созвона"), ("Ильяс Галиев", "готовит вопросы инвесторов"),
                                                         ("Тимур Касенов", "отвечает за финансовую модель")]
    assert [(o["kind"], o.get("actor"), o.get("due")) for o in seeds.outcomes] == [
        ("agreement", None, None), ("action", "Тимур", "до пятницы"), ("action", "Ильяс", "до среды")]
    assert seeds.dated and seeds.dated[0]["date"] == "21 января 2027 года"
    transcript = parsed["transcript"]
    rows = [r for r in parsed["rows"] if r["section"] == "fact" and r["kind"] == "identity"]
    assert rows
    for entry, passage in [(seeds.title, seeds.title.passage), (seeds.date, seeds.date.passage), *[(p, p.passage) for p in seeds.parties]]:
        row = next(r for r in rows if entry.value in r["visible"].values())
        field = next(k for k, v in row["visible"].items() if v == entry.value)
        resolved = READER.resolve(parsed, min(row["evidence"][field]))[0]
        lo, hi = passage.byte_range
        assert passage.unit.startswith("segment:") and transcript[lo:hi].decode() == resolved == passage.quote


def test_the_eligible_text_and_every_stored_block_hold_no_header_guide_timecode_label_or_entity_form(tmp_path, capsys):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Даурен Альжанов", ["я"], run=None, owner=True)
    setup = model_mod.configure_injected(models_env(tmp_path, ALL_TRANSCRIPTS))
    p = params(e.store, model_mod.InjectedSource([CALL_ANSWER]), None, setup=setup)
    outcome = run_mod.process_note(p, content_id=CALL, note=NOTES["call.md"], epoch=1, file="F", modified_at="2027-01-15T09:30:00Z")
    assert outcome.result == "handoff"
    blocks = {r["block"]: r["text"] for r in e.store.q("SELECT block, text FROM draft_blocks WHERE run=?", (outcome.run,))}
    assert blocks["eligible_text"].rstrip("\n") == transcript_of("call.md").decode() or transcript_of("call.md").decode() in blocks["eligible_text"]
    forbidden = ["speech-s", "mdfy-speech", "Time Contents", "## Transcript", "&#", "0:00:0", "transcript_sha256", "timeline_sha256",
                 "speech_guide_version", "summary_points", "enriched_by", "<a id"]
    for name, text in blocks.items():
        for bad in forbidden:
            assert bad not in text, (name, bad)
    read_line = next(l for l in capsys.readouterr().err.splitlines() if "NOTE_READ" in l)
    assert "material=transcripts" in read_line and "doc_type=meeting_notes" in read_line and "records_meeting=true" in read_line
    assert f"eligible_sha256={READER.read_speech_note(NOTES['call.md'])['header']['transcript_sha256']}" in read_line


def refusal_outcome(tmp_path, note, capsys):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Даурен Альжанов", ["я"], run=None, owner=True)
    setup = model_mod.configure_injected(models_env(tmp_path, ALL_TRANSCRIPTS))
    source = model_mod.InjectedSource([CALL_ANSWER])
    p = params(e.store, source, None, setup=setup)
    capsys.readouterr()
    outcome = run_mod.process_note(p, content_id=CALL, note=note, epoch=1, file="F", modified_at="2027-01-15T09:30:00Z")
    err = capsys.readouterr().err
    assert "ANSWER_INJECTED" not in err and "EGRESS_" not in err and "MODEL_CALL" not in err          # nothing sent, nothing asked
    return outcome


@pytest.mark.parametrize("path", [FIXTURES / "speech_v2" / "brief_typed.md", FIXTURES / "speech_v3" / "brief_typed.md"])
def test_an_earlier_guide_version_the_speech_reader_reads_is_stopped_by_the_graphs_version_check(path, tmp_path, capsys):
    raw = path.read_bytes()
    assert READER.read_speech_note(raw)["guide_version"] in (2, 3)                   # the pipeline's reader reads it
    with pytest.raises(note_mod.ReaderRefused):
        note_mod.read_note_bytes(raw)
    outcome = refusal_outcome(tmp_path, raw, capsys)
    assert (outcome.result, outcome.reason) == ("skipped", "reader_not_supported")


def test_a_base_note_and_a_note_the_speech_reader_refuses_end_skipped_and_the_writers_own_version_five_is_read(tmp_path, capsys):
    assert refusal_outcome(tmp_path, NOTES["call-base.md"], capsys).reason == "reader_not_supported"
    broken = NOTES["call.md"].replace(b"speech_timeline_version: 1", b"speech_timeline_version: 2")
    assert refusal_outcome(tmp_path / "b", broken, capsys).reason == "reader_not_supported"
    writer_made = (FIXTURES / "speech_v5" / "brief_typed.md").read_bytes()
    read = note_mod.read_note_bytes(writer_made)
    assert read.material == "transcripts" and read.eligible.sha256 == READER.read_speech_note(writer_made)["header"]["transcript_sha256"]


def test_a_transcript_over_the_limit_ends_not_done_note_too_long_with_no_request(tmp_path, capsys):
    assert note_mod.read_note_bytes(NOTES["long.md"]).eligible.chars > note_mod.MAX_ELIGIBLE_CHARS
    outcome = refusal_outcome(tmp_path, NOTES["long.md"], capsys)
    assert (outcome.result, outcome.reason) == ("not_done", "note_too_long")


# ---- quotes -------------------------------------------------------------------------------------------------------------------------

def test_quotes_are_found_in_the_transcript_inside_a_row_and_across_two_rows_and_never_with_a_timecode_or_an_entity_form():
    read = note_mod.read_note_bytes(NOTES["call.md"])
    transcript = transcript_of("call.md")
    inside = quotes.find(read.eligible, read.fragments, "Даурен Альжанов")
    assert inside.found and inside.unit == "segment:2" and inside.anchor == "speech-s2"
    assert transcript[slice(*inside.byte_range)].decode() == "Даурен Альжанов"
    across = quotes.find(read.eligible, read.fragments, "я ведущий созвона. Со мной Ильяс Галиев")      # the line feed between rows reads as a space
    assert across.found and across.unit == "segment:2" and across.anchor == "speech-s2"
    assert transcript[slice(*across.byte_range)].decode() == "я ведущий созвона.\nСо мной Ильяс Галиев"
    assert not quotes.find(read.eligible, read.fragments, "[0:00:07.000] Меня зовут").found
    assert not quotes.find(read.eligible, read.fragments, "Созвон по раунду Qadam AI&#44;").found
    compact = make_note(StubReader(), "x", "Привет.\n\nМир.")
    assert quotes.find(note_mod.read_note_bytes(compact, _stub_with(compact)).eligible, [{"id": 1, "start": 0, "end": 5}], "Привет").unit \
        in ("fragment:1", None)


def _stub_with(raw):
    reader = StubReader()
    make_note(reader, "x", "Привет.\n\nМир.")
    return reader


# ---- through the command: consent, the meeting, the units ---------------------------------------------------------------------------

def test_a_file_with_no_transcripts_rule_skips_both_speech_notes_with_no_request_and_the_text_note_is_done(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, TEXT_ONLY)
    scripted.replies = [priced(ANSWER)]
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--content-id", VOICE, "--content-id", "sha256:" + "a" * 64,
                             "--today", TODAY)
    assert code == 0, (out, err[-800:])
    assert last(out)["skipped"] == 2 and last(out)["done"] == 1 and last(out)["not_done"] == 0
    refused = [l for l in err.splitlines() if "EGRESS_REFUSED" in l]
    assert len(refused) == 2 and all("material=transcripts" in l and "reason=egress_not_allowed" in l for l in refused)
    assert err.count("NOTE_RUN_SKIPPED") == 2 and "reason=transcripts_not_allowed" in err
    rows = {r[0]: r for r in runs_of(data)}
    assert rows[CALL][1:] == ("skipped", "transcripts_not_allowed", "transcripts")
    assert rows[VOICE][1:] == ("skipped", "transcripts_not_allowed", "transcripts")
    s = Store.open(data, write=False)
    assert s.q("SELECT COUNT(*) AS n FROM draft_drafts d JOIN run_runs r ON r.run=d.run WHERE r.source_content_id IN (?,?)", (CALL, VOICE))[0]["n"] == 0
    s.close()
    assert len(scripted.posted) == 1                                           # the text note's request only


def test_after_the_file_consents_the_next_process_reads_and_sends_the_note(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, TEXT_ONLY)
    assert process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)[0] == 0
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS, "yes.toml")
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)
    assert code == 0 and last(out)["done"] == 1 and "EGRESS_DECIDED" in err
    assert [r[1:3] for r in runs_of(data)] == [("skipped", "transcripts_not_allowed"), ("done", None)]


def test_a_transcripts_rule_listing_the_call_only_sends_the_call_and_skips_the_voice_message(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, HEAD + OPENAI + JOB + rule(["text", "transcripts"], "listed", [digest_of("call.md")]))
    scripted.replies = [priced(CALL_ANSWER)]
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--content-id", VOICE, "--today", TODAY)
    assert len(scripted.posted) == 1
    assert code == 0 and last(out)["done"] == 1 and last(out)["skipped"] == 1
    decided = next(l for l in err.splitlines() if "EGRESS_DECIDED" in l)
    assert "scope=listed" in decided and "material=transcripts" in decided
    rows = {r[0]: r for r in runs_of(data)}
    assert rows[CALL][1] == "done" and rows[VOICE][1:3] == ("skipped", "transcripts_not_allowed")


def test_sources_all_with_transcripts_sends_both_and_a_local_provider_needs_a_rule_too(stand, scripted, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    scripted.replies = [priced(CALL_ANSWER), priced(VOICE_ANSWER)]
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--content-id", VOICE, "--today", TODAY)
    assert code == 0 and last(out)["done"] == 2 and err.count("material=transcripts scope=all") == 2
    use_file(monkeypatch, tmp, LOCAL, "local.toml")                              # a local provider gets no free pass for a transcript
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--again", "--answer-file", answers_file(tmp, CALL_ANSWER),
                             "--today", TODAY)
    assert code == 0 and last(out)["skipped"] == 1 and "material=transcripts reason=egress_not_allowed" in err
    use_file(monkeypatch, tmp, LOCAL + rule(["transcripts"], to="local_stub"), "local-yes.toml")
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--again", "--answer-file", answers_file(tmp, CALL_ANSWER),
                             "--today", TODAY)
    assert code == 0 and last(out)["done"] == 1


def test_a_step_one_refusal_ends_a_speech_note_not_done_with_that_refusal(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, HEAD + OPENAI + "[jobs.other]\nuse = [\"openai:gpt-6.1-terra\"]\n")          # no extract_graph job
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)
    assert code == 7 and last(out)["not_done"] == 1 and "transcripts_not_allowed" not in err
    assert runs_of(data)[0][1:3] == ("not_done", "job_unknown")


def test_a_speech_note_run_with_no_egress_question_asked_ends_skipped_before_any_answer_is_used(tmp_path, capsys):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Даурен Альжанов", ["я"], run=None, owner=True)
    source = model_mod.InjectedSource([CALL_ANSWER])
    p = params(e.store, source, None)                                                # no job set up: the question cannot be asked
    capsys.readouterr()
    outcome = run_mod.process_note(p, content_id=CALL, note=NOTES["call.md"], epoch=1, file="F", modified_at="2027-01-15T09:30:00Z")
    err = capsys.readouterr().err
    assert (outcome.result, outcome.reason) == ("skipped", "transcripts_not_allowed") and "ANSWER_INJECTED" not in err
    assert e.store.one("SELECT material FROM run_runs WHERE run=?", (outcome.run,))["material"] == "transcripts"


def test_the_call_typed_meeting_notes_makes_one_meeting_and_the_others_make_none(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    code, out, err = process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)
    assert code == 0 and last(out)["done"] == 1
    assert "class=records" in err and "class=mentioned_in" in err
    draft = drafts_of(data, CALL)
    assert draft["extractor_version"] == "2.14" and draft["source"]["eligible_sha256"] == READER.read_speech_note(NOTES["call.md"])["header"]["transcript_sha256"]
    by_name = {i["name"]: i for i in draft["items"] if i["kind"] == "object"}
    assert by_name["Тимур Касенов"]["unit"] == "segment:4" and by_name["Ильяс Галиев"]["unit"] == "segment:3"
    transcript = transcript_of("call.md")
    for item in by_name.values():
        lo, hi = item["byte_range"]
        assert transcript[lo:hi].decode() == item["quote"]
    for name, cid, extra in (("call-as-note", ASNOTE, CALL_ANSWER.replace(', "match": "M-REC"', "")), ("voice", VOICE, VOICE_ANSWER)):
        meeting_free = answer(*[i for i in json.loads(extra)["items"] if i["kind"] != "object" or i["type"] != "meeting"])
        code, out, err = process(lake, data, capsys, "--content-id", cid, "--answer-file", answers_file(tmp, meeting_free, name + ".json"),
                                 "--today", TODAY)
        assert code == 0 and last(out)["done"] == 1, (name, out, err[-800:])
        assert "class=records" not in err, name
        s = Store.open(data, write=False)
        assert s.q("SELECT COUNT(*) AS n FROM idx_objects WHERE object_id IN (SELECT object_id FROM idx_keys WHERE form='Созвон')")[0]["n"] <= 1
        s.close()


def test_a_staged_run_keeps_the_unit_and_the_anchor_of_the_speech_row(stand, capsys, monkeypatch):
    from staged_support import links, roots
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    r = answers_file(tmp, roots(obj("o1", "organization", "Qadam AI", "Qadam AI"), obj("p1", "person", "Тимур Касенов", "Тимур Касенов")), "r.json")
    li = answers_file(tmp, links(), "l.json")
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CALL, "--answer-file", f"roots:{r}",
                             "--answer-file", f"links:{li}", "--today", TODAY)
    assert code == 0, (out, err[-800:])
    items = {i["name"]: i for i in drafts_of(data, CALL)["items"] if i["kind"] == "object"}
    assert (items["Qadam AI"]["unit"], items["Qadam AI"]["anchor"]) == ("segment:1", "speech-s1")
    assert (items["Тимур Касенов"]["unit"], items["Тимур Касенов"]["anchor"]) == ("segment:4", "speech-s4")


# ---- the backfill -------------------------------------------------------------------------------------------------------------------

def test_the_backfill_of_a_speech_note_under_a_file_with_no_transcripts_rule_is_skipped_with_no_request(stand, capsys, monkeypatch):
    from staged_support import links, roots
    from test_types_backfill import BY, apply, preview
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    r = answers_file(tmp, roots(obj("o1", "organization", "Qadam AI", "Qadam AI")), "r.json")
    li = answers_file(tmp, links(), "l.json")
    assert process(lake, data, capsys, "--passes", "staged", "--content-id", CALL, "--answer-file", f"roots:{r}", "--answer-file", f"links:{li}",
                   "--today", TODAY)[0] == 0
    for argv in (["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Supplier", "--definition", "A party that supplies goods.", *BY],
                 ["inbox", "add", "--data", data, "--kind", "link_type", "--name", "Supplies", "--definition", "A supplier supplies an organization.",
                  "--domain", "supplier", "--range", "organization", "--key", "supplies", *BY],
                 ["inbox", "accept", "--data", data, "--entry", "P-0001", "--key", "supplier", *BY],
                 ["inbox", "accept", "--data", data, "--entry", "P-0002", "--key", "supplies", *BY]):
        assert run(argv, lake, capsys)[0] == 0
    use_file(monkeypatch, tmp, TEXT_ONLY, "text.toml")
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key-value")
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"])
    s = Store.open(data, write=False)
    row = s.one("SELECT result, reason, material FROM run_runs WHERE mode='backfill'")
    s.close()
    assert (row["result"], row["reason"], row["material"]) == ("skipped", "transcripts_not_allowed", "transcripts")
    assert "material=transcripts reason=egress_not_allowed" in err and "MODEL_CALL_SENT" not in err


# ---- other notes' material ----------------------------------------------------------------------------------------------------------

class Spy:
    def __init__(self, real):
        self.real, self.seen = real, []

    def extract_graph_allows(self, job, digest, environ, material, also=()):
        self.seen.append((digest, material, dict(also)))
        return self.real.extract_graph_allows(job, digest, environ, material, also)

    def __getattr__(self, name):
        return getattr(self.real, name)


def run_in(e, setup, raw, cid, answers, reader=None, passes="single"):
    p = params(e.store, model_mod.InjectedSource(answers), reader, setup=setup, passes=passes)
    return p, run_mod.process_note(p, content_id=cid, note=raw, epoch=1, file="F", modified_at="2027-01-15T09:30:00Z")


TEXT_CID = "sha256:" + "7" * 64
TEXT_BODY = "Планёрка. Тимур Касенов обещал прислать план."


def text_note(reader):
    return make_note(reader, "t", TEXT_BODY, people=["Тимур Касенов"], title=None)


def test_other_sources_are_judged_by_their_own_material_and_a_store_of_text_only_makes_the_same_call_as_before(tmp_path, capsys):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Даурен Альжанов", ["я"], run=None, owner=True)
    setup = model_mod.configure_injected(models_env(tmp_path, ALL_TRANSCRIPTS))
    spy = Spy(setup.module)
    setup.module = spy
    reader = StubReader()
    raw = text_note(reader)
    run_in(e, setup, raw, TEXT_CID, [answer(obj("p", "person", "Тимур Касенов", "Тимур Касенов"))], reader)
    assert spy.seen[-1][1] == "text"
    run_in(e, setup, NOTES["call.md"], CALL, [CALL_ANSWER])
    assert spy.seen[-1][1:] == ("transcripts", {TEXT_CID.split(":")[1]: "text", CALL.split(":")[1]: "transcripts"})
    assert egress_mod.other_sources(e.store) == sorted([(TEXT_CID.split(":")[1], "text"), (CALL.split(":")[1], "transcripts")])
    run_in(e, setup, raw, TEXT_CID, [answer(obj("p", "person", "Тимур Касенов", "Тимур Касенов"))], reader)
    assert spy.seen[-1] == (TEXT_CID.split(":")[1], "text", {TEXT_CID.split(":")[1]: "text", CALL.split(":")[1]: "transcripts"})


def test_a_text_rule_with_sources_all_says_nothing_of_a_transcript_so_the_blocks_are_filtered_and_with_the_source_allowed_they_are_not(tmp_path, capsys):
    def stand_for(sub):
        e = Env(tmp_path / sub, level=4)
        with e.store.tx():
            ObjectIndex(e.store).add_object("person", "Даурен Альжанов", ["я"], run=None, owner=True)
        return e
    e = stand_for("a")
    yes = model_mod.configure_injected(models_env(tmp_path / "a", ALL_TRANSCRIPTS))
    p, speech = run_in(e, yes, NOTES["call.md"], CALL, [CALL_ANSWER])
    assert speech.result == "handoff"
    reader = StubReader()
    raw = text_note(reader)
    capsys.readouterr()
    (tmp_path / "narrow").mkdir()
    narrow = model_mod.configure_injected(models_env(tmp_path / "narrow", TEXT_ONLY))     # its own file: the setups read their files at each question
    p, outcome = run_in(e, narrow, raw, TEXT_CID, [answer(obj("p", "person", "Тимур Касенов", "Тимур Касенов"))], reader)
    err = capsys.readouterr().err
    line = next(l for l in err.splitlines() if "BLOCKS_FILTERED" in l)
    assert "scope=all" in line and re.search(r"objects_withheld=([1-9])", line)
    cands = e.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (outcome.run,))["text"]
    assert "Тимур Касенов" not in cands and "Qadam" not in cands            # no form that came only from the transcript is in the block
    # with the speech source allowed nothing is filtered
    e2 = stand_for("b")
    run_in(e2, yes, NOTES["call.md"], CALL, [CALL_ANSWER])
    capsys.readouterr()
    _, allowed = run_in(e2, yes, raw, TEXT_CID, [answer(obj("p", "person", "Тимур Касенов", "Тимур Касенов"))], reader)
    assert "BLOCKS_FILTERED" not in capsys.readouterr().err
    assert "Тимур Касенов" in e2.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (allowed.run,))["text"]


# ---- the store, the relay, the pins --------------------------------------------------------------------------------------------------

def test_the_store_step_adds_the_material_once_and_an_earlier_row_reads_as_text(tmp_path, monkeypatch):
    from test_store_step3 import old_store
    folder = old_store(tmp_path, monkeypatch, steps=4)
    s = Store.open(folder)
    assert s.info()["schema_version"] == len(store_mod.MIGRATIONS) and store_mod.MIGRATIONS[4][0] == "0005_run_material"
    assert {r["name"] for r in s.q("PRAGMA table_info(run_runs)")} >= {"material"}
    assert all(r["material"] is None for r in s.q("SELECT material FROM run_runs"))
    pairs = egress_mod.other_sources(s)
    assert pairs and all(material == "text" for _, material in pairs)
    s.close()
    again = Store.open(folder)
    assert again.info()["schema_version"] == 8
    again.close()


def test_the_servers_relay_lists_material_among_its_code_keys():
    text = (APPS / "server" / "src" / "GraphRun.ts").read_text()
    codes = re.search(r"const codeKeys = new Set\(\[(.*?)\]\)", text, re.S).group(1)
    assert '"material"' in codes


def test_the_extractor_versions_and_the_pinned_digests_do_not_move():
    from kos_graph import extraction
    assert (extraction.EXTRACTOR_VERSION, extraction.STAGED_EXTRACTOR_VERSION) == ("2.14", "3.14")


def test_the_script_writes_the_five_notes_each_read_by_the_pipelines_reader_and_nothing_with_a_real_address(tmp_path):
    PERSONA.main(["notes", str(tmp_path)])
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["call-as-note.md", "call-base.md", "call.md", "long.md", "voice.md"]
    for p in tmp_path.iterdir():
        READER.read_speech_note(p.read_bytes())
        assert not any(f in p.read_text().lower() for f in forbidden_strings())
    assert READER.read_speech_note((tmp_path / "call.md").read_bytes())["header"]["doc_type"] == "meeting_notes"
    assert READER.read_speech_note((tmp_path / "call-as-note.md").read_bytes())["header"]["doc_type"] == "note"
    assert READER.read_speech_note((tmp_path / "call-as-note.md").read_bytes())["header"]["sha256"] != \
        READER.read_speech_note((tmp_path / "call.md").read_bytes())["header"]["sha256"]
    assert len(READER.read_speech_note((tmp_path / "long.md").read_bytes())["transcript"].decode()) > 48000
    assert not READER.read_speech_note((tmp_path / "call-base.md").read_bytes())["rows"]


# ---- SPEC-324 A1, C2, test 17: a recording no rule lets through waits for nobody ----

def _count_waiting(tmp_path, allows, notes, *, refused=None, skip=None):
    """`commands._to_take` over a plan of real notes, with the egress question answered by `allows` (a function, as the models module's)."""
    from types import SimpleNamespace
    from kos_graph.extraction import commands
    store = Store.open(str(tmp_path / "t"), write=True)
    try:
        setup = SimpleNamespace(module=SimpleNamespace(extract_graph_allows=allows), job={"provider": "p"}, model="m", environ={})
        p = params(store, source=SimpleNamespace(), reader=READER, setup=setup, config_refusal=refused, passes="staged")
        plan = [SimpleNamespace(skip=skip, content_id=cid, fetched=SimpleNamespace(data=data, note_content_id="sha256:" + hashlib.sha256(data).hexdigest()))
                for cid, data in notes]
        return commands._to_take(plan, store, False, frozenset(), p)
    finally:
        store.close()


def test_a_recording_without_a_consent_rule_is_not_counted_as_waiting_but_one_whose_question_failed_is(tmp_path):
    notes = [(CALL, NOTES["call.md"])]
    no_rule = lambda *a, **k: {"allowed": False, "reason": "egress_not_allowed"}
    def broken(*a, **k):
        raise RuntimeError("unreadable")
    yes = lambda *a, **k: {"allowed": True, "scope": "all", "also": {}}
    assert _count_waiting(tmp_path / "a", no_rule, notes) == 0                                  # every run skips it: no note waits
    assert _count_waiting(tmp_path / "b", broken, notes) == 1                                   # the question could not be answered
    assert _count_waiting(tmp_path / "c", yes, notes) == 1                                      # consent given: the run takes it
    assert _count_waiting(tmp_path / "d", no_rule, notes, refused="invalid_model_config") == 1  # a refused configuration changes nothing
    assert _count_waiting(tmp_path / "e", no_rule, notes, skip="not_final") == 1                # still being written: counted
    assert _count_waiting(tmp_path / "f", no_rule, [(CALL, NOTES["call.md"]), (BASE, NOTES["call-base.md"])]) == 1   # a note that is no recording is counted


def test_the_count_logs_one_line_and_no_egress_decision_per_recording(tmp_path, capsys):
    """Round 7c: the consent question asked to count is no decision for a run: no EGRESS_DECIDED or EGRESS_REFUSED, one EGRESS_COUNTED."""
    notes = [(CALL, NOTES["call.md"])]
    no_rule = lambda *a, **k: {"allowed": False, "reason": "egress_not_allowed"}
    yes = lambda *a, **k: {"allowed": True, "scope": "all", "also": {}}
    capsys.readouterr()
    assert _count_waiting(tmp_path / "a", no_rule, notes) == 0
    assert _count_waiting(tmp_path / "b", yes, notes) == 1
    err = capsys.readouterr().err
    assert "EGRESS_DECIDED" not in err and "EGRESS_REFUSED" not in err
    assert err.count("EGRESS_COUNTED") == 1 and "blocked_recordings" in err


def test_the_count_and_the_next_real_run_agree_a_note_it_leaves_out_ends_unchanged_and_the_harness_route_has_its_own_settings(stand, capsys, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from kos_graph.extraction import commands
    lake, data, tmp = stand
    use_file(monkeypatch, tmp, ALL_TRANSCRIPTS)
    first = process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)
    assert first[0] == 0 and last(first[1])["done"] == 1
    store = Store.open(data, write=True)
    try:
        item = SimpleNamespace(skip=None, content_id=CALL, fetched=SimpleNamespace(data=NOTES["call.md"], note_content_id="sha256:" + hashlib.sha256(NOTES["call.md"]).hexdigest()))
        allows = SimpleNamespace(module=SimpleNamespace(extract_graph_allows=lambda *a, **k: {"allowed": True, "scope": "all", "also": {}}),
                                 job={"provider": "p"}, model="m", environ={})
        live = dict(source=SimpleNamespace(), setup=allows)           # consent given: the recording is not blocked
        same = params(store, passes="single", **live)
        # The run's settings alone (the checking run stored none of a model's) say whether the note would be left unchanged.
        version, digest = run_mod.settings_of(same)
        assert run_mod.same_as_latest(store, CALL, item.fetched.note_content_id, version, digest) is not None
        assert commands._to_take([item], store, False, frozenset(), same) == 0
        assert commands._to_take([item], store, True, frozenset(), same) == 1                          # asked to extract again: nothing left out
        other = params(store, passes="single", prompt="another prompt", **live)
        assert commands._to_take([item], store, False, frozenset(), other) == 1                        # another prompt digest: the run would take it
        harness = params(store, passes="single", harness=SimpleNamespace(sampling=None, setup=None), **live)
        assert run_mod.settings_of(harness)[0] != version and run_mod.settings_of(harness)[1] != digest   # the Harness route's own version and digest
    finally:
        store.close()
    second = process(lake, data, capsys, "--content-id", CALL, "--answer-file", answers_file(tmp, CALL_ANSWER), "--today", TODAY)
    assert second[0] == 0 and last(second[1])["unchanged"] == 1                                         # the count was right: nothing to take
