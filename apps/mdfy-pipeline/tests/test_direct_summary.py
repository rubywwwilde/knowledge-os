"""One-call native summaries through Door, the transport boundary and the offline compact reader."""

import json
import logging
import subprocess
from hashlib import sha256
from types import SimpleNamespace

import pytest

from compact_note_reader import read_note

from memory_os import door_steps, model_transport
from memory_os.direct_summary import INPUT_LIMIT
from memory_os.door import DoorError
from memory_os.model_roles import ModelError, ModelRoles
from memory_os.notes import split_note
from memory_os.section_windows import SectionMapError
from test_door_models import running


CANONICAL = "https://api.openai.com/v1"
MODEL = "gpt-6.1-terra"
ENV = {
    "MEMORY_OS_TEXT_ENDPOINT": CANONICAL,
    "MEMORY_OS_TEXT_MODEL": MODEL,
    "MEMORY_OS_DIRECT_TERRA_SUMMARY": "1",
    "OPENAI_API_KEY": "fictional-key",
}


def configured(digest=None, **env):
    restriction = {} if digest is None else {
        "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1",
        "MEMORY_OS_ALLOWED_SHA256": digest,
        "MEMORY_OS_ALLOWED_MODEL": MODEL,
    }
    return ModelRoles.from_env(ENV | restriction | env)


def make_source(tmp_path, raw):
    path = tmp_path / "fiction.md"
    path.write_bytes(raw)
    instance = tmp_path / "instance"
    instance.mkdir()
    return instance, path, sha256(raw).hexdigest()


def submit(door, path, digest):
    return door.submit(str(path), 5, "direct-summary-test", format="text", expected_sha256=digest)


def row(statement, *quotes):
    return {"statement": statement, "quotes": list(quotes)}


def scripted_transport(monkeypatch, reply):
    captured = []

    def launch(args, *, input, timeout, **_):
        del args
        request = json.loads(input)
        captured.append(request)
        output = reply(request)
        return subprocess.CompletedProcess([], 0, json.dumps(output).encode())

    monkeypatch.setattr(subprocess, "run", launch)
    return captured


def answer_transport(monkeypatch, *rows):
    return scripted_transport(monkeypatch, lambda _: {"content": json.dumps({"summary": rows})})


def absolute_span(note, reference):
    span = note["spans"][reference]
    fragment = note["fragments"][span["fragment"] - 1]
    lo = fragment["start"] + span["start"]
    hi = fragment["start"] + span["end"]
    assert note["source"][lo:hi].decode() == span["text"]
    return lo, hi, span["text"]


def test_authorized_request_frozen_shape_exact_quotations_and_compact_recovery(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="memory_os")
    metadata = "---\nprivate: закрытые данные\n# Protected heading\n---\n"
    first = "Порт открыт."
    multiline = "\n  Только по списку.\nДо полудня."
    last = "[карта](https://example.invalid/map) <i>legend</i>"
    source = (
        f"# Повтор\n\n🚀 Первый факт: {first} {last}\n"
        f"{multiline}\n\n"
        "```md\n# Fenced lookalike\n```\n\n> # Nested heading\n\n"
        "Срок\n====\n\n# Повтор\n\nповтор слова\n\nповтор слова\n\naaaaa\n"
    )
    normalized = (metadata + source).encode()
    raw = ("\ufeff" + (metadata + source).replace("\n", "\r\n")).encode()
    instance, path, digest = make_source(tmp_path, raw)
    statement = "Условие [карта](https://example.invalid/) <b>выделение</b>."
    calls = answer_transport(
        monkeypatch,
        row(statement, multiline, first, first),
        row("Отклонена из-за двух одинаковых мест.", first, "повтор слова"),
        row("Отклонена из-за пересекающихся вхождений.", "aaa"),
        row("Отклонена из-за закрытой строки.", "private: закрытые данные"),
        row("Отклонена из-за отсутствующей строки.", "не было"),
        row("Отклонена из-за пустой опоры.", "\n  "),
        row("Карта сохранена.", last),
        row(statement, first, multiline),
    )

    with running(instance, configured(digest)) as door:
        result = submit(door, path, digest)
        changes = door.changes(0, 200, digest, "direct-events")["items"]
    assert result["final"] and result["reason"] == "described"
    assert result["stages"]["convert"]["state"] == "done"
    assert result["stages"]["describe"]["state"] == "done"
    assert result["stages"]["describe"]["model"] == MODEL
    assert path.read_bytes() == raw
    request, = calls
    assert request["endpoint"] == CANONICAL and 0 < request["timeout"]  # all the time left (SPEC-072)
    payload = request["payload"]
    assert payload["stream"] is True and request["progress"]["response"] and request["progress"]["answer"] is None
    assert payload["model"] == MODEL
    system, user = payload["messages"]
    assert system["role"] == "system"
    assert sha256(system["content"].encode()).hexdigest() == (
        "8a762b6fefe27f4267cd7dd7a26769b38158bba847941b75cbd56c3183c00983"
    )
    assert user == {"role": "user", "content": source}
    fmt = json.dumps(payload["response_format"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert sha256(fmt.encode()).hexdigest() == "39a5f3f9c496b633d8502db465e7a344806200bbfebd0df1391f52b3cdc8790e"

    export = result["note"]["markdown"]
    assert changes[-2]["note_sha256"] == result["note"]["sha256"] == sha256(export.encode()).hexdigest()
    assert export.count(normalized.decode()) == 1
    assert "## Brief" not in export and not any(line.startswith("- " + statement) for line in export.split("\n"))
    restored = read_note(export)
    assert restored["source"] == normalized
    assert restored["header"]["sha256"] == digest
    assert restored["header"]["summary_method"] == "direct_v1"
    assert restored["eligible_runs"] == [[len(metadata.encode()), len(normalized)]]
    brief = [item for item in restored["guide"] if item["id"].startswith("b")]
    statements = [item["fields"]["statement"] for item in brief]
    assert statements == [statement, "Карта сохранена."]
    assert [point["statement"] for point in restored["header"]["summary_points"]] == statements
    assert restored["header"]["summary"] == " ".join(statements)
    for item, expected in zip(brief, ((first, multiline), (last,)), strict=True):
        assert [absolute_span(restored, reference) for reference in item["evidence"]["statement"]] == [
            (normalized.index(quote.encode()), normalized.index(quote.encode()) + len(quote.encode()), quote)
            for quote in expected
        ]
    outline = [item for item in restored["guide"] if item["id"].startswith("t")]
    assert [item["fields"]["title"] for item in outline] == ["Повтор", "Срок", "Повтор"]
    positions = [absolute_span(restored, item["evidence"]["title"][0]) for item in outline]
    assert [lo for lo, _, _ in positions] == [
        normalized.index("# Повтор".encode()), normalized.index("Срок".encode()),
        normalized.rindex("# Повтор".encode()),
    ]
    assert [literal for _, _, literal in positions] == ["# Повтор", "Срок", "# Повтор"]

    traces = [record.message for record in caplog.records if "[describe]" in record.message]
    for event in ("PROVENANCE_VERIFIED", "SECTION_MODEL_REQUEST", "SECTION_MODEL_RETURNED",
                  "DIRECT_SUMMARY_VALIDATED", "TEXT_GUIDE_VERIFIED", "SOURCE_CONFIRMED", "RESULT_COMMITTED"):
        assert sum(f"[{event}]" in trace for trace in traces) == 1
    assert sum("phase=direct_summary" in trace for trace in traces) == 2
    assert all("закрытые данные" not in trace and "fictional-key" not in trace and first not in trace for trace in traces)


@pytest.mark.parametrize("blank", ["\ufeff", "\u00a0 \ufeff\t"])
@pytest.mark.parametrize("keep_grounded_row", [True, False])
def test_bom_and_whitespace_alone_are_not_evidence(tmp_path, monkeypatch, blank, keep_grounded_row):
    quote = f"{blank}Метка."
    source = f"Начало.\n🚀{quote}\nФинал."
    raw = source.encode()
    assert source.count(blank) == 1
    instance, path, digest = make_source(tmp_path, raw)
    rows = [row("Строка с пустой опорой.", "Начало.", blank)]
    statement = "\ufeffСтрока с точной опорой."
    if keep_grounded_row:
        rows.append(row(statement, quote))
    calls = answer_transport(monkeypatch, *rows)
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert len(calls) == 1
    if not keep_grounded_row:
        assert result["reason"] == "section_map_invalid"
        assert split_note(result["note"]["markdown"])[1] == source
        return

    assert result["reason"] == "described"
    restored = read_note(result["note"]["markdown"])
    assert restored["source"] == raw
    brief, = [item for item in restored["guide"] if item["id"].startswith("b")]
    assert brief["fields"]["statement"] == restored["header"]["summary"] == statement
    reference, = brief["evidence"]["statement"]
    lo = raw.index(quote.encode())
    assert absolute_span(restored, reference) == (lo, lo + len(quote.encode()), quote)


def test_exact_codepoint_limit_and_capped_outline_include_last_heading(tmp_path, monkeypatch):
    headings = "".join(f"# Раздел {i}\n\n" for i in range(1, 70))
    tail = "\n\n# Последний раздел\n\nНовая бирка говорит о дожде.\n"
    source = headings + "🚀" * (INPUT_LIMIT - len(headings) - len(tail)) + tail
    raw = source.encode()
    instance, path, digest = make_source(tmp_path, raw)
    calls = answer_transport(monkeypatch, row("Бирка говорит о дожде.", "Новая бирка говорит о дожде."))
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["reason"] == "described"
    assert len(calls) == 1 and calls[0]["payload"]["messages"][1]["content"] == source
    restored = read_note(result["note"]["markdown"])
    assert restored["source"] == raw
    outline = [item for item in restored["guide"] if item["id"].startswith("t")]
    assert [item["fields"]["title"] for item in outline] == [
        *(f"Раздел {i}" for i in range(1, 64)), "Последний раздел",
    ]
    # The header's topics are the same 64: the first 63 headings and the last one.
    topics = restored["header"]["topics"]
    assert len(topics) == 64 and topics[-1]["title"] == "Последний раздел" and topics[-1]["id"] == "t64"
    lo, _, literal = absolute_span(restored, outline[-1]["evidence"]["title"][0])
    assert literal == "# Последний раздел" and lo == raw.index(literal.encode())


@pytest.mark.parametrize("empty_line", ["", "\ufeff", " \ufeff\t"])
def test_heading_free_contents_targets_first_eligible_nonblank_character(tmp_path, monkeypatch, empty_line):
    first = "\ufefffirst eligible line"
    raw = f"---\nprivate: hidden\n---\n\n{empty_line}\n  {first}\n\nno final newline".encode()
    instance, path, digest = make_source(tmp_path, raw)
    calls = answer_transport(monkeypatch, row("Последняя строка сохранена.", "no final newline"))
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["reason"] == "described"
    assert len(calls) == 1 and calls[0]["payload"]["messages"][1]["content"].endswith("no final newline")
    restored = read_note(result["note"]["markdown"])
    outline, = [item for item in restored["guide"] if item["id"].startswith("t")]
    lo, _, literal = absolute_span(restored, outline["evidence"]["title"][0])
    assert literal == first and lo == raw.index(first.encode())


def test_invisible_heading_titles_leave_the_outline_fallback(tmp_path, monkeypatch):
    first = "first visible line"
    long_title = "\ufeff" * 160 + "text beyond the label limit"
    raw = f"\n\ufeff\n{first}\n\n# \ufeff\n\n# {long_title}\n".encode()
    instance, path, digest = make_source(tmp_path, raw)
    calls = answer_transport(monkeypatch, row("Первая строка.", first))
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["reason"] == "described" and len(calls) == 1
    restored = read_note(result["note"]["markdown"])
    outline, = [item for item in restored["guide"] if item["id"].startswith("t")]
    assert outline["fields"]["title"] == "Начало текста"
    reference, = outline["evidence"]["title"]
    lo = raw.index(first.encode())
    assert absolute_span(restored, reference) == (lo, lo + len(first), first)


def test_multiline_setext_heading_targets_its_first_visible_line(tmp_path, monkeypatch):
    heading = "Visible title"
    raw = f"\n\ufeff\n{heading}\n====\n\nEvidence.\n".encode()
    instance, path, digest = make_source(tmp_path, raw)
    calls = answer_transport(monkeypatch, row("Опора.", "Evidence."))
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["reason"] == "described" and len(calls) == 1
    restored = read_note(result["note"]["markdown"])
    outline, = [item for item in restored["guide"] if item["id"].startswith("t")]
    assert outline["fields"]["title"] == f"\ufeff {heading}"
    reference, = outline["evidence"]["title"]
    lo = raw.index(heading.encode())
    assert absolute_span(restored, reference) == (lo, lo + len(heading), heading)


@pytest.mark.parametrize(("source", "options", "reason"), [
    ("---\nsecret: unclosed\n# title", {}, "source_frontmatter_unclosed"),
    ("---\nsecret: closed\n---\n \t\n", {}, "no_eligible_text"),
    ("---\nsecret: closed\n---\n \ufeff\t\n", {}, "no_eligible_text"),
    ("\n \ufeff\t\n", {}, "no_eligible_text"),
    ("Fiction.", {"digest": "e" * 64}, "source_not_authorized"),
    ("Fiction.", {"MEMORY_OS_TEXT_MODEL": "", "MEMORY_OS_TEXT_ENDPOINT": ""}, "model_not_configured"),
])
def test_no_dispatch_for_ineligible_sources(tmp_path, monkeypatch, source, options, reason):
    raw = source.encode()
    instance, path, digest = make_source(tmp_path, raw)
    calls = scripted_transport(monkeypatch, lambda _: pytest.fail("unexpected dispatch"))
    with running(instance, configured(**options)) as door:
        result = submit(door, path, digest)
    assert result["final"] and result["reason"] == reason and calls == []
    assert split_note(result["note"]["markdown"])[1] == source
    assert result["stages"]["convert"]["state"] == "done"


def test_mismatched_submitted_digest_never_dispatches(tmp_path, monkeypatch):
    instance, path, _ = make_source(tmp_path, b"Fiction.")
    calls = scripted_transport(monkeypatch, lambda _: pytest.fail("unexpected dispatch"))
    with running(instance, configured()) as door:
        with pytest.raises(DoorError, match="changed_since_submitted"):
            submit(door, path, "e" * 64)
    assert calls == []


@pytest.mark.parametrize(("source", "options"), [
    ("Fiction.", {"MEMORY_OS_DIRECT_TERRA_SUMMARY": "0"}),
    ("\n \ufeff\t\n", {"MEMORY_OS_DIRECT_TERRA_SUMMARY": "0"}),
    ("Fiction.", {"MEMORY_OS_TEXT_MODEL": "another-model"}),
    ("Fiction.", {"MEMORY_OS_TEXT_ENDPOINT": "https://provider.example.com/v1"}),
    ("F" * (INPUT_LIMIT + 1), {}),
])
def test_non_direct_sources_enter_existing_fragment_route(tmp_path, monkeypatch, source, options):
    instance, path, digest = make_source(tmp_path, source.encode())
    legacy = []

    def reached(body, *_args, **_options):
        legacy.append(body)
        raise SectionMapError("section_map_limit")

    monkeypatch.setattr(door_steps, "build_fragments", reached)
    calls = scripted_transport(monkeypatch, lambda _: pytest.fail("unexpected dispatch"))
    with running(instance, configured(**options)) as door:
        result = submit(door, path, digest)
    assert result["reason"] == "section_map_limit" and legacy == [source] and calls == []
    assert "summary_method" not in result["note"]["header"]


@pytest.mark.parametrize("flag", ["", "2", "true", " 1"])
def test_only_zero_and_one_are_valid_flags(flag):
    with pytest.raises(ModelError, match="invalid_model_config"):
        configured(MEMORY_OS_DIRECT_TERRA_SUMMARY=flag)
    assert not ModelRoles.from_env({}).direct_terra_configured


@pytest.mark.parametrize("bad_answer", [
    {"summary": [], "summary_method": "override"},
    {"summary": []},
    {"summary": [row("Слишком много строк.", "Visible.")] * 13},
    {"summary": [row("а" * 601, "Visible.")]},
    {"summary": [row("Слишком длинная цитата.", "а" * 801)]},
    {"summary": [row("Слишком много цитат.", *(["Visible."] * 5))]},
    {"summary": [row("Нет подходящих цитат.", "Missing source.")]},
    {"summary": [row("Одна допустима.", "Visible."), row(" ", "Visible.")]},
    {"summary": [row("\u00a0 \ufeff\t", "Visible.")]},
])
def test_invalid_or_unsupported_answer_keeps_base_note(tmp_path, monkeypatch, bad_answer):
    source = "Visible.\n"
    instance, path, digest = make_source(tmp_path, source.encode())
    calls = scripted_transport(monkeypatch, lambda _: {"content": json.dumps(bad_answer)})
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["final"] and result["reason"] == "section_map_invalid" and len(calls) == 1
    assert result["stages"]["describe"]["state"] == "failed"
    header, body = split_note(result["note"]["markdown"])
    assert "summary" not in header and body == source


@pytest.mark.parametrize("reason", ["model_timeout", "model_unreachable"])
def test_transport_failure_never_retries_and_keeps_base(tmp_path, monkeypatch, reason):
    source = "Visible."
    instance, path, digest = make_source(tmp_path, source.encode())

    def failed(_):
        if reason == "model_timeout":
            raise subprocess.TimeoutExpired("fictional-transport", 90)
        return {"error": reason, "transport_error": "reset"}

    calls = scripted_transport(monkeypatch, failed)
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["final"] and result["reason"] == ("model_budget" if reason == "model_timeout" else reason) and len(calls) == 1  # the deadline stopped the call
    assert result["stages"]["describe"]["state"] == "failed"
    assert split_note(result["note"]["markdown"])[1] == source


def test_redirect_returns_refusal_without_a_second_send(tmp_path, monkeypatch):
    instance, path, digest = make_source(tmp_path, b"Visible.")
    outbound = []

    class RedirectingConnection:
        def __init__(self, host, port, *, timeout):
            assert host == "api.openai.com" and port is None and timeout > 0

        def request(self, method, path, body, _headers):
            outbound.append((method, path, json.loads(body)))

        def getresponse(self):
            return SimpleNamespace(status=307, getheader=lambda name: "https://other.example.com/")

        def close(self):
            pass

    monkeypatch.setattr(model_transport.http.client, "HTTPSConnection", RedirectingConnection)
    calls = scripted_transport(monkeypatch, model_transport.exchange)
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["final"] and result["reason"] == "model_refused"
    assert len(calls) == len(outbound) == 1
    assert outbound[0] == ("POST", "/v1/chat/completions", calls[0]["payload"])


def test_source_identity_changes_after_packaging_refuse_publication(tmp_path, monkeypatch):
    source = "Visible."
    instance, path, digest = make_source(tmp_path, source.encode())
    calls = answer_transport(monkeypatch, row("Опора сохранена.", source))
    describe = door_steps.describe

    def changed(*args):
        result = describe(*args)
        assert result.outcome == "done"
        path.write_bytes(b"Changed after packaging.")
        return result

    monkeypatch.setattr(door_steps, "describe", changed)
    with running(instance, configured()) as door:
        result = submit(door, path, digest)
    assert result["final"] and result["reason"] == "source_changed" and len(calls) == 1
    assert result["stages"]["describe"]["state"] == "failed"
    assert split_note(result["note"]["markdown"])[1] == source
