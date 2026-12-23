"""SPEC-327 B5: a fact's line is made of parts that name where their text is read from, and one gate lets each part to a job or not.

Every text that comes only from the recording holds a word of its own here, whichever field of the fact it stands in, and the whole request
bodies are searched for those words. Invented names, recordings and models; the requests go to a stub on loopback."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from graph_fixture import GRAPH_SRC, Fixture, add_note, cid, graph_modules, range_of, read_all, search_result
from kos_search import claim_evidence, fact_line
from kos_search.fact_line import FIXED, OWN, FactLine, Field, Part
from kos_search.graph import GraphReader
from kos_search.jobs import Consent, source_digest
from kos_search.store import Index
from spec106_rig import FLASH, RERANKER
from test_a2_request_bodies import CLOSED, OP, OPEN, ask, rigs, rule, text  # noqa: F401  (`rigs` is a fixture)

PLAIN = cid("plain-document")
A, B = source_digest(OPEN), source_digest(CLOSED)
SAID = ("The launch plan is due 2027-03-08.", "The launch plan goes to AO.", "The launch plan stays with our colleague.",
        "The launch plan moves to the north hall.", "The launch plan waits for the crane.", "The launch plan has a budget of 40 units.")
HEARD = ("AO is Qazyna Endova, and Olga Objectova is our colleague. Vera Valuova, Sania Speakova and Kamila Candidova came. Dina Datova too. "
         "The launch plan is due 2027-04-09.")
# What only the recording holds, by the field of the fact's line it would stand in.
FIELDS = {"the end of a link": "Endova", "an object as a value": "Objectova", "the text of a value": "Valuova", "the speaker": "Speakova",
          "a candidate of a doubt": "Candidova", "the words of a date": "Datova", "a date of another note": "2027-04-09"}
# Words where the graph's code writes one of its own: nothing says where these come from.
UNKNOWN = {"the kind": "Kindova", "the basis": "Basisova", "the modality": "Modalova", "a mark": "Markova", "the basis of a year": "Yearova"}


def evidence_over(monkeypatch, extra):
    """The evidence of a published fact over the invented store; `extra(a)` gives the fields of one fact."""
    def load(db, assertions):
        for a in assertions:
            a["evidence"] = {"kind": "statement", "basis": "explicit", "contentId": a["content_id"], "unit": a["unit"], "start": 0, "end": 1,
                             "wording": a["quote"], "quote": a["quote"], "noteContentId": "n", "epoch": 1, "dates": [], "marks": [], **extra(a)}
        return []

    monkeypatch.setattr(claim_evidence, "load", load)
    for name in ("version_matches", "inside", "matches_passage"):
        monkeypatch.setattr(claim_evidence, name, lambda *a: True)


def world(folder, index, monkeypatch, described=(), *, words=True):
    """A document's facts about the launch plan, and a recording that alone holds a word for every field of their lines."""
    rows = [{"id": f"d{k}", "anchor": f"d-f{k}", "text": said} for k, said in enumerate(SAID, 1)]
    spans = add_note(index, PLAIN, rows, kind="text", reader="harness")
    heard = add_note(index, CLOSED, [{"id": "c1", "anchor": "speech-s1", "text": HEARD, "family": "speech", "segments": (1, 1)}], kind="media", reader="harness", file_ids=("file-2",))
    g = Fixture(folder / "graph")
    g.run_row("run-d", PLAIN, "text")
    g.run_row("run-c", CLOSED, "transcripts")
    task = g.obj("launch plan", "task", run="run-d")
    people = {name.split()[1]: g.obj(name, run="run-c") for name in ("Qazyna Endova", "Olga Objectova", "Vera Valuova", "Sania Speakova",
                                                                    "Kamila Candidova", "Dina Datova")}

    def at(k):
        quote = SAID[k - 1].rstrip(".")
        return dict(content=PLAIN, unit=f"fragment:{k}", byte_range=range_of(spans, f"d{k}", quote), quote=quote)

    g.value(task, "due_date", "date", "2027-03-08", **at(1))
    g.link(task, "assigned_to", people["Endova"], **at(2))
    g.value(task, "keeper", "object", people["Objectova"], **at(3))
    g.value(task, "remark", "text", "moves to the north hall", **at(4))
    g.value(task, "waits_for", "text", "the crane of Vera Valuova", **at(5))
    g.value(task, "budget", "text", "40 units", **at(6))
    said = "The launch plan is due 2027-04-09"
    g.value(task, "due_date", "date", "2027-04-09", content=CLOSED, unit="segment:1", byte_range=range_of(heard, "c1", said), quote=said)
    g.close()

    def extra(a):
        if a["relation"] == "remark":
            return {"speaker": "Sania Speakova", "asWritten": "the day of Dina Datova", "marks": ["identity_unresolved"],
                    "candidates": ["Kamila Candidova"], "modality": "proposed"}
        if a["relation"] == "budget" and words:
            return {"kind": "Kindova", "basis": "Basisova", "modality": "Modalova", "marks": ["Markova"],
                    "yearQualifier": {"written": "8 March", "year": 2027, "basis": "Yearova"}}
        return {}

    evidence_over(monkeypatch, extra)
    return folder / "graph"


def found(bodies, words):
    return {field for field, word in words.items() if word in text(bodies)}


@pytest.mark.parametrize("digests", [(A,), None])
def test_no_field_of_a_facts_line_carries_a_word_of_a_recording_that_no_rule_names(rigs, digests):
    """`None`: no rule at all. The document's facts still go: each without the part it may not carry."""
    rules = [rule("mac_chat", FLASH, *digests), rule("mac_rerank", RERANKER, *digests)] if digests else []
    got, writes, checks, reranks = ask(rigs((), *rules, make=world), (PLAIN, CLOSED))
    assert (len(writes), len(checks), bool(reranks)) == (2, 1, bool(digests)), got["answer"]          # with no rule the reranker is not asked
    for bodies in (writes[:1], writes[1:], checks, reranks):
        assert found(bodies, FIELDS) == set() and found(bodies, UNKNOWN) == set()
    for kept in ("moves to the north hall", "due date: 2027-03-08", "budget: 40 units", "modality proposed", "marks identity_unresolved"):
        assert kept in text(writes[:1]) and (kept in text(reranks) or not digests), kept                      # the fact stays, and its own fields with it


def test_with_a_rule_for_that_recording_every_field_goes_with_its_word(rigs):
    got, writes, checks, reranks = ask(rigs((), rule("mac_chat", FLASH, B), rule("mac_rerank", RERANKER, B), make=world), (PLAIN, CLOSED))
    assert len(writes) == 2 and checks, got["answer"]
    for bodies in (writes[:1], writes[1:], reranks):
        assert found(bodies, FIELDS) == set(FIELDS)
        assert found(bodies, UNKNOWN) == set()                                              # no rule names the source of an unknown word


def test_each_job_gets_the_line_that_its_own_consent_allows(rigs):
    """The answer's model may have the recording and the reranker may not: the same fact goes to both, shorter to the second."""
    _got, writes, _checks, reranks = ask(rigs((), rule("mac_chat", FLASH, B), rule("mac_rerank", RERANKER, A), make=world), (PLAIN, CLOSED))
    assert found(writes[:1], FIELDS) == set(FIELDS) and found(reranks, FIELDS) == set()
    assert "moves to the north hall" in text(reranks)


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def lines(folder, index, consent, query="launch plan"):
    return read_all(GraphReader(str(folder)), OP, query, [], index, {"versions": "all", "filters": {}}, consent)


def test_the_words_beside_the_line_in_the_check_pass_the_same_gate(tmp_path, index, monkeypatch):
    out = lines(world(tmp_path, index, monkeypatch), index, Consent())
    fact = next(f for f in out.facts if f["relation"] == "budget")
    assert (fact["basis"], fact["modality"], fact["marks"]) == (None, None, [])


def test_a_speaker_that_the_facts_own_note_names_is_shown(tmp_path, index, monkeypatch):
    graph = world(tmp_path, index, monkeypatch)
    add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": SAID[3] + " Sania Speakova wrote this."}], kind="text", reader="harness")
    reader = GraphReader(str(graph))
    seen = reader.read(OP, "launch plan", [], index, {"versions": "all", "filters": {}}, Consent()).run
    assert seen.listed_name("Sania Speakova", "a passage without it", PLAIN) is None
    assert seen.listed_name("Kamila Candidova", "a passage without it", PLAIN) == {B}
    assert seen.listed_name("Nobody Known", "a passage without it", PLAIN) == frozenset()


def test_with_no_recordings_the_lines_stay_as_they_were_byte_for_byte(tmp_path, index, monkeypatch):
    """The lines as the reader wrote them before its parts had sources."""
    folder = tmp_path / "graph"
    said = ("The parser task is due 8 March.", "Timur Bekov owns the parser task.", "The parser task may cost 1500 USD.", "The parser task is due 9 April.")
    spans = add_note(index, PLAIN, [{"id": f"d{k}", "anchor": f"d-f{k}", "text": t} for k, t in enumerate(said, 1)], kind="text", reader="harness")
    g = Fixture(folder)
    g.run_row("run-d", PLAIN, "text")
    task, timur = g.obj(LONG, "task", run="run-d"), g.obj("Timur Bekov", run="run-d")
    state = g.member("open_question")

    def at(k):
        quote = said[k - 1].rstrip(".")
        return dict(content=PLAIN, unit=f"fragment:{k}", byte_range=range_of(spans, f"d{k}", quote), quote=quote)

    g.value(task, "due_date", "date", "2027-03-08", valid_from="2027-03-08", valid_to="2027-03-08", **at(1))
    g.link(task, "assigned_to", timur, valid_from="2027-03-01", time_kind="starts", **at(2))
    g.value(task, "budget", "text", "may cost\n1500 USD", status="superseded", **at(3))
    g.value(task, "due_date", "date", "2027-04-09", **at(4))
    g.value(task, "state", "object", state, **at(3))
    g.close()

    def extra(a):
        if a["value"] == "2027-03-08":
            return {"asWritten": "8 March", "marks": ["year_inferred"], "basis": "derived", "modality": "planned",
                    "yearQualifier": {"written": "8 March", "year": 2027, "basis": "document_date"}}
        if a["relation"] == "assigned_to":
            return {"speaker": "Dana\tOrazova", "modality": "decided", "kind": "decision", "dates": [{"kind": "start", "inferred": False}],
                    "marks": ["identity_unresolved"], "candidates": ["Timur Bekov", {"name": "Timur Bekov (depot)"}, "", "Timur B.", "Tim"]}
        return {"kind": "an older word", "basis": "stated"} if a["relation"] == "budget" else {}

    evidence_over(monkeypatch, extra)
    for consent in (Consent(), Consent(everything=True)):
        out = lines(folder, index, consent, LONG)
        assert out.lines == EXPECTED
        assert all(len(line.encode()) <= 300 for line in out.lines)


def test_only_names_shrink_when_a_line_has_no_room(tmp_path, index, monkeypatch):
    """Two bytes a letter, a long speaker and long words as written: the names shrink to the last step, and the type and the relation stay
    whole. The line is the one the reader wrote before its parts had sources."""
    said = "Товарищество готовит договор аренды склада до конца следующей недели"
    spans = add_note(index, PLAIN, [{"id": "d1", "anchor": "d-f1", "text": said + "."}], kind="text", reader="harness")
    g = Fixture(tmp_path / "graph")
    g.run_row("run-d", PLAIN, "text")
    task, firm = g.obj(LONG_RU, "task", run="run-d"), g.obj("Товарищество складских работников", "organization", run="run-d")
    g.link(task, "assigned_to", firm, content=PLAIN, unit="fragment:1", byte_range=range_of(spans, "d1", said), quote=said)
    g.value(task, "open_question", "text", "до конца следующей недели", content=PLAIN, unit="fragment:1", byte_range=range_of(spans, "d1", said), quote=said)
    g.close()
    evidence_over(monkeypatch, lambda a: {"speaker": "Айгерим Маратовна Садыкова, заместитель директора", "modality": "hypothesis",
                                          "asWritten": "до конца следующей недели или позже того", "marks": ["identity_unresolved", "date_unresolved"],
                                          "candidates": ["Товарищество складских работн", "Товарищество складов и работ"]})
    for consent in (Consent(), Consent(everything=True)):
        assert lines(tmp_path / "graph", index, consent, LONG_RU).lines == EXPECTED_RU


LONG_RU = "подготовить договор аренды склада на проверку юристам"
EXPECTED_RU = [
    '[G1] statement (explicit) | task "подготов" — open question: до конца следующей недели'
    ' | no dates | current | modality hypothesis; marks identity_unresolved, date_unresolved'
    '; speaker Айгерим Маратовна Садыкова, заместитель директора; as written до конца следующей недели или позже того'
    '; candidates Товарищество складских работн, Товарищество складов и работ | passage 1',
    '[G2] statement (explicit) | task "подготов" — assigned to → organization "Товарище"'
    ' | no dates | current | modality hypothesis; marks identity_unresolved, date_unresolved'
    '; speaker Айгерим Маратовна Садыкова, заместитель директора; as written до конца следующей недели или позже того'
    '; candidates Товарищество складских работн, Товарищество складов и работ | passage 1']
LONG = "parser task of the long and wide northern harbour depot of the long and wide northern harbour depot"
EXPECTED = [
    '[G1] statement (explicit) | task "parser task of the long and wide northern harbour depot of the long and wide nor"'
    ' — state: open_question | no dates | current | passage 1',
    '[G2] statement (explicit) | task "parser task of the long and wide northern harbour depot of the long and wide nor"'
    ' — due date: 2027-04-09 | no dates | current | marks date_conflict; alternatives 8 March / 2027-04-09 (2) | passage 2',
    '[G3] statement (derived) | task "parser task of the long and wide northern harbour depot of the l"'
    ' — due date: 2027-03-08 | no dates | current | modality planned; marks year_inferred, date_conflict; as written 8 March; year basis document_date; alternatives 8 March / 2027-04-09 (2) | passage 3',
    '[G4] an older word (stated) | task "parser task of the long and wide northern harbour depot of the long and wide nor"'
    ' — budget: may cost 1500 USD | no dates | no longer current | passage 1',
    '[G5] decision (explicit) | task "parser task of the long and wide northern harbour depot "'
    ' — assigned to → person "Timur Bekov" | from 2027-03-01 | current | modality decided; marks identity_unresolved; speaker Dana Orazova; candidates Timur Bekov, Timur Bekov (depot), Timur B. | passage 4']


# -- the parts themselves ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("source, needs", [(None, ()), ("", ()), ("somewhere", ()), (OWN, None)])
def test_a_text_without_a_known_source_is_no_part(source, needs):
    with pytest.raises(ValueError):
        Part("a text", source, needs)


def test_a_field_takes_parts_only():
    with pytest.raises(ValueError):
        Field("speaker", ("Sania Speakova",))


def test_the_line_is_the_only_text_of_a_fact_and_a_withheld_part_leaves_no_trace():
    closed = (frozenset({B}),)
    task = Part("task", "registry", ()), Part("launch plan", "name", ())
    line = FactLine(fact=(), subject=task, relation=Part("remark", "registry", ()), target=None, value=Part("goes north", OWN, (), 80),
                    moment=Part("no dates", OWN, (), 80), current=True, head=(Part("statement", FIXED, (), 40), Part("explicit", FIXED, (), 40)),
                    fields=(Field("speaker", (Part("Sania", "named", closed, 80),)),
                            Field("candidates", tuple(Part(name, "named", closed if name == "Kamila" else (), 30) for name in ("Kamila", "Ann", "Bo", "Cy", "Di")), most=3)),
                    room=280, longest=80)
    assert line.line(Consent()) == 'statement (explicit) | task "launch plan" — remark: goes north | no dates | current | candidates Ann, Bo, Cy'
    assert "speaker Sania; candidates Kamila, Ann, Bo" in line.line(Consent(digests=frozenset({B})))


def test_the_fixed_words_are_those_that_the_graphs_code_writes():
    """A word added there without being added here would be withheld where recordings are, so this fails first."""
    graph_modules()
    from kos_graph.extraction import draft

    source = (GRAPH_SRC / "kos_graph" / "extraction" / "evidence.py").read_text()
    dates = (GRAPH_SRC / "kos_graph" / "dates.py").read_text()
    body = dates[dates.index("def choose_reference"):dates.index("class Interval")]
    assert set(draft.MODALITIES) == fact_line.MODALITIES
    assert set(re.findall(r'marks\.append\("(\w+)"\)', source)) | {"date_conflict"} == fact_line.MARKS
    assert set(re.findall(r'return [^\n]*, "(\w+)"', body)) | {"time_mention"} == fact_line.DATE_RULES and '"time_mention"' in source
    kinds = source[source.index("def _kind_basis"):source.index("def _segment_text")] + source[source.index("KIND_OF ="):source.index("ASSUMED =")]
    assert fact_line.KINDS | fact_line.BASES <= set(re.findall(r'"(\w+)"', kinds))
    assert set(re.findall(r'"(\w+)"', kinds)) <= fact_line.VOCABULARY
