"""SPEC-074 Amendment 1: the proposal stem key (its examples and its known gaps), store step 4 (`0004_proposal_stem_keys`), the
read-only commands on a version-3 store, a suppressed proposal's form and the lowest entry ID joined (AC-1, AC-6, AC-8, AC-17)."""

import hashlib
import json
import sqlite3

import pytest
from fakelake import FakeLake

from kos_graph import log, store as store_mod
from kos_graph.extraction.normalize import normalise, stems
from kos_graph.inbox import place, read
from kos_graph.inbox.keys import proposal_keys, proposal_stem_key, same_keys, stem_proposal_word
from kos_graph.store import Store

from staged_support import add_decision, add_entry
from test_cli import run


def stem(text):
    return proposal_stem_key(normalise(text))


@pytest.mark.parametrize("a,b,key", [
    ("Ритуал", "ритуалы", "ритуал"), ("Метод", "методы", "метод"), ("Труд", "Труды", "труд"), ("Привычка", "привычки", "привычк"),
    ("Привычка", "ПРИВЫЧКУ", "привычк"), ("Понятие", "понятия", "понят"), ("Concept", "Concepts", "concept"),
    ("Theory", "Theories", "theory"), ("Class", "Classes", "class"), ("Ритуал", "ритуалов", "ритуал")])
def test_the_proposal_stem_key_joins_the_examples_of_the_amendment(a, b, key):
    assert stem(a) == stem(b) == key
    assert same_keys(proposal_keys(a), proposal_keys(b))


def test_the_proposal_stem_key_keeps_apart_words_that_differ_before_their_ending():
    assert stem("метод") != stem("метр") and stem("труд") != stem("труба")
    assert stem("место") == stem("месть") == "мест"                  # known: words that differ only in their ending can meet


def test_the_known_gaps_of_the_proposal_stem_key_are_the_ones_the_amendment_accepts():
    assert stem("Привычек") == "привычек" != stem("Привычка")               # a genitive plural with a fleeting vowel
    assert stem("медленного") == "медленног"                                 # an adjective case ending outside the list
    assert stem("analysis") == "analysi" != stem("analyses")                  # English words with a Greek plural
    assert stem("балалар") == "балалар"                                      # a Kazakh plural with no Kazakh-only letter is read as Russian


def test_each_removal_happens_once_the_longest_ending_leaving_three_letters_and_the_stems_are_sorted_and_unique():
    assert stem_proposal_word("ритуалами") == "ритуал"            # the longest ending of its list: `ами`
    assert stem_proposal_word("дом") == "дом" and stem_proposal_word("дома") == "дом"     # `а` leaves 3 letters
    assert stem_proposal_word("доме") == "дом" and stem_proposal_word("до") == "до"        # nothing leaves fewer than 3 letters
    assert stem_proposal_word("авы") == "авы"                                              # `ы` would leave 2
    assert stem_proposal_word("кітаптарның") == "кітап"                                    # Kazakh: a case ending, then a plural ending
    assert stem_proposal_word("кітаптар") == "кітап" and stem_proposal_word("кітаптың") == "кітап"
    assert stem_proposal_word("theories") == "theory" and stem_proposal_word("boxes") == "box" and stem_proposal_word("class") == "class"
    assert stem_proposal_word("buses") == "bus" and stem_proposal_word("bus") == "bus" and stem_proposal_word("2026") == "2026"
    assert stem_proposal_word("中文字") == "中文字"                                          # another script is kept
    assert stem("Новые понятия понятия") == "нов понят"
    assert stem("Понятия новые") == stem("новые понятие")                                   # sorted
    assert stem("The idea of idea") == "idea"                                               # stop words dropped, repeats joined


def test_the_latin_key_keeps_its_final_s_rule_so_a_latin_plural_meets_a_cyrillic_entry():
    assert proposal_keys("Rituals")[1] == proposal_keys("Ритуал")[1] == "ritual"
    assert proposal_keys("Gas")[1] == "gas"
    assert same_keys(proposal_keys("Rituals"), proposal_keys("Ритуал"))


# ---- store step 4 -----------------------------------------------------------------------------------------------------------


def version3_store(tmp_path, monkeypatch):
    """A store at version 3 with entries whose stem keys were made by amendment 21's stem (the old key)."""
    folder = tmp_path / "d"
    with monkeypatch.context() as m:
        m.setattr(store_mod, "MIGRATIONS", store_mod.MIGRATIONS[:3])
        s = Store.open(folder)
        for entry_id, name, status, forms in (("P-0001", "Ритуал", "pending", []), ("P-0002", "ритуалы", "pending", ["Ритуалы"]),
                                              ("P-0003", "Метод", "pending", ["Методы"]), ("P-0004", "Идея", "rejected", [])):
            add_old(s, entry_id, name, status, forms)
        s.close()
    return folder


def add_old(s, entry_id, name, status, forms):
    n = normalise(name)
    with s.tx():
        s.conn.execute("INSERT INTO inbox_entries (entry_id, kind, level, name, normalised, latin_key, stem_key, definition, origin, "
                       "status, created_at) VALUES (?,?,?,?,?,?,?,?,'model',?,'t')",
                       (entry_id, "object_type", "root", name, n, proposal_keys(name)[1], " ".join(sorted(stems(n))), "d", status))
        for form in (name, *forms):
            fn = normalise(form)
            s.conn.execute("INSERT OR IGNORE INTO inbox_forms (entry_id, form, normalised, latin_key, stem_key, run) VALUES (?,?,?,?,?,?)",
                           (entry_id, form, fn, proposal_keys(form)[1], " ".join(sorted(stems(fn))), "00000001"))


def digest_of(conn, table, skip=()):
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[1] not in skip]
    rows = conn.execute(f"SELECT {','.join(cols)} FROM {table} ORDER BY 1, 2").fetchall()
    return hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()


def test_the_read_only_commands_on_a_version_three_store_answer_from_the_stored_keys_and_change_nothing(tmp_path, monkeypatch, capsys):
    folder = version3_store(tmp_path, monkeypatch)
    path = folder / "graph.sqlite"
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    code, out, err = run(["inbox", "list", "--data", str(folder), "--json"], FakeLake(), capsys)
    d = json.loads(out)
    assert code == 0 and d["store_version"] == 3 and [e["entry"] for e in d["entries"]] == ["P-0001", "P-0002", "P-0003"]
    code, out, err = run(["registry", "show", "--data", str(folder), "--json"], FakeLake(), capsys)
    assert code == 0 and json.loads(out)["store_version"] == 3
    keys = Store.open(folder, write=False)
    assert keys.q("SELECT stem_key FROM inbox_entries WHERE entry_id IN ('P-0001','P-0002') ORDER BY entry_id") == [
        {"stem_key": "риту"}, {"stem_key": "ритуал"}]                 # the old keys, as they are
    keys.close()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha


def test_step_four_recomputes_only_the_stem_keys_merges_nothing_and_a_later_proposal_joins_the_lowest_entry_id(tmp_path, monkeypatch, capsys):
    folder = version3_store(tmp_path, monkeypatch)
    old = sqlite3.connect(folder / "graph.sqlite")
    before = {t: digest_of(old, t, skip=("stem_key",)) for t in ("inbox_entries", "inbox_forms", "inbox_decisions", "reg_coverage")}
    others = {t: digest_of(old, t) for t in ("run_runs", "asrt_assertions", "idx_objects")}
    old.close()
    log.setup("00000000-0000-7000-8000-000000000004", 4, "test")
    code, out, err = run(["prepare", "--data", str(folder)], FakeLake(), capsys)
    assert code == 0 and "STORE_MIGRATED" in err and "from=3" in err and "to=8" in err and "steps=5" in err
    s = Store.open(folder)
    for table, text_col in (("inbox_entries", "name"), ("inbox_forms", "form")):
        for r in s.q(f"SELECT {text_col} AS text, stem_key FROM {table}"):
            assert r["stem_key"] == proposal_keys(r["text"])[2]
    later = ("narrows", "given_key", "given_differs")      # the columns step 7 adds (SPEC-074 Amendment 6, SPEC-069 amendment 38)
    assert {t: digest_of(s.conn, t, skip=("stem_key", *later)) for t in before} == before                 # no other column changed
    assert {t: digest_of(s.conn, t, skip=later) for t in others} == others
    assert [r["entry_id"] for r in s.q("SELECT entry_id FROM inbox_entries WHERE status='pending' AND stem_key='ритуал'")] == [
        "P-0001", "P-0002"]                                                                          # still two entries: no merge by code
    items = [{"kind": "type_proposal", "key": "r.p", "id": "p", "level": "root", "name": "ритуалов", "definition": "d"},
             {"kind": "object", "key": "r.o", "instance": {"level": "root", "proposal": "p", "proposal_key": "r.p"}}]     # used (SPEC-104 C10.3)
    rows = [{"key": "r.p"}]
    with s.tx():
        placed = place.place(s, "run-1", items, rows)
    assert placed.counts["joined"] == 1 and items[0]["entry"] == "P-0001" and items[0]["outcome"] == "joined"     # the lowest ID
    assert "ритуалов" in read.forms_of(s, "P-0001")
    s.close()
    # opening again does not run the step twice
    code, out, err = run(["prepare", "--data", str(folder)], FakeLake(), capsys)
    assert code == 0 and "STORE_MIGRATED" not in err


def test_a_suppressed_proposals_form_joins_the_rejected_entry_and_its_line_shows_the_name_and_four_other_forms(tmp_path):
    s = Store.open(tmp_path / "s")
    add_entry(s, "P-0001", "Ритуал", "root", status="rejected")
    add_decision(s, "P-0001")
    for n, form in enumerate(["ритуалы", "ритуалов", "ритуалом", "ритуале", "ритуалу"], 1):
        items = [{"kind": "type_proposal", "key": f"r.p{n}", "id": f"p{n}", "level": "root", "name": form, "definition": "d"},
                 {"kind": "object", "key": f"r.o{n}", "instance": {"level": "root", "proposal": f"p{n}", "proposal_key": f"r.p{n}"}}]
        with s.tx():
            placed = place.place(s, f"0000000{n}", items, [{"key": f"r.p{n}"}])
        assert placed.counts["suppressed"] == 1 and items[0]["outcome"] == "suppressed" and items[0]["entry"] == "P-0001"
    assert read.forms_of(s, "P-0001") == ["Ритуал", "ритуалы", "ритуалов", "ритуалом", "ритуале", "ритуалу"]   # the rejected entry gains each form
    assert read.do_not_propose_block(s, "root").split("\n", 4)[4] == "- Ритуал; ритуалу; ритуале; ритуалом; ритуалов"            # name and the latest four
    assert s.one("SELECT status FROM inbox_entries WHERE entry_id='P-0001'")["status"] == "rejected"
    s.close()
