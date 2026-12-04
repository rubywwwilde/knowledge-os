"""Exact text conversion, page-less section evidence and provider boundaries."""

import hashlib
import json
from time import monotonic

import pytest

from compact_note_reader import read_note

from memory_os import door_steps
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.notes import MAX_MARKDOWN_BYTES, render_note, split_note
from memory_os.reader import MAX_SOURCE_BYTES, read_host_text
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA
from memory_os.section_windows import WINDOW_CHARACTERS, SectionMapError, SectionSource


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def source_item(tmp_path, raw, roles=ModelRoles()):
    path = tmp_path / "host_blob"
    path.write_bytes(raw)
    item = {"kind": "text", "source": str(path), "sha256": digest(raw), "epoch": 4}
    step = door_steps.convert(item, roles, lambda *args, **kwargs: None)
    item.update(note=json.dumps(step.note), provenance=json.dumps(step.provenance))
    return item, step


def describe(item, roles):
    return door_steps.describe(item, roles, lambda *args, **kwargs: None, monotonic() + 30)


def test_base_note_preserves_all_normalized_bytes_and_ignores_page_role(tmp_path):
    raw = ("\ufeff---\r\n# comment\rkind: garbage\r\n...\r\nПривет   \r\ne\u0301\t\r\n\r").encode()
    item, result = source_item(tmp_path, raw)
    assert result.outcome == "done" and result.pages is result.model is None
    header, body = split_note(result.note["markdown"])
    assert body == "---\n# comment\nkind: garbage\n...\nПривет   \ne\u0301\t\n\n"
    assert header == {
        "kind": "text", "media_type": "text/plain", "sha256": digest(raw),
        "size_bytes": len(raw), "converter": "utf8",
    }
    roles = ModelRoles(page_role=Role("page-fixture", "http://127.0.0.1", ""))
    assert describe(item, roles).reason == "model_not_configured"


@pytest.mark.parametrize(("raw", "reason", "outcome"), [
    (b"", "empty_source", "unsupported"),
    (b"\xef\xbb\xbf\t\n\r", "empty_source", "unsupported"),
    ("fiction".encode("utf-32"), "invalid_text_encoding", "failed"),
    (b"\xff\xfe" + "fiction".encode("utf-16-le") + b"\x41", "invalid_text_encoding", "failed"),
    (b"\xc0" * 30 + b"\x98", "invalid_text_encoding", "failed"),
    ("fiction".encode("utf-16-le"), "unsupported_format", "unsupported"),
    (b"\xff\xfe\x00\x00\x00", "invalid_text_encoding", "failed"),
    (b"test\x00text", "unsupported_format", "unsupported"),
    ("test\u0085text".encode(), "unsupported_format", "unsupported"),
    (b"\x89PNG\r\n\x1a\n", "unsupported_format", "unsupported"),
    (b"\xff\xd8\xff", "unsupported_format", "unsupported"),
    (b"GIF87a matches a signature", "unsupported_format", "unsupported"),
    (b"GIF89a matches a signature", "unsupported_format", "unsupported"),
    (b"PK\x03\x04", "unsupported_format", "unsupported"),
    (b"\x1f\x8b", "unsupported_format", "unsupported"),
    (b"\x7fELF", "unsupported_format", "unsupported"),
    (b'  {"example":[0,true]}\r\n', "unsupported_format", "unsupported"),
    (b"[" * 1500 + b'{"inner":true}' + b"]" * 1500, "unsupported_format", "unsupported"),
    (b" \n<!-- license -->\n<!-- header -->\n<!DocType HTML>", "unsupported_format", "unsupported"),
    (b"<HtMl data-kind='test'>", "unsupported_format", "unsupported"),
    (b"<bOdY>", "unsupported_format", "unsupported"),
    (b"<HEAD\t>", "unsupported_format", "unsupported"),
    (b"\t<?XmL version='1.0' ?>", "unsupported_format", "unsupported"),
])
def test_refused_text_has_no_note(tmp_path, raw, reason, outcome):
    _, result = source_item(tmp_path, raw)
    assert (result.outcome, result.reason, result.note) == (outcome, reason, None)


@pytest.mark.parametrize("raw", [
    b'---\n# heading\nOrdinary prose with HTML <html> in the line.',
    b'---\n- A list\n- A second entry',
    b'---\n["example",]\n---\n',
    b'<htmlitious>an inline tag</htmlitious>',
    b'<span>Markdown with authored inline HTML</span>',
    b'```json\n{"test": 1}\n```',
    b'[NaN]',
    b"[" * 1500 + b'{"inner":true,}' + b"]" * 1500,
])
def test_literal_examples_remain_local_text(tmp_path, raw):
    _, result = source_item(tmp_path, raw)
    assert split_note(result.note["markdown"])[1].encode() == raw


def test_source_and_full_markdown_limits(tmp_path):
    path = tmp_path / "blob"
    overhead = len(render_note("", "a" * 64, MAX_MARKDOWN_BYTES, "utf8", kind="text").encode())
    for size, reason in [
        (MAX_MARKDOWN_BYTES - overhead, None),
        (MAX_MARKDOWN_BYTES - overhead + 1, "markdown_limit"),
        (MAX_SOURCE_BYTES, "markdown_limit"),
        (MAX_SOURCE_BYTES + 1, "source_limit"),
    ]:
        raw = b"a" * size
        path.write_bytes(raw)
        result = read_host_text(path, digest(raw))
        assert result.reason == reason
        if reason is None:
            assert len(result.markdown.encode()) == MAX_MARKDOWN_BYTES


TEXT_ROLE = ModelRoles(text_role=Role("text-fixture", "http://127.0.0.1", ""))
CATALOG = dict(doc_type="article", topic="Cartography", summary="A fictional note about maps.",
               tags=["maps"], people=[], organizations=[], places=[])
# The answer to the type request (SPEC-071): the type the fixtures carry, and no meeting claim.
TYPE_ANSWER = {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": CATALOG["doc_type"]}


def discovered(title, summary, quote, *, credits=(), claims=()):
    return {"fragments": [{
        "start": 1, "title": title, "summary": summary,
        "credits": list(credits), "claims": list(claims), "concepts": [], "mentions": [],
        "time_cues": [], "passages": [{"quote": quote}], "signals": [],
    }]}


def synthesized(rows, *, narrative="A fictional note about maps."):
    supported = [row for row in rows if row["quotes"]]
    refs = [next(iter(row["quotes"])) for row in supported]
    return {
        **CATALOG,
        "chapters": [{"title": "Maps", "summary": narrative, "evidence": refs,
                      "fragment_ids": [row["fragment_id"] for row in supported], "concepts": []}],
        "synthesis": {"overview": [{"statement": narrative, "evidence": refs}], "outcomes": []},
    }


def decoded_rows(user):
    return [json.loads(line) for line in user.splitlines()]


@pytest.mark.parametrize(("prefix", "reason"), [
    ("---\n# comment only", "source_frontmatter_unclosed"),
    ("---\n# ignored\n{ broken", "source_frontmatter_unclosed"),
    ("---\n%YAML 1.2\n---\nbody: value", "source_frontmatter_unclosed"),
    ("---\n%TAG !test! urn:fiction:test\na: b\n...\nBody", "source_frontmatter_unclosed"),
    ("---\n# only YAML\n...\n  \n\t", "no_eligible_text"),
    ("---\n'author':malformed\n---\n\t", "no_eligible_text"),
    ("---\nsecret: opaque\n---\n```\nliteral", "section_map_invalid"),
])
def test_no_dispatch_when_source_cannot_produce_a_map(tmp_path, monkeypatch, prefix, reason):
    monkeypatch.setattr(Role, "ask", lambda *args, **_: pytest.fail("unexpected model dispatch"))
    item, base = source_item(tmp_path, prefix.encode())
    result = describe(item, TEXT_ROLE)
    assert (result.reason, result.note, result.model) == (reason, None, None)
    assert split_note(base.note["markdown"])[1] == prefix


def covers_in_some_order(pieces, text):
    """True when the pieces, put in some order, concatenate to exactly `text`."""
    def place(position, remaining):
        if not remaining:
            return position == len(text)
        return any(text.startswith(piece, position) and place(position + len(piece), remaining[:i] + remaining[i + 1:])
                   for i, piece in enumerate(remaining) if piece not in remaining[:i])

    return place(0, list(pieces))


def test_multilingual_windows_use_only_eligible_literal_source(tmp_path, monkeypatch):
    opaque = "---\n# source-only\n%YAML 1.2\n---\n{malformed: LOCAL_HEADER_SENTINEL}\n...\n"
    title = "# Карты острова"
    claim = "Ли считает, что порт не откроется, если затихнет ветер."
    opening = (
        f"{title}\n\nАвтор: Ли\nДата: около 1902 года\n\n{claim}\n\n"
        "Ссылки: [карты](https://navigation.invalid/fiction) ![берег](../local-target).\n\n"
        "<!--mdfy:section:mdfy-smap-0-1-->\n\n"
        "Повтор. Повтор.\n\n"
    )
    padding = ("Обзор карт и берега. " * 200 + "\n\n") * 16
    tail = "Последняя глава содержит уникальный маяк."
    eligible = opening + padding + tail
    item, base = source_item(tmp_path, (opaque + eligible).encode())
    streams = []

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        assert role.name == "text-fixture"
        assert "LOCAL_HEADER_SENTINEL" not in user and "host_blob" not in user
        rows = decoded_rows(user)
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            assert "LOCAL_HEADER_SENTINEL" not in user
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FINAL_SCHEMA:
            assert all({"first", "last", "fragment_id", "title", "summary", "quotes"} <= set(row)
                       for row in rows)
            assert tail in rows[-1]["quotes"].values()
            return synthesized(rows, narrative=tail)
        assert schema == FRAGMENT_SCHEMA
        assert all(set(row) == {"candidate", "text"} for row in rows)
        text = "".join(row["text"] for row in rows)
        streams.append(text)
        first = text.startswith(title)  # the windows are in flight together: the first request is not window 1
        credits = [
            {"role": "title", "value": "Карты острова", "quote": title},
            {"role": "author", "value": "Ли", "quote": "Автор: Ли"},
            {"role": "date", "value": "около 1902 года", "quote": "Дата: около 1902 года"},
        ] if first else []
        claims = [
            {"subject": "порт", "relation": "не откроется, если", "object": "затихнет ветер",
             "attribution": "Ли считает", "quote": claim},
            {"subject": "повтор", "relation": "повторяется", "object": "строка",
             "attribution": "наблюдение", "quote": "Повтор."},
        ] if first else []
        return discovered("Карты", "Описание карт и берега.", tail if tail in text else claim,
                          claims=claims, credits=credits)

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, TEXT_ROLE)
    assert result.outcome == "done" and result.model == result.note["header"]["enriched_by"] == "text-fixture"
    # The windows are in flight together, so the requests are not in window order: together they still hold
    # every character of the eligible text exactly once, in some order that concatenates to it.
    assert len(streams) > 1 and covers_in_some_order(streams, eligible)
    header, marked = split_note(result.note["markdown"])
    assert header["section_map_version"] == 6 and header["evidence_version"] == 2
    assert not {"fragment_map", "section_toc", "document_credits", "chapters"} & header.keys()
    decoded = read_note(result.note["markdown"])
    assert decoded["source"] == (opaque + eligible).encode()
    assert decoded["eligible_start"] == len(opaque.encode())
    assert header["unmarked_body_sha256"] == digest(decoded["source"])
    first, last = decoded["fragments"][0], decoded["fragments"][-1]
    topic = next(row for row in decoded["guide"] if row["id"].startswith("t"))
    brief = next(row for row in decoded["guide"] if row["id"].startswith("b"))
    assert topic["links"] == [first["id"], last["id"]]
    assert brief["fields"]["statement"] == tail
    expected_credits = {"title": "Карты острова", "author": "Ли", "date": "около 1902 года"}
    assert {row["role"]: row["value"] for row in decoded["credits"]} == expected_credits
    lone_claim, = first["annotations"]["claims"]
    assert lone_claim[-1][0] == "Ли считает"
    assert [decoded["spans"][ref]["text"] for ref in lone_claim[4]] == [claim]
    assert all(span["start"] + decoded["fragments"][span["fragment"] - 1]["start"] >= len(opaque.encode())
               for span in decoded["spans"].values())
    assert base.note["sha256"] != result.note["sha256"]


def test_dense_text_discovery_splits_at_physical_blocks_without_repeating_source(tmp_path, monkeypatch):
    blocks = [f"Карта {index} — " + "é山 " * 115 + "\n\n" for index in range(130)]
    fence = "```\n" + "é山 " * 6000 + "\n# Inside the fence\n```\n\n"
    blocks.insert(47, fence)
    source = "".join(blocks)
    item, _ = source_item(tmp_path, source.encode())
    batches = []

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            assert "LOCAL_HEADER_SENTINEL" not in user
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FINAL_SCHEMA:
            return synthesized(decoded_rows(user))
        assert schema == FRAGMENT_SCHEMA
        rows = decoded_rows(user)
        chunks = [row["text"] for row in rows]
        assert 1 <= len(chunks) <= 48
        assert sum(map(len, chunks)) <= WINDOW_CHARACTERS
        assert [row["candidate"] for row in rows] == list(range(1, len(rows) + 1))
        batches.append(chunks)
        return discovered("Maps", "A fictional map.", chunks[0].split(" — ", 1)[0])

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, TEXT_ROLE)
    assert result.outcome == "done"
    batches.sort(key=lambda batch: blocks.index(batch[0]))  # the windows are in flight together
    assert [len(batch) for batch in batches] == [48, 48, 35]
    assert [chunk for batch in batches for chunk in batch] == blocks
    entries = read_note(result.note["markdown"])["fragments"]
    byte_offsets = [0, len("".join(blocks[:48]).encode()), len("".join(blocks[:96]).encode())]
    assert [entry["start"] for entry in entries] == byte_offsets
    assert [entry["end"] for entry in entries] == byte_offsets[1:] + [len(source.encode())]


def test_dense_candidate_limit_does_not_change_pdf_windows():
    body = ("Карта и берег. " * 22 + "\n\n") * 130
    span = {"start_byte": 0, "end_byte": len(body.encode()), "eligible": True, "page": 1}
    window, = SectionSource(body, [span]).windows()
    assert (window.end, len(window.positions)) == (len(body), 130)


def test_text_single_protected_block_keeps_existing_character_limit():
    def windows(length):
        body = "```\n" + "山" * (length - 9) + "\n```\n"
        span = {"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}
        return list(SectionSource(body, [span], paginated=False).windows())

    window, = windows(WINDOW_CHARACTERS)
    assert (window.start, window.end, window.positions) == (0, WINDOW_CHARACTERS, (0,))
    with pytest.raises(SectionMapError, match="section_map_limit"):
        windows(WINDOW_CHARACTERS + 1)


def test_restricted_text_scope_and_identity_are_rechecked(tmp_path, monkeypatch):
    item, _ = source_item(tmp_path, b"Fictional cartography reports an inlet")
    model_env = {
        "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1", "MEMORY_OS_ALLOWED_SHA256": item["sha256"],
        "MEMORY_OS_ALLOWED_MODEL": "fixture", "MEMORY_OS_TEXT_MODEL": "fixture",
        "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1", "OPENAI_API_KEY": "synthetic-only",
    }
    roles = ModelRoles.from_env(model_env)
    with pytest.raises(ModelError, match="source_not_authorized"):
        roles.authorized_text_role(item["sha256"], kind="pdf")
    with pytest.raises(ModelError, match="invalid_model_config"):
        ModelRoles.from_env(model_env | {"MEMORY_OS_PAGE_MODEL": "fixture",
                                         "MEMORY_OS_PAGE_ENDPOINT": "https://api.openai.com/v1"})
    with pytest.raises(ModelError, match="invalid_model_config"):
        ModelRoles.from_env(model_env | {"MEMORY_OS_TEXT_MODEL": "wrong"})
    with pytest.raises(ModelError, match="invalid_model_config"):
        ModelRoles.from_env(model_env | {"MEMORY_OS_TEXT_ENDPOINT": "https://other.invalid/v1"})
    monkeypatch.setattr(Role, "ask", lambda *args, **_: pytest.fail("unexpected model dispatch"))
    decoy_roles = ModelRoles.from_env(model_env | {"MEMORY_OS_ALLOWED_SHA256": "4" * 64})
    assert describe(item, decoy_roles).reason == "source_not_authorized"
    bad_provenance = item | {"provenance": json.dumps({"epoch": 3, "note_sha256": "x"})}
    assert describe(bad_provenance, roles).reason == "section_map_invalid"

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if schema == FRAGMENT_SCHEMA:
            return discovered("Map", "The text mentions an inlet.", "Fictional cartography reports an inlet")
        assert schema == FINAL_SCHEMA
        with open(item["source"], "wb") as changed:
            changed.write(b"Fictional replacement text")
        return synthesized(decoded_rows(user))

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, roles)
    assert (result.reason, result.note, result.model) == ("source_changed", None, None)


@pytest.mark.parametrize(("text", "expected"), [
    ("Island maps\nBy Mika Nen\nDate: circa 1902\n\nA fictional inlet.", "Island maps"),
    ("Island maps\n===========\n\nA fictional inlet.", "Island maps"),
    ("An ordinary sentence about an inlet.\n\nMika Nen enters the room.", None),
    ("A sentence about an inlet.\nBy Mika Nen\nDate: circa 1902", None),
])
def test_opening_title_credit_requires_a_printed_cue(tmp_path, monkeypatch, text, expected):
    item, _ = source_item(tmp_path, text.encode())
    first_line = text.splitlines()[0]

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            assert "LOCAL_HEADER_SENTINEL" not in user
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FINAL_SCHEMA:
            return synthesized(decoded_rows(user))
        assert schema == FRAGMENT_SCHEMA
        assert "opening title" in system
        return discovered("Map", "A fictional source mentions an inlet.", first_line,
                          credits=[{"role": "title", "value": first_line, "quote": first_line}])

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, TEXT_ROLE)
    assert result.outcome == "done"
    credits = read_note(result.note["markdown"])["credits"]
    assert next((row["value"] for row in credits if row["role"] == "title"), None) == expected
