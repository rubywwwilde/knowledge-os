import datetime as dt
import hashlib

import pytest

from kos_graph.claims import assertion_key, canonical_json, number_canonical, read_batches
from kos_graph.errors import InputRefused

from helpers import batch, sha
import json


@pytest.mark.parametrize("raw,canon", [("1.50", "1.5"), ("007", "7"), ("-0", "0"), ("0.0", "0"), ("100", "100"),
                                        ("-3.140", "-3.14"), ("0.10", "0.1"), ("42000", "42000"), ("1.0", "1")])
def test_number_form(raw, canon):
    assert number_canonical(raw) == canon


def test_key_recipe_is_the_sha_of_the_json_array():
    vf, vt = dt.date(2026, 9, 1), dt.date(2026, 9, 30)
    key, core = assertion_key("S1", "mrr", ("number", "42000"), vf, vt, "holds at", sha("doc"))
    body = ["kos-graph.assertion/1", "S1", "mrr", ["number", "42000"], "2026-09-01", "2026-09-30", "holds at"]
    text = json.dumps(body + [sha("doc")], ensure_ascii=False, separators=(",", ":"))
    assert key == "a1:" + hashlib.sha256(text.encode()).hexdigest()
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    assert core == "c1:" + hashlib.sha256(text.encode()).hexdigest()


def test_core_ignores_the_source_and_key_does_not():
    args = ("S", "role", ("text", "Заметка"), None, dt.date(2026, 9, 1), "starts")
    k1, c1 = assertion_key(*args, sha("a"))
    k2, c2 = assertion_key(*args, sha("b"))
    assert c1 == c2 and k1 != k2


def test_time_kind_and_value_kind_change_the_key():
    base = ("S", "r", ("object", "X"), None, dt.date(2026, 9, 1))
    assert assertion_key(*base, "starts", "c")[0] != assertion_key(*base, "holds at", "c")[0]
    assert assertion_key("S", "r", ("member", ""), None, None, "holds at", "c")[0].startswith("a1:")
    assert canonical_json(["é"]) == '["é"]'


def _line(**kw):
    return json.dumps(batch(**kw))


def test_a_whole_file_is_read_and_checked_first():
    good = _line(claims=[])
    with pytest.raises(InputRefused) as e:
        read_batches(good + "\nnot json\n")
    assert e.value.reason == "not_json" and e.value.fields["line"] == 2
    bad = json.loads(good)
    bad["format"] = "other"
    with pytest.raises(InputRefused) as e:
        read_batches(json.dumps(bad))
    assert e.value.reason == "bad_format"


@pytest.mark.parametrize("mutate,reason", [
    (lambda b: b["source"].pop("file"), "bad_source"),
    (lambda b: b["source"].update(content_id="sha256:zz"), "bad_source"),
    (lambda b: b["source"].update(note_epoch=-1), "bad_source"),     # the pipeline's epochs start at 0 (SPEC-061)
    (lambda b: b["source"]["reference"].update(document_date="2026-13-01"), "bad_source"),
    (lambda b: b["source"].update(extra=1), "unknown_field"),
    (lambda b: b.update(extra=1), "unknown_field"),
    (lambda b: b.update(objects={}), "bad_shape"),
    (lambda b: b.update(claims="x"), "bad_shape"),
    (lambda b: b["claims"].append({"subject": {"ref": "a"}, "relation": "role", "bogus": 1}), "unknown_field"),
    (lambda b: b["claims"].append("x"), "bad_shape"),
])
def test_file_faults(mutate, reason):
    b = json.loads(_line())
    mutate(b)
    with pytest.raises(InputRefused) as e:
        read_batches(json.dumps(b))
    assert e.value.reason == reason
