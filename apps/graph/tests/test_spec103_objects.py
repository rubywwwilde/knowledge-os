"""SPEC-103 parts B, C, D(c) and E: a spelling variant of a known person goes to the second look; no object is named by a hash; the inbox's
default keys; a mention of a Lake file links to that file. Invented data only."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from kos_graph import claims as claims_mod, log
from kos_graph.extraction import batch as batch_mod, matching, model as model_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import spelling_variant
from kos_graph.extraction.note import EligibleText, Segment
from kos_graph.inbox import fill as fill_mod
from kos_graph.inbox.service import _default_key

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from helpers import Env
from test_second_look import CIDS, Stand, by_id, events, not_same, pairs_answer, same
from test_matching_policy import add, block_of, item

TODAY = dt.date(2026, 11, 12)


# ---- B: the predicate ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, expected", [
    ("aigerim saparova", "aigerem saporova", True),            # AC-7: both words one letter off, trigram similarity below 0.6
    ("aigerim jumabaeva", "aigerem jumaboeva", True),
    ("alia nurlanova", "alia saparova", False),               # the second word is another name
    ("aigerim saparova", "saparova aigerim", False),          # equal words in another order: no pair is unequal
    ("saparova aigerem", "aigerim saporova", True),           # a pairing in another order counts
    ("aigerim", "aigerem", False),                            # one word
    ("aigerim saparova", "aigerim saparova", False),          # equal keys
    ("a b c d e", "a b c d f", False),                        # five words
    ("aigerim saparova ismailova kenzhebek", "aigerem saporova ismailova kenzhebek", True),     # four words
    ("ali bek", "ala bek", False),                            # under 4 letters a word must be equal
    ("anna sidorova", "anne sidorovo", True),                 # 4 to 7 letters: one edit; 8 or more: up to two
    ("anna sidorova", "anne sidorava", True),
    ("anna sidorova", "enne sidorova", False),                # two edits in a 4-letter word
    ("kenzhebek aigerim", "kenzhabik aigerim", True),         # two edits in a 9-letter word
    ("kenzhebek aigerim", "kenzhabik aigerom", True),
    ("aigerim saparova", "aigerem saporova x", False),        # not the same number of words
    ("abra cadabra", "acca cadabra", False),                  # a 4-letter word with two edits
    ("ab cd", "ba cd", False),
])
def test_the_spelling_variant_predicate(a, b, expected):
    assert spelling_variant(a, b) is expected


def test_a_transposition_is_one_edit():
    assert spelling_variant("aigerim saparova", "aigeirm saparova")      # optimal string alignment: two neighbours swapped cost one


# ---- B: the index and the policy -----------------------------------------------------------------------------------------------------

@pytest.fixture
def index(tmp_path):
    from kos_graph.store import Store
    s = Store.open(tmp_path / "d")
    yield ObjectIndex(s)
    s.close()


def test_near_keeps_a_variant_row_for_persons_only(index):
    person = add(index, "person", "Айгерим Сапарова")
    org = add(index, "organization", "Айгерим Сапарова")
    assert dict(index.near("person", "Айгерем Сапорова")) == {person.object_id: pytest.approx(0.478, abs=0.01)}
    assert index.near("organization", "Айгерем Сапорова") == []        # trigram similarity 0.478 < 0.6: a variant row is for persons
    assert org.object_id not in dict(index.near("person", "Айгерем Сапорова"))


def decide(index, items, block=None, **more):
    refusals, causes = [], {}
    d = matching.decide(items, block or block_of(index), index, has_meeting=False, registry=registry_base(), refusals=refusals,
                        causes=causes, **more)
    return d, refusals, causes


def test_a_new_person_that_is_a_spelling_variant_is_unsure_with_exactly_one_pair_whether_or_not_the_block_offered_it(index):
    add(index, "person", "Берик Нурланов", owner=True)
    known = add(index, "person", "Айгерим Сапарова")
    it = item("a", "person", "Айгерем Сапорова")
    for block in (block_of(index), block_of(index, [("Айгерем Сапорова", "person")])):
        d, refusals, causes = decide(index, [it], block)
        assert (d["a"].decision, d["a"].layer, d["a"].pairs, d["a"].cause) == ("unsure", "none", [known.object_id], "spelling_variant")
        assert refusals == [("a", known.object_id)] and causes == {("a", known.object_id): "spelling_variant"}
        assert matching.counts(d, [])["spelling_variants"] == 1 and matching.counts(d, [])["merges_unquoted"] == 0


def test_a_confirmed_variant_is_enriched_by_the_second_look_and_nothing_else_merges(index):
    add(index, "person", "Берик Нурланов", owner=True)
    known = add(index, "person", "Айгерим Сапарова")
    it = item("a", "person", "Айгерем Сапорова")
    d, _, _ = decide(index, [it], confirmed=frozenset({("a", known.object_id)}))
    assert (d["a"].decision, d["a"].layer, d["a"].object_id, d["a"].restored) == ("enriched", "second_look", known.object_id, known.object_id)
    assert matching.counts(d, [])["by_second_look"] == 1
    # an answer of "not same" (no pair confirmed) and a failed second look both leave the unsure outcome: nothing merges
    d, _, _ = decide(index, [it], confirmed=frozenset())
    assert d["a"].decision == "unsure"


def test_two_items_of_one_name_end_on_the_known_person_when_the_variant_is_confirmed_and_no_object_is_left_dangling(index):
    add(index, "person", "Берик Нурланов", owner=True)
    known = add(index, "person", "Айгерим Сапарова")
    first, second = item("a", "person", "Айгерем Сапорова"), item("b", "person", "Айгерем Сапорова")
    d, _, _ = decide(index, [first, second], confirmed=frozenset({("a", known.object_id), ("b", known.object_id)}))
    assert [(d[i].decision, d[i].object_id) for i in "ab"] == [("enriched", known.object_id)] * 2
    assert all(index.get(d[i].object_id) is not None for i in "ab")


def test_the_first_known_person_in_creation_order_is_the_target_and_the_owner_is_left_out(index):
    owner = add(index, "person", "Айгерим Сапарова", owner=True)
    first = add(index, "person", "Айгерем Сапарова")
    add(index, "person", "Айгерим Сапорова")
    d, refusals, _ = decide(index, [item("a", "person", "Айгерем Сапорова")])
    assert d["a"].pairs == [first.object_id] and first.object_id != owner.object_id


def test_only_a_person_item_with_no_rule_hit_takes_the_branch(index):
    add(index, "person", "Берик Нурланов", owner=True)
    add(index, "person", "Айгерим Сапарова")
    add(index, "organization", "Айгерим Сапарова")
    d, refusals, _ = decide(index, [item("o", "organization", "Айгерем Сапорова")])
    assert d["o"].decision == "unsure" or d["o"].decision == "new"
    assert refusals == [] and d["o"].cause is None               # an organisation is never a spelling-variant pair
    d, refusals, _ = decide(index, [item("p", "person", "Айгерим Сапарова")])      # an equal key is a rule hit
    assert d["p"].decision == "enriched" and d["p"].layer == "rule" and refusals == []
    d, refusals, _ = decide(index, [item("q", "person", "Даурен Токтаров")])
    assert d["q"].decision == "new" and refusals == []


def test_a_pick_of_the_variant_is_asked_as_merge_unquoted_by_the_guard(index):
    add(index, "person", "Берик Нурланов", owner=True)
    known = add(index, "person", "Айгерим Сапарова")
    block = block_of(index, [("Айгерем Сапорова", "person")])
    label = next(k for k, v in block.labels.items() if v == known.object_id)
    d, refusals, causes = decide(index, [item("a", "person", "Айгерем Сапорова", match=label)], block)
    assert (d["a"].decision, d["a"].pairs, d["a"].cause) == ("unsure", [known.object_id], "merge_unquoted")
    assert refusals == [("a", known.object_id)] and causes[("a", known.object_id)] == "merge_unquoted"


# ---- B: the second look end to end -------------------------------------------------------------------------------------------------

KNOWN_TEXT = "Сымбат Нуржанова печатает афиши."
VARIANT_TEXT = "Сымбад Нуржонова принесла афиши."


@pytest.fixture
def stand(tmp_path):
    s = Stand(tmp_path)
    s.run(1, KNOWN_TEXT, [obj("p", "person", "Сымбат Нуржанова", KNOWN_TEXT)])
    return s


def persons(stand):
    return [(k.name, k.aliases) for k in stand.objects("person") if not k.owner]


def run_variant(stand, second, *, items=None, people=("Сымбад Нуржонова",)):
    """The variant note, its header naming the person (so the candidate block offers the known one as a near candidate)."""
    raw = make_note(stand.reader, f"v{len(stand.reader.notes)}", VARIANT_TEXT, doc_type="note", people=list(people))
    src = model_mod.InjectedSource([answer(*(items or [obj("v", "person", "Сымбад Нуржонова", VARIANT_TEXT)]))], second_look=second)
    p = params(stand.env.store, src, stand.reader)
    outcome = run_mod.process_note(p, content_id=CIDS[2], note=raw, epoch=0, file="F2", modified_at="2026-12-01T10:00:00Z")
    run_mod.complete_handoff(p, outcome, stand.env.enter([outcome.batch], run=outcome.run))
    return outcome


def test_same_gives_one_person_with_the_variant_as_an_alias_layer_second_look(stand, capsys):
    capsys.readouterr()
    out = run_variant(stand, pairs_answer(same(1, VARIANT_TEXT)))
    err = capsys.readouterr().err
    item_ = by_id(out)["v"]
    assert (item_["decision"], item_["layer"]) == ("enriched", "second_look")
    assert item_["second_look"]["cause"] == "spelling_variant" and item_["second_look"]["outcome"] == "merged"
    assert persons(stand) == [("Сымбат Нуржанова", ["Сымбад Нуржонова"])]
    asked = events(err, "SECOND_LOOK_ASKED")
    assert len(asked) == 1 and "variant_pairs=1" in asked[0] and "pairs=1" in asked[0]
    assert "spelling_variants=1" in events(err, "MATCHES_DECIDED")[0] and "Нуржон" not in err


def test_not_same_makes_a_new_person_with_one_possibly_same_as_and_nothing_merges(stand):
    out = run_variant(stand, pairs_answer(not_same(1)))
    item_ = by_id(out)["v"]
    assert (item_["decision"], item_["layer"]) == ("unsure", "none") and len(item_["pairs"]) == 1
    assert item_["second_look"]["outcome"] == "refused" and item_["second_look"]["reason"] == "not_same"
    assert [name for name, _ in persons(stand)] == ["Сымбат Нуржанова", "Сымбад Нуржонова"]
    possibly = [c for c in out.batch["claims"] if c["relation"] == "possibly_same_as"]
    assert len(possibly) == 1 and out.counts["possibly_same"] == 1


def test_a_failed_second_look_leaves_a_new_person_with_one_pair(stand):
    out = run_variant(stand, None)                              # no second-look answer: the pair is refused `no_answer`
    item_ = by_id(out)["v"]
    assert item_["decision"] == "unsure" and len(item_["pairs"]) == 1 and item_["second_look"]["reason"] == "no_answer"
    assert len(persons(stand)) == 2


def test_a_pick_of_the_known_person_by_the_model_is_asked_as_merge_unquoted(stand, capsys):
    known = stand.objects("person")[1]
    capsys.readouterr()
    out = run_variant(stand, pairs_answer(not_same(1)), items=[obj("v", "person", "Сымбад Нуржонова", VARIANT_TEXT, match="K-0001")])
    err = capsys.readouterr().err
    item_ = by_id(out)["v"]
    assert item_["second_look"]["cause"] == "merge_unquoted" and item_["decision"] == "unsure" and item_["pairs"] == [known.object_id]
    assert "variant_pairs=0" in events(err, "SECOND_LOOK_ASKED")[0] and "spelling_variants=0" in events(err, "MATCHES_DECIDED")[0]


def test_a_variant_the_block_did_not_offer_is_asked_under_a_label_minted_for_the_second_look(stand, capsys):
    capsys.readouterr()
    out = run_variant(stand, pairs_answer(same(1, VARIANT_TEXT)), people=())        # the header names no one: the block shows no known person
    err = capsys.readouterr().err
    item_ = by_id(out)["v"]
    assert (item_["decision"], item_["layer"]) == ("enriched", "second_look") and item_["second_look"]["outcome"] == "merged"
    assert persons(stand) == [("Сымбат Нуржанова", ["Сымбад Нуржонова"])]
    asked = events(err, "SECOND_LOOK_ASKED")
    assert "pairs=1" in asked[0] and "not_asked=0" in asked[0] and "variant_pairs=1" in asked[0]


def test_an_unoffered_variant_that_is_not_the_same_stays_unsure_with_one_pair(stand):
    out = run_variant(stand, pairs_answer(not_same(1)), people=())
    item_ = by_id(out)["v"]
    assert (item_["decision"], len(item_["pairs"])) == ("unsure", 1) and item_["second_look"]["reason"] == "not_same"
    assert len(persons(stand)) == 2


def test_an_unoffered_variant_whose_second_look_fails_stays_unsure_with_one_pair(stand):
    out = run_variant(stand, None, people=())
    item_ = by_id(out)["v"]
    assert (item_["decision"], len(item_["pairs"]), item_["second_look"]["reason"]) == ("unsure", 1, "no_answer")


# ---- C: the meeting's name ------------------------------------------------------------------------------------------------------------

def seeds(title=None, date=None):
    row = lambda v: SimpleNamespace(value=v) if v else None       # noqa: E731
    return SimpleNamespace(title=row(title), date=row(date))


@pytest.mark.parametrize("title, date, file_name, expected", [
    ("Планёрка по плану", "3 ноября", "planerka.md", "Планёрка по плану"),            # the title first
    (None, "3 ноября", "planerka-potok5.md", "planerka-potok5 3 ноября"),            # the file's name without its last extension, then the date
    (None, None, "planerka-potok5.md", "planerka-potok5"),
    (None, None, "archive.tar.gz", "archive.tar"),
    (None, "3 ноября", None, "Meeting 3 ноября"),
    (None, None, None, "Untitled meeting"),
    (None, None, "  ", "Untitled meeting"),
    (None, "3 ноября", "   ", "Meeting 3 ноября"),
])
def test_meeting_name_order(title, date, file_name, expected):
    name = batch_mod.meeting_name(seeds(title, date), "sha256:" + "ab" * 32, file_name)
    assert name == expected and "abababababab" not in name


def test_meeting_name_is_cut_to_the_bound_and_never_holds_the_content_id():
    assert len(batch_mod.meeting_name(seeds(), "sha256:" + "a" * 64, "m" * 1500 + ".md")) == batch_mod.MAX_NAME
    assert batch_mod.meeting_name(seeds(), "sha256:" + "a" * 64) == "Untitled meeting"


CID = "sha256:" + "6" * 64
HASH_NAME = "Meeting 666666666666"
BODY = "Планёрка потока. Камила Нурланова собрала список студентов.\n\nПлан на следующую неделю согласован."
QUOTE = "Камила Нурланова собрала список студентов."
FILE = "planerka-potok5.md"


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    log.setup("00000000-0000-7000-8000-000000000001", 6, "test")
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


def run_meeting(env, reader, *, epoch=1, again=False, file_name=FILE, hand_off=True, title=None, date=None, seed="m", lake_files=()):
    raw = make_note(reader, f"{seed}{epoch}", BODY, doc_type="meeting_notes", title=title, date=date, people=["Камила Нурланова"])
    p = params(env.store, model_mod.InjectedSource([answer(obj("p", "person", "Камила Нурланова", QUOTE))]), reader,
               lake_files=list(lake_files))
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=epoch, file="FILE-1", file_name=file_name,
                                   modified_at="2026-11-03T12:00:00.000Z", again=again)
    assert outcome.result == "handoff"
    claims_mod.parse_batch(outcome.batch, 1)
    if hand_off:
        run_mod.complete_handoff(p, outcome, env.enter([outcome.batch], today=TODAY, run=outcome.run))
    return outcome


def meeting(env):
    return ObjectIndex(env.store).by_ref(f"meeting:{CID}")


def name_rows(env, object_id):
    return [(r["form_kind"], r["form"]) for r in env.store.q("SELECT form_kind, form FROM idx_keys WHERE object_id=? ORDER BY rowid",
                                                             (object_id,))]


def make_old(env, lake=True):
    """The state before SPEC-103: the meeting is named `Meeting <12 hex>` in the index and, with `lake`, in the Lake."""
    known = meeting(env)
    with env.store.tx():
        ObjectIndex(env.store).rename(known.object_id, HASH_NAME, "old")
    if lake:
        env.lake.objs[known.lake_id]["name"] = HASH_NAME
    return known


def test_a_new_meeting_with_no_literal_title_or_date_is_named_by_its_file(env):
    outcome = run_meeting(env, StubReader())                      # the Enrich header gave no title or date that occurs in the text
    known = meeting(env)
    assert known.name == "planerka-potok5" and env.lake.objs[known.lake_id]["name"] == "planerka-potok5"
    assert "666666666666" not in known.name


def test_a_format_2_header_whose_title_and_date_are_not_in_the_text_names_the_meeting_by_its_file():
    """AC-8's run on the format that filters a title by its literalness: the Harness note (format 2). A format-1 header names the meeting by its
    title as written, by design, so this case cannot be made there."""
    from kos_graph.extraction import note as note_mod
    source = ("---\nenrich: x\n---\n" + BODY).encode()
    start = source.index(BODY.encode())
    header = {"kind": "text", "doc_type": "meeting_notes", "title": "Совещание по потоку", "date": "3 ноября 2026", "mentions": [],
              "outcomes": []}

    class Harness:
        def read_note(self, note):
            return {"source": source, "header": header, "version": 2,
                    "fragments": [{"id": "f1", "source_start_byte": start, "source_end_byte": len(source)}]}

    class Compact:
        def eligible_start(self, data):
            return start

    read = note_mod._harness_note(Harness(), b"note:f2", Compact())
    assert read.seeds.title is None and read.seeds.date is None                         # neither occurs in the eligible text
    assert batch_mod.meeting_name(read.seeds, CID, FILE) == "planerka-potok5"
    header["title"] = "Планёрка потока"                                                  # a literal title still names it
    assert batch_mod.meeting_name(note_mod._harness_note(Harness(), b"note:f2", Compact()).seeds, CID, FILE) == "Планёрка потока"


def test_a_title_that_occurs_in_the_text_names_the_meeting_as_before(env):
    run_meeting(env, StubReader(), title="Планёрка потока", date="Планёрка потока")
    assert meeting(env).name == "Планёрка потока"


def test_a_hash_named_meeting_is_renamed_once_in_the_index_and_in_the_lake(env, capsys):
    reader = StubReader()
    run_meeting(env, reader)
    known = make_old(env)
    capsys.readouterr()
    renames = len([c for c in env.lake.calls if c[0] == "rename"])
    outcome = run_meeting(env, reader, epoch=2, again=True)
    err = capsys.readouterr().err
    now = meeting(env)
    assert now.name == "planerka-potok5" and now.object_id == known.object_id
    assert name_rows(env, now.object_id) == [("name", "planerka-potok5")]             # one name row, no form of the hash remains
    assert now.aliases == [] and env.store.one("SELECT name FROM idx_objects WHERE object_id=?", (now.object_id,))["name"] == "planerka-potok5"
    declared = [d for d in outcome.batch["objects"] if d.get("lake_id") == known.lake_id]
    assert declared == [{"lake_id": known.lake_id, "name": "planerka-potok5", "rename_from": HASH_NAME}]
    assert env.lake.objs[known.lake_id]["name"] == "planerka-potok5"
    assert len([c for c in env.lake.calls if c[0] == "rename"]) == renames + 1        # the Lake's meeting, once
    assert len(events(err, "MEETING_RENAMED")) == 1 and "lake=true" in events(err, "MEETING_RENAMED")[0]
    assert f"object={known.object_id}" in events(err, "MEETING_RENAMED")[0] and "planerka" not in events(err, "MEETING_RENAMED")[0]
    assert len(events(err, "OBJECT_RENAMED")) >= 1
    # a later full run renames nothing more
    capsys.readouterr()
    calls = len(env.lake.calls)
    run_meeting(env, reader, epoch=3, again=True)
    err = capsys.readouterr().err
    assert not events(err, "MEETING_RENAMED") and not events(err, "OBJECT_RENAMED")
    assert [c for c in env.lake.calls[calls:] if c[0] == "rename"] == []


def test_a_meeting_the_app_renamed_keeps_its_lake_name_while_the_index_follows(env):
    reader = StubReader()
    run_meeting(env, reader)
    known = make_old(env)
    env.lake.objs[known.lake_id]["name"] = "Named by hand"
    run_meeting(env, reader, epoch=2, again=True)
    assert meeting(env).name == "planerka-potok5" and env.lake.objs[known.lake_id]["name"] == "Named by hand"


def test_a_lake_whose_rename_failed_is_renamed_on_the_next_full_run(env, capsys):
    reader = StubReader()
    run_meeting(env, reader)
    known = make_old(env)
    run_meeting(env, reader, epoch=2, again=True, hand_off=False)                      # the index is renamed, the hand-off never happened
    assert meeting(env).name == "planerka-potok5" and env.lake.objs[known.lake_id]["name"] == HASH_NAME
    capsys.readouterr()
    run_meeting(env, reader, epoch=3, again=True)
    err = capsys.readouterr().err
    assert env.lake.objs[known.lake_id]["name"] == "planerka-potok5" and not events(err, "MEETING_RENAMED")


def test_a_hash_named_meeting_with_no_lake_id_is_declared_under_its_new_name(env, capsys):
    reader = StubReader()
    run_meeting(env, reader, hand_off=False)                                             # no Lake object yet
    known = make_old(env, lake=False)
    assert known.lake_id is None
    capsys.readouterr()
    outcome = run_meeting(env, reader, epoch=2, again=True, hand_off=False)
    declared = next(d for d in outcome.batch["objects"] if d.get("ref") == f"meeting:{CID}")
    assert declared["name"] == "planerka-potok5" and "lake_id" not in declared
    assert "lake=false" in events(capsys.readouterr().err, "MEETING_RENAMED")[0]


def test_an_arbitrary_hash_form_in_the_index_is_replaced_and_a_lake_name_that_differs_is_left(env):
    reader = StubReader()
    run_meeting(env, reader)
    known = meeting(env)
    with env.store.tx():
        ObjectIndex(env.store).rename(known.object_id, "Meeting 0123456789ab", "old")
    run_meeting(env, reader, epoch=2, again=True)
    assert meeting(env).name == "planerka-potok5" and env.lake.objs[known.lake_id]["name"] == "planerka-potok5"   # the Lake was never hashed


def test_the_index_rename_replaces_the_one_name_row_and_keeps_the_aliases(index):
    known = add(index, "meeting", "Meeting 0123456789ab", ["Weekly"])
    index.rename(known.object_id, "planerka", "r1")
    again = index.get(known.object_id)
    assert (again.name, again.aliases) == ("planerka", ["Weekly"])
    assert index.rule_hits("meeting", "Meeting 0123456789ab") == [] and index.rule_hits("meeting", "Planerka") == [known.object_id]


# ---- C: a fill or backfill content takes the Lake file's name -------------------------------------------------------------------------

class FileClient:
    def __init__(self, name):
        self.name = name

    def processing(self, file_ids=None, content_ids=None):
        return {"versions": [{"fileId": "F1", "contentId": c} for c in content_ids]}

    def get_object(self, object_id):
        return {"object": {"id": object_id, "name": self.name}}


def test_a_fill_asks_the_lake_for_the_file_and_without_a_client_names_nothing():
    assert fill_mod.lake_file_name(FileClient("tea-notes.md"), CID) == "tea-notes.md"
    assert fill_mod.lake_file_name(None, CID) is None
    assert fill_mod.ctx_client(SimpleNamespace(writer=SimpleNamespace(client="C"), session=None)) == "C"
    assert fill_mod.ctx_client(SimpleNamespace(writer=None, session=SimpleNamespace(client="S"))) == "S"
    assert fill_mod.ctx_client(SimpleNamespace(writer=None, session=None)) is None


# ---- D(c): the inbox's keys ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, kind, key", [
    ("Collection", "object_type", "collection"),
    ("Company", "object_type", "company"),
    ("Соглашение", "object_type", "soglashenie"),
    ("Тихий совет", "object_type", "tikhiy_sovet"),
    ("Café Menu", "object_type", "cafe_menu"),
    ("  Project -- plan!  ", "link_type", "project_plan"),
    ("3D model", "object_type", "type_3d_model"),
    ("3D model", "link_type", "link_3d_model"),
    ("Developed by", "link_type", "developed_by"),
    ("!!!", "object_type", ""),
])
def test_default_key(name, kind, key):
    assert _default_key(name, kind) == key


def test_a_long_name_is_cut_to_64_and_a_prefixed_key_stays_a_valid_key():
    from kos_graph.registry import KEY
    assert len(_default_key("a" * 100)) == 64
    assert KEY.match(_default_key("1" * 100, "link_type")) and len(_default_key("1" * 100, "link_type")) <= 64


def test_accepting_collection_stores_the_readable_key(tmp_path, capsys):
    from fakelake import FakeLake
    from staged_support import add_entry
    from test_cli import run
    from test_inbox_commands import BY, cmd, seed

    data = str(tmp_path / "d")
    assert run(["prepare", "--data", data], FakeLake(), capsys)[0] == 0
    seed(data, lambda s: (add_entry(s, "P-0001", "Collection", "root", definition="A set."),
                          add_entry(s, "P-0002", "Company", "root", definition="A firm.")))
    assert cmd(capsys, data, "accept", "--entry", "P-0001", *BY)[1]["fields"]["key"] == "collection"
    assert cmd(capsys, data, "accept", "--entry", "P-0002", *BY)[1]["fields"]["key"] == "company"


# ---- E: a mention of a file --------------------------------------------------------------------------------------------------------------

def eligible(*texts):
    segments, char, byte = [], 0, 0
    for text in texts:
        segments.append(Segment(char, byte, text))
        char += len(text) + 2
        byte += len(text.encode()) + 2
    return EligibleText("\n\n".join(texts), segments, "x")


FRAGMENTS = [{"id": 1, "start": 0, "end": 10_000, "anchor": "f1", "unit": "u1"}]
FILES = [("L1", "afishi-potok5.txt"), ("L2", "smeta-tipografiya-2027.csv"), ("L3", "plan.txt"), ("L4", "Договор аренды"), ("L5", "plan")]


def found(text, files=FILES, own=None):
    return batch_mod.lake_file_mentions(eligible(text), FRAGMENTS, files, own)


def test_forms_need_four_characters_and_a_dash_an_underscore_a_dot_or_a_digit():
    f = batch_mod._file_forms
    assert f("plan") == [] and f("Договор аренды") == [] and f("a-b") == [] and f("ab.c") == ["ab.c"]
    assert f("plan.txt") == ["plan.txt"]                                           # the stem "plan" is no form
    assert f("smeta-tipografiya-2027.csv") == ["smeta-tipografiya-2027.csv", "smeta-tipografiya-2027"]
    assert f("report2027") == ["report2027"] and f("my_notes.md") == ["my_notes.md", "my_notes"]
    assert f("Договор аренды №2.pdf") == ["Договор аренды №2.pdf", "Договор аренды №2"]


def test_a_file_named_in_the_text_is_found_with_its_range_and_the_notes_own_text():
    text = "Афиши лежат в файле Afishi-Potok5.TXT, смета ниже."
    mentions, listed, cut = found(text)
    assert (listed, cut) == (5, 0) and [m[0] for m in mentions] == ["L1"]
    lake_id, (unit, (lo, hi), shown) = mentions[0]
    assert unit == "u1" and shown == "Afishi-Potok5.TXT" and text.encode()[lo:hi].decode() == shown          # case-folded find, the note's own text


def test_the_stem_of_a_name_with_hyphens_and_a_number_occurs_and_plan_never_does():
    mentions, _, _ = found("Смотри smeta-tipografiya-2027 и ещё план plan, также plan.txt.")
    assert [m[0] for m in mentions] == ["L2", "L3"]                                # the order of the first occurrence; "plan" alone is no form
    assert mentions[1][1][2] == "plan.txt"                                         # a full stop right after the name is not a letter


@pytest.mark.parametrize("text", ["see my-afishi-potok5.txt now", "see afishi-potok5x.txt now", "see afishi-potok5-b.txt now",
                                  "see _afishi-potok5.txt", "see afishi-potok5_.txt", "see xafishi-potok5.txt", "see afishi-potok5э.txt"])
def test_a_form_inside_a_longer_word_does_not_count(text):
    assert found(text)[0] == []


@pytest.mark.parametrize("text", ["(afishi-potok5.txt)", "see afishi-potok5.txt.", "see «afishi-potok5.txt»", "afishi-potok5.txt"])
def test_a_form_with_punctuation_or_a_line_end_around_it_counts(text):
    assert [m[0] for m in found(text)[0]] == ["L1"]


def test_the_notes_own_file_gets_no_link_and_the_list_is_cut_at_the_bound():
    assert found("afishi-potok5.txt", own="L1")[0] == []
    files = [(f"L{n:02d}", f"file-{n:02d}.txt") for n in range(25)]
    text = " ".join(f"file-{n:02d}.txt" for n in range(25))
    mentions, listed, cut = found(text, files)
    assert (len(mentions), listed, cut) == (batch_mod.LAKE_FILES_MAX, 25, 5) and [m[0] for m in mentions] == [f"L{n:02d}" for n in range(20)]


def test_files_in_the_order_of_the_text_not_of_the_list():
    mentions, _, _ = found("сначала smeta-tipografiya-2027.csv потом afishi-potok5.txt")
    assert [m[0] for m in mentions] == ["L2", "L1"]


def test_a_second_occurrence_is_not_the_passage_and_a_file_is_one_claim():
    mentions, _, _ = found("a afishi-potok5.txt b afishi-potok5.txt")
    assert len(mentions) == 1 and mentions[0][1][1] == (2, 19)


FILE_BODY = "Афиши в файле afishi-potok5.txt готовы.\n\nСмета в smeta-tipografiya-2027.csv согласована, а plan.txt ещё нет."


def lake_file(env, lake_id, name):
    env.lake.objs[lake_id] = {"id": lake_id, "name": name, "typeIds": ["system:file"], "supertypeId": None, "text": None, "file": None,
                              "trashed": False}


def test_a_note_that_names_files_links_them_and_changes_nothing_else_of_them(env, capsys):
    reader = StubReader()
    for lake_id, name in (("fl1", "afishi-potok5.txt"), ("fl2", "smeta-tipografiya-2027.csv"), ("fl3", "plan.txt"), ("fl4", "planerka.md")):
        lake_file(env, lake_id, name)
    before = {k: dict(v) for k, v in env.lake.objs.items() if k.startswith("fl")}
    raw = make_note(reader, "files", FILE_BODY, doc_type="note", people=["Камила Нурланова"])
    quote = "Афиши в файле afishi-potok5.txt готовы."
    p = params(env.store, model_mod.InjectedSource([answer(obj("p", "person", "Камила Нурланова", "Смета в smeta-tipografiya-2027.csv согласована"))]),
               reader, lake_files=[("fl1", "afishi-potok5.txt"), ("fl2", "smeta-tipografiya-2027.csv"), ("fl3", "plan.txt"), ("fl4", "planerka.md")])
    capsys.readouterr()
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="fl4", modified_at="2026-11-03T12:00:00.000Z")
    assert outcome.result == "handoff"
    claims_mod.parse_batch(outcome.batch, 1)
    file_claims = [c for c in outcome.batch["claims"] if c.get("rule") == "file_name_in_text"]
    assert [(c["subject"], c["relation"], c["origin"]) for c in file_claims] == [({"lake_id": "fl1"}, "mentioned_in", "code"),
                                                                              ({"lake_id": "fl2"}, "mentioned_in", "code"),
                                                                              ({"lake_id": "fl3"}, "mentioned_in", "code")]
    assert file_claims[0]["object"] == {"ref": f"content:{CID}"} and file_claims[0]["quote"] == "afishi-potok5.txt"
    assert file_claims[0]["byte_range"][1] - file_claims[0]["byte_range"][0] == len(b"afishi-potok5.txt")
    assert not [d for d in outcome.batch["objects"] if d.get("lake_id") in ("fl1", "fl2", "fl3", "fl4")]
    err = capsys.readouterr().err
    assert "files=4 mentioned=3 cut=0" in events(err, "LAKE_FILES_MENTIONED")[0]
    result = env.enter([outcome.batch], today=TODAY, run=outcome.run)
    run_mod.complete_handoff(p, outcome, result)
    writes = [c for c in env.lake.calls if c[0] in ("rename", "set_type", "trash", "create_object", "restore") and c[1].get("id", "").startswith("fl")]
    assert writes == [] and {k: v["name"] for k, v in env.lake.objs.items() if k.startswith("fl")} == {k: v["name"] for k, v in before.items()}
    assert {k: v["typeIds"] for k, v in env.lake.objs.items() if k.startswith("fl")} == {k: v["typeIds"] for k, v in before.items()}
    assert {k: v["trashed"] for k, v in env.lake.objs.items() if k.startswith("fl")} == {k: v["trashed"] for k, v in before.items()}
    added = [c for c in env.lake.calls if c[0] == "add_value" and c[1].get("id") in ("fl1", "fl2", "fl3", "fl4")]
    assert sorted(c[1]["id"] for c in added) == ["fl1", "fl2", "fl3"]


def test_a_recorded_meeting_is_the_mention_target_and_a_note_with_no_name_has_none(env, capsys):
    reader = StubReader()
    lake_file(env, "fl1", "afishi-potok5.txt")
    raw = make_note(reader, "mfiles", "Афиши в файле afishi-potok5.txt готовы.\n\nСобрание прошло.", doc_type="meeting_notes")
    p = params(env.store, model_mod.InjectedSource([answer(obj("p", "person", "Камила Нурланова", "Собрание прошло."))]), reader,
               lake_files=[("fl1", "afishi-potok5.txt")])
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    claim = next(c for c in outcome.batch["claims"] if c.get("rule") == "file_name_in_text")
    assert claim["object"] == {"ref": f"meeting:{CID}"}
    capsys.readouterr()
    raw = make_note(reader, "nofiles", BODY, doc_type="note")
    p = params(env.store, model_mod.InjectedSource([answer(obj("p", "person", "Камила Нурланова", QUOTE))]), reader,
               lake_files=[("fl1", "afishi-potok5.txt")])
    outcome = run_mod.process_note(p, content_id="sha256:" + "7" * 64, note=raw, epoch=1, file="F2", modified_at="2026-11-03T12:00:00.000Z")
    assert not [c for c in outcome.batch["claims"] if c.get("rule") == "file_name_in_text"]
    assert "files=1 mentioned=0 cut=0" in events(capsys.readouterr().err, "LAKE_FILES_MENTIONED")[0]


def test_a_fill_or_backfill_batch_makes_no_file_claim(env):
    reader = StubReader()
    run_meeting(env, reader)
    facts = batch_mod.NoteFacts("F", CID, 1, None, SimpleNamespace(as_batch=lambda: {"document_date": None, "meeting_date": None,
                                                                                       "modified_at": None}, document_date=None,
                                                                    meeting_date=None, modified_at=None),
                                SimpleNamespace(title=None, date=None, parties=[]), False, None,
                                file_mentions=[("fl1", ("u", (0, 3), "abc"))])
    outcome = run_meeting(env, reader, epoch=2, again=True, hand_off=False)
    built = batch_mod.build(facts, outcome.draft, ObjectIndex(env.store), run_mod.ModelView(env.reg), complete=False, header=False)
    assert not [c for c in built.batch["claims"] if c.get("rule") == "file_name_in_text"]


def test_a_lake_refusal_while_asking_for_the_file_name_falls_back_to_the_content_id_name(capsys):
    from kos_graph.errors import LakeRefused

    class Refusing(FileClient):
        def get_object(self, object_id):
            raise LakeRefused("no such object", tool="get_object")

    assert fill_mod.lake_file_name(Refusing("x"), CID) is None
    assert "FILE_NAME_UNKNOWN" in capsys.readouterr().err
