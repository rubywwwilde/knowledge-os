"""T-328 (SPEC-081 amendment 10, AC-63 to AC-65, AC-67, AC-68 and AC-71): an `all` rule admits any digest on a synthetic
instance and every other refusal stays; a listed rule works as before; the stored base of an office kind is the Harness
input, verified before any byte leaves; media needs transcript consent; under the profile a switched kind is converted
by Docling or fails with its reason.

Offline: models files written to a temporary folder, a scripted Docling worker over invented office files built by
`fixtures/harness_a10/make_files.py`, a spy on `harness_enrich.run` in place of the two models, and the stubs of the
default-route tests. No container, no model, no network. AC-66, AC-70 and AC-72's live parts are separate runs; AC-72's
local-Docling cases are `test_docling_holds_a10.py`."""

import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import zipfile

import pytest

from memory_os import door_steps, harness_enrich, harness_structured, model_config, visual_input
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from test_docling_default import (FALLBACKS, converts, earlier_must_not_run, fails_with, isolated_route,  # noqa: F401
                                  item_of, make_docx, runtime, stub_office)

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("a10_make_files", HERE / "fixtures" / "harness_a10" / "make_files.py")
files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(files)

MODEL = harness_enrich.MODEL
DIGEST, OTHER = "a" * 64, "b" * 64
ROUTE_TEXT = '[jobs.{job}.request]\nprovider = {{ order = ["Wafer", "DeepInfra"], allow_fallbacks = true }}\n'


def models_text(*, rules, base_url="https://openrouter.ai/api/v1", model=MODEL, review=True, uses=None,
                locality="cloud", layer="synthetic"):
    text = (f'version = 1\n[instance]\nlayer = "{layer}"\n[providers.openrouter]\nprotocol = "chat-completions"\n'
            f'locality = "{locality}"\nbase_url = "{base_url}"\nkey = {{ env = "STUB_KEY" }}\n{rules}')
    for job in ("harness_generate", "harness_review") if review else ("harness_generate",):
        use = uses or f'["openrouter:{model}"]'
        text += f"[jobs.{job}]\nuse = {use}\n" + ROUTE_TEXT.format(job=job)
    return text


def egress(material, sources="all", listed=(), extra=""):
    text = (f'[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = {json.dumps(list(material))}\n'
            f'sources = "{sources}"\n{extra}')
    if listed:
        text += "listed = [" + ", ".join(f'{{ sha256 = "{d}" }}' for d in listed) + "]\n"
    return text


def roles_of(tmp_path, text):
    path = tmp_path / "models.toml"
    path.write_text(text)
    path.chmod(0o600)
    return ModelRoles.from_env({"KOS_MODELS_CONFIG": str(path), "STUB_KEY": "invented-key"})


ALL_TEXT = egress(["text"])


# --- AC-63 · an `all` rule admits any digest on a synthetic instance, and every other refusal stays ---------------------

def test_an_all_rule_admits_a_digest_named_in_no_list(tmp_path):
    roles = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    keys = harness_enrich.authorize(roles, "synthetic", DIGEST)
    assert keys.egress == "all"


@pytest.mark.parametrize("what, expected", [
    ("profile", ("egress_not_allowed", "profile_refused")),
    ("base_url", ("egress_not_allowed", "route_refused")),
    ("model", ("egress_not_allowed", "route_refused")),
    ("uses", ("egress_not_allowed", "route_refused")),
    ("job", ("model_not_configured", "harness_review")),
])
def test_every_other_refusal_stays_under_an_all_rule(tmp_path, what, expected):
    other_model = "deepseek/deepseek-v4"
    rules = ALL_TEXT + (egress(["text"], extra=f'models = ["{other_model}"]\n') if what == "model" else "")
    text = {
        "profile": models_text(rules=ALL_TEXT),
        "base_url": models_text(rules=ALL_TEXT, base_url="https://other.example/api/v1"),
        "model": models_text(rules=rules, model=other_model),
        "uses": models_text(rules=ALL_TEXT),
        "job": models_text(rules=ALL_TEXT, review=False),
    }[what]
    roles = roles_of(tmp_path, text)
    if what == "uses":
        # The models file allows one entry a job today: build the two-entry configuration directly.
        import dataclasses

        job = roles.effective.jobs["harness_generate"]
        roles.effective.jobs["harness_generate"] = dataclasses.replace(
            job, uses=job.uses + (("openrouter", other_model),))
    profile = "other" if what == "profile" else "synthetic"
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, profile, DIGEST)
    assert (refusal.value.reason, refusal.value.detail) == expected


def test_a_rule_that_names_only_pages_is_refused_by_the_models_file(tmp_path):
    path = tmp_path / "models.toml"
    path.write_text(models_text(rules=egress(["pages"])))
    path.chmod(0o600)
    effective = model_config.load({"KOS_MODELS_CONFIG": str(path), "STUB_KEY": "invented-key"}, keys="skip")
    assert any(error.reason == "job_without_egress" for error in effective.errors)


def test_a_configuration_whose_rule_matches_no_job_is_refused_route_refused_by_authorize(tmp_path):
    roles = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    eff = roles.effective
    monkey = pytest.MonkeyPatch()
    try:
        monkey.setattr(model_config, "egress_summary", lambda eff, job: ("none", None))
        with pytest.raises(harness_enrich.HarnessFailure) as refusal:
            harness_enrich.authorize(roles, "synthetic", DIGEST)
    finally:
        monkey.undo()
    assert (refusal.value.reason, refusal.value.detail) == ("egress_not_allowed", "route_refused")


# --- AC-64 · a listed rule works exactly as before ------------------------------------------------------------------------

def test_a_listed_rule_admits_a_listed_digest_and_refuses_another(tmp_path):
    roles = roles_of(tmp_path, models_text(rules=egress(["text"], "listed", [DIGEST])))
    assert harness_enrich.authorize(roles, "synthetic", DIGEST).egress == "listed"
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, "synthetic", OTHER)
    assert (refusal.value.reason, refusal.value.detail) == ("egress_not_allowed", "source_refused")


def test_a_listed_entry_with_pages_is_refused_source_refused(tmp_path):
    rules = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "listed"\n'
             f'listed = [ {{ sha256 = "{DIGEST}", pages = [1] }} ]\n')
    roles = roles_of(tmp_path, models_text(rules=rules))
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, "synthetic", DIGEST)
    assert refusal.value.detail == "source_refused"


def test_one_listed_and_one_all_rule_give_an_admitted_item_listed(tmp_path):
    rules = egress(["text"], "listed", [DIGEST], 'models = ["' + MODEL + '"]\n') + egress(
        ["text"], extra='models = ["deepseek/deepseek-v4"]\n')
    roles = roles_of(tmp_path, models_text(rules=rules))
    assert harness_enrich.authorize(roles, "synthetic", DIGEST).egress == "listed"


# --- AC-68 · media needs transcript consent --------------------------------------------------------------------------------

def media_item(tmp_path):
    source = tmp_path / "talk.m4a"
    source.write_bytes(b"invented audio bytes")
    return {"kind": "media", "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "source": str(source),
            "epoch": 1, "item_id": "i1", "note": "{}", "provenance": None, "note_sha256": "0" * 64}


class Trace:
    def __init__(self):
        self.events = []

    def __call__(self, importance, block, /, **facts):
        self.events.append((block, facts))

    def of(self, block):
        return [facts for name, facts in self.events if name == block]


def spy_run(monkeypatch):
    """Stands in for `run`: it records its input and stops before any model."""
    calls = []

    def run(body, spans, header, keys, trace, deadline, cancelled, current, **options):
        calls.append(dict(body=body, spans=spans, header=header, keys=keys, options=options))
        raise harness_enrich.HarnessFailure("section_map_invalid", "spy")

    monkeypatch.setattr(harness_enrich, "run", run)
    return calls


def test_media_without_a_transcripts_rule_is_refused_with_zero_requests_even_under_a_text_all_rule(tmp_path, monkeypatch):
    roles = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps._describe_harness(media_item(tmp_path), roles, trace, 10**12, None, "synthetic")
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized")
    assert not calls
    [line] = trace.of("HARNESS_NOT_PUBLISHED")
    assert line["harness_reason"] == "source_refused"


@pytest.mark.parametrize("sources, expected", [("all", "all"), ("listed", "listed")])
def test_a_transcripts_rule_admits_media_and_keys_egress_follows_it(tmp_path, sources, expected):
    listed = [hashlib.sha256(b"invented audio bytes").hexdigest()] if sources == "listed" else []
    rules = ALL_TEXT + egress(["transcripts"], sources, listed)
    roles = roles_of(tmp_path, models_text(rules=rules))
    digest = hashlib.sha256(b"invented audio bytes").hexdigest()
    assert harness_enrich.authorize(roles, "synthetic", digest, "transcripts").egress == expected


def test_a_text_rule_alone_does_not_admit_a_transcript(tmp_path):
    roles = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, "synthetic", DIGEST, "transcripts")
    assert refusal.value.detail == "source_refused"




# --- AC-71 · under the profile a switched kind is converted by Docling or ends failed with its reason ---------------------

@pytest.mark.parametrize("error, fallback", FALLBACKS, ids=[type(e).__name__ + "-" + fb for e, fb in FALLBACKS])
def test_under_the_profile_each_failure_ends_the_unit_failed_with_no_earlier_reader(
        runtime, tmp_path, monkeypatch, error, fallback):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    path, digest = make_docx(tmp_path)
    (runtime.folder / f"{digest}.3.json").write_text("{}")
    stub_office(monkeypatch, fails_with(error))
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest)
    # A size limit ends with the reason a person reads for it (SPEC-333); every other failure keeps `docling_<fallback>`.
    expected = {"source_limit": "source_limit", "comparison_markdown_limit": "character_limit"}.get(
        getattr(error, "reason", None) or str(error), "docling_" + fallback)
    assert (result.outcome, result.reason) == ("failed", expected) and result.note is None
    failed = trace.one("UNIT_FAILED")
    assert failed["route"] == "docling-comparison"
    assert failed["reason"] == expected and failed["docling_reason"]
    assert "DOCLING_FALLBACK" not in trace.blocks()
    finished = trace.one("CONVERT_ROUTE_FINISHED")
    assert (finished["route"], finished["outcome"]) == ("docling", "failed")
    assert not (runtime.folder / f"{digest}.3.json").exists()      # the attempt's files are removed


def test_without_the_profile_each_failure_still_falls_back(runtime, tmp_path, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, fails_with(cmp.ComparisonError("scope", "comparison_office_word_table_ownership")))
    result, trace = converts(path, digest)
    assert result.outcome == "done" and result.route == "docx"
    assert trace.one("DOCLING_FALLBACK")["reason"] == "docling_held"


def test_under_the_profile_a_runtime_that_is_not_there_gives_docling_unavailable(runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    path, digest = make_docx(tmp_path)
    stub_office(monkeypatch, fails_with(cmp.ComparisonError("worker", "comparison_runtime_unavailable")))
    earlier_must_not_run(monkeypatch)
    result, trace = converts(path, digest)
    assert (result.outcome, result.reason) == ("failed", "docling_unavailable")
    assert trace.one("DOCLING_RUNTIME_CHECKED")["outcome"] == "unavailable"
    again, second = converts(path, digest)       # at `decide`: the runtime is already marked unavailable
    assert (again.outcome, again.reason) == ("failed", "docling_unavailable")
    assert "DOCLING_FALLBACK" not in second.blocks()


def test_under_the_profile_the_four_reasons_are_result_reasons_of_the_host_vocabulary():
    fixture = json.loads((HERE / "fixtures" / "host_vocabulary.json").read_text())
    for reason in ("docling_held", "docling_failed", "docling_timeout", "docling_unavailable"):
        assert reason in fixture["reasons"] and reason not in fixture["trace_only_reasons"]


# --- AC-67 · the stored base of an office kind is the Harness input ---------------------------------------------------------

EPOCH = 3
UNIT = "unit-a10"
VERSIONS = {"docling": "2.99.0", "docling-core": "2.82.0",
            "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"}
PAGE = ModelRoles(page_role=Role("picture", "http://127.0.0.1:9/v1", "", provider="local"))


def cell(text, header=False):
    return {"text": text, "colspan": 1, "rowspan": 1, "header": header}


def scripted(monkeypatch, kind, items, media=None):
    """A Docling worker that answers with `items` (and one chunk over all of them): the reply of a real run, no process."""

    def read_worker(trial, kind_, source, **options):
        built = []
        for item in items:
            item = json.loads(json.dumps(item))
            if item["kind"] == "picture":
                with zipfile.ZipFile(io.BytesIO(source)) as projected:
                    name = media or next(n for n in projected.namelist() if "/media/" in n)
                    item["image"] = base64.b64encode(projected.read(name)).decode()
            built.append(item)
        return {"items": built, "chunks": [[i["id"] for i in built]], "versions": VERSIONS,
                "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest()}}

    monkeypatch.setattr(cmp, "read_worker", read_worker)


@pytest.fixture
def stub_page_job(monkeypatch):
    monkeypatch.setattr(visual_input, "read_visual", lambda *a, **k: visual_input.VisualReading(
        text="Reading of the picture.", claims=[], credits=[]))
    monkeypatch.setattr(visual_input.VisualSession, "admit", lambda self, *a, **k: None, raising=False)


def stored(tmp_path, monkeypatch, kind, data, items, *, roles=PAGE, edit=None):
    """Convert an invented office file as the default route does, and shape the item row the Harness describes."""
    directory = tmp_path / "receipts"
    directory.mkdir(exist_ok=True)
    docling_route.configure(directory)
    source = tmp_path / f"source.{kind}"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    scripted(monkeypatch, kind, items)
    trial = cmp.Trial(directory, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, source, kind, digest, EPOCH, UNIT, roles, lambda *a, **k: None)
    note = door_steps._note(markdown)
    row = {"kind": kind, "sha256": digest, "source": str(source), "epoch": EPOCH, "item_id": "i-" + kind,
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps(provenance | {"reader": cmp.READER})}
    return row, markdown, directory


def describe(row, roles, spy_calls, monkeypatch=None):
    trace = Trace()
    result = door_steps._describe_harness(row, roles, trace, 10**12, None, "synthetic")
    return result, trace


@pytest.fixture
def harness_roles(tmp_path):
    return roles_of(tmp_path, models_text(rules=ALL_TEXT + egress(["transcripts"])))


def docx_items():
    return [{"id": "#/texts/0", "kind": "paragraph", "text": "First paragraph.", "location": {}},
            {"id": "#/texts/1", "kind": "paragraph", "text": "Second paragraph.", "location": {}},
            {"id": "#/pictures/0", "kind": "picture", "text": "", "location": {}}]


def check_input(calls, markdown, *, reader="docling", kind):
    [call] = calls
    _, body = split_note(markdown)
    assert call["body"] == body                                           # the stored body, byte for byte
    assert call["options"]["reader"] == reader
    view, eligible = harness_enrich.source_view(call["body"].encode("utf-8"), call["spans"])
    return call, eligible


def test_a_docx_base_with_an_inline_picture_and_its_reading_reaches_run_byte_for_byte(
        tmp_path, monkeypatch, stub_page_job, harness_roles):
    data = files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)])
    row, markdown, _ = stored(tmp_path, monkeypatch, "docx", data, docx_items())
    calls = spy_run(monkeypatch)
    result, trace = describe(row, harness_roles, calls)
    call, eligible = check_input(calls, markdown, kind="docx")
    body = call["body"].encode("utf-8")
    text = b"".join(body[a:b] for a, b in eligible).decode()
    assert "First paragraph." in text and "Reading of the picture." in text and "![" not in text
    [verified] = trace.of("HARNESS_HANDOFF_VERIFIED") or [None]
    assert "NO_RUN" not in str(trace.events) and not trace.of("HARNESS_NOT_RUN")


@pytest.mark.parametrize("kind", ["pptx", "xlsx"])
def test_a_pptx_and_an_xlsx_base_reach_run_with_their_eligible_ranges(tmp_path, monkeypatch, stub_page_job,
                                                                      harness_roles, kind):
    if kind == "pptx":
        data = files.pptx()
        items = [{"id": "#/texts/0", "kind": "heading", "level": 1, "text": "Quarterly harbour plan",
                  "location": {"slide": 1}},
                 {"id": "#/texts/1", "kind": "paragraph", "text": "Lanterns are lit at dusk.",
                  "location": {"slide": 1}}]
    else:
        data = files.xlsx()
        items = [{"id": "#/tables/0", "kind": "table", "text": "Stock", "location": {
            "sheet": 1, "address": "A1", "end_address": "B3"},
            "rows": [[cell("Item", True), cell("Count", True)], [cell("Apples"), cell("3")], [cell("Pears"), cell("5")]]}]
    row, markdown, _ = stored(tmp_path, monkeypatch, kind, data, items)
    calls = spy_run(monkeypatch)
    describe(row, harness_roles, calls)
    call, eligible = check_input(calls, markdown, kind=kind)
    assert eligible and sum(b - a for a, b in eligible) > 0


def test_an_office_receipt_whose_ownership_is_unchecked_is_read_and_described(tmp_path, monkeypatch, stub_page_job,
                                                                              harness_roles):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    data = files.xlsx(chart=True)
    items = [{"id": "#/tables/0", "kind": "table", "text": "Stock", "location": {"sheet": 1},
              "rows": [[cell("Item", True), cell("Count", True)], [cell("Apples"), cell("3")]]}]
    row, markdown, directory = stored(tmp_path, monkeypatch, "xlsx", data, items)
    report = json.loads(next(directory.glob("*.json")).read_text())
    assert report["office"]["ownership"] == "unchecked"
    calls = spy_run(monkeypatch)
    describe(row, harness_roles, calls)
    call, eligible = check_input(calls, markdown, kind="xlsx")
    # The whole table item is eligible: no cell range was recorded for it.
    assert any(b - a >= len("<table>") for a, b in eligible)


def run_row(tmp_path, monkeypatch, stub_page_job, roles, edit):
    data = files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)])
    row, markdown, directory = stored(tmp_path, monkeypatch, "docx", data, docx_items())
    edit(row, directory, tmp_path)
    calls = spy_run(monkeypatch)
    result, trace = describe(row, roles, calls)
    return result, trace, calls


def tamper_note(row, *_):
    row["note_sha256"] = "0" * 64


def tamper_epoch(row, *_):
    row["provenance"] = json.dumps(json.loads(row["provenance"]) | {"epoch": EPOCH + 1})


def tamper_receipt(row, *_):
    row["provenance"] = json.dumps(json.loads(row["provenance"]) | {"comparison_receipt_sha256": "1" * 64})


@pytest.mark.parametrize("edit", [tamper_note, tamper_epoch, tamper_receipt])
def test_a_base_that_does_not_match_its_provenance_or_receipt_fails_section_map_invalid_with_no_request(
        tmp_path, monkeypatch, stub_page_job, harness_roles, edit):
    result, trace, calls = run_row(tmp_path, monkeypatch, stub_page_job, harness_roles, edit)
    assert (result.outcome, result.reason) == ("failed", "section_map_invalid") and not calls
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["reason"] == "section_map_invalid"


def test_a_source_changed_since_conversion_ends_source_changed_with_no_request(tmp_path, monkeypatch, stub_page_job,
                                                                                harness_roles):
    def change(row, *_):
        Path(row["source"]).write_bytes(Path(row["source"]).read_bytes() + b"x")

    result, trace, calls = run_row(tmp_path, monkeypatch, stub_page_job, harness_roles, change)
    assert result.outcome == "failed" and not calls
    assert result.reason == "source_changed"


def test_a_base_an_earlier_reader_stored_ends_skipped_section_map_unavailable_with_no_request(
        tmp_path, monkeypatch, stub_page_job, harness_roles):
    def earlier(row, *_):
        row["provenance"] = json.dumps(json.loads(row["provenance"]) | {"reader": "earlier-reader"})

    result, trace, calls = run_row(tmp_path, monkeypatch, stub_page_job, harness_roles, earlier)
    assert (result.outcome, result.reason) == ("skipped", "section_map_unavailable") and not calls
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "earlier_base"


def test_a_failed_receipt_with_comparison_chunks_missing_is_described_like_a_ready_one(
        tmp_path, monkeypatch, stub_page_job, harness_roles):
    data = files.docx(["First paragraph.", "Second paragraph."], pictures=[files.png(1)])
    directory = tmp_path / "receipts"
    directory.mkdir()
    docling_route.configure(directory)
    source = tmp_path / "source.docx"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    real = cmp.read_worker

    def no_chunks(trial, kind, wire, **options):
        reply = real(trial, kind, wire, **options)
        reply["chunks"] = []
        return reply

    scripted(monkeypatch, "docx", docx_items())
    scripted_worker = cmp.read_worker
    monkeypatch.setattr(cmp, "read_worker", lambda *a, **k: (lambda r: r | {"chunks": []})(scripted_worker(*a, **k)))
    trial = cmp.Trial(directory, Path("/x"), Path("/y"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, source, "docx", digest, EPOCH, UNIT, PAGE, lambda *a, **k: None)
    report = json.loads((directory / f"{digest}.{EPOCH}.json").read_text())
    assert (report["status"], report["reason"]) == ("failed", "comparison_chunks_missing")
    note = door_steps._note(markdown)
    row = {"kind": "docx", "sha256": digest, "source": str(source), "epoch": EPOCH, "item_id": "i", "note": json.dumps(note),
           "note_sha256": note["sha256"], "provenance": json.dumps(provenance)}
    calls = spy_run(monkeypatch)
    describe(row, harness_roles, calls)
    check_input(calls, markdown, kind="docx")


def test_a_failed_receipt_with_a_reserved_marker_ends_skipped_with_its_reason_and_no_request(
        tmp_path, monkeypatch, stub_page_job, harness_roles):
    data = files.docx(["A paragraph that carries mdfy-v3-0- inside it."])
    items = [{"id": "#/texts/0", "kind": "paragraph", "text": "A paragraph that carries mdfy-v3-0- inside it.",
              "location": {}}]
    row, markdown, _ = stored(tmp_path, monkeypatch, "docx", data, items)
    calls = spy_run(monkeypatch)
    result, trace = describe(row, harness_roles, calls)
    assert (result.outcome, result.reason) == ("skipped", "section_map_unavailable") and not calls
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "comparison_reserved_marker"




# --- the office route is only under the profile: part 10 on the default route ----------------------------------------------

def test_the_unchecked_retry_is_taken_once_and_only_under_the_profile(tmp_path, monkeypatch, stub_page_job):
    data = files.docx(["Opening line."], table=[["Item", "Count"], ["Apples", "3"]])
    items = [{"id": "#/texts/0", "kind": "paragraph", "text": "Opening line.", "location": {}},
             {"id": "#/tables/0", "kind": "table", "text": "", "location": {},
              "rows": [[cell("Item", True), cell("Count", True)], [cell("Apples"), cell("3")]]}]
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    started = []
    row, markdown, directory = stored(tmp_path / "profile", monkeypatch, "docx", data, items) if (
        tmp_path / "profile").mkdir() is None else None
    report = json.loads(next(directory.glob("*.json")).read_text())
    assert report["office"]["ownership"] == "unchecked" and report["office"]["worker_starts"] == 1
    assert report["office"]["ownership_reasons"] == ["comparison_office_word_table_ownership"]
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
    (tmp_path / "plain").mkdir()
    with pytest.raises(cmp.ComparisonError) as held:
        stored(tmp_path / "plain", monkeypatch, "docx", data, items)
    assert held.value.reason == "comparison_office_word_table_ownership"
