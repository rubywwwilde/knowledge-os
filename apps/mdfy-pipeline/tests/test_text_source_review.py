import json
from types import SimpleNamespace

import pytest

from memory_os import text_source_review as review
from memory_os.model_roles import ModelError
from memory_os.text_synthesis import synthesize_text


EARLY = "Ira: I'll mail the sketches. I hope the permit is issued by June.\n"
LATE = "Rémi: I will test the wells by Friday. We could lease meters or install owned meters.\n"


def _input():
    local = "---\nsecret: local-only\n---\n"
    body = local + EARLY + LATE
    start = len(local.encode())
    mid = start + len(EARLY.encode())
    end = len(body.encode())
    spans = [{"start_byte": 0, "end_byte": start, "eligible": False},
             {"start_byte": start, "end_byte": end, "eligible": True}]
    fragments = {
        "fragment-1": {"title": "Plans", "summary": "Permit and sketches.", "start_byte": 0,
                       "end_byte": mid, "passages": [_link("fragment-1", start, EARLY.strip())]},
        "fragment-2": {"title": "Meters", "summary": "Meter options and tests.", "start_byte": mid,
                       "end_byte": end, "passages": [_link("fragment-2", mid, LATE.strip())]},
    }
    return body, spans, fragments


def _link(fragment, start, text):
    return {"fragment_id": fragment, "source": "native", "start_byte": start,
            "end_byte": start + len(text.encode()), "quote": text}


def _ref(row, quote):
    return {"row": row, "quote": quote}


def _field(value, ref):
    return {"value": value, "evidence": [ref]}


def _outcome(statement, evidence, **fields):
    return {"kind": "action", "statement": statement, "evidence": [evidence],
            **dict.fromkeys(review.QUALIFIERS), **fields}


def _empty():
    return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}


class _Model:
    roles = SimpleNamespace(text="fictional-model")

    def __init__(self):
        self.batches = []

    def _ask(self, prompt, user, schema, **facts):
        rows = [json.loads(line) for line in user.splitlines()]
        if not facts.get("source_review"):
            first = "fragment-1:1"
            return {
                "chapters": [{"title": "Sketches", "summary": "Mailing the sketches.",
                              "fragment_ids": ["fragment-1"], "evidence": [first], "concepts": []}],
                "synthesis": {"overview": [{"statement": "Mail the sketches by June.", "evidence": [first]}],
                              "outcomes": [{"kind": "action", "statement": "Ira will mail the sketches.",
                                            "evidence": [first], "modality": "promise", "certainty": "explicit",
                                            "due": _field("by June", first),
                                            "actor": _field("Ira", first), "attribution": None}]},
                "doc_type": "meeting_notes", "topic": "Sketches and permits",
                "summary": "Ira will mail the sketches by June.", "tags": [],
                "people": [], "organizations": [], "places": [],
            }
        assert "local-only" not in user
        self.batches.append(rows)
        return self.review(rows)

    def review(self, rows):
        return _empty()


def _trace(*args, **facts):
    pass


def test_final_review_checks_actual_operations_and_local_contrasts():
    class Model(_Model):
        def review(self, rows):
            assert rows[-1]["local_concepts"] == {"f1": [], "f2": []}
            early = _ref("r1", "Ira: I'll mail the sketches.")
            permit = _ref("r1", "I hope the permit is issued by June.")
            late = _ref("r2", "Rémi: I will test the wells by Friday.")
            meters = _ref("r2", "We could lease meters or install owned meters.")
            return {
                "chapters": [{"id": "c1", "edit": "extend",
                              "row": {"title": "Sketches, permits and meters",
                                      "summary": "Ira will mail sketches. Rémi will test wells. Leasing and ownership are open options.",
                                      "evidence": [late, meters], "concepts": []}}],
                "overview": [{"id": "s1", "edit": "replace",
                              "row": {"statement": "Ira will mail the sketches. June is a target for the permit.",
                                      "evidence": [early, permit]}}],
                "outcomes": [
                    {"id": "o1", "edit": "replace",
                     "row": _outcome("Ira will mail the sketches.", early, actor=_field("Ira", early))},
                    {"id": "new", "edit": "add",
                     "row": _outcome("Rémi will test the wells.", late, actor=_field("Rémi", late),
                                     due=_field("by Friday", _ref("r2", "by Friday")))}],
                "concepts": [{"label": "Meter leasing versus ownership", "evidence": [meters]}],
                "catalog": {"topic": "Sketches, permits and meter options",
                            "summary": "The discussion treats June as a target for the permit and assigns sketch delivery to Ira.",
                            "evidence": [early, permit]},
            }

    body, spans, fragments = _input()
    model = Model()
    guide = synthesize_text(fragments, model, _trace, body=body, spans=spans)
    assert len(model.batches) == 1
    assert model.batches[0][-1]["outcomes"][0]["due"] == "by June"
    assert guide["chapters"][0]["fragment_ids"] == ["fragment-1", "fragment-2"]
    first, second = guide["synthesis"]["outcomes"]
    assert "due" not in first
    assert body.encode()[slice(*(second["due"]["evidence"][0][field] for field in ("start_byte", "end_byte")))] == b"by Friday"
    assert second["actor"]["value"] == "Rémi"
    assert "June as a target for the permit" in guide["summary"]
    assert guide["summary"] != guide["synthesis"]["overview"][0]["statement"]
    concept, = fragments["fragment-2"]["concepts"]
    assert concept["evidence"][0]["fragment_id"] == "fragment-2"


def test_late_batch_rechecks_early_outcomes_with_neighboring_context(monkeypatch):
    monkeypatch.setattr(review, "BATCH_TARGET", 100)
    body, spans, fragments = _input()
    model = _Model()
    synthesize_text(fragments, model, _trace, body=body, spans=spans)
    assert len(model.batches) == 2
    early, late = model.batches
    assert late[0] == early[0]
    assert late[1]["text"] == LATE
    assert late[-1]["outcomes"][0]["fragments"] == ["f1"]


@pytest.mark.parametrize("quote", ["spurious quote", "local-only"])
def test_review_never_materializes_unverified_source_text(quote):
    class Model(_Model):
        def review(self, rows):
            return {**_empty(), "overview": [{"id": "s1", "edit": "replace",
                                              "row": {"statement": "Unsupported.", "evidence": [_ref("r1", quote)]}}]}

    body, spans, fragments = _input()
    with pytest.raises(ModelError, match="section_map_invalid"):
        synthesize_text(fragments, Model(), _trace, body=body, spans=spans)


def test_invalid_partial_patch_is_discarded_before_retry():
    class Model(_Model):
        def review(self, rows):
            if len(self.batches) == 1:
                return {
                    **_empty(),
                    "outcomes": [{"id": "o1", "edit": "remove", "row": None}],
                    "concepts": [{"label": "Unsupported", "evidence": [_ref("r1", "missing")]}],
                }
            assert rows[-1]["outcomes"][0]["id"] == "o1"
            return _empty()

    body, spans, fragments = _input()
    model = Model()
    result = synthesize_text(fragments, model, _trace, body=body, spans=spans)
    assert len(model.batches) == 2
    assert result["synthesis"]["outcomes"][0]["actor"]["value"] == "Ira"
    assert all("concepts" not in fragment for fragment in fragments.values())


def test_source_review_timeout_retries_smaller_active_coverage():
    class Model(_Model):
        def __init__(self):
            super().__init__()
            self.windows = []

        def _ask(self, prompt, user, schema, **facts):
            if facts.get("source_review"):
                span = facts["first"], facts["last"]
                self.windows.append(span)
                if span == (1, 2):
                    raise ModelError("model_timeout")
            return super()._ask(prompt, user, schema, **facts)

    body, spans, fragments = _input()
    model = Model()
    synthesize_text(fragments, model, _trace, body=body, spans=spans)
    assert model.windows == [(1, 2), (1, 1), (2, 2)]
    assert model.batches[1][0]["text"] == EARLY and model.batches[1][1]["text"] == LATE


def test_clipped_prose_is_rewritten_before_publication():
    class Model(_Model):
        def review(self, rows):
            statement = "Two clauses. " + "x" * 587 if len(self.batches) == 1 else "Ira will mail sketches."
            return {**_empty(), "overview": [{"id": "s1", "edit": "replace", "row": {
                "statement": statement, "evidence": [_ref("r1", "Ira: I'll mail the sketches.")],
            }}]}

    body, spans, fragments = _input()
    model = Model()
    result = synthesize_text(fragments, model, _trace, body=body, spans=spans)
    assert len(model.batches) == 2
    assert result["synthesis"]["overview"][0]["statement"] == "Ira will mail sketches."


def test_paragraph_selector_resolves_speaker_and_statement_to_original_utf8():
    text = "Éva: I will bring the map.\n\nBob: Fine.\n"
    first, second = review._pieces(text)
    assert first + second == text
    entry = review._Passage("r1", "", "fragment-1", 0, first)
    links = review._links([_ref("r1", "@row")], {"r1": entry})
    assert links == [_link("fragment-1", 0, first.strip())]
    huge = review._Passage("r1", "", "fragment-1", 0, "x" * 801)
    with pytest.raises(ValueError, match="row quote invalid"):
        review._links([_ref("r1", "@row")], {"r1": huge})


def test_agreement_is_challenged_against_the_competing_native_options():
    class Model(_Model):
        def _ask(self, prompt, user, schema, **facts):
            if facts.get("agreement_check"):
                rows = [json.loads(line) for line in user.splitlines()]
                assert "lease meters or install owned meters" in rows[1]["text"]
                assert "competing suggestions" in prompt
                return {**_empty(), "outcomes": [{"id": "o1", "edit": "replace", "row": {
                    **_outcome("Lease meters or install owned meters?", _ref("r2", "@row")),
                    "kind": "open_question",
                }}]}
            return super()._ask(prompt, user, schema, **facts)

        def review(self, rows):
            return {**_empty(), "outcomes": [{"id": "o1", "edit": "replace", "row": {
                **_outcome("Lease meters.", _ref("r2", "@row")), "kind": "agreement",
            }}]}

    body, spans, fragments = _input()
    result = synthesize_text(fragments, Model(), _trace, body=body, spans=spans)
    outcome, = result["synthesis"]["outcomes"]
    assert outcome["kind"] == "open_question"
    assert outcome["evidence"][0]["quote"] == LATE.strip()


@pytest.mark.parametrize("paragraph", [
    "Éva reviewed rainfall. " * 100,
    "слово " * 350,
    "界" * 1800,
])
def test_long_review_paragraphs_can_be_selected_without_losing_source_bytes(paragraph):
    original = paragraph + "\n\nSecond paragraph.\n"
    offset = 0
    pieces = list(review._pieces(original))
    assert "".join(pieces) == original
    for number, piece in enumerate(pieces, 1):
        assert len(piece) <= review.PASSAGE_LIMIT
        key = f"r{number}"
        passage = review._Passage(key, "", "fragment-1", offset, piece)
        link, = review._links([_ref(key, "@row")], {key: passage})
        assert original.encode()[link["start_byte"]:link["end_byte"]].decode() == piece.strip()
        offset += len(piece.encode())
