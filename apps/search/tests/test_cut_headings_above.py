"""A passage carries the headings above it: the section map of a described note adds to the source's own headings and hides
none of them, so a passage of a file with several projects says which one it is about."""

from __future__ import annotations

import json

import pytest

from kos_search.cut import cut_note
from test_cut_s0 import A, anchored, build, contexts, kept_anchors, rerank_context, section

PROJECTS = anchored("# Project Lazurite\n\nPlans for spring.\n\n", "## Stores\n\nMaria checks the water.\n\n",
                    "# Project Sapphire\n\nPlans for autumn.\n\n", "## Delivery\n\nOlga signs the acts.\n")


def test_a_passage_keeps_its_project_when_the_map_puts_every_section_at_one_level(monkeypatch):
    sections = [section(n, 1, title, A(n)) for n, title in enumerate(("Project Lazurite", "Stores", "Project Sapphire", "Delivery"), 1)]
    cut = cut_note(build(PROJECTS, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(2)] == "Invented log · Project Lazurite · Stores"
    assert contexts(cut)[A(4)] == "Invented log · Project Sapphire · Delivery"


def test_a_passage_names_its_own_project_beside_the_one_before_it_when_the_map_leaves_its_own_out(monkeypatch):
    """A limit: a line printed as large as a project's title, or a section written one level too high, looks the same."""
    sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 2, "Stores", A(2)), section(3, 2, "Delivery", A(4))]
    cut = cut_note(build(PROJECTS, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(4)] == "Invented log · Project Lazurite · Project Sapphire · Delivery"


def mapped(monkeypatch, blocks, listed, first=False, **header):
    """The path of each paragraph `name: note n`. A block is (the level of its row, title, text); as in the pipeline a fragment
    begins at each row and the first one at byte 0. `listed`: the levels that the map has. `first`: only the first paragraph of
    each unit, where a unit may hold the end of one section and the beginning of the next."""
    parts, sections = [""], []
    for level, title, body in blocks:
        if level in listed:
            parts += [""] if sections else []
            sections.append((level, title))
        parts[-1] += body
    sections = [section(n, level, title, A(n), "model") for n, (level, title) in enumerate(sections, 1)]
    raw = build(anchored(*parts), {"sections": sections, **header}, monkeypatch)
    return {name: path for marks, path in paths(cut_note(raw), raw) for name in marks.split("+")[:1 if first else None] if name}


@pytest.mark.parametrize("listed", [(1, 2), (1,)], ids=["projects-and-sections", "projects"])
@pytest.mark.parametrize("lines", [("Project Lazurite", "Project Sapphire"), ("**Project Lazurite**", "**Project Sapphire**"),
                                   ("1. Project Lazurite", "2. Project Sapphire")], ids=["plain", "bold", "number"])
def test_a_project_whose_title_is_a_plain_line_stands_above_the_headings_after_it(monkeypatch, lines, listed):
    blocks = [(0, "", "# Port report\n\nWords.\n\n"), (1, "Project Lazurite", lines[0] + "\n\nPlans.\n\n"), (2, "Stores", f"## Stores\n\n{text('Stores')}"),
              (2, "Ropes", f"## Ropes\n\n{text('Ropes')}"), (1, "Project Sapphire", lines[1] + "\n\nPlans.\n\n"), (2, "People", f"## People\n\n{text('People')}")]
    assert mapped(monkeypatch, blocks, listed) == {"Stores": "Project Lazurite · Stores", "Ropes": "Project Lazurite · Ropes", "People": "Project Sapphire · People"}


@pytest.mark.parametrize("listed", [(1, 2), (1,)], ids=["projects-and-sections", "projects"])
@pytest.mark.parametrize("start", ["![Full-page scan · page 1](page.png)\n\n", "A sheet from the folder.\n\n", ""], ids=["picture", "text", "heading"])
def test_a_scan_whose_first_project_the_map_titles_in_other_words_still_names_it(monkeypatch, start, listed):
    """Every heading of a scan is level 1."""
    blocks = [(1, "The northern pier", f"{start}# Project Lazurite, repair of the pier\n\n{text('Pier')}"), (2, "Stores", f"# Stores\n\n{text('Stores')}"),
              (1, "Project Sapphire", "# Project Sapphire\n\nPlans.\n\n"), (2, "People", f"# People\n\n{text('People')}")]
    found = mapped(monkeypatch, blocks, listed, kind="pdf")
    assert found.pop("Pier") == "The northern pier" + (" · Project Lazurite, repair of the pier" if start else "")
    assert found == {"Stores": "The northern pier · Stores", "People": "Project Sapphire · People"}


@pytest.mark.parametrize("listed", [(1, 2), (1,)], ids=["projects-and-sections", "projects"])
def test_a_section_written_at_the_level_of_the_projects_keeps_its_project(monkeypatch, listed):
    """Uneven levels: a text typed by hand, or a file with one scanned page between printed ones. Nothing in such levels says what the
    title stands above, so the paths begin at the project, which the map names."""
    blocks = [(0, "", "# Plan\n\nWords.\n\n"), (1, "Project Lazurite", "## Project Lazurite\n\nPlans.\n\n"), (2, "Stores", f"### Stores\n\n{text('Stores')}"),
              (2, "Supply", f"## Supply\n\n{text('Supply')}"), (1, "Project Sapphire", "## Project Sapphire\n\nPlans.\n\n"), (2, "People", f"### People\n\n{text('People')}")]
    assert mapped(monkeypatch, blocks, listed) == {"Stores": "Project Lazurite · Stores", "Supply": "Project Lazurite · Supply",
                                                   "People": "Project Sapphire · People"}


def three_projects(levels, lengths=(2, 2, 2), count=3):
    """The blocks of a note with a title and three projects at `levels`; the sections of each stand one level under it."""
    blocks = [(1, "Port report", "# Port report\n\nWords.\n\n")]
    for name, level, sections, length in zip(("Lazurite", "Sapphire", "Amber"), levels, (("Stores", "Supply"), ("Delivery", "People"), ("Terms", "Costs")), lengths):
        blocks.append((2, f"Project {name}", f"{'#' * level} Project {name}\n\n{text(name, count)}"))
        blocks += [(3, title, f"{'#' * (level + 1)} {title}\n\n{text(title, count)}") for title in sections[:length]]
    return blocks


OWN = {"Lazurite": "Lazurite", "Stores": "Lazurite", "Supply": "Lazurite", "Sapphire": "Sapphire", "Delivery": "Sapphire",
       "People": "Sapphire", "Amber": "Amber", "Terms": "Amber", "Costs": "Amber"}


def named(found):
    """{paragraph: the projects in its path}"""
    return {name: [part.removeprefix("Project ") for part in path.split(" · ") if part.startswith("Project ")] for name, path in found.items()}


@pytest.mark.parametrize("lengths", [(2, 2, 2), (2, 0, 2)], ids=["with-sections", "the-second-without-sections"])
@pytest.mark.parametrize("levels", [(1, 2, 1), (3, 1, 3)], ids=["one-level-deeper", "one-level-higher"])
@pytest.mark.parametrize("titled", [True, False], ids=["title-and-projects", "projects"])
def test_a_project_written_at_another_level_does_not_stand_under_the_one_before_it(monkeypatch, titled, levels, lengths):
    """The map lists the projects side by side: each passage has its own project and no other."""
    blocks = [(1 if level == 2 and not titled else level, *rest) for level, *rest in three_projects(levels, lengths)]
    found = named(mapped(monkeypatch, blocks if titled else [(0, *blocks[0][1:]), *blocks[1:]], (1, 2) if titled else (1,)))
    assert found == {name: [OWN[name]] for name in found} and len(found) == 3 + sum(lengths)


@pytest.mark.parametrize("levels", [(1, 2, 1), (3, 1, 3), (1, 3, 1), (2, 1, 2), (1, 1, 2)], ids=str)
@pytest.mark.parametrize("count", [3, 60], ids=["short", "long"])
@pytest.mark.parametrize("listed", ["all-at-one-level", "title", "sections", "headings", "none"])
def test_a_source_of_uneven_levels_gives_no_passage_another_project(monkeypatch, listed, count, levels):
    """The map does not say what stands under what, and the levels do not repeat: less is said, nothing false."""
    want = {"all-at-one-level": (1, 1, 1), "title": (1, 0, 0), "sections": (0, 0, 1), "headings": (1, 2, 2), "none": (0, 0, 0)}[listed]
    blocks = [(want[level - 1], *rest) for level, *rest in three_projects(levels, count=count)]
    extra = {"section_map": "headings" if listed == "headings" else "model"}
    if listed == "none":
        raw = build(anchored("".join(body for _, _, body in blocks)), {}, monkeypatch)
        found = {marks.split("+")[0]: path for marks, path in paths(cut_note(raw), raw)[1:] if marks}      # a unit is judged by its first paragraph
    else:
        found = mapped(monkeypatch, blocks, (1, 2), first=True, **extra)
    assert found and all(set(names) <= {OWN[name]} for name, names in named(found).items()), found


@pytest.mark.parametrize("start", ["# WORK PLAN\n\n", ""], ids=["a-line-above-the-title", "nothing"])
def test_the_only_project_of_a_file_stands_above_its_sections(monkeypatch, start):
    """A heading with nothing under it, as a line above a title is read from a PDF, is no other project."""
    parts = anchored(f"{start}# Project Lazurite\n\n", "## Stores\n\nMaria checks the water.\n\n", "## Supply\n\nFor watering 42 containers were ordered.\n")
    sections = [section(1, 1, "Work plan", A(1), "model"), section(2, 1, "Stores", A(2)), section(3, 1, "Supply", A(3))]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(3)] == "Invented log · Project Lazurite · Supply"


def test_a_map_that_nests_the_flat_headings_of_a_scan_still_gives_the_project(monkeypatch):
    parts = anchored("# Project Lazurite\n\nPlans.\n\n", "# Stores\n\nMaria checks the water.\n\n", "She writes the count down.\n")
    sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 2, "Stores", A(2))]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(2)] == contexts(cut)[A(3)] == "Invented log · Project Lazurite · Stores"


def test_a_heading_whose_title_was_refused_is_shown_as_the_source_has_it(monkeypatch):
    parts = anchored("# 1. Lazurite\n\nPlans.\n\n", "## 1.2. Stores\n\nMaria checks the water.\n")
    sections = [section(1, 1, "§1", A(1), "none"), section(2, 2, "§2", A(2), "none")]
    cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
    assert contexts(cut)[A(2)] == "Invented log · 1. Lazurite · 1.2. Stores"


def test_the_headings_of_a_converted_note_are_read_without_their_escapes(monkeypatch):
    parts = anchored("# Stock \\[spring\\]\n\nPlans.\n\n", "## Water \\*cold\\*\n\nMaria checks the water.\n")
    for extra in ({}, {"sections": [section(1, 1, "Water", A(1), "model"), section(2, 1, "§2", A(2), "none")]}):
        cut = cut_note(build(parts, {"kind": "pdf", **extra}, monkeypatch))
        assert contexts(cut)[A(2)].endswith(" · Water *cold*"), contexts(cut)[A(2)]


def test_a_title_dropped_as_a_heading_alone_stands_above_the_next_passage(monkeypatch):
    parts = anchored("# Project Lazurite\n\n", "## Stores\n\n", "Maria checks the water.\n")
    for levels in ((1, 2), (1, 1)):
        sections = [section(1, levels[0], "Project Lazurite", A(1)), section(2, levels[1], "Stores", A(2))]
        cut = cut_note(build(parts, {"sections": sections}, monkeypatch))
        assert contexts(cut)[A(3)] == "Invented log · Project Lazurite · Stores"
        assert kept_anchors(cut)[-1] == A(3)


def base_note(kind, body):
    return f"---\nkind: {kind}\nsha256: {'ab' * 32}\n---\n\n{body}".encode()


def test_a_passage_of_a_deck_or_a_workbook_without_a_description_carries_its_slide_or_sheet():
    """The layout of the converters in use: `# Slide N` with the slide's own title after it, and `# <the sheet's name>`."""
    deck = base_note("pptx", "# Slide 1\n\n# Project Lazurite\n\nWork plan\n\n# Slide 2\n\n# Supply\n\n- 42 containers were ordered.\n")
    found = {unit.text: unit.context for unit in cut_note(deck).units}
    assert found["# Supply\n\n- 42 containers were ordered."] == "Supply"
    book = base_note("xlsx", "# Stock\n\n<table>\n<tr>\n<th>Item</th>\n</tr>\n<tr>\n<td>Rope</td>\n</tr>\n</table>\n\n"
                             "# Orders\n\n<table>\n<tr>\n<th>Who</th>\n</tr>\n<tr>\n<td>Maria</td>\n</tr>\n</table>\n")
    assert [unit.context for unit in cut_note(book).units] == ["Stock", "Orders"]


def text(mark, count=30):
    """Paragraphs of a section that are longer than one unit."""
    return "".join(f"{mark}: note {n}, the keeper counts the ropes, the lamps and the barrels of water.\n\n" for n in range(1, count + 1))


def paths(cut, raw):
    """(the marks of the paragraphs in a unit, its heading path), in order. Each unit is what the note has at its place, the
    reranker is told the same headings, and none of the text is left out."""
    at, found = raw.index(b"\n---\n\n") + 6, []
    for unit in cut.units:
        assert unit.note_start == at and raw[unit.note_start:unit.note_end].decode() == unit.text
        at = unit.note_end
        assert rerank_context(unit) in (None, unit.context)
        marks = list(dict.fromkeys(line.split(":")[0] for line in unit.text.splitlines() if ": note" in line))
        found.append(("+".join(marks), unit.context.removeprefix("Invented log").removeprefix(" · ")))
    assert at == len(raw)
    return found


@pytest.mark.parametrize("number", ["", "1. "])
def test_a_map_that_lists_only_the_projects_leaves_the_title_above_every_one_of_them(monkeypatch, number):
    """The pipeline puts the first section at byte 0, where the title of the document stands."""
    parts = anchored(f"# Spring plan\n\n{text('Plan')}## {number}Project Lazurite\n\n{text('Lazurite')}",
                     "## Project Sapphire\n\nSapphire: note 1.\n\n", "## Project Amber\n\nAmber: note 1.\n")
    sections = [section(n, 1, f"Project {name}", A(n)) for n, name in enumerate(("Lazurite", "Sapphire", "Amber"), 1)]
    found = paths(cut_note(raw := build(parts, {"sections": sections}, monkeypatch)), raw)
    assert found[0] == ("Plan", "Spring plan")
    assert found[-3:] == [("Lazurite", "Spring plan · Project Lazurite"), ("Sapphire", "Spring plan · Project Sapphire"),
                          ("Amber", "Spring plan · Project Amber")]


def test_a_first_section_in_other_words_takes_the_place_of_the_title_in_its_own_passages_only(monkeypatch):
    parts = anchored("# Spring plan\n\nPlan: note 1.\n\n## Project Lazurite\n\nLazurite: note 1.\n\n",
                     "## Project Sapphire\n\nSapphire: note 1.\n")
    sections = [section(1, 1, "The northern yard", A(1), "model"), section(2, 1, "The southern yard", A(2), "model")]
    found = paths(cut_note(raw := build(parts, {"sections": sections}, monkeypatch)), raw)
    assert [path for _, path in found] == ["The northern yard", "The southern yard"]


def test_each_passage_of_a_long_fragment_has_the_headings_above_itself(monkeypatch):
    """The map lists only the projects, so all the sections of one are in one fragment."""
    parts = anchored(f"# Project Lazurite\n\nPlans.\n\n## Stores\n\n{text('Stores')}### Ropes\n\n{text('Ropes')}## Delivery\n\n{text('Delivery')}### Lamps\n\n{text('Lamps')}",
                     "# Project Sapphire\n\nText.\n")
    sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 1, "Project Sapphire", A(2))]
    cut = cut_note(raw := build(parts, {"sections": sections}, monkeypatch))
    above = {"Stores": "Stores", "Ropes": "Stores · Ropes", "Delivery": "Delivery", "Lamps": "Delivery · Lamps"}
    found = [pair for pair in paths(cut, raw) if pair[0]]
    assert {mark.split("+")[0] for mark, _ in found} == set(above)
    for mark, path in found[1:]:      # the first unit begins with the project's own heading
        assert path == "Project Lazurite · " + above[mark.split("+")[0]], mark
    told = {unit.context: json.loads(unit.semantic)["fragment"]["metadata"]["headingPath"] for unit in cut.units}
    assert told["Invented log · Project Lazurite · Stores · Ropes"] == ["Project Lazurite", "Stores", "Ropes"]


@pytest.mark.parametrize("nested", [True, False], ids=["map-of-two-levels", "map-of-one-level"])
def test_where_the_source_has_one_level_the_map_says_the_project_and_the_source_the_nearest_heading(monkeypatch, nested):
    """A scan: every heading is level 1. A heading that the map went past without listing it is a part of the section."""
    parts = anchored("# Project Lazurite\n\nPlans.\n\n", f"# Stores\n\n{text('Stores')}# Ropes\n\n{text('Ropes')}",
                     "# Project Sapphire\n\nSapphire: note 1.\n")
    sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 2, "Stores", A(2)), section(3, 1, "Project Sapphire", A(3))]
    path = "Project Lazurite · Stores · Ropes"
    if not nested:
        parts = anchored(parts[0][1] + parts[1][1], parts[2][1])
        sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 1, "Project Sapphire", A(2))]
        path = "Project Lazurite · Ropes"
    found = paths(cut_note(raw := build(parts, {"sections": sections}, monkeypatch)), raw)
    assert found[-2:] == [("Ropes", path), ("Sapphire", "Project Sapphire")]


@pytest.mark.parametrize("last", [True, False], ids=["after-the-map", "inside-the-map"])
def test_where_the_source_has_one_level_the_nearest_heading_is_named_even_when_the_map_leaves_it_out(monkeypatch, last):
    """A limit: nothing in such a source says that the section before it has ended."""
    parts = anchored("# Project Lazurite\n\nPlans.\n\n", f"# Stores\n\n{text('Stores')}# Project Sapphire\n\n{text('Sapphire')}", "# Annex\n\nText.\n")
    sections = [section(1, 1, "Project Lazurite", A(1)), section(2, 2, "Stores", A(2)), section(3, 1, "Annex", A(3))]
    raw = build(parts[:2], {"sections": sections[:2]}, monkeypatch) if last else build(parts, {"sections": sections}, monkeypatch)
    found = dict(paths(cut_note(raw), raw))
    assert found["Stores"] == "Project Lazurite · Stores" and found["Sapphire"] == "Project Lazurite · Stores · Project Sapphire"


def test_a_note_of_more_headings_than_a_map_holds_names_the_heading_above_each_passage(monkeypatch):
    names = [f"Project {n}" for n in range(1, 71)]
    raw = build(anchored("# Projects\n\n" + "".join(f"## {name}\n\n{text(name, 5)}" for name in names)), {}, monkeypatch)
    found = paths(cut_note(raw), raw)
    assert len(found) > 10
    for mark, path in found[1:]:
        assert path == f"Projects · {mark.split('+')[0]}"


def test_the_sections_of_a_project_are_named_when_the_map_stops_at_the_projects(monkeypatch):
    parts = anchored("# Spring plan\n\nPlans.\n\n", f"## Project Lazurite\n\nPlans.\n\n### Stores\n\n{text('Stores')}### Supply\n\n{text('Supply')}",
                     f"## Project Sapphire\n\nPlans.\n\n### Delivery\n\n{text('Delivery')}")
    sections = [section(1, 1, "Spring plan", A(1)), section(2, 2, "The northern yard", A(2), "model"), section(3, 2, "Project Sapphire", A(3))]
    found = paths(cut_note(raw := build(parts, {"sections": sections}, monkeypatch)), raw)
    above = {"Stores": "The northern yard · Stores", "Supply": "The northern yard · Supply", "Delivery": "Project Sapphire · Delivery"}
    seen = {}
    for marks, path in found:
        seen.setdefault(marks.split("+")[0], []).append(path)
    for mark, path in above.items():      # the first unit of a project begins with its own heading
        assert set(seen[mark]) - {"Spring plan · " + path.split(" · ")[0]} == {"Spring plan · " + path}
