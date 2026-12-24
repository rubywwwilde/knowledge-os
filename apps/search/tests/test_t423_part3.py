"""SPEC-338 part 3 (AC-5): a recording is named as such to the writer and the check, and only a recording. Invented data."""
from __future__ import annotations

import hashlib
import json

from kos_search import answer as A


def passage(n, kind, topic, context, text):
    return {"n": n, "topic": topic, "context": context, "text": text, "kind": kind, "truncated": False, "sentWhole": True}


REC = passage(1, "media", None, "Time Contents", "добрый день это Айдос я привезу доски в среду")
TXT = passage(2, "text", "Список", "Список", "Чайник, кружки, печенье.")
FILE = passage(1, "text", None, "Time Contents", "добрый день это Айдос я привезу доски в среду")
RULE_WORDS = "A passage whose header says `recording` is a machine's transcript of speech."
CHECK_WORDS = "Recordings. A passage whose header says `recording` is a machine's transcript that does not mark who is speaking."
TODO = [{"text": "Айдос привезёт доски «в среду».", "cites": [1], "marks": ["quote_not_verbatim"]}]
LINKS = ['[G1] task "x" — about → person "y" | passage 1']
# The requests built before part 3, for passages with no recording: their SHA-256 (JSON, `ensure_ascii=False`) is fixed here.
WRITER_DIGEST = "951aa3d8ca50e88ada8ebe953649d7deb60205e89ccabc8404504156ddd16fdf"
CHECK_DIGEST = "477439485d42e14f889531500deec04a376f2aef494a2a52813ec8c465dbefbd"


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False).encode()).hexdigest()


def test_versions():
    assert A.PROMPT_VERSION == "a14" and A.CHECK_VERSION == "c6"


def test_a_recording_is_named_in_header_writer_and_check():
    w = A.messages_for("Кто привезёт доски?", [REC, TXT], None, "cyrillic", False)
    assert "[1] topic: - | place: - | context: Time Contents | recording, speakers not marked\n" in w[1]["content"]
    assert "[2] topic: Список | place: - | context: Список\n" in w[1]["content"]
    assert RULE_WORDS in w[0]["content"]
    assert w[0]["content"].index(RULE_WORDS) > w[0]["content"].index("- `facts` lists the numbers")
    assert w[0]["content"].index(RULE_WORDS) < w[0]["content"].index("- When the passages answer part")
    c = A.check_messages([{"text": "Айдос привезёт доски.", "cites": [1], "marks": []}], None, [REC, TXT], {})
    assert CHECK_WORDS in c[0]["content"]
    assert c[0]["content"].index(CHECK_WORDS) < c[0]["content"].index("Marks. ")
    assert "recording, speakers not marked" in c[1]["content"]


def test_a_recording_after_a_text_file_still_brings_the_rule_and_the_paragraph():
    later = dict(REC, n=2)
    first = dict(TXT, n=1)
    w = A.messages_for("Кто?", [first, later], None, "cyrillic", False)
    assert RULE_WORDS in w[0]["content"] and "[2] topic: - | place: - | context: Time Contents | recording, speakers not marked" in w[1]["content"]
    assert CHECK_WORDS in A.check_messages(TODO, None, [first, later], {})[0]["content"]


def test_without_a_recording_the_requests_are_those_of_before_part_3():
    for passages in ([FILE, TXT], [TXT]):
        assert RULE_WORDS not in A.messages_for("Кто?", passages, None, None, True)[0]["content"]
        assert CHECK_WORDS not in A.check_messages(TODO, None, passages, {})[0]["content"]
    writers = [A.messages_for("Кто?", [FILE, TXT], links, script, other)
               for script, other in ((None, True), ("cyrillic", False), ("latin", True)) for links in (None, LINKS)]
    assert digest(writers) == WRITER_DIGEST
    assert digest(A.check_messages(TODO, "что-то", [FILE, TXT], {})) == CHECK_DIGEST
