"""The vocabulary the module shares with the host: trace keys with their value forms, and failure reasons.

`tests/fixtures/host_vocabulary.json` is read by the module's collectors (`tests/conftest.py`,
`tests/test_host_vocabulary.py`) and by the host's own test (`apps/server/src/PipelineVocabulary.test.ts`).
A key or reason the module emits that is not listed, or a value outside its key's form, makes the host
drop the whole trace line, or turn the reason into `invalid_response`.
"""

import json
import re
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "host_vocabulary.json"
EVENT = re.compile(r"^\[IMP:(\d{1,2})\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32})\] (.+?) *$")


def load():
    data = json.loads(FILE.read_text())
    forms = {name: re.compile(entry["pattern"]) for name, entry in data["forms"].items()}
    return data, forms


IDENTIFIER_FORMS = {"identifier", "identifier_or_none"}


def check_line(message, keys, forms, *, labels=False):
    """The problems of one trace line against the vocabulary: `(kind, key, value)` rows.

    `labels` lets an identifier carry any label: a test names its operations ("submit"), where the
    service makes them from the clock. The key must still be listed.
    """
    match = EVENT.match(message)
    if match is None:
        return []
    problems = []
    for fact in match.group(4).split(" "):
        key, separator, value = fact.partition("=")
        if not separator or "=" in value:
            problems.append(("malformed", fact, ""))
        elif key not in keys:
            problems.append(("unlisted_key", key, value))
        elif keys[key] in IDENTIFIER_FORMS and labels:
            continue
        elif not forms[keys[key]].fullmatch(value):
            problems.append(("bad_value", key, value))
    return problems


def reasons_of(message):
    match = EVENT.match(message)
    if match is None:
        return []
    return [fact.partition("=")[2] for fact in match.group(4).split(" ") if fact.startswith("reason=")]
