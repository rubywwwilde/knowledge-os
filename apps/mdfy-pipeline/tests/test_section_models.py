import json
import time
from dataclasses import replace

import pytest

from memory_os import section_models
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_models import SectionModels


DIGEST = "1" * 64
DESCRIPTION = dict(doc_type="article", topic="Topic", summary="Summary", tags=["tag"],
                   people=[], organizations=[], places=[])


@pytest.fixture
def models(monkeypatch):
    calls = []
    events = []

    def ask(role, system, user, schema, timeout, **_):
        records = [json.loads(line) for line in user.split("\n")]
        calls.append((records, user, timeout))
        if schema == section_models.SECTION_SCHEMA:
            return {"sections": [{"start": 1, "title": "First", "summary": "Summary", "keywords": ["First"],
                                  "credits": [], "claims": []}]}
        return DESCRIPTION

    monkeypatch.setattr(Role, "ask", ask)
    roles = ModelRoles(text_role=Role("fixture", "http://127.0.0.1", ""))
    instance = SectionModels(roles, DIGEST, lambda _, name, **data: events.append((name, data)),
                             time.monotonic() + 30)
    return instance, calls, events


def _toc(count, summary):
    return {f"id-{i}": dict(title="Title", summary=summary, keywords=["key"],
                            eligible_bytes=100, local_bytes=5, first_page=1, last_page=2,
                            anchor="#id", start_byte=0, end_byte=105,
                            credits=[{"value": "non-reduction credit"}],
                            claims=[{"evidence": {"quote": "non-reduction quote"}}])
            for i in range(1, count + 1)}


def test_discovery_sends_exact_text_and_synthesis_sends_only_toc_fields(models):
    instance, calls, _ = models
    chunks = [(1, "First — α\n\n"), (2, "Second \"quoted\"")]
    assert instance.discover(chunks)[0]["title"] == "First"
    assert [(row["candidate"], row["text"]) for row in calls[0][0]] == chunks
    assert all(row["keyword_options"] and all(term in row["text"] for term in row["keyword_options"])
               for row in calls[0][0])
    assert 0 < calls[0][2] <= 30

    assert instance.synthesize(_toc(1, "Summary")) == {
        "doc_type": "article", "topic": "Topic", "summary": "Summary", "tags": ["tag"],
        "enriched_by": "fixture",
    }
    assert calls[1][0] == [{"id": "id-1", "title": "Title", "summary": "Summary", "keywords": ["key"],
                            "eligible_bytes": 100, "local_bytes": 5}]


def test_rare_glossary_term_survives_frequent_surrounding_prose(models):
    instance, calls, _ = models
    body = "1. Nacre\nDefinition of the first material.\n2. Feldspar\n" + "Quartz Mineral " * 30
    instance.discover([(1, body)])
    options = calls[0][0][0]["keyword_options"]
    assert "Nacre" in options and "Feldspar" in options
    assert all(term in body and "\n" not in term for term in options)


def test_synthesis_dispatches_catalog_limits_and_accepts_their_boundaries(models, monkeypatch):
    instance, _, _ = models
    answer = {
        **DESCRIPTION, "topic": "t" * 300, "summary": "s" * 2000,
        "tags": ["t" * 118 + f"{index:02}" for index in range(12)],
        "people": [f"Person {index}" for index in range(60)],
    }

    def ask(role, system, user, schema, timeout, **_):
        fields = schema["properties"]
        assert fields["topic"] == {"type": "string", "minLength": 1, "maxLength": 300}
        assert fields["summary"] == {"type": "string", "minLength": 1, "maxLength": 2000}
        entries = {"type": "string", "minLength": 1, "maxLength": 120}
        assert fields["tags"] == {"type": "array", "minItems": 1, "maxItems": 12, "items": entries}
        for key in ("people", "organizations", "places"):
            assert fields[key] == {"type": "array", "minItems": 0, "maxItems": 60, "items": entries}
        return answer

    monkeypatch.setattr(Role, "ask", ask)
    assert instance.synthesize(_toc(1, "Summary")) == {
        **{key: value for key, value in answer.items() if value}, "enriched_by": "fixture",
    }


@pytest.mark.parametrize("field, invalid", [
    ("topic", "t" * 301), ("summary", "s" * 2001), ("tags", []),
    ("tags", ["tag"] * 13), ("people", ["Person"] * 61), ("places", ["p" * 121]),
])
def test_synthesis_rejects_out_of_bounds_provider_answers(models, monkeypatch, field, invalid):
    instance, _, _ = models
    monkeypatch.setattr(Role, "ask", lambda *args, **_: {**DESCRIPTION, field: invalid})
    with pytest.raises(ModelError, match="section_map_invalid"):
        instance.synthesize(_toc(1, "Summary"))


def test_reduction_preserves_exact_coverage_across_multiple_rounds(models, monkeypatch):
    instance, calls, events = models
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 700)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 250)
    instance.synthesize(_toc(19, "я" * 380))  # First level is all singletons.
    assert all(len(message) <= 700 for _, message, _ in calls)
    level = [data for name, data in events if name == "SECTION_MODEL_REQUEST"]
    first = [data for data in level if data["level"] == 1]
    # The level's groups are in flight together, so their requests are not in group order.
    assert sorted((data["first"], data["last"]) for data in first) == [(i, i) for i in range(1, 20)]
    assert sorted(row["id"] for records, _, _ in calls[:19] for row in records) == sorted(
        f"id-{i}" for i in range(1, 20))
    assert {data["level"] for data in level} >= {1, 2, 3}
    for records, _, _ in calls[19:]:
        assert len(records) > 1
        assert all(row["description"] == DESCRIPTION for row in records)
        assert all(x["last"] + 1 == y["first"] for x, y in zip(records, records[1:]))
    assert level[-1]["first"] == 1 and level[-1]["last"] == 19 and level[-1]["final_round"] == 1


def test_call_budget_and_source_guard_are_shared_by_both_passes(models, monkeypatch):
    instance, calls, _ = models
    guard_calls = []
    instance.check_source = lambda: guard_calls.append(True)
    monkeypatch.setattr(section_models, "TEXT_CALLS", 2)
    instance.discover([(1, "First")])
    instance.synthesize(_toc(1, "Summary"))
    with pytest.raises(ModelError, match="model_budget"):
        instance.discover([(1, "First")])
    assert len(calls) == len(guard_calls) == 2


def test_refuses_changed_source_between_passes(models):
    instance, calls, _ = models
    instance.discover([(1, "First")])

    def changed():
        raise ModelError("source_changed")

    instance.check_source = changed
    with pytest.raises(ModelError, match="source_changed"):
        instance.synthesize(_toc(1, "Summary"))
    assert len(calls) == 1


def test_expired_deadline_stops_dispatch_and_publication(models):
    instance, calls, _ = models
    instance.deadline = time.monotonic()
    with pytest.raises(ModelError, match="model_budget"):
        instance.discover([(1, "First")])
    with pytest.raises(ModelError, match="model_budget"):
        instance.check_deadline()
    assert calls == []


def test_restricted_recipient_is_rechecked_at_dispatch(models):
    instance, calls, _ = models
    instance.roles = replace(instance.roles, allowed_digest=DIGEST, allowed_model="fixture")
    with pytest.raises(ModelError, match="invalid_model_config"):
        instance.discover([(1, "First")])
    instance.digest = "2" * 64
    with pytest.raises(ModelError, match="source_not_authorized"):
        instance.discover([(1, "First")])
    assert calls == []


def test_rejects_oversize_intermediate_records_and_invalid_answers(models, monkeypatch):
    instance, calls, _ = models
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 300)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 100)
    # This test is about the record limit, not concurrency: one group at a time keeps its exact count. With
    # six in flight the second group's request may or may not be sent before the first group fails.
    monkeypatch.setattr(SectionModels, "in_flight", property(lambda self: 1))
    with pytest.raises(ModelError, match="section_map_invalid"):
        instance.synthesize(_toc(2, "A" * 130))
    assert len(calls) == 1

    monkeypatch.setattr(Role, "ask", lambda *args, **_: {"sections": [], "unexpected": "value"})
    with pytest.raises(ModelError, match="section_map_invalid"):
        instance.discover([(1, "First")])
    with pytest.raises(ModelError, match="section_map_invalid"):
        instance.synthesize(_toc(1, "Summary"))


def test_native_transport_retry_counts_each_dispatch_and_rechecks_the_source(models, monkeypatch):
    instance, _, events = models
    instance.kind = "text"
    guards = []
    calls = []
    instance.check_source = lambda: guards.append(True)
    def ask(role, system, user, schema, timeout, **_):
        calls.append(user)
        if len(calls) == 1:
            raise ModelError("model_unreachable")
        return {"ok": True}
    monkeypatch.setattr(Role, "ask", ask)
    assert instance._ask("system", "same", {}, phase="discovery") == {"ok": True}
    assert calls == ["same", "same"] and len(guards) == instance.calls == 2
    assert [name for name, _ in events].count("SECTION_MODEL_RETRY") == 1


def test_native_retry_cannot_exceed_model_budget(models, monkeypatch):
    instance, _, _ = models
    instance.kind = "text"
    monkeypatch.setattr(section_models, "TEXT_CALLS", 1)
    def unreachable(*args, **kwargs):
        raise ModelError("model_unreachable")
    monkeypatch.setattr(Role, "ask", unreachable)
    with pytest.raises(ModelError, match="model_budget"):
        instance._ask("system", "record", {})
    assert instance.calls == 1
