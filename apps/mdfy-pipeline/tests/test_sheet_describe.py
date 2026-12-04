"""Ground XLSX and CSV guides in addressed rows through the durable Door."""

import hashlib
import json
import logging
import sqlite3
from contextlib import closing

import pytest
import sheet_fixtures as fixture
from compact_note_reader import read_note
from memory_os import door_steps, sheet_reader, text_source_review, text_synthesis
from memory_os.converters import csv_table, sheet_render
from memory_os.description import TYPE_SCHEMA
from memory_os.facts import READ_ORDER
from memory_os.model_roles import OPENAI_BASE, ModelError, ModelRoles, Role
from memory_os.notes import split_note
from memory_os.text_fragments import FRAGMENT_SCHEMA
from test_door import make_source
from test_door_models import describe_hold, running
from test_sheet_pictures import PLACED_SCAN, SCAN_CODE, SCAN_SHEET, SCAN_TEXT, scan_workbook
from test_text_fragments import fragment


ASSESSMENT = "QF-17 is below the release minimum."
INSPECTION_ROLE = "Units passed inspection"
MINIMUM_ROLE = "Minimum units required for release"
OBSERVED_ROW = "| 3 | QF-17 | 42 | units |"
MINIMUM_ROW = f"| 3 | QF-17 | 50 | units | {ASSESSMENT} |"
OBSERVED_CSV = "| 2 | Observation | QF-17 | 42 | units | Counted at<br>receiving |"
MINIMUM_CSV = f"| 3 | Requirement | QF-17 | 50 | units | Minimum for release. {ASSESSMENT} |"
CSV = (
    "Kind,Lot,Value,Unit,Note\n"
    'Observation,QF-17,42,units,"Counted at\nreceiving"\n'
    f"Requirement,QF-17,50,units,Minimum for release. {ASSESSMENT}\n"
    "Context,QF-27,61,units,Sentinel record four\n"
)
SHIPMENT_QUOTES = (INSPECTION_ROLE, MINIMUM_ROLE, OBSERVED_ROW, MINIMUM_ROW, OBSERVED_CSV, MINIMUM_CSV)
PICTURE = "Amethyst came from the pixels."
ROLE = Role("fictional.transport", OPENAI_BASE, "")


def workbook():
    book = fixture.Book()
    book.core(title="HeaderMetadataSentinel")
    book.sheet("Inspections", fixture.sheet_xml([
        fixture.row(1, fixture.c("A1", inline="Lot"), fixture.c("B1", inline=INSPECTION_ROLE),
                    fixture.c("C1", inline="Unit")),
        fixture.row(3, fixture.c("A3", inline="QF-17"), fixture.c("B3", 42), fixture.c("C3", inline="units")),
    ], after="<headerFooter><oddHeader>PrintHeaderSentinel</oddHeader></headerFooter>"))
    book.sheet("Release rules", fixture.sheet_xml([
        fixture.row(1, fixture.c("A1", inline="Lot"), fixture.c("B1", inline=MINIMUM_ROLE),
                    fixture.c("C1", inline="Unit"), fixture.c("D1", inline="Release assessment")),
        fixture.row(3, fixture.c("A3", inline="QF-17"), fixture.c("B3", 50),
                    fixture.c("C3", inline="units"), fixture.c("D3", inline=ASSESSMENT)),
    ]))
    return book.build()


class Transport:
    def __init__(self, monkeypatch):
        self.text = []
        self.visual = []
        self.picture_answer = lambda _: PICTURE
        self.extra = ()
        self.failure = None
        self.on_dispatch = lambda: None
        self.use_review_rows = False
        self.review_replacements = 0
        monkeypatch.setattr(Role, "ask", self.ask)

    def ask(self, system, user, schema, timeout, **_):
        if isinstance(user, list):
            self.visual.append(user)
            return {"text": self.picture_answer(user), "claims": [], "credits": []}
        self.text.append(user)
        self.on_dispatch()
        if self.failure:
            raise ModelError(self.failure)
        rows = [json.loads(line) for line in user.splitlines()]
        assert "assessment only when the source explicitly states it" in system
        if schema is TYPE_SCHEMA:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "other"}
        if schema is FRAGMENT_SCHEMA:
            native = "".join(row["text"] for row in rows)
            passages = [{"quote": quote} for quote in (*SHIPMENT_QUOTES, *self.extra) if quote in native]
            assert passages
            facts = {name: [] for name in READ_ORDER}
            for amount, quotes in (("42", (OBSERVED_ROW, OBSERVED_CSV)), ("50", (MINIMUM_ROW, MINIMUM_CSV))):
                quote = next((quote for quote in quotes if quote in native), None)
                if quote:
                    statement = {
                        OBSERVED_ROW: "QF-17 passed inspection for 42 units.",
                        MINIMUM_ROW: "The release minimum for QF-17 is 50 units.",
                        OBSERVED_CSV: "QF-17 was observed at receiving with 42 units.",
                        MINIMUM_CSV: "The release minimum for QF-17 is 50 units.",
                    }[quote]
                    facts["quantity"].append({"statement": statement, "quote": quote, "amount": amount})
            return {"fragments": [fragment(1, title="Shipment entries", summary="Shipment entries as recorded.",
                                            passages=passages)], "facts": facts}
        if schema is text_source_review.SCHEMA:
            result = {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
            if self.use_review_rows:
                result.update(self.review_at_row(rows))
            return result
        assert schema is text_synthesis.FINAL_SCHEMA
        quotes = {ref: quote for row in rows for ref, quote in row["quotes"].items()}
        facts = [fact["id"] for row in rows for fact in row.get("facts", ())]
        observation = [ref for ref, quote in quotes.items() if
                       any(marker in quote for marker in (INSPECTION_ROLE, OBSERVED_ROW, OBSERVED_CSV))]
        requirement = [ref for ref, quote in quotes.items() if
                       any(marker in quote for marker in (MINIMUM_ROLE, MINIMUM_ROW, MINIMUM_CSV))]
        overview = []

        def statement(text, evidence):
            overview.append({"statement": text, "evidence": evidence})

        if observation:
            location = "passed inspection" if INSPECTION_ROLE in " ".join(quotes.values()) else "were counted at receiving"
            statement(f"For lot QF-17, 42 units {location}.", observation)
        if requirement:
            statement("The release minimum for lot QF-17 is 50 units.", requirement)
        if observation and requirement:
            assert any(ASSESSMENT in quote for quote in quotes.values())
            statement(f"QF-17 has 42 units against a release minimum of 50. {ASSESSMENT}", observation + requirement)
        if not overview:
            statement("The spreadsheet records entries.", list(quotes))
        summary = " ".join(entry["statement"] for entry in overview)
        return {
            "doc_type": "other", "topic": "Shipment entries", "summary": summary,
            "tags": [], "people": [], "organizations": [], "places": [],
            "chapters": [{"title": "Shipment entries", "summary": summary,
                          "fragment_ids": list(dict.fromkeys(ref.split(":")[0] for ref in quotes)),
                          "evidence": list(quotes), "concepts": [], "facts": facts}],
            "synthesis": {"overview": overview, "outcomes": []},
        }

    def review_at_row(self, rows):
        def evidence(markers):
            return [{"row": next(row["id"] for row in rows[:-1] if marker in row["text"]), "quote": "@row"}
                    for marker in markers]

        def replace(item, fields):
            self.review_replacements += 1
            return {"id": item["id"], "edit": "replace", "row": fields}

        is_workbook = any(INSPECTION_ROLE in row["text"] for row in rows[:-1])
        observed = (INSPECTION_ROLE, OBSERVED_ROW) if is_workbook else (OBSERVED_CSV,)
        required = (MINIMUM_ROLE, MINIMUM_ROW) if is_workbook else (MINIMUM_CSV,)
        guide = rows[-1]
        return {
            "overview": [
                replace(entry, {"statement": entry["statement"], "evidence": evidence(markers)})
                for entry, markers in zip(guide["overview"], (observed, required, observed + required), strict=True)
            ],
            "chapters": [
                replace(entry, {"title": entry["title"], "summary": entry["summary"], "concepts": [],
                                "evidence": evidence(observed + required)})
                for entry in guide["chapters"]
            ],
        }


def setup(tmp_path, kind, data=None):
    instance = tmp_path / "instance"
    instance.mkdir()
    if data is None:
        data = workbook() if kind == "xlsx" else CSV.encode()
    source, digest = make_source(tmp_path, "PathMarker.blob", data)
    return instance, source, digest


def submit(door, path, digest, kind, wait=10):
    return door.submit(str(path), wait, "submit", format=kind, expected_sha256=digest)


def stored(instance, digest):
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        note, provenance = db.execute(
            "SELECT note, provenance FROM items WHERE sha256 = ?", (digest,),
        ).fetchone()
        return json.loads(note), json.loads(provenance)


def restricted(digest, pages=None, **changes):
    env = {
        "OPENAI_API_KEY": "synthetic-placeholder-never-sent",
        "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1",
        "MEMORY_OS_ALLOWED_SHA256": digest,
        "MEMORY_OS_ALLOWED_MODEL": ROLE.name,
        "MEMORY_OS_TEXT_MODEL": ROLE.name,
        "MEMORY_OS_TEXT_ENDPOINT": OPENAI_BASE,
        **changes,
    }
    if pages is not None:
        env["MEMORY_OS_ALLOWED_PAGES"] = pages
    return ModelRoles.from_env(env)


def check_evidence(decoded, entry, field, markers):
    spans = [decoded["spans"][identifier] for identifier in entry["evidence"][field]]
    assert len(spans) == len(markers) and all("\n" not in span["text"] for span in spans)
    for span, marker in zip(spans, markers, strict=True):
        assert marker in span["text"]
        offset = decoded["fragments"][span["fragment"] - 1]["start"]
        lo, hi = offset + span["start"], offset + span["end"]
        assert any(start <= lo < hi <= end for start, end in decoded["eligible_runs"])
        assert decoded["source"][lo:hi].decode() == span["text"]


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_guide_binds_the_separate_roles_amounts_and_authored_assessment(tmp_path, monkeypatch, caplog, kind):
    caplog.set_level(logging.INFO)
    instance, path, digest = setup(tmp_path, kind)
    transport = Transport(monkeypatch)
    transport.use_review_rows = True
    standalone = sheet_reader.convert(kind, path, digest, roles=ModelRoles())
    roles = restricted(digest) if kind == "csv" else ModelRoles(text_role=ROLE)
    with running(instance, roles) as door:
        final = submit(door, path, digest, kind)
        assert final["final"] and final["stages"]["convert"]["state"] == "done"
        assert final["stages"]["describe"]["state"] == "done", final["stages"]
        note, provenance = stored(instance, digest)
        assert note == final["note"]
        reprocessed = door.again(digest, 10, "reprocess")
        assert reprocessed["reason"] == "described"
        assert stored(instance, digest)[1]["epoch"] == reprocessed["epoch"] > provenance["epoch"]
    base_header, body = split_note(standalone.markdown)
    decoded = read_note(note["markdown"])
    assert decoded["source"] == body.encode()
    assert decoded["eligible_runs"] == [[span["start_byte"], span["end_byte"]]
                                        for span in standalone.spans if span["eligible"]]
    assert all(decoded["header"][key] == value for key, value in base_header.items())
    assert decoded["markdown_sha256"] == note["sha256"]
    assert provenance["note_sha256"] == hashlib.sha256(standalone.markdown.encode()).hexdigest()
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    observed = (INSPECTION_ROLE, OBSERVED_ROW) if kind == "xlsx" else (OBSERVED_CSV,)
    required = (MINIMUM_ROLE, MINIMUM_ROW) if kind == "xlsx" else (MINIMUM_CSV,)
    guide = {row["id"]: row for row in decoded["guide"]}
    assert ("passed inspection" if kind == "xlsx" else "counted at receiving") in guide["b1"]["fields"]["statement"]
    assert ASSESSMENT in guide["b3"]["fields"]["statement"]
    for identifier, field, markers in (
        ("b1", "statement", observed),
        ("b2", "statement", required),
        ("b3", "statement", observed + required),
        ("t1", "description", observed + required),
    ):
        check_evidence(decoded, guide[identifier], field, markers)
    verdict_refs = guide["b3"]["evidence"]["statement"]
    assert any(ASSESSMENT in decoded["spans"][ref]["text"] for ref in verdict_refs)
    quantities = [entry for entry in decoded["guide"] if entry["kind"] == "quantity"]
    if kind == "xlsx":
        assert not quantities
        assert any("[SHEET_FACTS_WITHHELD]" in line and "count=2" in line for line in caplog.messages)
    if kind == "csv":
        assert [entry["fields"]["amount"] for entry in quantities] == ["42", "50"]
        for quantity, markers in zip(quantities, (observed, required), strict=True):
            check_evidence(decoded, quantity, "amount", (markers[-1],))
        assert OBSERVED_CSV in body and "| 4 | Context | QF-27 | 61 | units | Sentinel record four |" in body
    assert transport.review_replacements == 8
    assert not transport.visual
    for marker in ("PathMarker", "HeaderMetadataSentinel", "PrintHeaderSentinel", f"mdfy-{kind}-"):
        assert all(marker not in user for user in transport.text)
    for event in (f"{kind.upper()}_REVERIFIED", "PROVENANCE_VERIFIED", "SECTION_MODEL_REQUEST", "TEXT_NOTE_PACKAGED"):
        assert any(f"[{event}]" in line for line in caplog.messages)


@pytest.mark.parametrize(("kind", "pages", "wrong_digest", "reason"), [
    ("xlsx", "1", False, "described"),
    ("xlsx", "3", False, "no_eligible_text"),
    ("xlsx", None, False, "source_not_authorized"),
    ("xlsx", "1", True, "source_not_authorized"),
    ("csv", "1", False, "source_not_authorized"),
    ("csv", None, True, "source_not_authorized"),
])
def test_restricted_spreadsheet_egress(tmp_path, monkeypatch, kind, pages, wrong_digest, reason):
    instance, path, digest = setup(tmp_path, kind)
    transport = Transport(monkeypatch)
    roles = restricted("f" * 64 if wrong_digest else digest, pages)
    with running(instance, roles) as door:
        final = submit(door, path, digest, kind)
    assert final["reason"] == reason, final["stages"]
    assert final["stages"]["convert"]["state"] == "done"
    if reason != "described":
        assert transport.text == []
        return
    for marker in (MINIMUM_ROLE, ASSESSMENT, "Release rules", "| 50 |"):
        assert all(marker not in user for user in transport.text)
    decoded = read_note(final["note"]["markdown"])
    body = decoded["source"]
    assert MINIMUM_ROW.encode() in body
    eligible = b"\n".join(body[start:end] for start, end in decoded["eligible_runs"]).decode()
    assert INSPECTION_ROLE in eligible and OBSERVED_ROW in eligible and MINIMUM_ROLE not in eligible
    for row in decoded["guide"]:
        assert all(ASSESSMENT not in str(value) and "50" not in str(value) for value in row["fields"].values())


@pytest.mark.parametrize("changes", [
    {"MEMORY_OS_ALLOWED_PAGES": ""},
    {"MEMORY_OS_TEXT_MODEL": "different-model"},
    {"MEMORY_OS_TEXT_ENDPOINT": "https://models.example.com/v1"},
])
def test_restricted_configuration_refuses_an_empty_list_or_different_recipient(changes):
    with pytest.raises(ModelError, match="^invalid_model_config$"):
        restricted("a" * 64, **changes)


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
@pytest.mark.parametrize(("mode", "calls"), [
    ("epoch", 0), ("spans", 0), ("before", 0), ("during", 1),
    ("publish", 4), ("unreachable", 2), ("disabled", 0),  # publish: discovery, type, final and review (SPEC-071)
])
def test_description_refusals_leave_the_base_intact(tmp_path, monkeypatch, caplog, kind, mode, calls):
    caplog.set_level(logging.INFO)
    instance, path, digest = setup(tmp_path, kind)
    transport = Transport(monkeypatch)
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(), hooks) as door:
        submit(door, path, digest, kind, 0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
    if mode in {"epoch", "spans"}:
        _, provenance = stored(instance, digest)
        if mode == "epoch":
            provenance["epoch"] = 19
        else:
            provenance["spans"][0]["end_byte"] -= 1
        with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
            db.execute("UPDATE items SET provenance = ? WHERE sha256 = ?", (json.dumps(provenance), digest))
    if mode == "before":
        path.write_bytes(b"replacement")
    if mode == "during":
        transport.on_dispatch = lambda: path.write_bytes(b"replacement")
    if mode == "publish":
        describe = door_steps.describe

        def replaced_before_commit(*args):
            result = describe(*args)
            assert result.outcome == "done"
            path.write_bytes(b"replacement")
            return result

        monkeypatch.setattr(door_steps, "describe", replaced_before_commit)
    if mode == "unreachable":
        transport.failure = "model_unreachable"
    reasons = {"epoch": f"{kind}_note_invalid", "spans": f"{kind}_note_invalid",
               "unreachable": "model_unreachable", "disabled": "model_not_configured"}
    roles = ModelRoles() if mode == "disabled" else ModelRoles(text_role=ROLE)
    with running(instance, roles) as door:
        result = door.get(digest, 10, "complete")
        assert result["final"] and result["stages"]["convert"]["state"] == "done"
        assert result["reason"] == reasons.get(mode, "source_changed"), result["stages"]
        assert result["note"] == base == stored(instance, digest)[0]
        writes = [event for event in door.changes(0, 200, digest, "feed")["items"] if event["change"] == "note_written"]
        assert len(writes) == 1 and writes[0]["note_sha256"] == base["sha256"]
    assert len(transport.text) == calls
    event = "PUBLICATION_REFUSED" if mode == "publish" else "DESCRIPTION_SKIPPED" if mode == "disabled" else "DESCRIPTION_FAILED"
    assert any(f"[{event}]" in line and f"reason={result['reason']}" in line for line in caplog.messages)


def test_existing_authorized_empty_sheet_heading_can_ground_a_guide(tmp_path, monkeypatch):
    book = fixture.Book()
    book.sheet("Empty", fixture.sheet_xml([]))
    book.sheet("Unlisted", fixture.sheet_xml([fixture.row(1, fixture.c("A1", inline="Unlisted content"))]))
    instance, path, digest = setup(tmp_path, "xlsx", book.build())
    transport = Transport(monkeypatch)
    transport.extra = ("## Sheet 1 · Empty",)
    with running(instance, restricted(digest, "1")) as door:
        result = submit(door, path, digest, "xlsx")
    assert result["reason"] == "described", result["stages"]
    decoded = read_note(result["note"]["markdown"])
    assert [decoded["source"][start:end].decode() for start, end in decoded["eligible_runs"]] == ["## Sheet 1 · Empty"]
    assert all("mdfy-xlsx-" not in request and "Unlisted" not in request for request in transport.text)


@pytest.mark.parametrize(("pages", "included", "withheld"), [
    ("1", ("North | 14 | 22", "Counts from the north gauge only."), ("HIDDENSENTINEL", "VERYSENTINEL", "Sheet chart")),
    ("2,3", ("HIDDENSENTINEL", "VERYSENTINEL"), ("North | 14 | 22", "Counts from the north gauge only.", "Sheet chart")),
])
def test_native_chart_and_hidden_sheet_text_follow_their_sheet_scope(tmp_path, monkeypatch, pages, included, withheld):
    instance, path, digest = setup(tmp_path, "xlsx", fixture.main_workbook())
    transport = Transport(monkeypatch)
    transport.extra = included
    with running(instance, restricted(digest, pages)) as door:
        result = submit(door, path, digest, "xlsx")
    assert result["reason"] == "described", result["stages"]
    joined = "\n".join(transport.text)
    for value in included:
        assert value in transport.text[0]
        assert value in result["note"]["markdown"]
    for value in (*withheld, "PathMarker", "SECRETHEADER", "SECRETCOMMENT", "FALLBACKTEXT"):
        assert value not in joined
    decoded = read_note(result["note"]["markdown"])
    eligible = b"\n".join(decoded["source"][start:end] for start, end in decoded["eligible_runs"]).decode()
    assert all(value in eligible for value in included)
    assert all(value not in eligible for value in withheld)


def test_large_csv_profile_can_leave_but_middle_kept_record_stays_local(tmp_path, monkeypatch):
    lines = ["Name,Description"]
    for index in range(1000):
        # The converter profiles short distinct values. Keep this sentinel inside
        # a long cell so its only appearance is the authored kept row.
        prefix = "KeptRowSentinel" if index == 500 else ""
        lines.append(f"Group,{prefix}{'x' * 245}{index}")
    data = ("\n".join(lines) + "\n").encode()
    instance, path, digest = setup(tmp_path, "csv", data)
    transport = Transport(monkeypatch)
    transport.extra = ("1001 rows with values", "| 1 | Name | Description |")
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        result = submit(door, path, digest, "csv")
    assert result["reason"] == "described", result["stages"]
    decoded = read_note(result["note"]["markdown"])
    assert decoded["header"]["csv_census"]["large_sheets"] == 1
    assert b"KeptRowSentinel" in decoded["source"]
    assert "**Shape**" in transport.text[0]
    assert any("1001 rows with values" in span["text"] for span in decoded["spans"].values())
    assert all("KeptRowSentinel" not in request and "Kept, not sent" not in request for request in transport.text)
    assert all(b"KeptRowSentinel" not in decoded["source"][start:end] for start, end in decoded["eligible_runs"])


def test_uncut_workbook_table_over_shared_window_limit_keeps_the_base(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    book = fixture.Book()
    addresses = [f"{sheet_render.letters(column)}1" for column in range(1, 65)]
    links = "".join(f'<hyperlink ref="{address}" r:id="rId{address}"/>' for address in addresses)
    relations = [(f"rId{address}", f"{fixture.REL}/hyperlink",
                  f"https://example.invalid/{address}/{'x' * 1100}", True) for address in addresses]
    book.sheet("Linked cells", fixture.sheet_xml([
        fixture.row(1, *(fixture.c(address, inline=address) for address in addresses)),
    ], after=f"<hyperlinks>{links}</hyperlinks>"), rels=relations)
    instance, path, digest = setup(tmp_path, "xlsx", book.build())
    transport = Transport(monkeypatch)
    standalone = sheet_reader.convert("xlsx", path, digest, roles=ModelRoles())
    assert standalone.outcome == "done", standalone.reason
    assert max(map(len, split_note(standalone.markdown)[1].splitlines())) > 60_000
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        result = submit(door, path, digest, "xlsx")
    assert result["stages"]["convert"]["state"] == "done"
    assert result["stages"]["describe"]["reason"] == "section_map_limit"
    assert result["note"]["markdown"] == standalone.markdown
    assert transport.text == []
    assert any("[SECTION_WINDOW_UNCUT]" in line and "block_type=table" in line for line in caplog.messages)


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_later_epoch_reverifies_legacy_scan_or_csv_without_another_picture_request(tmp_path, monkeypatch, kind):
    data = scan_workbook() if kind == "xlsx" else b"\xff\xfe" + CSV.replace(",", "\t").encode("utf-16-le")
    instance, path, digest = setup(tmp_path, kind, data)
    transport = Transport(monkeypatch)
    transport.extra = (f"## Sheet 1 · {SCAN_SHEET}",)
    transport.picture_answer = lambda user: SCAN_TEXT if user[0]["text"].startswith("Faithfully transcribe") else ""
    page_role = ROLE if kind == "xlsx" else None
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(page_role=page_role), hooks) as door:
        submit(door, path, digest, kind, 0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
    if kind == "xlsx":
        assert len(transport.visual) == 2 and PLACED_SCAN in base["markdown"]
    else:
        assert base["header"]["source_encoding"] == "utf-16-le"
        assert base["header"]["csv_dialect"]["delimiter"] == "tab"
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        db.execute("UPDATE items SET epoch = 5 WHERE sha256 = ?", (digest,))
    with running(instance, ModelRoles(page_role=page_role, text_role=ROLE)) as door:
        final = door.get(digest, 10, "complete")
    assert final["epoch"] == 5 and final["reason"] == "described", final["stages"]
    decoded = read_note(final["note"]["markdown"])
    assert decoded["source"] == split_note(base["markdown"])[1].encode()
    if kind == "xlsx":
        assert len(transport.visual) == 2
        assert all(SCAN_CODE not in request and "Акт сверки" not in request for request in transport.text)
        assert all(SCAN_CODE.encode() not in decoded["source"][start:end] for start, end in decoded["eligible_runs"])
    else:
        assert not transport.visual and OBSERVED_CSV.encode() in decoded["source"]


def test_pending_legacy_csv_that_changes_encoding_rules_is_refused_before_egress(tmp_path, monkeypatch):
    text = fixture.csv_text(fixture.RUSSIAN_RECORDS, ";")
    instance, path, digest = setup(tmp_path, "csv", text.encode("cp1251"))
    transport = Transport(monkeypatch)
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(), hooks) as door:
        submit(door, path, digest, "csv", 0)
        assert hold.entered.wait(5)
        base = door.get(digest, 0, "base")["note"]
        assert base["header"]["source_encoding"] == "windows-1251"
    monkeypatch.setenv(csv_table.SETTING, "none")
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        final = door.get(digest, 10, "complete")
    assert final["reason"] == "csv_note_invalid"
    assert final["note"] == base and transport.text == []


@pytest.mark.parametrize("kind", ["xlsx", "csv"])
def test_historical_description_skip_is_inert_until_explicit_full_reprocess(tmp_path, monkeypatch, kind):
    instance, path, digest = setup(tmp_path, kind)
    transport = Transport(monkeypatch)
    with running(instance, ModelRoles()) as door:
        base = submit(door, path, digest, kind)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        db.execute("UPDATE items SET describe_reason = 'description_not_built' WHERE sha256 = ?", (digest,))
        db.execute("UPDATE events SET fields = json_set(fields, '$.reason', 'description_not_built') "
                   "WHERE json_extract(fields, '$.reason') = 'model_not_configured'")
    with running(instance, ModelRoles(text_role=ROLE)) as door:
        before = door.changes(0, 200, digest, "feed")["items"]
        old = door.get(digest, 0, "historical")
        after = door.changes(0, 200, digest, "feed")["items"]
        assert old["reason"] == "description_not_built" and old["final"]
        assert before == after and old["note"] == base["note"] and old["epoch"] == base["epoch"]
        assert transport.text == []
        final = door.again(digest, 10, "reprocess")
        assert final["epoch"] > old["epoch"] and final["reason"] == "described"
        assert transport.text
