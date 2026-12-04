"""PPTX description at the durable Door with a controlled model transport."""

import json
import logging
import sqlite3
from contextlib import closing

import pytest

import pptx_fixtures as fixture
from compact_note_reader import read_note
from memory_os import door_steps, text_source_review, text_synthesis
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import OPENAI_BASE, ModelError, ModelRoles, Role
from memory_os.notes import split_note
from memory_os.pptx_reader import read_host_pptx
from memory_os.text_fragments import FRAGMENT_SCHEMA
from test_door import make_source
from test_door_models import describe_hold, running
from test_text_fragments import fragment

FIRST = "Cobalt trials measure delivery."
HIDDEN = "Topaz is the hidden reading."
NOTES = "Quartz repair is required."
PICTURE = "Amethyst appears in these pixels."
ROLE = Role("fictional.transport", OPENAI_BASE, "")


def deck(*, picture_only=False, table_value=""):
    made = fixture.DeckBuilder()
    made.standard_layouts()
    if not picture_only:
        made.slide(fixture.title(2, "Delivery review") + fixture.shape(3, "Box", [fixture.paragraph(FIRST)]))
        made.slide(fixture.shape(2, "Box", [fixture.paragraph(HIDDEN)]), show="false",
                   notes=[fixture.paragraph(NOTES)])
    made.part("ppt/media/image1.png", fixture.digits_png("4017"))
    made.slide(fixture.table([[fixture.cell(table_value), fixture.cell("")]]) + fixture.picture(3, "rIdImg"),
               relationships=[("rIdImg", f"{fixture.REL}/image", "../media/image1.png", False)])
    return made.build()


class Transport:
    def __init__(self, monkeypatch):
        self.text = []
        self.pictures = []
        self.on_dispatch = lambda: None
        self.reason = None
        monkeypatch.setattr(Role, "ask", lambda _, system, user, schema, timeout, **__: self.ask(user, schema))

    def ask(self, user, schema):
        if isinstance(user, list):
            self.pictures.append(user)
            return {"text": PICTURE, "claims": [], "credits": []}
        self.text.append(user)
        self.on_dispatch()
        if self.reason:
            raise ModelError(self.reason)
        if schema is TYPE_SCHEMA:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "other"}
        if schema is FRAGMENT_SCHEMA:
            source = "".join(json.loads(line)["text"] for line in user.splitlines())
            quotes = [quote for quote in (FIRST, HIDDEN, NOTES, "4017") if quote in source]
            return {"fragments": [fragment(1, title="Delivery review", summary="Fictional delivery review.",
                                            passages=[{"quote": quote} for quote in quotes])]}
        if schema is text_source_review.SCHEMA:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        assert schema is text_synthesis.FINAL_SCHEMA
        rows = [json.loads(line) for line in user.splitlines()]
        ids = [quote for row in rows for quote in row["quotes"]]
        return {
            "doc_type": "other", "topic": "Delivery review", "summary": "Fictional delivery review.",
            "tags": [], "people": [], "organizations": [], "places": [],
            "chapters": [{"title": "Delivery review", "summary": "Fictional delivery review.",
                          "fragment_ids": list(dict.fromkeys(ident.split(":")[0] for ident in ids)),
                          "evidence": ids, "concepts": []}],
            "synthesis": {"overview": [{"statement": "Fictional delivery review.", "evidence": ids}], "outcomes": []},
        }


@pytest.fixture
def setup(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, "PathMarker.pptx", deck())
    return instance, source, digest, Transport(monkeypatch)


def place(door, source, digest, wait=10):
    return door.submit(str(source), wait, "submit", format="pptx", expected_sha256=digest)


def stored(instance, digest):
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        note, provenance = db.execute(
            "SELECT note, provenance FROM items WHERE sha256 = ?", (digest,),
        ).fetchone()
        return json.loads(note), json.loads(provenance)


@pytest.mark.parametrize("restricted", [False, True])
def test_only_authorized_native_deck_material_can_leave_or_supply_evidence(setup, restricted):
    instance, source, digest, transport = setup
    roles = ModelRoles(ROLE, ROLE, digest, frozenset({2, 3}), ROLE.name) if restricted else ModelRoles(ROLE, ROLE)
    hold, hooks = describe_hold()
    with running(instance, roles, hooks) as door:
        place(door, source, digest, wait=0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
        assert PICTURE in base["markdown"] and "**Speaker notes**" in base["markdown"]
        hold.released.set()
        final = door.get(digest, 10, "complete")
        assert final["stages"]["describe"]["state"] == "done", final["stages"]
        assert len(transport.pictures) == 1 and len(transport.text) >= 2
        for withheld in (PICTURE, "**Speaker notes**", "PathMarker", "mdfy-pptx-", "## Slide", "| --- |"):
            assert all(withheld not in request for request in transport.text)
        assert all(marker in transport.text[0] for marker in (HIDDEN, NOTES))
        assert (FIRST in transport.text[0]) != restricted
        note, provenance = stored(instance, digest)
        assert note == final["note"]
        decoded = read_note(note["markdown"])
        base_body = split_note(base["markdown"])[1].encode()
        assert decoded["source"] == base_body and provenance["note_sha256"] == base["sha256"]
        eligible = b"\n".join(base_body[start:end] for start, end in decoded["eligible_runs"]).decode()
        assert all(marker not in eligible for marker in (PICTURE, "**Speaker notes**", "## Slide", "| --- |"))
        assert all(marker in eligible for marker in (HIDDEN, NOTES)) and (FIRST in eligible) != restricted
        assert {row["text"] for row in decoded["spans"].values()} >= {HIDDEN, NOTES}
        again = door.again(digest, 10, "explicit")
        assert again["final"] and again["stages"]["describe"]["state"] == "done"
        assert stored(instance, digest)[1]["epoch"] == again["epoch"] > provenance["epoch"]


@pytest.mark.parametrize("mode, reason, calls", [
    ("wrong_epoch", "pptx_note_invalid", 0),
    ("spans", "pptx_note_invalid", 0),
    ("unread_type", "pptx_note_invalid", 0),
    ("before", "source_changed", 0),
    ("during", "source_changed", 1),
    ("publish", "source_changed", None),
    ("unreachable", "model_unreachable", 2),
    ("disabled", "model_not_configured", 0),
    ("no_slides", "source_not_authorized", 0),
])
def test_refusals_preserve_the_exact_base_note(setup, monkeypatch, caplog, mode, reason, calls):
    instance, source, digest, transport = setup
    caplog.set_level(logging.INFO)
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(), hooks) as door:
        place(door, source, digest, wait=0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
    if mode in {"wrong_epoch", "spans", "unread_type"}:
        _, provenance = stored(instance, digest)
        if mode == "wrong_epoch":
            provenance["epoch"] = 19
        elif mode == "spans":
            provenance["spans"][0]["end_byte"] -= 1
        else:
            assert provenance["unread"] == {"1": "model_not_configured"}
            provenance["unread"]["1"] = {"reason": "model_not_configured"}
        with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
            db.execute("UPDATE items SET provenance = ? WHERE sha256 = ?", (json.dumps(provenance), digest))
    if mode == "before":
        source.write_bytes(b"new source")
    if mode == "during":
        transport.on_dispatch = lambda: source.write_bytes(b"new source")
    if mode == "publish":
        describe = door_steps.describe

        def replace_after_description(*args):
            description = describe(*args)
            assert description.outcome == "done"
            source.write_bytes(b"new source")
            return description

        monkeypatch.setattr(door_steps, "describe", replace_after_description)
    if mode == "unreachable":
        transport.reason = reason
    roles = ModelRoles(text_role=ROLE)
    if mode == "disabled":
        roles = ModelRoles()
    if mode == "no_slides":
        roles = ModelRoles(text_role=ROLE, allowed_digest=digest, allowed_model=ROLE.name)
    with running(instance, roles) as door:
        final = door.get(digest, 10, "complete")
        assert final["final"] and final["stages"]["convert"]["state"] == "done"
        assert final["stages"]["describe"]["reason"] == reason, final["stages"]
        assert final["note"] == base == stored(instance, digest)[0]
        writes = [event for event in door.changes(0, 200, digest, "feed")["items"] if event["change"] == "note_written"]
        assert len(writes) == 1 and writes[0]["note_sha256"] == base["sha256"]
    if calls is not None:
        assert len(transport.text) == calls
    else:
        assert len(transport.text) > 1
        assert any("[PUBLICATION_REFUSED]" in line and "reason=source_changed" in line for line in caplog.messages)


def test_pending_epoch_zero_conversion_is_reverified_at_a_later_epoch(setup):
    instance, source, digest, transport = setup
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(), hooks) as door:
        place(door, source, digest, wait=0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        db.execute("UPDATE items SET epoch = 5 WHERE sha256 = ?", (digest,))
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        final = door.get(digest, 10, "complete")
        assert final["final"] and final["epoch"] == 5 and final["reason"] == "described"
        assert transport.text and read_note(final["note"]["markdown"])["source"] == split_note(base["markdown"])[1].encode()


@pytest.mark.parametrize(("picture_only", "table_value"), [(True, ""), (False, ""), (False, "4017")])
def test_picture_and_empty_table_are_not_native_text_but_a_table_value_is(setup, picture_only, table_value):
    instance, source, _, transport = setup
    source, digest = make_source(source.parent, source.name, deck(picture_only=picture_only, table_value=table_value))
    allowed = frozenset({1 if picture_only else 3})
    roles = ModelRoles(ROLE, ROLE, digest, allowed, ROLE.name)
    with running(instance, roles) as door:
        final = place(door, source, digest)
        assert final["final"] and final["stages"]["convert"]["state"] == "done"
        assert PICTURE in final["note"]["markdown"]
        if not table_value:
            assert final["reason"] == "no_eligible_text" and transport.text == []
        else:
            assert final["reason"] == "described" and "4017" in transport.text[0]
        assert len(transport.pictures) == 1


def test_generated_chart_labels_stay_local_but_native_chart_data_remains(tmp_path, monkeypatch):
    transport = Transport(monkeypatch)
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, "Chart.pptx", fixture.main_deck())
    transport.reason = "model_unreachable"
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        final = place(door, source, digest)
        assert final["reason"] == "model_unreachable"
    assert "**Chart 1**" in final["note"]["markdown"]
    assert "**Chart 1**" not in transport.text[0]
    assert "North pier | 14 | 22" in transport.text[0]
    standalone = read_host_pptx(source, digest, roles=ModelRoles())
    assert standalone.markdown == final["note"]["markdown"]


@pytest.mark.parametrize("authored", ["", "title", "series", "category", "value"])
def test_empty_chart_layout_is_local_and_authored_chart_material_is_eligible(tmp_path, monkeypatch, authored):
    transport = Transport(monkeypatch)
    instance = tmp_path / "instance"
    instance.mkdir()
    point = "<c:v>4017</c:v>" if authored == "value" else "<c:v/>"
    series_name = f"<c:tx><c:v>{FIRST}</c:v></c:tx>" if authored == "series" else ""
    series = (f'<c:ser>{series_name}<c:val><c:numLit><c:ptCount val="1"/><c:pt idx="0">{point}'
              '</c:pt></c:numLit></c:val></c:ser>')
    chart = fixture.column_chart(series, {0: FIRST} if authored == "category" else None)
    if authored == "title":
        chart = chart.replace(b"<c:chart>", b"<c:chart>" + fixture._title(FIRST).encode(), 1)
    made = fixture.DeckBuilder()
    made.standard_layouts()
    made.part("ppt/charts/chart1.xml", chart, fixture.CHART_TYPE)
    made.slide(fixture.graphic(10, fixture.URI_CHART, f'<c:chart xmlns:c="{fixture.NS_C}" r:id="rIdChart"/>'),
               relationships=[("rIdChart", f"{fixture.REL}/chart", "../charts/chart1.xml", False)])
    source, digest = make_source(tmp_path, "Chart.pptx", made.build())
    standalone = read_host_pptx(source, digest, roles=ModelRoles())
    assert "**Chart 1** · column" in standalone.markdown and "| Series |" in standalone.markdown
    roles = ModelRoles(text_role=ROLE, allowed_digest=digest, allowed_pages=frozenset({1}), allowed_model=ROLE.name)
    with running(instance, roles) as door:
        final = place(door, source, digest)
    if not authored:
        assert final["reason"] == "no_eligible_text" and not transport.text
        assert final["note"]["markdown"] == standalone.markdown
        return
    assert final["reason"] == "described" and transport.text
    assert ("4017" if authored == "value" else FIRST) in transport.text[0]
    decoded = read_note(final["note"]["markdown"])
    body = decoded["source"]
    assert body == split_note(standalone.markdown)[1].encode()
    if authored == "title":
        assert "Series 1" not in transport.text[0]
        assert [body[start:end].decode() for start, end in decoded["eligible_runs"]] == [FIRST]
