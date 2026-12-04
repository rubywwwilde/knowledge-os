"""A local fake model that drives the speech description without any network."""

import hashlib
import json
from time import monotonic

from header_fact_cases import facts_object
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.speech import guide
from memory_os.speech.timeline import build_base
from memory_os.text_fragments import FRAGMENT_SCHEMA

DIGEST = "b" * 64
ROLE = Role("speech-fixture", "http://127.0.0.1:8167/fixture", "")
CATALOG = dict(doc_type="article", topic="Harbor plan", summary="A fictional harbor plan.",
               tags=["harbor"], people=[], organizations=[], places=[])
EMPTY_REVIEW = {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def make_item(segments, duration_ms=620_000, digest=DIGEST):
    meta = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": duration_ms}
    wire = build_base(digest, 123, meta, segments)
    header, _ = split_note(wire)
    provenance = {"epoch": 4, "note_sha256": sha(wire), "timeline_sha256": header["timeline_sha256"],
                  "transcript_sha256": header["transcript_sha256"]}
    item = {"sha256": digest, "epoch": 4, "note": json.dumps({"sha256": sha(wire), "header": header,
                                                             "markdown": wire}),
            "provenance": json.dumps(provenance)}
    return item, wire


def roles(digest=DIGEST, **overrides):
    return ModelRoles.from_env({
        "MEMORY_OS_TEXT_MODEL": ROLE.name, "MEMORY_OS_TEXT_ENDPOINT": ROLE.endpoint,
        "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": digest,
        "MEMORY_OS_SPEECH_TEXT_ENDPOINT": ROLE.endpoint + "/", "MEMORY_OS_SPEECH_TEXT_MODEL": ROLE.name,
        **overrides,
    })


def discovery(texts, plan, window, facts=None):
    """Fragments over the window; each quotes the chosen segments as concepts.

    `plan` lists `(first segment index, [segment indexes quoted])` per fragment; `window` is the
    list of global segment indexes the request carries. A concept quote is grounded exactly, so
    each chosen segment becomes one reference of its own.
    """
    fragments = []
    for first, quoted in plan:
        if first not in window:
            continue
        fragments.append({
            "start": window.index(first) + 1, "title": f"H{first}", "summary": "Harbor.",
            "credits": [], "claims": [], "mentions": [], "time_cues": [], "signals": [], "passages": [],
            "concepts": [{"label": f"P{n}", "quote": texts[n]} for n in quoted if n in window],
        })
    return {"fragments": fragments, "facts": facts_object(facts or [])}


class FakeModel:
    """Answer discovery, the final request and review by schema; keep every request."""

    def __init__(self, texts, plan, final, review=None, full=None, facts=None):
        self.facts = facts
        self.full = {text: n for n, text in enumerate(full or texts)}
        self.texts = texts
        self.plan = plan
        self.final = final
        self.review = review or (lambda user: EMPTY_REVIEW)
        self.requests = []

    def ask(self, system, user, schema, timeout, **_):
        self.requests.append((system, user, schema))
        properties = schema["properties"]
        if schema == TYPE_SCHEMA:  # the type request (SPEC-071): the type the golden notes carry, no meeting claim
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": CATALOG["doc_type"]}
        if schema == FRAGMENT_SCHEMA:
            rows = [json.loads(line) for line in user.splitlines()]
            return discovery(self.texts, self.plan, [self.full[row["text"].rstrip("\n")] for row in rows], self.facts)
        if "catalog" in properties:
            return self.review(user)
        rows = [json.loads(line) for line in user.splitlines()]
        return self.final(rows)


def head_of(text):
    """The first sentence of a segment: the exact words a fake model quotes as evidence."""
    return text.split(". ", 1)[0].rstrip(".") + "."


def run(monkeypatch, segments, plan, final, review=None, *, duration_ms=3_600_000, trace=None, emit=None,
        facts=None):
    """Return `(state, reason, markdown, fake, wire)` of one description through the fake model."""
    item, wire = make_item(segments, duration_ms)
    fake = FakeModel([head_of(text) for _, _, text in segments], plan, final, review,
                     [text for _, _, text in segments], facts)
    monkeypatch.setattr(guide._Dispatch, "ask", lambda self, system, user, schema, timeout, **_:
                        fake.ask(system, user, schema, timeout))
    events = trace if trace is not None else []
    sink = emit or (lambda *args, **facts: events.append((args[1], facts)))
    state, reason, markdown, _ = guide.describe(item, roles(), lambda: None, sink, monotonic() + 60)
    return state, reason, markdown, fake, wire


def refs_for(rows, texts, indexes):
    """The reference IDs that quote the given segments, in the given order."""
    by_text = {quote: ref for row in rows for ref, quote in row["quotes"].items()}
    return [by_text[texts[n]] for n in indexes]


def chapter(rows, texts, indexes, title="Harbor topic", facts=()):
    refs = refs_for(rows, texts, indexes)
    return {"title": title, "summary": "A fictional chapter.", "evidence": refs,
            "fragment_ids": list(dict.fromkeys(ref.rsplit(":", 1)[0] for ref in refs)), "concepts": [],
            "facts": list(facts)}


def outcome(rows, texts, kind, statement, indexes, **fields):
    """An outcome; each extra field is `(literal value, [segment indexes])`."""
    row = {"kind": kind, "statement": statement, "evidence": refs_for(rows, texts, indexes),
           "modality": "stated", "certainty": "firm", "attribution": None, "actor": None, "due": None}
    for name, (value, where) in fields.items():
        row[name] = {"value": value, "evidence": refs_for(rows, texts, where)}
    return row


def final_answer(rows, texts, chapters, brief, outcomes=()):
    """The final-request answer: `brief` is `[(statement, [segment indexes], kind)]`."""
    return {**CATALOG, "chapters": chapters,
            "synthesis": {"overview": [{"statement": text, "evidence": refs_for(rows, texts, where), "kind": kind}
                                       for text, where, kind in brief],
                          "outcomes": list(outcomes)}}


def script_discovery(patch, script, seen=None, dispatches=None):
    """Answer the fake model's discovery requests from `script`, then as the fake model does.

    Steps: `bad` (the first fragment's summary is blank), `weak` (a concept whose quote the window
    does not hold), `cut` (the reply was cut at the length limit), `junk` (the reply cannot be
    parsed) and `drop` (the connection failed, as the transport reports it). With
    `dispatches` every request of every kind is counted and `dispatches[n]` is `drop` to fail the
    n-th one (1-based). `seen` receives `(system, user, step)` of each discovery request.
    """
    from memory_os.model_roles import ModelError

    original = FakeModel.ask
    state = {"discovery": 0, "all": 0}

    def dropped():
        error = ModelError("model_unreachable")
        error.child_end, error.transport_error = "exit_ok", "reset"
        return error

    def ask(self, system, user, schema, timeout, **_):
        state["all"] += 1
        if dispatches is not None and dispatches.get(state["all"]) == "drop":
            raise dropped()
        if schema != FRAGMENT_SCHEMA:
            return original(self, system, user, schema, timeout)
        step = script[state["discovery"]] if state["discovery"] < len(script) else "ok"
        state["discovery"] += 1
        if seen is not None:
            seen.append((system, user, step))
        if step == "drop":
            raise dropped()
        if step == "cut":
            raise ModelError("model_answer_truncated")
        if step == "junk":
            raise ModelError("model_answer_invalid")
        answer = original(self, system, user, schema, timeout)
        if step == "bad":
            answer["fragments"][0]["summary"] = "  "
        if step == "weak":
            answer["fragments"][0]["concepts"].append({"label": "Nothing", "quote": "No such words were said."})
        return answer

    patch.setattr(FakeModel, "ask", ask)
    return state
