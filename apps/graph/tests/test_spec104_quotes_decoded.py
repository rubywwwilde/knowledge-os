"""SPEC-104 A6 (AC-27): the speech note's character references are read by one decoding in the quote finder, the check for a name and the
mention check, for every kind of note. Invented notes only."""

from pathlib import Path

from kos_graph.extraction import note as note_mod, quotes
from extraction_support import StubReader, make_note

TEXT = ("# Harbour minutes\n\nThe deal closed on 2027&#45;03&#45;14&#46; Everyone agreed&#44; quietly&#58; no vote was needed&#46;\n\n"
        "A plain line follows here.")
SPEECH = ("# Recording\n\n- [00:00:01](#t) Wen Okafor said the quay opens on Monday&#46;\n- [00:00:09](#t) Then Ilsa asked&#44; who pays&#63;")
PIPELINE = Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "src" / "memory_os" / "speech" / "timeline.py"


def read(body):
    reader = StubReader()
    return note_mod.read_note_bytes(make_note(reader, "d", body), reader)


def test_27_the_table_is_the_speech_timelines():
    text = PIPELINE.read_text()
    line = next(line for line in text.splitlines() if line.startswith("ENTITIES = "))
    assert line == 'ENTITIES = {f"&#{ord(char)};": char for char in punctuation + "·"}'
    from string import punctuation
    assert quotes.ENTITIES == {f"&#{ord(char)};": char for char in punctuation + "·"}
    assert quotes.ENTITY.pattern == r"&#[0-9]{1,4};"
    assert "ENTITY = re.compile(r\"&#[0-9]{1,4};\")" in text


def test_27_decode_keeps_a_start_and_an_end_for_each_decoded_character_and_leaves_other_references():
    decoded, starts, ends = quotes.decode("a&#44;b&#1046;c&#46;")
    assert decoded == "a,b&#1046;c."                      # a letter's reference is not in the table: it stays as written
    assert starts[1] == 1 and ends[1] == 6 and ends[-1] == len("a&#44;b&#1046;c&#46;")
    assert quotes.decode("plain") == ("plain", [0, 1, 2, 3, 4], [1, 2, 3, 4, 5])


def test_27_a_quote_written_decoded_is_found_with_a_byte_range_that_includes_the_closing_reference():
    r = read(TEXT)
    found = quotes.find(r.eligible, r.fragments, "Everyone agreed, quietly: no vote was needed.")
    assert found.found and found.match == "decoded"
    lo, hi = found.byte_range
    assert r.source[lo:hi].decode() == "Everyone agreed&#44; quietly&#58; no vote was needed&#46;" == found.text
    item = {"quote_found": True}
    quotes.record(item, found)
    assert item["quote_match"] == "decoded" and quotes.counts([item])["by_entities"] == 1


def test_27_a_quote_copied_with_the_references_is_exact_and_a_letter_reference_is_not_decoded():
    r = read(TEXT)
    found = quotes.find(r.eligible, r.fragments, "Everyone agreed&#44; quietly")
    assert found.found and found.match == "exact"
    assert not quotes.find(r.eligible, r.fragments, "Everyone agreed&#1046; quietly").found
    assert quotes.counts([])["by_entities"] == 0


def test_27_an_escaped_date_is_found_by_the_decoded_quote_in_a_text_note_and_in_a_recording():
    r = read(TEXT)
    found = quotes.find(r.eligible, r.fragments, "closed on 2027-03-14.")
    assert found.found and found.match == "decoded"
    s = read(SPEECH)
    found = quotes.find(s.eligible, s.fragments, "Then Ilsa asked, who pays?")
    assert found.found and found.match == "decoded"


def test_27_the_checks_read_the_decoded_quote_beside_the_one_as_written():
    quote = "closed on 2027&#45;03&#45;14&#46; Everyone"
    assert quotes.mention_in("2027-03-14", quote) and quotes.mention_in("2027&#45;03&#45;14", quote)
    assert quotes.mention_in("14. Everyone", quote) and not quotes.mention_in("2027-03-15", quote)
    texts = quotes.check_texts({"quote": quote})
    assert texts[0] == quote and any("2027-03-14" in t for t in texts)
    plain = {"quote": "No references here."}
    assert quotes.check_texts(plain) == ["No references here.", *quotes.plain_pieces("No references here.")]       # nothing that passed before fails or changes


def test_27_the_eligible_view_keeps_the_references_as_written():
    r = read(TEXT)
    assert "2027&#45;03&#45;14&#46;" in r.source.decode()
    found = quotes.find(r.eligible, r.fragments, "2027&#45;03&#45;14&#46;")
    assert found.found and found.match == "exact"


def test_27_enter_takes_a_date_written_with_references_as_written_and_still_refuses_another():
    import pathlib, tempfile
    from test_enter import Env, batch, claim, ext_registry, person
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        env = Env(tmp, extra_registry=[ext_registry(tmp)])
        quote = "closed on 2027&#45;03&#45;14&#46; Everyone agreed"
        good = claim(time=[{"as_written": "2027-03-14", "kind": "holds_at"}], quote=quote)
        bad = claim(time=[{"as_written": "2027-03-15", "kind": "holds_at"}], quote=quote)
        res = env.enter([batch("f", "x", [good], [person()], document_date="2027-03-20")])
        assert res["batches"][0]["claims"][0]["outcome"] != "refused"
        res = env.enter([batch("g", "y", [bad], [person()], document_date="2027-03-20")])
        assert res["batches"][0]["claims"][0]["reason"] == "as_written_not_in_quote"
        dated = claim(relation="due_date", value={"date": "2027-03-14"}, quote=quote)
        res = env.enter([batch("h", "z", [dated], [person()], document_date="2027-03-20")])
        assert res["batches"][0]["claims"][0].get("reason") != "as_written_not_in_quote"
