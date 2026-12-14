"""The invented world of the SPEC-105 tests: Dauren Alzhanov's team, a graph store and the notes that hold its quotes."""

from __future__ import annotations

from dataclasses import dataclass, field

from graph_fixture import Fixture, add_note, cid, range_of, search_result

F1 = ("Timur Bekov owns the parser task. Dauren Alzhanov agreed the pilot schedule. Timur joins the weekly sync every Monday. "
      "The parser task is due on 2026-12-15. The earlier due date was 2026-11-30. The task budget is 1500 USD. "
      "Timur skipped the Friday retro. The parser task is open.")
F2_1 = "Filler about the harbour depot. " * 70
F2_2 = "Madina Sultanova will check the labels. Timur Bekov will review the parser task."
F3 = "Budget filler for the depot. " * 260 + "The review budget was agreed at last."
OPS = "00000000-0000-0000-0000-0000000000c1"


@dataclass
class World:
    folder: object
    index: object
    ids: dict = field(default_factory=dict)
    lake: dict = field(default_factory=dict)
    spans: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)


def build(tmp_path, index) -> World:
    world = World(tmp_path / "graph", index)
    c = world.ids = {name: cid(name) for name in ("A", "B", "P", "T", "X", "S", "F")}
    A = add_note(index, c["A"], [
        {"id": "mdfy-v3-1-f1", "anchor": "mdfy-v3-1-f1", "text": F1},
        {"id": "mdfy-v3-1-f2.1", "anchor": "mdfy-v3-1-f2", "text": F2_1},
        {"id": "mdfy-v3-1-f2.2", "anchor": "mdfy-v3-1-f2", "text": F2_2},
        {"id": "mdfy-v3-1-f3", "anchor": "mdfy-v3-1-f3", "text": F3}], epoch=3)
    B = add_note(index, c["B"], [{"id": "mdfy-v3-2-f1", "anchor": "mdfy-v3-2-f1", "text": "Timur Bekov will review the parser task."}])
    add_note(index, c["P"], [{"id": "p1", "text": "The pilot week starts on Monday."}])
    T = add_note(index, c["T"], [{"id": "mdfy-v3-3-f1", "anchor": "mdfy-v3-3-f1", "text": "Timur kept the old folder."}], in_trash=True)
    X = add_note(index, c["X"], [{"id": "mdfy-v3-4-f1", "anchor": "mdfy-v3-4-f1", "text": "Timur sat in the side room."}],
                 file_ids=("file-2",))
    S = add_note(index, c["S"], [{"id": "speech-s2", "family": "speech", "anchor": "speech-s2", "segments": (2, 3),
                                  "text": "Timur called the finance office about the budget."}], kind="media")
    Fb = add_note(index, c["F"], [{"id": "u1", "anchor": None, "ranges": False, "text": "Timur belongs to the team since spring."}])
    world.spans = {"A": A, "B": B, "T": T, "X": X, "S": S, "F": Fb}
    g = Fixture(world.folder)
    L = world.lake
    L["dauren"] = g.obj("Dauren Alzhanov", owner=True)
    L["timur"] = g.obj("Timur Bekov", aliases=("Timur",))
    for k in range(9):
        L[f"team{k}"] = g.obj("team", "organization")
    L["parser"] = g.obj("parser task", "task")
    L["sync"] = g.obj("Weekly sync", "meeting")
    L["retro"] = g.obj("Friday retro", "meeting")
    L["pilot"] = g.obj("Pilot rollout", "project")
    L["gone"] = g.obj("Removed folder", "project")
    L["old"] = g.obj("Old folder", "project")
    L["side"] = g.obj("Side room", "project")
    L["call"] = g.obj("Call with finance", "meeting")
    L["budget"] = g.obj("Budget review", "meeting")
    g.trash(L["gone"])
    open_member = g.member("state.open")

    def at(note, unit, quote):
        return {"content": c[note], "byte_range": range_of(world.spans[note], unit, quote), "quote": quote}

    k = world.keys
    # older copy of the parser link, in note B (written first, so it comes later in the walk)
    k["dup"] = g.link(L["parser"], "assigned_to", L["timur"], **at("B", "mdfy-v3-2-f1", "Timur Bekov will review the parser task"),
                      unit="fragment:1", epoch=1)
    k["main"] = g.link(L["parser"], "assigned_to", L["timur"], **at("A", "mdfy-v3-1-f2.2", "Timur Bekov will review the parser task"),
                       unit="fragment:2", epoch=3)
    k["stale"] = g.link(L["timur"], "about", L["sync"], **at("A", "mdfy-v3-1-f1", "Timur joins the weekly sync every Monday"),
                        unit="fragment:1", epoch=1, valid_from="2026-12-07")
    k["gone"] = g.link(L["timur"], "about", L["retro"], content=c["A"], unit="fragment:1", byte_range="0-10",
                       quote="Timur skipped the Thursday retro", epoch=1)
    k["code"] = g.link(L["timur"], "part_of", L["pilot"], origin="code")
    g.link(L["timur"], "about", L["pilot"], status="withdrawn", **at("A", "mdfy-v3-1-f1", "Timur Bekov owns the parser task"),
           unit="fragment:1", epoch=3)
    k["trashed"] = g.link(L["timur"], "about", L["gone"], **at("A", "mdfy-v3-1-f1", "Timur skipped the Friday retro"),
                          unit="fragment:1", epoch=3)
    k["intrash"] = g.link(L["timur"], "about", L["old"], **at("T", "mdfy-v3-3-f1", "Timur kept the old folder"), unit="fragment:1")
    k["filtered"] = g.link(L["timur"], "about", L["side"], **at("X", "mdfy-v3-4-f1", "Timur sat in the side room"), unit="fragment:1")
    k["speech"] = g.link(L["timur"], "participant_of", L["call"], **at("S", "speech-s2", "Timur called the finance office"),
                         unit="segment:2")
    k["fallback"] = g.link(L["timur"], "member_of", L["team0"], content=c["F"], unit="fragment:1", byte_range="0-5",
                           quote="Timur belongs to the team", epoch=1)
    k["beyond"] = g.link(L["timur"], "participant_of", L["budget"], **at("A", "mdfy-v3-1-f3", "The review budget was agreed at last"),
                         unit="fragment:3", epoch=3)
    k["owner"] = g.link(L["dauren"], "participant_of", L["sync"], **at("A", "mdfy-v3-1-f1", "Dauren Alzhanov agreed the pilot schedule"),
                        unit="fragment:1", epoch=3)
    g.assertion(L["timur"], "person", "membership", "member", "")
    k["due"] = g.value(L["parser"], "due_date", "date", "2026-12-15", **at("A", "mdfy-v3-1-f1", "The parser task is due on 2026-12-15"),
                       unit="fragment:1", epoch=3, valid_from="2026-12-15")
    g.value(L["parser"], "due_date", "date", "2026-11-30", status="superseded",
            **at("A", "mdfy-v3-1-f1", "The earlier due date was 2026-11-30"), unit="fragment:1", epoch=3)
    g.value(L["timur"], "role", "text", "lead", status="contradicted", **at("A", "mdfy-v3-1-f1", "Timur Bekov owns the parser task"),
            unit="fragment:1", epoch=3)
    g.value(L["timur"], "role", "text", "member", status="contradicted", **at("A", "mdfy-v3-1-f1", "Timur Bekov owns the parser task"),
            unit="fragment:1", epoch=3)
    k["number"] = g.value(L["parser"], "budget", "number", "1500", **at("A", "mdfy-v3-1-f1", "The task budget is 1500 USD"),
                          unit="fragment:1", epoch=3)
    k["state"] = g.value(L["parser"], "state", "object", open_member, **at("A", "mdfy-v3-1-f1", "The parser task is open"),
                         unit="fragment:1", epoch=3)
    k["other"] = g.value(L["parser"], "zz_flag", "member", "", **at("A", "mdfy-v3-1-f1", "The parser task is open"),
                         unit="fragment:1", epoch=3)
    g.commit()
    g.close()
    return world


def search_passages(world: World):
    """The search passages of the world: the plain note's unit and the long unit of note A (its quote lies beyond what is sent)."""
    from kos_search.answer import budget, passages_of

    result = search_result(world.index, world.ids["P"], world.ids["A"], only={"p1", "mdfy-v3-1-f3"})
    passages, _ = passages_of(result, False)
    passages, _ = budget(passages, world.index)
    return result, passages


REQUEST = {"query": "Какие у меня задачи у Тимура?", "limit": 8, "units_per_note": 3, "versions": "current",
           "filters": {"file_ids": ["file-1"]}}
