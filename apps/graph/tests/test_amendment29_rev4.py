"""SPEC-069 amendment 29, revision 4 (AC-26 (i), automated tests): a proper name of a product, service or organisation names one
individual in every note. The new bullet, the third example, the guards of revision 3 that stay, the unchanged system line, the new digest,
the versions 2.10 and 3.10 and a 3.9 draft extracted again. Invented data only."""

import hashlib

from test_staged_run import CID, StubReader, basic_answers, env, hand_off, note, staged_note  # noqa: F401  (the fixture)

from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, prompt as prompt_mod, secondlook

TEXT = prompt_mod.STAGE_PROMPTS["second_look"]
NEW_DIGEST = "18d728285bdd5d8f6e9e01e13a311d15fed0236ed21981a27cdd8560f0b348af"

BULLET = ("- A proper name of a product, service, organization, platform or tool also names one individual, the same in every note. A note that "
          "speaks of it in general still means that one individual, not a kind, and a different conversation, chat, session, account or use of it "
          "is not a different individual. Judge the object its name names, not something else the passage speaks of. A thing that only bears the "
          "name or lives on it, such as a deal with the organization, a bot on the platform or a project named after it, is a different individual "
          "from the one the name names, unless the note shows that the found object is that very thing.\n")
FIRST = "agrees with the known object's passages.\n"
EXAMPLE = ('A known product "Pellora", named before in "I asked Pellora to tidy the slides", and a found product "Pellora" in "in this chat '
           'Pellora suggested a shorter title" are the same: one product, whatever conversation it is used in.')


def test_the_digest_is_pinned_and_is_the_sha256_of_the_text():
    assert prompt_mod.stage_digest("second_look") == NEW_DIGEST
    assert hashlib.sha256(TEXT.encode("utf-8")).hexdigest() == NEW_DIGEST


def test_the_new_bullet_follows_the_first_bullet_and_the_third_example_ends_the_paragraph():
    assert FIRST + BULLET + "- Being of one kind is not evidence." in TEXT
    assert TEXT.count(BULLET) == 1
    assert TEXT.count("Three invented examples.") == 1 and "Two invented examples." not in TEXT
    assert "the same person, the same document and the same date. " + EXAMPLE + "\n\n# What to return" in TEXT
    for word in ("Pellora",):
        assert word in TEXT


def test_revision_threes_guards_still_stand_and_the_system_line_is_unchanged():
    for guard in ("Equal or similar names are not evidence when the name is a common word for a kind of thing",
                  "Being of one kind is not evidence.",
                  "When one side means a kind in general and the other a particular one, they are not the same.",
                  "So when you are unsure, answer false.",
                  'Where a line or message names who wrote it, "I" in it is that writer; elsewhere "I" is the owner.'):
        assert guard in TEXT
    assert prompt_mod.SYSTEM_LINES["second_look"] == ("You decide whether objects found in one note are individuals already known. "
                                                      "A shared common word or kind is not enough. Reply with JSON only.")


def test_the_versions_are_2_10_and_3_10_and_the_gate_compares_numbers():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == ("2.11", "3.11")
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)} and secondlook.SECOND_LOOK_MAX_PAIRS == 20


def test_a_note_whose_latest_done_run_is_3_9_is_extracted_again(env):
    reader = StubReader()
    raw = note(reader)
    p, first = staged_note(env, reader, raw, CID, basic_answers())
    hand_off(env, p, first)
    assert env.store.one("SELECT extractor_version FROM run_runs WHERE run=?", (first.run,)) == {"extractor_version": "3.11"}
    p2, same_version = staged_note(env, reader, raw, CID, {})
    assert (same_version.result, same_version.reason) == ("unchanged", "unchanged")
    with env.store.tx():
        env.store.conn.execute("UPDATE run_runs SET extractor_version='3.9' WHERE run=?", (first.run,))      # the run as revision 3 made it
    p3, again = staged_note(env, reader, raw, CID, basic_answers())
    assert again.result != "unchanged" and again.reason != "unchanged"
