"""SPEC-074 Amendment 4 (the real round 3's two defects), invented text only: AC-20 (an inverted link entry is filled in its class's
direction and an out-of-range instance covers nothing), the coverage rule for a link class, and the backfill's `known` block (R3-D2)."""

import json

import pytest

from kos_graph import fault, log
from kos_graph.errors import InboxRefused
from kos_graph.extraction import draft as draft_mod, registry_view
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import backfill as backfill_mod, read, tools
from kos_graph.store import Store

from extraction_support import link, obj
from staged_support import add_entry, links, proposal, roots
from test_extraction_cli import CID, NOTE, NOTE_ID, QUOTE, URL, NoteLake, last, process, run
from types_support import BY

CIDS = ["sha256:" + c * 64 for c in "123"]
CLIENT = '(the "Client")'
CONCEPT = "A named idea the text treats as a thing of its own."
PACK = '''format = "kos-graph.inbox-pack/1"

[[entry]]
kind = "object_type"
level = "root"
key = "concept"
name = "Concept"
definition = "An idea that the text names."

[[entry]]
kind = "object_type"
level = "root"
key = "publication"
name = "Publication"
definition = "A written work that can be cited."

[[entry]]
kind = "link_type"
level = "link"
key = "developed_by"
name = "Developed by"
domain = ["concept"]
range = ["person", "organization"]
definition = "Who created the concept."

[[entry]]
kind = "link_type"
level = "link"
key = "authored_by"
name = "Authored by"
domain = ["publication"]
range = ["person", "organization"]
definition = "Who wrote the publication."
'''


class ThreeNotes(NoteLake):
    """The fake Lake with three contents that all hold the one invented note."""

    def __init__(self):
        super().__init__()
        self.files = {f"F{n}": (cid, "2027-01-15T09:30:00.000Z") for n, cid in enumerate(CIDS, 1)}

    def call_raw(self, tool, args):
        if tool == "read_note" and args["contentId"] in CIDS:
            args = {**args, "contentId": CID}
        return super().call_raw(tool, args)


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


@pytest.fixture
def stand3(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = ThreeNotes()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    return lake, data, tmp_path


def write(tmp, name, text):
    path = tmp / name
    path.write_text(text)
    return str(path)


def staged(lake, data, capsys, tmp, n, r, li):
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CIDS[n - 1],
                             "--answer-file", f"roots:{write(tmp, f'r{n}.json', r)}",
                             "--answer-file", f"links:{write(tmp, f'l{n}.json', li)}", "--today", "2027-02-01")
    assert code == 0, (out, err[-1500:])


def three_notes(stand3, capsys):
    """Note 1 "Wrote" (person -> publication), note 2 "Coined" (person -> concept), note 3 "Developed by" in each direction. The concept is
    the term the quote defines, set off in quotation marks (`(the "Supplier")`), so it meets SPEC-074 Amendment 5's bar (it was
    "Resilience Ring", which the note never names)."""
    lake, data, tmp = stand3
    irina = obj("a", "person", "Irina Vesnina", CLIENT)
    staged(lake, data, capsys, tmp, 1,
           roots(proposal("pp", "root", "Publication", "A written work.", QUOTE), obj("b", "pp", "Kestrel Handbook", QUOTE), irina),
           links(proposal("lw", "link", "Wrote", "Who wrote a publication.", QUOTE), link("l1", "lw", "a", "b", QUOTE)))
    staged(lake, data, capsys, tmp, 2,
           roots(proposal("cp", "root", "Concept", CONCEPT, QUOTE), obj("c", "cp", "Supplier", QUOTE), irina),
           links(proposal("lc", "link", "Coined", "Who coined an idea.", QUOTE), link("l1", "lc", "a", "c", QUOTE)))
    staged(lake, data, capsys, tmp, 3,
           roots(proposal("cp", "root", "Concept", CONCEPT, QUOTE), obj("c", "cp", "Supplier", QUOTE), irina),
           links(proposal("ld", "link", "Developed by", "Who created an idea.", QUOTE), link("l1", "ld", "c", "a", QUOTE),
                 link("l2", "ld", "a", "c", QUOTE)))
    return lake, data, tmp


def inbox(lake, data, capsys, *args, code=0):
    got, out, err = run(["inbox", *args, "--data", data], lake, capsys)
    assert got == code, (got, out, err[-800:])
    return out, err


def entries(lake, data, capsys):
    code, out, _ = run(["inbox", "list", "--data", data, "--json", "--status", "pending", "--status", "accepted", "--status",
                        "applied", "--status", "merged"], lake, capsys)
    assert code == 0, out
    text = out.strip()
    return {e["name"]: e["entry"] for e in json.loads(text)["entries"]}


def sql(data, query, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(query, args)
    finally:
        s.close()


def release_one(lake, data, capsys, tmp):
    inbox(lake, data, capsys, "add", "--from", write(tmp, "pack.toml", PACK), *BY)
    by_name = entries(lake, data, capsys)
    for name in ("Concept", "Publication", "Developed by", "Authored by"):
        inbox(lake, data, capsys, "accept", "--entry", by_name[name], *BY)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--no-backfill")
    return out, err


def preview(lake, data, capsys, *more):
    code, out, _ = run(["types", "preview", "--data", data, "--json", *more], lake, capsys)
    assert code == 0, out
    return json.loads(out)


def apply(lake, data, capsys, digest, *more, expected=0):
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today",
                          "2027-02-01", *more], lake, capsys)
    assert code == expected, (code, out, err[-2000:])
    return last(out), err


def snapshot(data):
    return (sql(data, "SELECT entry_id, status, merged_into FROM inbox_entries ORDER BY entry_id"),
            sql(data, "SELECT entry_id, action FROM inbox_decisions ORDER BY decision_id"))


def refused(lake, data, capsys, reason, *args):
    before = snapshot(data)
    code, out, err = run(["inbox", *args, "--data", data], lake, capsys)
    assert code == 6 and last(out)["reason"] == reason, (code, out)
    assert snapshot(data) == before                       # the store is unchanged
    return out, err


# ---- AC-20 ---------------------------------------------------------------------------------------------------------------------


def test_ac20_an_inverted_link_entry_is_filled_in_its_classs_direction_and_an_out_of_range_instance_covers_nothing(stand3, capsys):
    lake, data, tmp = three_notes(stand3, capsys)
    release_one(lake, data, capsys, tmp)
    # release 1 filled note 3's in-range "Developed by" link, and left the opposite one: no coverage of the class for note 3
    cover = {(r["content_id"], r["type_key"]): r["how"] for r in sql(data, "SELECT * FROM reg_coverage")}
    assert (CIDS[2], "concept") in cover and (CIDS[2], "developed_by") not in cover
    assert sql(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='developed_by'")[0]["n"] == 1
    by_name = entries(lake, data, capsys)
    wrote, coined = by_name["Wrote"], by_name["Coined"]
    inbox(lake, data, capsys, "add", "--kind", "object_type", "--name", "Gadget", "--definition", "A device.", *BY)
    inbox(lake, data, capsys, "add", "--kind", "link_type", "--name", "Cited", "--definition", "A citation.", *BY)
    by_name = entries(lake, data, capsys)
    # the refusals: an object-type entry, an entry ID as the target, and endpoints that do not fit
    refused(lake, data, capsys, "inverse_not_link", "merge", "--entry", by_name["Gadget"], "--into", "developed_by", "--inverse", *BY)
    refused(lake, data, capsys, "inverse_not_link", "merge", "--entry", by_name["Cited"], "--into", coined, "--inverse", *BY)
    out, err = refused(lake, data, capsys, "inverse_does_not_fit", "merge", "--entry", wrote, "--into", "developed_by", "--inverse", *BY)
    assert "reason=inverse_does_not_fit" in err
    with pytest.raises(InboxRefused) as caught:            # over MCP: the same refusal, with the schema taking `inverse`
        tools.call("inbox_merge", {"entry": wrote, "into": "developed_by", "inverse": True, "by": "t", "basis": "b"}, data, "r-mcp")
    assert caught.value.reason == "inverse_does_not_fit" and tools.refusal(caught.value)["reason"] == "inverse_does_not_fit"
    assert any(t["name"] == "inbox_merge" and t["inputSchema"]["properties"]["inverse"] == {"type": "boolean"} for t in tools.TOOLS)
    # the inverse merge, and a plain merge of "Coined"
    out, _ = inbox(lake, data, capsys, "merge", "--entry", wrote, "--into", "authored_by", "--inverse", *BY)
    assert last(out)["inverse"] is True and last(out)["merged_into"] == "authored_by"
    inbox(lake, data, capsys, "merge", "--entry", coined, "--into", "developed_by", *BY)
    p = preview(lake, data, capsys)
    aliases = [e["alias"] for e in p["release"]["entries"] if e["kind"] == "type_alias"]
    assert aliases == ["Coined"]                            # an inverse merge adds no alias
    assert p["from_draft"]["links_inverse"] == 1 and p["from_draft"]["links"] == 1
    assert p["inverse_merges"] == [{"entry": wrote, "into": "authored_by"}]
    types = {b["content_id"]: b["types"] for b in p["backfill"]["contents"]}
    assert "authored_by" not in types[CIDS[0]] and "developed_by" in types[CIDS[1]] and "developed_by" in types[CIDS[2]]
    out, err = apply(lake, data, capsys, p["digest"], "--no-backfill")
    assert out["fills"]["links"] == 1 and out["claims_refused"] == 0
    # release 2's fill wrote publication -> person, in range
    book = sql(data, "SELECT lake_id FROM idx_objects WHERE name='Kestrel Handbook'")[0]["lake_id"]
    written = sql(data, "SELECT subject_id, value FROM asrt_assertions WHERE relation_key='authored_by'")
    assert len(written) == 1 and written[0]["subject_id"] == book
    cover = {(r["content_id"], r["type_key"]): r["how"] for r in sql(data, "SELECT * FROM reg_coverage")}
    assert cover[(CIDS[0], "authored_by")] == "draft"
    assert (CIDS[1], "developed_by") not in cover and (CIDS[2], "developed_by") not in cover       # out-of-range instances cover nothing
    # a later proposal of the form "Wrote" resolves to authored_by with `inverse: true` and its endpoints swapped
    from kos_graph import registry as registry_mod
    s = Store.open(data, write=False)
    reg = registry_mod.compose_for_store(s, [], False, writing=False).registry
    forms, merged = read.form_index(s, "link"), read.merged_type_forms(s, "link")
    s.close()

    def checked(*items):
        ctx = draft_mod.StageContext("links", registry_view.ModelView(reg), frozenset(), False, forms=forms, merged=merged)
        return draft_mod.validate_stage(json.dumps({"items": list(items)}), ctx)["items"]
    item = next(i for i in checked(proposal("lw", "link", "Wrote", "Who wrote.", QUOTE), link("l1", "lw", "a", "b", QUOTE))
                if i["kind"] == "link")
    assert item["type"] == "authored_by" and item["inverse"] is True and (item["from"], item["to"]) == ("b", "a")
    item = checked(link("l2", "Wrote", "a", "b", QUOTE))[0]                     # typed by the form itself
    assert item["type"] == "authored_by" and item["inverse"] is True and (item["from"], item["to"]) == ("b", "a")


def test_the_backfill_after_release_two_is_selected_with_the_cut_counted_and_covers_what_it_read(stand3, capsys):
    lake, data, tmp = three_notes(stand3, capsys)
    release_one(lake, data, capsys, tmp)
    by_name = entries(lake, data, capsys)
    inbox(lake, data, capsys, "merge", "--entry", by_name["Wrote"], "--into", "authored_by", "--inverse", *BY)
    p = preview(lake, data, capsys)
    answers = tmp / "ans"
    answers.mkdir()
    for cid in CIDS:
        (answers / f"{cid.split(':')[1]}.backfill.1.json").write_text('{"items": []}')
    assert p["backfill"]["tokens_out_upper_bound"] is True                      # no backfill answer of this store yet
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", str(answers))
    assert out["backfills"]["done"] == 3 and out["fills"]["links"] == 1
    assert "known_cut=0" in err.split("BACKFILL_SELECTED")[1].split("\n")[0]
    started = [line for line in err.splitlines() if "STAGE_STARTED" in line and "stage=backfill" in line]
    assert len(started) == 3 and all("known_cut=0" in line for line in started)
    cover = {(r["content_id"], r["type_key"]): r["how"] for r in sql(data, "SELECT * FROM reg_coverage")}
    assert cover[(CIDS[0], "authored_by")] == "draft" and cover[(CIDS[1], "developed_by")] == "backfill"
    assert cover[(CIDS[2], "developed_by")] == "backfill"


def test_a_reopen_followed_by_a_plain_merge_changes_the_digest(stand3, capsys):
    lake, data, tmp = three_notes(stand3, capsys)
    release_one(lake, data, capsys, tmp)
    wrote = entries(lake, data, capsys)["Wrote"]
    inbox(lake, data, capsys, "merge", "--entry", wrote, "--into", "authored_by", "--inverse", *BY)
    inverse = preview(lake, data, capsys)
    inbox(lake, data, capsys, "reopen", "--entry", wrote, *BY)                  # an unapplied merge into a type may be reopened
    inbox(lake, data, capsys, "merge", "--entry", wrote, "--into", "authored_by", *BY)
    plain = preview(lake, data, capsys)
    assert inverse["digest"] != plain["digest"] and inverse["from_draft"]["links_inverse"] == 1
    assert plain["from_draft"]["links_inverse"] == 0 and plain["inverse_merges"] == []
    assert [e["alias"] for e in plain["release"]["entries"] if e["kind"] == "type_alias"] == ["Wrote"]   # a plain merge adds its forms


def test_a_pack_joined_entry_keeps_the_direction_the_model_gave_it(stand3, capsys):
    """Round 3's shape: a pack gave `Developed by` (concept -> person); note 3's opposite instance stays out of range and the class is not
    covered for the note, so the backfill reads it."""
    lake, data, tmp = three_notes(stand3, capsys)
    release_one(lake, data, capsys, tmp)
    draft = json.loads(sql(data, "SELECT draft_json FROM draft_drafts WHERE source_content_id=? ORDER BY draft_id ASC", (CIDS[2],))[0]["draft_json"])
    ranges = {i["id"]: i["range"] for i in draft["items"] if i["kind"] == "link"}
    assert ranges == {"l1": "proposed", "l2": "proposed"}                         # as the pass saw them (the entry was not yet a class)
    p = preview(lake, data, capsys)
    assert CIDS[2] in {b["content_id"] for b in p["backfill"]["contents"]}


# ---- the coverage rule --------------------------------------------------------------------------------------------------------


def test_a_fill_plan_covers_a_link_class_only_when_it_wrote_one_and_left_none_out_of_range():
    from types import SimpleNamespace

    from kos_graph.inbox.fill import FillPlan
    reg = SimpleNamespace(classes={"developed_by": 1})
    plan = FillPlan("c", "n", 1, "r", {}, "0.1", ("d",), registry=reg)
    plan.types = {"concept", "developed_by"}
    plan.links = [({}, "developed_by", {}, {})]
    assert plan.coverage() == {"concept", "developed_by"}                            # planned in range, none left out of range
    assert plan.coverage(wrote=[]) == {"concept"}                                    # the claim was refused: it covers nothing
    assert plan.coverage(wrote=["developed_by"]) == {"concept", "developed_by"}      # recorded or unchanged
    plan.open_classes = {"developed_by"}                                             # an instance left out of range
    assert plan.coverage() == {"concept"} and plan.coverage(wrote=["developed_by"]) == {"concept"}
    plan.links = []
    plan.open_classes = set()
    assert plan.coverage() == {"concept"}


# ---- R3-D2: the backfill's known block --------------------------------------------------------------------------------------------

EXT = ('format = "kos-graph.registry/1"\nversion = "0.1"\n\n[[object_type]]\nkey = "concept"\nname = "Concept"\nparent = "thing"\n'
       'aliases = []\nsince = "0.1"\nsystem = false\n')


def test_the_known_block_lists_every_object_of_the_missing_types_hits_first_then_the_types_a_shown_class_touches(tmp_path):
    from kos_graph import registry
    ext = tmp_path / "concept.toml"
    ext.write_text(EXT)
    reg = registry.load_with_base([ext])
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    with s.tx():
        ix.add_object("person", "Owner Invented", ["I"], run="r", owner=True)
        for n in range(70):                                           # seventy concepts, the one the note names the first made
            ix.add_object("concept", f"Кольцо доверия" if n == 0 else f"Идея номер{n}", (), run="r")
        for n in range(5):
            ix.add_object("organization", f"Орг{n}", (), run="r")
        ix.add_object("person", "Ирина", (), run="r")
    item = backfill_mod.BackfillItem("c", "n", 1, "r", {"items": []}, "0.1", ("d",), ["concept"], [], frozenset(["concept"]), 1)
    item.run = "no-such-run"
    lines, labels, cut = backfill_mod.known_block(s, ix, reg, item, "Это Кольца доверия в тексте.", None, shown=["member_of"])
    assert len(lines) == 60 and lines[0].startswith("K-0000 | person | Owner Invented")
    assert lines[1].startswith("K-0001 | concept | Кольцо доверия")      # the inflected mention is a stem hit: first, though the oldest
    assert all(" | concept | " in line for line in lines[1:])         # the missing type's objects fill the block before any other type
    assert cut == (70 + 5 + 1) - 59 and len(labels) == 60
    s.close()


def test_the_other_types_a_shown_class_touches_follow_the_missing_types_when_there_is_room(tmp_path):
    from kos_graph import registry
    ext = tmp_path / "concept.toml"
    ext.write_text(EXT)
    reg = registry.load_with_base([ext])
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    with s.tx():
        for n in range(3):
            ix.add_object("concept", f"Идея {n}", (), run="r")
        ix.add_object("organization", "Орг Один", (), run="r")
        ix.add_object("product", "Продукт", (), run="r")
    item = backfill_mod.BackfillItem("c", "n", 1, "r", {"items": []}, "0.1", ("d",), ["concept"], [], frozenset(["concept"]), 1)
    item.run = "none"
    lines, labels, cut = backfill_mod.known_block(s, ix, reg, item, "Орг Один тут.", None, shown=["member_of"])
    kinds = [line.split(" | ")[1] for line in lines]
    assert kinds == ["concept", "concept", "concept", "organization"] and cut == 0            # a product is of no type a shown class touches
    s.close()


def test_the_previews_backfill_output_is_an_upper_bound_until_the_store_holds_backfill_answers(tmp_path):
    from types import SimpleNamespace

    from kos_graph.extraction import model as model_mod, persist
    s = Store.open(tmp_path / "d")
    items = [SimpleNamespace(run="x"), SimpleNamespace(run="x")]
    est = backfill_mod.estimate(s, items)
    assert est["tokens_out"] == 3000 and est["tokens_out_upper_bound"] is True
    with s.tx():
        persist.start_run(s, run="b1", run_id="r", trigger="backfill", content_id="c", note_content_id="n", epoch=1, extractor_version="3.3",
                          prompt_digest="d", registry_version="0.1", model="m", injected=False, mode="backfill")
        persist.put_calls(s, "b1", [model_mod.CallRecord(1, "h", "{}", "{}", "{}", 200, tokens_in=10, tokens_out=100, seconds=2.0, stage="backfill")])
    est = backfill_mod.estimate(s, items)
    assert est["tokens_out"] == 200 and "tokens_out_upper_bound" not in est and est["minutes_method"] == "last_backfill_requests"
    s.close()
