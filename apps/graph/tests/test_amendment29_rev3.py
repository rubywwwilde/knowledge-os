"""SPEC-069 amendment 29, revision 3 (AC-21 (xiii), automated tests): the second look asks for one individual, not one name. The request's
text, the system line, the digest, the versions, the two new answer keys (asked of the model, never checked by code) and the draft and the
log holding neither key. The expected text is the spec's, with `<PAIRS>` and `<NOTE>` as the placeholders. Invented data only."""

import json

import pytest

from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, prompt as prompt_mod, secondlook

from test_second_look import CHAT1, CHAT2, by_id, events, pairs_answer, run_g2, same, stand  # noqa: F401  (the fixture)

SYSTEM_LINE = 'You decide whether objects found in one note are individuals already known. A shared common word or kind is not enough. Reply with JSON only.'

REQUEST = 'You decide whether objects found in one note are individuals already known. Reply with one JSON object and nothing else.\n\n# Pairs\n\nEach pair shows an object found in the note, with the passage of the note it was found in, and a known object under its label, with its names and up to two passages where it was named before. The notes are one owner\'s: his own writing, and his conversations with other people. Where a line or message names who wrote it, "I" in it is that writer; elsewhere "I" is the owner.\n\n<PAIRS>\n\n# How to judge a pair\n\nThe found object and the known object are the same only when the note shows that both refer to one individual: one particular person, organization, thing, project, task, meeting or piece of work, the very one the known object\'s passages are about.\n\n- Equal or similar names are not evidence when the name is a common word for a kind of thing: such a name fits many individuals and does not say which one is meant. A proper name of a person, organization or place is different: it names one individual. A shorter form of it, such as a first name for a full name, names the same one when what the note says of it agrees with the known object\'s passages.\n- A proper name of a product, service, organization, platform or tool also names one individual, the same in every note. A note that speaks of it in general still means that one individual, not a kind, and a different conversation, chat, session, account or use of it is not a different individual. Judge the object its name names, not something else the passage speaks of. A thing that only bears the name or lives on it, such as a deal with the organization, a bot on the platform or a project named after it, is a different individual from the one the name names, unless the note shows that the found object is that very thing.\n- Being of one kind is not evidence. Two meetings, two tasks or two products of the same sort are two individuals unless the note ties the found one to the known one.\n- What ties them is what tells an individual apart: a proper name, an owner, a date, a place, the people taking part, or the same event or commitment, shown by the note and agreeing with the known object\'s passages.\n- When one side means a kind in general and the other a particular one, they are not the same. When the note does not show which individual the found object is, they are not the same.\n- A wrong true joins two different individuals for good; a wrong false only leaves the pair for the owner to review. So when you are unsure, answer false.\n\nThree invented examples. A known product "notebook", named before in "students bring their own notebooks", and a found product "notebook" in "Teva lent me the notebook with her drafts" are not the same: the first is notebooks in general, the second is Teva\'s own. A known task "send the signed lease", named before in "Orrin promised to send the signed lease by 12 May", and a found task "send the lease" in "Orrin: the lease goes out to you before the 12th" are the same: the same person, the same document and the same date. A known product "Pellora", named before in "I asked Pellora to tidy the slides", and a found product "Pellora" in "in this chat Pellora suggested a shorter title" are the same: one product, whatever conversation it is used in.\n\n# What to return\n\n{"pairs": [ ... ]} with one entry for every pair, its keys in this order: {"id": "P1", "found_is": "...", "known_is": "...", "same": true, "quote": "..."} or {"id": "P1", "found_is": "...", "known_is": "...", "same": false}.\n\n- "found_is": in a few words, which individual the note means by the found object, or that it means a kind in general.\n- "known_is": the same for the known object, from its names and passages.\n- "same": true only when these two are one individual by the rules above. Then "quote" is one short passage copied letter for letter from the note text below that shows it (no more than 25 words, no changes, no "…").\n- The passages of the known object come from other notes. They help you recognise it; never quote them.\n\n# The note text\n\n<NOTE>\n'

DIGEST = "18d728285bdd5d8f6e9e01e13a311d15fed0236ed21981a27cdd8560f0b348af"
# re-pinned with SPEC-103 (the Tasks and type-worth paragraphs, 2.13 and 3.13), after SPEC-069 amendments 37 and 38 (task names, deadlines, `given`), on the same rise; the second look's prompt stays
OLD = {"single": "1883d5a1d1d4343ee9b4882dfbf8e7c001f1d404db33c73d490bf5657a1f2421",
       "staged": "4264b270da55810c07a0c96153712188ebe4027227ed23f3ed11c69c1b3a7d54",
       "roots": "8b03b6ad033ebd7647b05126ad000abdc38a0404214e57c3fd62f096848d95b2"}


def test_the_request_and_the_system_line_are_revision_threes_text():
    assert prompt_mod.STAGE_PROMPTS["second_look"] == REQUEST.replace("<PAIRS>", "{{PAIRS}}").replace("<NOTE>", "{{NOTE}}")
    assert prompt_mod.SYSTEM_LINES["second_look"] == SYSTEM_LINE
    block, note = "### P1 pair block", "The note text."
    rendered = prompt_mod.render_stage("second_look", {"pairs": prompt_mod.stage_block(block), "eligible_text": prompt_mod.stage_block(note)}, "")
    assert rendered == REQUEST.replace("<PAIRS>", block).replace("<NOTE>", note)


def test_the_digest_and_the_versions_are_pinned_and_no_other_prompt_moves():
    assert prompt_mod.stage_digest("second_look") == DIGEST
    assert (prompt_mod.digest(), prompt_mod.staged_digest(), prompt_mod.stage_digest("roots")) == (OLD["single"], OLD["staged"], OLD["roots"])
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == (("2.14", "3.14"))
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)} and secondlook.SECOND_LOOK_MAX_PAIRS == 20


def test_the_request_holds_the_sentence_on_who_i_is_and_the_first_bullet_on_proper_names_letter_for_letter():
    assert ('The notes are one owner\'s: his own writing, and his conversations with other people. Where a line or message names who wrote '
            'it, "I" in it is that writer; elsewhere "I" is the owner.') in REQUEST
    assert ("- Equal or similar names are not evidence when the name is a common word for a kind of thing: such a name fits many individuals "
            "and does not say which one is meant. A proper name of a person, organization or place is different: it names one individual. A "
            "shorter form of it, such as a first name for a full name, names the same one when what the note says of it agrees with the known "
            "object's passages.") in prompt_mod.STAGE_PROMPTS["second_look"]
    assert "found_is" in REQUEST and REQUEST.index('"found_is": "...", "known_is"') < REQUEST.index('"same": true')


def entry(n, same_value, quote=None, **keys):
    return {"id": f"P{n}", **keys, "same": same_value, **({} if quote is None else {"quote": quote})}


KEYS = {"found_is": "this very ticket", "known_is": "that same ticket"}


def outcome_of(out):
    a, b = by_id(out)["a"], by_id(out)["b"]
    return [(i["decision"], i.get("layer"), i["second_look"]["outcome"], i["second_look"]["reason"]) for i in (a, b)]


def test_an_answer_with_found_is_and_known_is_is_judged_exactly_as_without_them(tmp_path):
    from test_second_look import Stand
    plain = [pairs_answer(entry(1, True, CHAT1), entry(2, False)), pairs_answer(entry(1, False), entry(2, True, "Grok: нет такого")),
             pairs_answer(entry(1, True), entry(2, True, "")), pairs_answer(entry(1, True, CHAT1 + " и ещё"), entry(2, False))]
    for n, text in enumerate(plain):
        rich = json.dumps({"pairs": [{"id": e["id"], **KEYS, **{k: v for k, v in e.items() if k != "id"}} for e in json.loads(text)["pairs"]]},
                          ensure_ascii=False)
        results = []
        for kind, answer_text in (("plain", text), ("rich", rich)):
            s = Stand(tmp_path / f"{n}{kind}")
            s.g1()
            results.append(outcome_of(run_g2(s, answer_text)))
        assert results[0] == results[1], (n, results)


@pytest.mark.parametrize("keys", [
    {"found_is": 5, "known_is": "x"},                                  # not a string
    {"known_is": "x", "found_is": "y"},                                # out of order
    {"known_is": None},                                                # one key missing and one null
])
def test_keys_out_of_order_or_not_strings_are_ignored_and_the_entry_is_judged_by_id_same_and_quote(tmp_path, keys):
    from test_second_look import Stand
    results = []
    for kind, extra in (("plain", {}), ("keyed", keys)):
        s = Stand(tmp_path / kind)
        s.g1()
        results.append(outcome_of(run_g2(s, pairs_answer(entry(1, True, CHAT1, **extra), entry(2, False, **extra)))))
    assert results[0] == results[1]


def test_a_same_true_entry_with_both_keys_and_no_quote_stays_no_quote(stand):
    out = run_g2(stand, pairs_answer(entry(1, True, **KEYS), entry(2, True, **KEYS)))
    assert [i["second_look"]["reason"] for i in (by_id(out)["a"], by_id(out)["b"])] == ["no_quote", "no_quote"]


def test_the_drafts_second_look_record_and_the_log_hold_neither_key(stand, capsys):
    capsys.readouterr()
    keys = {"found_is": "ZZFOUNDMARK", "known_is": "ZZKNOWNMARK"}
    out = run_g2(stand, pairs_answer(entry(1, True, CHAT1, **keys), entry(2, False, **keys)))
    err = capsys.readouterr().err
    assert "ZZFOUNDMARK" not in err and "ZZKNOWNMARK" not in err
    dump = json.dumps(out.draft, ensure_ascii=False)
    assert "ZZFOUNDMARK" not in dump and "ZZKNOWNMARK" not in dump and "found_is" not in dump and "known_is" not in dump
    for item in by_id(out).values():
        assert not {"found_is", "known_is"} & set(item["second_look"])
