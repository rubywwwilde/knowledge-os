"""Stub-driven regressions for picture kinds: the checker, the renderer, the legend merge and re-derivation."""

import hashlib
import logging

import pytest

import trace_support
from memory_os.converters.image import convert_picture, reverify_note
from memory_os.model_roles import ModelRoles, Role
from memory_os.visual_evidence import normalize_describe_answer
from memory_os.visual_input import NormalizedPicture, normalize_picture, open_visual_session, read_visual
from memory_os.visual_render import callout_rows, render_block, render_flowchart, validate_flowchart
from memory_os.visual_structure import (build_form, check_structure, merge_legend, occurs, transcription_forms,
                                        validate_structure_shape)

EMPTY_CHART = {"unit": "", "categories": [], "series": []}


def answer(kind="scene", **fields):
    base = {"kind": kind, "summary": "", "prose": "", "nodes": [], "edges": [], "callouts": [],
            "chart": dict(EMPTY_CHART)}
    base.update(fields)
    return base


def node(ident, label, group=""):
    return {"id": ident, "label": label, "group": group}


def edge(a, b, label="", direction="forward"):
    return {"from": a, "to": b, "label": label, "direction": direction}


def callout(number, name, drawn=True):
    return {"number": number, "name": name, "drawn": drawn}


def forms(text):
    return transcription_forms(text)


# ---- match form ---------------------------------------------------------------------------------

@pytest.mark.parametrize("source, item, expected", [
    ("й вал", "й", "й"),                    # NFD in the source, NFC in the item
    ("й вал", "й", "й"),                    # NFC in the source, NFD in the item
    ("Коленча-\nтый вал", "коленчатый", "Коленчатый"),
    ("на северо-\nзапад", "северо-запад", "северо-запад"),
    ("ко­лесо", "колесо", "колесо"),
    ("a b", "a b", "a b"),
    ("значение −5", "-5", "-5"),
    ("груз 12т", "12", None),                     # a letter directly after blocks the boundary
    ("а и б", "и", "и"),
    ("й", "и", None),                              # и does not occur inside й
    ("x²", "x", None),                        # a superscript digit blocks the boundary
])
def test_match_form_occurrence(source, item, expected):
    found = occurs(forms(source), item)
    assert (found.text if found else None) == expected


def test_a_value_may_be_followed_by_its_unit():
    found = occurs(forms("груз 12т на борту"), "12", unit="т")
    assert found and found.text == "12"
    assert occurs(forms("груз 12т на борту"), "12", unit="кг") is None
    assert occurs(forms("значение 1,5"), "1.5") is None   # a decimal comma is not a decimal point


# ---- the checker --------------------------------------------------------------------------------

def test_diagram_keeps_only_labels_that_occur_and_counts_the_rest():
    text = "Приём\nПроверка\nАрхив\nЦех А"
    found = check_structure(answer(
        "diagram", summary="Схема.",
        nodes=[node("a", "Приём", "Цех А"), node("b", "Проверка"), node("c", "Выдуманный блок", "Нет такого"),
               node("d", "Архив")],
        edges=[edge("a", "b"), edge("b", "c"), edge("b", "d", "нет метки"), edge("b", "d", "нет метки"),
               edge("d", "a", direction="both"), edge("a", "d", direction="both")]), text)
    assert found.fallback == "none" and found.view == "diagram"
    assert [n["id"] for n in found.nodes] == ["a", "b", "d"] and found.groups == ["Цех А"]
    # b->c dropped (node dropped), one duplicate b->d, one duplicate both-way edge; two edge labels blanked
    assert found.drops == {"dropped_nodes": 1, "dropped_edges": 3, "dropped_labels": 2, "dropped_callouts": 0,
                           "dropped_values": 0}
    assert [(e["from"], e["to"], e["label"]) for e in found.edges] == [("a", "b", ""), ("b", "d", ""), ("d", "a", "")]


def test_a_removed_group_leaves_its_nodes_ungrouped():
    found = check_structure(answer("diagram", nodes=[node("a", "Приём", "Нет"), node("b", "Архив")],
                                   edges=[edge("a", "b")]), "Приём Архив")
    assert found.groups == [] and found.nodes[0]["group"] == "" and found.drops["dropped_labels"] == 1


@pytest.mark.parametrize("case, expected", [
    (answer("diagram", prose="Просто текст.", nodes=[node("a", "Нет1"), node("b", "Нет2")], edges=[edge("a", "b")]),
     ("structure_too_small", {"dropped_nodes": 2})),
    (answer("callouts", prose="Список.", callouts=[callout("1", "Вал")]), ("structure_too_small", {})),
    (answer("chart", prose="График.", chart={"unit": "", "categories": ["Север"],
                                              "series": [{"name": "A", "values": ["999"]}]}),
     ("structure_too_small", {"dropped_values": 1})),
    (answer("diagram", prose="Дубли.", nodes=[node("a", "Вал"), node("a", "Втулка")], edges=[edge("a", "a")]),
     ("structure_invalid", {})),
    (answer("callouts", prose="Дубли.", callouts=[callout("1", "Вал"), callout("1", "Втулка")]),
     ("structure_invalid", {})),
    (answer("chart", prose="Длины.", chart={"unit": "", "categories": ["Вал", "Втулка"],
                                             "series": [{"name": "A", "values": ["1"]}]}),
     ("structure_invalid", {})),
])
def test_failed_structures_fall_back_to_prose(case, expected):
    found = check_structure(case, "Вал Втулка 1 Север")
    assert found.fallback == expected[0] and found.view == "prose" and found.prose and not found.abstained
    for key, value in expected[1].items():
        assert found.drops[key] == value
    assert render_block(found) == case["prose"]


def test_kind_text_without_a_transcription_falls_back():
    found = check_structure(answer("text", prose="Текст."), None)
    assert found.fallback == "structure_too_small" and render_block(found) == "Текст."


def test_kind_text_with_a_transcription_renders_nothing():
    found = check_structure(answer("text", prose="x"), "Текст на картинке")
    assert found.fallback == "none" and found.view == "none" and render_block(found) == ""


def test_scene_and_empty_prose_abstain():
    assert check_structure(answer("scene"), "").abstained
    assert check_structure(answer("diagram", nodes=[node("a", "Нет"), node("b", "Нет2")], edges=[edge("a", "b")]),
                           "").abstained
    assert not check_structure(answer("scene", prose="Дом и дерево."), "").abstained


def test_callouts_chart_and_drops():
    found = check_structure(answer(
        "callouts", summary="Узлы.",
        callouts=[callout("2", "Вал"), callout("10", "Втулка", False), callout("1", "Корпус"), callout("A", "Литера"),
                  callout("Z9", "Нет"), callout("3", "Нет такой"), callout("a", "Литера")]),
        "1 Корпус 2 Вал 10 Втулка A Литера")
    assert found.fallback == "none" and found.drops["dropped_callouts"] == 3
    assert [row["number"] for row in callout_rows(found.callouts)] == ["1", "2", "10", "A"]
    table = render_block(found)
    assert table.splitlines()[2:4] == ["| No. | Name | Drawn |", "|---|---|---|"]
    chart = check_structure(answer("chart", summary="Выпуск.", chart={
        "unit": "т", "categories": ["Север", "Юг", "Запад"],
        "series": [{"name": "План", "values": ["12", "7", "5"]}, {"name": "Нет серии", "values": ["13", "8", "1"]}]}),
        "Север 12т 13т\nЮг 7т 8\nПлан\nвыпуск, т")
    assert chart.fallback == "none" and chart.categories == ["Север", "Юг"]
    assert chart.series[0] == {"name": "План", "values": ["12", "7"]} and chart.series[1]["name"] == "Series 2"
    assert chart.drops["dropped_values"] == 2 and chart.unit == "т"
    assert "| Category | План (т) | Series 2 (т) |" in render_block(chart)


def test_table_cells_escape_pipes():
    found = check_structure(answer("callouts", callouts=[callout("1", "А|Б"), callout("2", "Вал")]), "1 А|Б 2 Вал")
    assert "А\\|Б" in render_block(found, escape=True) and "А|Б" in render_block(found)


def test_a_64_node_flowchart_with_every_escape_passes_the_validator():
    nodes = [node(f"i{n}", f'Узел {n} "q"#<>`') for n in range(64)]
    text = "\n".join(item["label"] for item in nodes)
    edges = [edge(f"i{n}", f"i{n + 1}") for n in range(63)]
    found = check_structure(answer("diagram", summary="Большая.", nodes=nodes, edges=edges), text)
    assert found.fallback == "none" and len(found.nodes) == 64 and len(found.edges) == 63
    block = render_block(found).split("\n\n", 1)[1]
    validate_flowchart(block)
    assert '#quot;q#quot;#35;#lt;#gt;#96;' in block and block == render_block(found).split("\n\n", 1)[1]


def test_flowchart_subset_and_validator():
    nodes = [node("a", "Приём"), node("b", "Архив", "Цех"), node("c", "end", "Цех")]
    block = render_flowchart(nodes, [edge("a", "b", "по | почте"), edge("b", "c", direction="none"),
                                     edge("c", "c", direction="both")])
    assert block.splitlines() == [
        "```mermaid", "flowchart TD", '  n1["Приём"]', '  subgraph g1["Цех"]', '    n2["Архив"]', '    n3["end"]', "  end",
        '  n1 -->|"по | почте"| n2', "  n2 --- n3", "  n3 <--> n3", "```"]
    validate_flowchart(block)
    for broken in (block.replace("flowchart TD", "graph TD"), block.replace("  end\n", ""),
                   block.replace("n2 --- n3", "n2 --- n9"), block.replace('["Архив"]', '["Ар"хив"]')):
        with pytest.raises(ValueError):
            validate_flowchart(broken)


def test_shape_check_refuses_answers_outside_the_schema():
    for broken in ({**answer(), "extra": 1}, {k: v for k, v in answer().items() if k != "chart"},
                   answer("poster"), answer(nodes=[{"id": "a"}]), answer(summary="x" * 301),
                   answer(prose="a\x00b"), answer(edges=[{**edge("a", "b"), "direction": "up"}]),
                   answer(callouts=[{"number": "1", "name": "x", "drawn": "yes"}])):
        with pytest.raises(ValueError):
            validate_structure_shape(broken)
    validate_structure_shape(answer())


# ---- the legend merge ----------------------------------------------------------------------------

ROWS = [("1", "Вал"), ("2", "Втулка")]


@pytest.mark.parametrize("text, rows, lines", [
    ("1 — Вал\n2 — Втулка", ROWS, 2),
    ("- 1. Вал\n- 2. Втулка", ROWS, 2),
    ("| 1 | Вал |\n|---|---|\n| 2 | Втулка |", ROWS, 3),
    ("1 Вал 2 Втулка", ROWS, 1),
    ("1. Крышка подшипника\nзадняя\n2. Втулка", [("1", "Крышка подшипника задняя"), ("2", "Втулка")], 3),
])
def test_legend_layouts_are_merged(text, rows, lines):
    merged = merge_legend(text, rows)
    assert merged.text == "" and merged.legend_lines_merged == lines and merged.legend_rows_unmerged == 0


def test_text_outside_the_legend_stays_byte_identical():
    rows = [("7", "Вал"), ("8", "Втулка")]
    text = "Деталь 7 вал передаёт момент\n7. Вал\n8. Втулка"
    assert merge_legend(text, rows).text == "Деталь 7 вал передаёт момент"
    label = merge_legend("3 Клапан\nЛегенда\n3. Клапан\n4. Втулка", [("3", "Клапан"), ("4", "Втулка")])
    assert label.text == "3 Клапан\nЛегенда" and label.legend_rows_unmerged == 0
    mixed = merge_legend("12 80\n12. Вал\n13. Втулка", [("12", "Вал"), ("13", "Втулка")])
    assert mixed.text == "12 80" and mixed.number_lines_merged == 0
    dropped = merge_legend("5\n1. Вал\n2. Втулка\n6 7", ROWS)
    assert dropped.text == "5\n\n6 7" and dropped.number_lines_merged == 0
    only = merge_legend("1\n2\n1. Вал\n2. Втулка\nСлед", ROWS)
    assert only.text == "След" and only.number_lines_merged == 2


def test_a_broken_legend_merges_the_block_with_more_rows_only():
    rows = [("1", "А"), ("2", "Б"), ("3", "В"), ("4", "Г"), ("6", "Е"), ("7", "Ж"), ("8", "З")]
    text = "\n".join(["Интро", "1. А", "2. Б", "3. В", "4. Г", "5. Д", "6. Е", "7. Ж", "8. З"])
    merged = merge_legend(text, rows)
    assert merged.text == "Интро\n\n5. Д\n6. Е\n7. Ж\n8. З" and merged.legend_rows_unmerged == 3
    assert merged.legend_lines_merged == 4


def test_no_block_removes_nothing_and_counts_every_row():
    text = "1. Вал\nнечто\n2. Втулка"
    merged = merge_legend(text, ROWS)
    assert merged.text == text and merged.legend_rows_unmerged == 2 and merged.number_lines_merged == 0


# ---- the whole conversion, with a reader that remembers the scan text ---------------------------------

def reader_factory(scan, describe, recorded):
    """A stand-in for `ModelRoles.page_reader` that keeps the contract: `unit`, string modes, both keywords."""
    def factory(self, digest, *, unit="page"):
        memory = {}

        def read(ordinal, png, mode, *, language=None, use_transcription=True):
            assert type(mode) is str and mode in ("scan", "mixed", "describe"), mode
            if mode == "describe":
                recorded.append({"ordinal": ordinal, "language": language, "scan": memory.get(ordinal),
                                 "use": use_transcription})
                return normalize_describe_answer(describe(ordinal) if callable(describe) else describe)
            result = scan(ordinal) if callable(scan) else scan
            if mode == "scan":
                memory[ordinal] = result["text"].strip()
            return result

        def transcription_digest(ordinal, use_transcription=True):
            own = memory.get(ordinal, "") if use_transcription is True else ""
            return hashlib.sha256(own.encode()).hexdigest() if own else ""

        read.default_language, read.transcription_digest = None, transcription_digest
        return read
    return factory


def scan_answer(text, claims=()):
    return {"text": text, "claims": list(claims), "credits": []}


@pytest.fixture
def convert(pictures, monkeypatch):
    raw = (pictures[0] / "still.png").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))

    def run(scan, describe, picture=raw):
        recorded = []
        monkeypatch.setattr(ModelRoles, "page_reader", reader_factory(scan, describe, recorded))
        lines = []
        converted = convert_picture(picture, hashlib.sha256(picture).hexdigest(), roles,
                                    lambda importance, block, **facts: lines.append((block, facts)))
        trace_support.check([trace_support.as_line(block, facts) for block, facts in lines], trace_support.SEEN)
        return converted, lines, recorded
    return run


def test_a_diagram_becomes_a_validated_flowchart_and_reverifies(convert, pictures):
    text = 'Приём заявок\nПроверка "A" <1>\nАрхив'
    described = answer("diagram", summary="Схема обработки.", nodes=[
        node("a", "Приём заявок"), node("b", 'Проверка "A" <1>', "Архив"), node("c", "Архив")],
        edges=[edge("a", "b", direction="both"), edge("b", "c")])
    result, lines, recorded = convert(scan_answer(text), described)
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert "### Visual content (picture 1)\n\nСхема обработки.\n\n```mermaid\nflowchart TD" in body
    assert '#quot;A#quot; #lt;1#gt;' in body
    validate_flowchart(body[body.index("```mermaid"):body.rindex("```") + 3])
    assert recorded == [{"ordinal": 1, "language": None, "scan": text, "use": True}]
    names = [block for block, _ in lines]
    assert names.index("PAGE_MODEL_ACCEPTED") < names.index("PICTURE_STRUCTURE_VALIDATED") < names.index("PICTURE_FINISHED")
    validated = dict(lines)["PICTURE_STRUCTURE_VALIDATED"]
    assert validated["kind"] == "diagram" and validated["nodes"] == 3 and validated["edges"] == 2
    accepted = [facts for block, facts in lines if block == "PAGE_MODEL_ACCEPTED" and facts["mode"] == "describe"]
    assert accepted[0]["kind"] == "diagram"
    assert result.pictures["structured"] == 1 and result.pictures["fallbacks"] == 0
    assert result.pictures["readings"][0] == {"picture": 1, "transcription": "accepted", "description": "accepted",
                                              "kind": "diagram", "fallback": "none"}
    entry = result.provenance["readings"]["1"]
    assert set(entry) == {"transcription", "description", "reason", "structure"} and entry["structure"] == described
    again = reverify_note((pictures[0] / "still.png").read_bytes(), hashlib.sha256(
        (pictures[0] / "still.png").read_bytes()).hexdigest(), result.markdown, result.provenance)
    assert again.markdown == result.markdown


def test_reverify_rejects_a_structure_whose_labels_do_not_occur(convert, pictures):
    raw = (pictures[0] / "still.png").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    result, _, _ = convert(scan_answer("Приём\nАрхив"),
                           answer("diagram", nodes=[node("a", "Приём"), node("b", "Архив")], edges=[edge("a", "b")]))
    provenance = {**result.provenance, "readings": {"1": {**result.provenance["readings"]["1"],
                                                         "transcription": "Приём\nДругое"}}}
    with pytest.raises(ValueError):
        reverify_note(raw, digest, result.markdown, provenance)
    forged = {**result.provenance["readings"]["1"], "description": result.provenance["readings"]["1"]["description"]
              .replace("Архив", "Архив2")}
    with pytest.raises(ValueError):
        reverify_note(raw, digest, result.markdown, {**result.provenance, "readings": {"1": forged}})


def test_fallbacks_are_visible_in_the_note_and_the_trace(convert):
    result, lines, _ = convert(scan_answer("Текст"), answer(
        "diagram", prose="Две коробки со стрелкой.", nodes=[node("a", "Нет"), node("b", "Нет2")], edges=[edge("a", "b")]))
    assert "Две коробки со стрелкой." in result.markdown and "mermaid" not in result.markdown
    fallback = dict(lines)["PICTURE_STRUCTURE_FALLBACK"]
    assert fallback == {"picture": 1, "kind": "diagram", "reason": "structure_too_small"}
    validated = dict(lines)["PICTURE_STRUCTURE_VALIDATED"]
    assert validated["fallback"] == "structure_too_small" and validated["dropped_nodes"] == 2 and validated["nodes"] == 0
    assert result.pictures["fallbacks"] == 1 and result.pictures["structured"] == 0


def test_abstention_and_invalid_answers_are_named_readings(convert):
    result, _, _ = convert(scan_answer("Текст"), answer("diagram", nodes=[node("a", "Нет"), node("b", "Нет2")],
                                                        edges=[edge("a", "b")]))
    assert result.pictures["readings"][0]["description"] == "model_abstained"
    result, _, _ = convert(scan_answer("Текст"), {"kind": "diagram"})
    assert result.pictures["readings"][0]["description"] == "model_answer_invalid"
    assert result.pictures["readings"][0]["kind"] == "none"


def test_kind_text_is_accepted_with_no_block_and_is_not_counted_as_described(convert):
    result, _, _ = convert(scan_answer("Текст письма"), answer("text"))
    reading = result.pictures["readings"][0]
    assert reading["description"] == "accepted" and reading["kind"] == "text"
    assert "Visual content" not in result.markdown and result.pictures["described"] == 0
    assert result.markdown.rstrip().endswith("Текст письма")
    result, _, _ = convert(lambda n: {"text": "", "claims": [], "credits": []}, answer("text", prose="Запасной текст."))
    assert result.pictures["readings"][0]["fallback"] == "structure_too_small"
    assert "Запасной текст." in result.markdown


def test_scene_is_prose_only(convert):
    result, _, _ = convert(lambda n: {"text": "", "claims": [], "credits": []},
                           answer("scene", summary="Дом.", prose="Дом с красной крышей и дерево."))
    assert result.pictures["readings"][0]["kind"] == "scene"
    assert "Дом с красной крышей и дерево." in result.markdown and "mermaid" not in result.markdown


def test_the_legend_appears_once_and_the_claim_on_its_line_is_dropped(convert):
    text = "1\n2\n3\n\nЛегенда\n1. Корпус\n2. Вал\n3. Втулка\n\nМасштаб 1:2"
    claims = [{"subject": "Деталь 2", "relation": "называется", "object": "Вал", "attribution": "Надпись",
               "quote": "2. Вал"},
              {"subject": "Масштаб", "relation": "равен", "object": "1:2", "attribution": "Надпись",
               "quote": "Масштаб 1:2"}]
    described = answer("callouts", summary="Детали.", callouts=[
        callout("1", "Корпус"), callout("2", "Вал"), callout("3", "Втулка", False), callout("9", "Нет")])
    result, lines, _ = convert(scan_answer(text, claims), described)
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert body.count("Корпус") == 1 and body.count("Вал") == 1
    assert "Легенда\n\nМасштаб 1:2" in body or "Легенда\nМасштаб 1:2" in body or "Легенда" in body
    assert "| 3 | Втулка | no |" in body and "| 1 | Корпус | yes |" in body
    validated = dict(lines)["PICTURE_STRUCTURE_VALIDATED"]
    assert validated["merge_dropped_claims"] == 1 and validated["number_lines_merged"] == 3
    assert validated["legend_lines_merged"] == 3 and validated["legend_rows_unmerged"] == 0
    assert validated["dropped_callouts"] == 1 and validated["callouts"] == 3
    stored = result.provenance["visual_evidence"]["1"]["transcription"]["claims"]
    assert [claim["quote"] for claim in stored] == ["Масштаб 1:2"]
    assert result.provenance["readings"]["1"]["transcription"] == text   # the whole transcription is kept


def test_the_same_reading_twice_in_one_session_is_reused(pictures, monkeypatch):
    raw = (pictures[0] / "still.png").read_bytes()
    recorded = []
    monkeypatch.setattr(ModelRoles, "page_reader", reader_factory(
        scan_answer("Вал\nВтулка"), answer("scene", prose="Описание."), recorded))
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))
    session = open_visual_session(roles, "0" * 64)
    picture = normalize_picture(raw, None, session=session)
    log = []
    trace = lambda importance, block, **facts: log.append((block, facts))
    read_visual("picture", 1, picture, "", session, trace, mode="scan")
    first = read_visual("picture", 1, picture, "", session, trace, mode="describe", transcription="Вал\nВтулка")
    again = session.reuse(raw, 1, "describe", 5, trace, transcription="Вал\nВтулка")
    assert again.reused and again.text == first.text and len(recorded) == 1 and session.requests == 2
    assert log[-1] == ("PAGE_MODEL_ACCEPTED", {"function": "read_picture", "picture": 5, "mode": "describe",
                                                "characters": len(first.text), "reused": 1, "kind": "scene"})
    assert session.reuse(raw, 1, "describe", 5, trace, transcription="другое") is None
    assert session.reuse(raw, 1, "describe", 5, trace, language="ru", transcription="Вал\nВтулка") is None


def test_the_session_makes_its_reader_once_for_pictures_and_reads_in_string_modes(pictures, monkeypatch):
    raw = (pictures[0] / "still.png").read_bytes()
    made, modes = [], []
    factory = reader_factory(scan_answer("Words"), answer("scene", prose="x"), [])

    def spy(self, digest, *, unit="page"):
        made.append(unit)
        read = factory(self, digest, unit=unit)

        def traced(ordinal, png, mode, **keywords):
            modes.append((mode, sorted(keywords)))
            return read(ordinal, png, mode, **keywords)
        traced.default_language, traced.transcription_digest = read.default_language, read.transcription_digest
        return traced
    monkeypatch.setattr(ModelRoles, "page_reader", spy)
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))
    result = convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles, lambda *a, **k: None)
    assert made == ["picture"] and result.pictures["requests"] == 2
    assert modes == [("scan", ["language", "use_transcription"]), ("describe", ["language", "use_transcription"])]


def test_a_filler_only_line_elsewhere_is_source_text():
    text = "Заголовок\n---\n1. Вал\n2. Втулка\n---\n*\nКонец\n- \n***"
    merged = merge_legend(text, ROWS)
    # the rule before the legend and the filler run right after it are removed; the lines far away stay
    assert merged.text == "Заголовок\n\nКонец\n- \n***"
    kept = merge_legend("Заголовок\n---\nтекст\n1. Вал\n2. Втулка", ROWS)
    assert kept.text == "Заголовок\n---\nтекст"
    assert merge_legend("A\n***\nB\n1. Вал\n2. Втулка\nC", ROWS).text == "A\n***\nB\n\nC"


def test_a_chart_unit_found_after_a_digit_is_kept():
    found = check_structure(answer("chart", summary="Выпуск.", chart={
        "unit": "т", "categories": ["Север", "Юг"],
        "series": [{"name": "План", "values": ["12", "7"]}]}), "Север 12т\nЮг 7т\nПлан")
    assert found.fallback == "none" and found.unit == "т" and found.series[0]["values"] == ["12", "7"]
    assert "| Category | План (т) |" in render_block(found)


LAYOUTS = ["1 — Вал\n2 — Втулка", "- 1. Вал\n- 2. Втулка", "| 1 | Вал |\n|---|---|\n| 2 | Втулка |",
           "1) Вал\n2) Втулка", "1: Вал\n\n2: Втулка"]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_whole_line_legend_leaves_one_blank_line_in_every_layout(layout):
    assert merge_legend(f"Начало\n{layout}\nКонец", ROWS).text == "Начало\n\nКонец"
    assert merge_legend(f"{layout}\nКонец", ROWS).text == "Конец"
    assert merge_legend(f"Начало\n{layout}", ROWS).text == "Начало"


def test_fallback_directly_precedes_validation_for_each_picture_of_a_multi_unit_source(pictures, monkeypatch):
    raw = (pictures[0] / "scan.tif").read_bytes()
    monkeypatch.setattr(ModelRoles, "page_reader", reader_factory(
        scan_answer("Текст"), answer("diagram", prose="Описание.", nodes=[node("a", "Нет"), node("b", "Нет2")],
                                     edges=[edge("a", "b")]), []))
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))
    lines = []
    convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles, lambda i, block, **f: lines.append((block, f)))
    names = [(block, facts.get("picture")) for block, facts in lines if block.startswith("PICTURE_STRUCTURE")]
    assert names == [("PICTURE_STRUCTURE_FALLBACK", 1), ("PICTURE_STRUCTURE_VALIDATED", 1),
                     ("PICTURE_STRUCTURE_FALLBACK", 2), ("PICTURE_STRUCTURE_VALIDATED", 2)]
    positions = [block for block, _ in lines]
    first = positions.index("PICTURE_STRUCTURE_FALLBACK")
    assert positions[first + 1] == "PICTURE_STRUCTURE_VALIDATED"


def test_the_test_only_mixed_option_keeps_the_mixed_request(pictures, monkeypatch):
    raw = (pictures[0] / "still.png").read_bytes()
    recorded = []
    monkeypatch.setattr(ModelRoles, "page_reader", reader_factory(scan_answer("Текст"), answer("scene", prose="x"), recorded))
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))
    result = convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles, lambda *a, **k: None, describe_mode="mixed")
    assert recorded == [] and result.pictures["readings"][0]["kind"] == "none"
