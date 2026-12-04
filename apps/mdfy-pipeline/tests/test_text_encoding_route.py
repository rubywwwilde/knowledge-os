"""SPEC-023: the text route reads an older encoding, says how it was established, and maps evidence to source bytes."""

import hashlib
import json
import logging
import re
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest
import text_encoding_fixtures as fixtures
from compact_note_reader import read_note, source_range

from memory_os import door_steps
from memory_os.converters.text import TextConversionError, convert_text, normalize_text
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.reader import read_host_text
from test_text_route import (
    FRAGMENT_SCHEMA, FINAL_SCHEMA, TEXT_ROLE, TYPE_ANSWER, TYPE_SCHEMA, decoded_rows, discovered, synthesized)

NEW = "MEMORY_OS_LEGACY_TEXT_ENCODING"
OLD = "MEMORY_OS_CSV_LEGACY_ENCODING"
EVENT = re.compile(r"\[IMP:(\d+)\]\[(\w+)\]\[([A-Z_]+)\] (.*)")
FIXTURES = {item.name: item for item in fixtures.small()}
READABLE = [item for item in fixtures.small() if item.encoding]
REFUSED = [item for item in fixtures.small() if not item.encoding]


@pytest.fixture(autouse=True)
def clean_setting(monkeypatch):
    monkeypatch.delenv(NEW, raising=False)
    monkeypatch.delenv(OLD, raising=False)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(tmp_path, caplog, data):
    path = tmp_path / "source.bin"
    path.write_bytes(data)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="memory_os.reader"):
        result = read_host_text(path, digest(data))
    events = []
    for record in caplog.records:
        found = EVENT.search(record.getMessage())
        if found:
            facts = dict(pair.split("=", 1) for pair in found.group(4).split() if "=" in pair)
            events.append((int(found.group(1)), found.group(3), facts))
    return result, events


def blocks(events):
    return [block for _, block, _ in events]


def fact(events, block):
    return next(facts for _, name, facts in events if name == block)


@pytest.mark.parametrize("item", READABLE, ids=lambda item: item.name)
def test_a_readable_old_encoding_gives_the_twin_body_and_names_the_encoding(tmp_path, caplog, item):
    result, events = read(tmp_path, caplog, item.data)
    assert result.reason is None, item.name
    header, body = split_note(result.markdown)
    assert header["source_encoding"] == item.encoding and header["source_encoding_basis"] == item.basis
    assert header["converter"] == "utf8" and header["kind"] == "text" and header["media_type"] == "text/plain"
    assert header["sha256"] == digest(item.data) and header["size_bytes"] == len(item.data)
    assert list(header)[-2:] == ["source_encoding", "source_encoding_basis"]
    assert body.encode() == item.twin.replace(b"\r\n", b"\n")
    normalized = fact(events, "TEXT_NORMALIZED")
    assert (normalized["encoding"], normalized["basis"]) == (item.encoding, item.basis)
    assert normalized["raw_bytes"] == str(len(item.data))
    weighed = [facts for _, name, facts in events if name == "ENCODING_WEIGHED"]
    if item.basis in ("letters", "guessed"):
        assert len(weighed) == 1 and weighed[0]["encoding"] == item.encoding and weighed[0]["basis"] == item.basis
        assert blocks(events).index("ENCODING_WEIGHED") < blocks(events).index("TEXT_NORMALIZED")
        assert set(weighed[0]) == {"words_1251", "odd_1251", "words_1252", "odd_1252", "veto_1251",
                                   "encoding", "basis", "operation_id", "sha256", "reader"}
    else:
        assert not weighed
    assert events[-1][1] == "FINISHED" and events[-1][2]["outcome"] == "success"


def test_ac_1_ac_2_the_weighing_counts_tell_the_two_readings_apart(tmp_path, caplog):
    for name, side, other in (("ru-1251.txt", "1251", "1252"), ("fr-1252.txt", "1252", "1251"),
                              ("de-1252.md", "1252", "1251")):
        _, events = read(tmp_path, caplog, FIXTURES[name].data)
        weighed = fact(events, "ENCODING_WEIGHED")
        assert weighed[f"odd_{side}"] == "0" and int(weighed[f"odd_{other}"]) * 20 > int(weighed[f"words_{other}"])


def test_ac_2_no_cyrillic_letter_enters_a_western_note(tmp_path, caplog):
    for name in ("fr-1252.txt", "de-1252.md", "en-1252-symbols.txt"):
        body = split_note(read(tmp_path, caplog, FIXTURES[name].data)[0].markdown)[1]
        assert not re.search("[Ѐ-ӿ]", body)


def test_ac_3_the_one_a9_byte_reads_as_a_copyright_sign(tmp_path, caplog):
    item = FIXTURES["en-a9.txt"]
    assert len(item.data) == 47_535 and item.data.count(b"\xa9") == 1
    result, events = read(tmp_path, caplog, item.data)
    body = split_note(result.markdown)[1]
    assert body.count("©") == 1 and body.encode() == item.twin
    assert "ENCODING_WEIGHED" not in blocks(events)
    assert fact(events, "TEXT_NORMALIZED")["raw_bytes"] == "47535"
    assert (fact(events, "TEXT_NORMALIZED")["encoding"], fact(events, "TEXT_NORMALIZED")["basis"]) == \
        ("windows-1251", "identical")


@pytest.mark.parametrize("item", REFUSED, ids=lambda item: item.name)
def test_a_refused_file_has_a_reason_a_check_and_no_note(tmp_path, caplog, item):
    result, events = read(tmp_path, caplog, item.data)
    assert (result.reason, result.markdown) == (item.reason, None), item.name
    failed = next(facts for importance, block, facts in events if block == "FAILED")
    assert failed["reason"] == item.reason and failed["check"] == item.check
    assert blocks(events).count("FAILED") == 1 and events[-1][1] == "FINISHED"
    if item.check == "encoding_unknown":
        weighed = fact(events, "ENCODING_WEIGHED")
        assert "encoding" not in weighed and "basis" not in weighed
        assert blocks(events).index("ENCODING_WEIGHED") < blocks(events).index("FAILED")
        assert failed["error_class"] == "DecodeRefusal"
    else:
        assert "ENCODING_WEIGHED" not in blocks(events)
    assert "TEXT_NORMALIZED" not in blocks(events)


def test_ac_5_the_kazakh_files_show_the_veto(tmp_path, caplog):
    for name in ("kk-kz1048.txt", "ru-with-kk.txt"):
        _, events = read(tmp_path, caplog, FIXTURES[name].data)
        assert fact(events, "ENCODING_WEIGHED")["veto_1251"] in ("south_slavic", "ukrainian_mix")


def test_a_text_refused_at_the_door_is_a_failed_or_unsupported_item(tmp_path):
    from test_text_route import source_item
    for item in REFUSED:
        _, step = source_item(tmp_path, item.data)
        assert (step.reason, step.note) == (item.reason, None)
        assert step.outcome == ("unsupported" if item.reason == "unsupported_format" else "failed")


def test_a_utf8_note_is_unchanged_and_says_nothing_of_encodings(tmp_path, caplog):
    for data, encoding, basis in ((fixtures.RU[0].encode(), "utf-8", "valid_utf8"),
                                  (b"\xef\xbb\xbf" + fixtures.RU[0].encode() + b"\r\n", "utf-8-bom",
                                   "byte_order_mark")):
        result, events = read(tmp_path, caplog, data)
        header, _ = split_note(result.markdown)
        assert set(header) == {"kind", "media_type", "sha256", "size_bytes", "converter"}
        assert (fact(events, "TEXT_NORMALIZED")["encoding"], fact(events, "TEXT_NORMALIZED")["basis"]) == \
            (encoding, basis)
        assert "ENCODING_WEIGHED" not in blocks(events)
    for item in READABLE:  # a UTF-8 twin reads alike, bodies equal
        if item.name.startswith(("ru-1251", "fr-", "de-")):
            twin = read(tmp_path, caplog, item.twin)[0]
            old = read(tmp_path, caplog, item.data)[0]
            assert split_note(twin.markdown)[1] == split_note(old.markdown)[1]
            assert "source_encoding" not in split_note(twin.markdown)[0]


# -- AC-6: the setting ---------------------------------------------------------------------------


def encoding_and_basis(result):
    header = split_note(result.markdown)[0]
    return header["source_encoding"], header["source_encoding_basis"]


def test_ac_6_the_setting_chooses_the_mode_for_texts(tmp_path, caplog, monkeypatch):
    ru, fr, only98 = FIXTURES["ru-1251.txt"].data, FIXTURES["fr-1252.txt"].data, FIXTURES["only-98.txt"].data
    utf8 = fixtures.RU[0].encode()

    def run(data, **environ):
        for key in (NEW, OLD):
            monkeypatch.delenv(key, raising=False)
        for key, value in environ.items():
            monkeypatch.setenv({"new": NEW, "old": OLD}[key], value)
        return read(tmp_path, caplog, data)

    assert encoding_and_basis(run(ru, new="auto")[0]) == ("windows-1251", "letters")
    assert encoding_and_basis(run(fr, new="auto")[0]) == ("windows-1252", "letters")
    assert encoding_and_basis(run(fr, new="windows-1251")[0]) == ("windows-1251", "setting")
    assert encoding_and_basis(run(ru, new="windows-1252")[0]) == ("windows-1252", "setting")
    result, events = run(only98, new="windows-1251")
    assert result.reason == "invalid_text_encoding" and fact(events, "FAILED")["check"] == "undefined_byte"
    assert "ENCODING_WEIGHED" not in blocks(events)
    for data in (ru, fr):
        result, events = run(data, new="none")
        assert result.reason == "invalid_text_encoding" and fact(events, "FAILED")["check"] == "legacy_off"
    # the CSV name alone behaves as SPEC-019 says for it
    assert encoding_and_basis(run(ru, old="windows-1251")[0]) == ("windows-1251", "setting")
    result, events = run(ru, old="none")
    assert fact(events, "FAILED")["check"] == "legacy_off"
    # a bad value or two names that disagree: refused for a file that reaches the fallback, not for UTF-8
    for environ in ({"new": "koi8"}, {"new": "auto", "old": "none"}, {"old": "auto"}):
        for data in (ru, fr, only98):
            result, events = run(data, **environ)
            assert (result.reason, result.markdown) == ("text_setting_invalid", None)
            failed = fact(events, "FAILED")
            assert failed["error_class"] == "SettingInvalid" and "check" not in failed
            assert "ENCODING_WEIGHED" not in blocks(events)
        result, events = run(utf8, **environ)
        assert result.reason is None
        assert fact(events, "TEXT_NORMALIZED")["basis"] == "valid_utf8"
    assert run(ru, new="none", old="none")[0].reason == "invalid_text_encoding"


def test_a_text_setting_invalid_is_a_failed_outcome(tmp_path, monkeypatch):
    from test_text_route import source_item
    monkeypatch.setenv(NEW, "koi8")
    _, step = source_item(tmp_path, FIXTURES["ru-1251.txt"].data)
    assert (step.outcome, step.reason, step.note) == ("failed", "text_setting_invalid", None)


# -- the converter functions ---------------------------------------------------------------------


def test_normalize_text_keeps_its_signature_and_decodes_the_old_encodings():
    item = FIXTURES["ru-1251.md"]
    assert normalize_text(item.data) == item.twin.decode()
    with pytest.raises(TextConversionError) as caught:
        normalize_text(FIXTURES["ru-98.txt"].data)
    assert (caught.value.args[0], caught.value.check) == ("invalid_text_encoding", "encoding_unknown")
    assert convert_text(item.data, digest(item.data)).encoding == "windows-1251"  # promotion of an `unknown` item


def test_line_ends_of_every_encoding_fold_to_lf(tmp_path, caplog):
    mixed = "Заметка\r\nвторая строка\rтретья\nчетвёртая\r\n"
    for data in (mixed.encode("cp1251"), b"\xff\xfe" + mixed.encode("utf-16-le"),
                 b"\xfe\xff" + mixed.encode("utf-16-be")):
        body = split_note(read(tmp_path, caplog, data)[0].markdown)[1]
        assert body == "Заметка\nвторая строка\nтретья\nчетвёртая\n"


# -- AC-9: evidence to source bytes --------------------------------------------------------------


def brute_force_cuts(header, source):
    """Every cut of the source that falls between two units, with the body bytes before it: found by decoding."""
    encoding = header.get("source_encoding", "utf-8")
    codec = {"windows-1251": "cp1251", "windows-1252": "cp1252"}.get(encoding, encoding)
    mark = 2 if encoding.startswith("utf-16") else 3 if source.startswith(b"\xef\xbb\xbf") else 0
    cuts = {}
    for stop in range(mark, len(source) + 1):
        try:
            prefix = source[mark:stop].decode(codec)
        except UnicodeDecodeError:
            continue
        if prefix.endswith("\r") and stop < len(source) and source[mark:stop + 2].decode(codec, "ignore").startswith(
                prefix[:-1] + "\r\n"):
            continue  # between the CR and the LF of one line end
        cuts[stop] = len(prefix.replace("\r\n", "\n").replace("\r", "\n").encode())
    return cuts


def fold(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


MAPPED = ["ru-1251.txt", "fr-1252.txt", "utf16le.txt", "en-a9.txt"]


@pytest.mark.parametrize("name", MAPPED)
def test_ac_9_every_boundary_of_the_body_maps_to_exact_source_bytes(tmp_path, caplog, name):
    data = FIXTURES[name].data if name != "en-a9.txt" else FIXTURES[name].data[:3000]
    if name == "en-a9.txt":
        data = data + b"\r\n\xa9 end \r\n"
    result, _ = read(tmp_path, caplog, data)
    header, body = split_note(result.markdown)
    codec = {"windows-1251": "cp1251", "windows-1252": "cp1252"}.get(header.get("source_encoding", "utf-8"),
                                                                     header.get("source_encoding", "utf-8"))
    mark = 2 if header.get("source_encoding", "").startswith("utf-16") else 0
    raw_body = body.encode()
    cuts = brute_force_cuts(header, data)
    by_body = {}
    for stop, size in cuts.items():
        by_body.setdefault(size, []).append(stop)
    boundaries = [0]
    for char in body:
        boundaries.append(boundaries[-1] + len(char.encode()))
    assert boundaries[-1] == len(raw_body)
    for index in boundaries:
        start, _ = source_range(header, data, index, index)
        assert fold(data[mark:start].decode(codec)).encode() == raw_body[:index]
        assert start in by_body[index]
    # a range: the mapped bytes decoded and folded equal the body bytes
    step = max(1, len(boundaries) // 60)
    for first in range(0, len(boundaries) - 1, step):
        for last in (first + 1, min(len(boundaries) - 1, first + 7)):
            low, high = source_range(header, data, boundaries[first], boundaries[last])
            assert fold(data[low:high].decode(codec)).encode() == raw_body[boundaries[first]:boundaries[last]]
            # the independent implementation: the largest cut at or before the start, the smallest at or after the end
            assert low == max(stop for stop, size in cuts.items() if size <= boundaries[first])
            assert high == min(stop for stop, size in cuts.items() if size >= boundaries[last])
    # a UTF-8 source with a mark and CR LF: offsets differ from the source's, the mapping finds them
    assert source_range({}, b"\xef\xbb\xbfa\r\nb", 0, 2) == (3, 6)


def test_the_mapping_of_a_bare_cr_and_of_a_surrogate_pair():
    header = {"source_encoding": "utf-16-le"}
    source = b"\xff\xfe" + "a\rb😀c\r\n".encode("utf-16-le")
    assert source_range(header, source, 1, 2) == (4, 6)  # the bare CR is the body's LF
    assert source_range(header, source, 3, 7) == (8, 12)  # the pair is four bytes in the source, four in the body
    assert source_range(header, source, 8, 9) == (14, 18)  # CR LF is one unit of four bytes
    assert source_range(header, source, 9, 9) == (18, 18)  # the end of the body is the end of the source


def described(tmp_path, monkeypatch, data, roles=TEXT_ROLE):
    path = tmp_path / "host_blob"
    path.write_bytes(data)
    item = {"kind": "text", "source": str(path), "sha256": digest(data), "epoch": 4}
    step = door_steps.convert(item, ModelRoles(), lambda *args, **kwargs: None)
    item.update(note=json.dumps(step.note), provenance=json.dumps(step.provenance))
    body = split_note(step.note["markdown"])[1]
    quote = next(q for line in body.split("\n") for words in [line.split(" ")] for i in range(len(words) - 2)
                 for q in [" ".join(words[i:i + 3])] if body.count(q) == 1)

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FINAL_SCHEMA:
            return synthesized(decoded_rows(user))
        assert schema == FRAGMENT_SCHEMA
        return discovered("Port", "A fictional port.", quote)

    monkeypatch.setattr(Role, "ask", ask)
    return item, door_steps.describe(item, roles, lambda *args, **kwargs: None, monotonic() + 30)


@pytest.mark.parametrize("name", ["ru-1251.txt", "fr-1252.txt", "utf16le.txt", "en-a9.txt"])
def test_ac_9_a_described_note_keeps_the_encoding_keys_and_its_spans_map_to_source_bytes(tmp_path, monkeypatch, name):
    item = FIXTURES[name]
    row, result = described(tmp_path, monkeypatch, item.data)
    assert result.outcome == "done", result.reason
    header, _ = split_note(result.note["markdown"])
    assert header["section_map_version"] == 6 and header["evidence_version"] == 2
    assert (header["source_encoding"], header["source_encoding_basis"]) == (item.encoding, item.basis)
    decoded = read_note(result.note["markdown"])
    assert decoded["header"]["source_encoding"] == item.encoding
    codec = {"windows-1251": "cp1251", "windows-1252": "cp1252"}.get(item.encoding, item.encoding)
    mark = 2 if item.encoding.startswith("utf-16") else 0
    assert decoded["spans"]
    for span in decoded["spans"].values():
        offset = decoded["fragments"][span["fragment"] - 1]["start"]
        low, high = source_range(header, item.data, offset + span["start"], offset + span["end"])
        assert fold(item.data[low:high].decode(codec)) == span["text"]
        assert low >= mark
    assert fold(item.data[mark:].decode(codec)).encode() == decoded["source"]


def test_a_change_of_setting_between_conversion_and_description_fails_the_description(tmp_path, monkeypatch):
    item = FIXTURES["ru-1251.txt"]
    row, first = described(tmp_path, monkeypatch, item.data)
    assert first.outcome == "done"
    calls = []
    monkeypatch.setattr(Role, "ask", lambda *args, **_: calls.append(args) or pytest.fail("a model request was made"))
    monkeypatch.setenv(NEW, "none")
    again = door_steps.describe(row, TEXT_ROLE, lambda *args, **kwargs: None, monotonic() + 30)
    assert (again.outcome, again.reason, again.note) == ("failed", "invalid_text_encoding", None)
    monkeypatch.setenv(NEW, "koi8")
    again = door_steps.describe(row, TEXT_ROLE, lambda *args, **kwargs: None, monotonic() + 30)
    assert (again.outcome, again.reason) == ("failed", "text_setting_invalid")
    monkeypatch.setenv(NEW, "windows-1252")  # another reading of the same bytes is another note
    again = door_steps.describe(row, TEXT_ROLE, lambda *args, **kwargs: None, monotonic() + 30)
    assert (again.outcome, again.reason) == ("failed", "section_map_invalid")
    assert calls == []


def test_the_choice_does_not_depend_on_the_hash_seed(tmp_path):
    path = tmp_path / "fr.txt"
    path.write_bytes(fixtures.large("fr", 400_000))
    code = ("import hashlib,sys;from memory_os.reader import read_host_text;d=open(sys.argv[1],'rb').read();"
            "r=read_host_text(sys.argv[1],hashlib.sha256(d).hexdigest());"
            "print(r.reason, hashlib.sha256(r.markdown.encode()).hexdigest())")
    runs = {subprocess.run([sys.executable, "-B", "-c", code, str(path)], capture_output=True, text=True, check=True,
                           env={"PYTHONHASHSEED": seed, "PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}).stdout
            for seed in ("1", "12345")}
    assert len(runs) == 1 and runs.pop().startswith("None ")
