"""Timed VTT carrier, exact source projection, attempt fences and local-only behavior."""

import copy
from dataclasses import replace
from hashlib import sha256
import html
import json
import math
from time import monotonic

import pytest

from memory_os import door_steps
from memory_os.converters import docling_comparison as common, docling_media_trial as media
from memory_os.compact_wire import literal
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.reader import _identity
from memory_os.speech import timeline


TEXTS = [
    "NOTE entry",
    "STYLE 蘭花",
    "REGION <mark> &lt; literal",
    "WEBVTT capsule",
    "Repeat <marker> & note",
    "Repeat <marker> & note",
    "cue: --> [link] and 🧭",
]


def segments(texts=TEXTS):
    return [timeline.Segment(i * 1100, i * 1100 + 1001, text) for i, text in enumerate(texts)]


def setup(tmp_path, cues=None):
    cues = segments() if cues is None else cues
    source = tmp_path / "blob"
    source.write_bytes(b"Fictional tested source")
    digest = sha256(source.read_bytes()).hexdigest()
    meta = {
        "media_kind": "video",
        "container": "matroska",
        "audio_stream": 2,
        "duration_ms": cues[-1].end_ms + 53,
    }
    markdown = timeline.build_base(digest, source.stat().st_size, meta, cues)
    note = door_steps._note(markdown)
    proof = {"epoch": 2, "note_sha256": note["sha256"]}
    proof.update({key: note["header"][key] for key in ("transcript_sha256", "timeline_sha256")})
    native = door_steps.StepResult(
        "done", route="whisper", note=note, source_identity=_identity(source.stat()), provenance=proof
    )
    cfg = common.Trial(tmp_path, tmp_path / "localpython", tmp_path / "tokenizer", media.MODE)
    item = {"epoch": 2, "kind": "media", "sha256": digest, "source": str(source)}
    return cfg, item, native


def simulated(cues, vtt, *, many_chunks=True):
    rows = [
        {
            "id": f"#/texts/{n - 1}",
            "text": media.PREFIX + html.escape(c.text, quote=False),
            "identifier": f"clip-{n}",
            "start_seconds": c.start_ms / 1000,
            "end_seconds": c.end_ms / 1000,
        }
        for n, c in enumerate(cues, 1)
    ]
    ids = [r["id"] for r in rows]
    return {
        "items": rows,
        "chunks": [[ref] for ref in ids] if many_chunks else [ids],
        "versions": media.PINS.copy(),
        "metrics": {
            "backend": "WebVTTDocumentBackend",
            "cue_count": len(cues),
            "transport_sha256": media.digest(vtt),
        },
    }


def prepare(pack, **kw):
    cfg, item, native = pack
    return media.prepare(
        cfg,
        item,
        native,
        lambda *args, **kwargs: None,
        unit=kw.pop("unit", "unit1"),
        confirm_attempt=kw.pop("confirm", lambda: None),
        **kw,
    )


def test_escape_once_controlled_carrier_and_reserve_keywords():
    cues = segments()
    vtt = media.carrier(cues)
    assert media.carrier_count(vtt) == len(cues)
    assert b"00:00:00.000 --> 00:00:01.001" in vtt
    assert b"cue: REGION &lt;mark&gt; &amp;lt; literal" in vtt
    assert b"cue: cue: --&gt; [link]" in vtt
    reply = simulated(cues, vtt)
    assert media.checked_items(cues, vtt, reply) == reply["chunks"]
    assert int(1.001 * 1000) == 1000 and media.milliseconds(1.001) == 1001
    for invalid in (math.nan, math.inf, True):
        with pytest.raises(media.Held, match="time_invalid"):
            media.milliseconds(invalid)


@pytest.mark.parametrize(
    "case",
    [
        "lost",
        "duplicate",
        "substitute",
        "order",
        "wrong_ref",
        "wrong_time",
        "wrong_escape",
        "bad_chunk",
        "reordered_chunks",
        "uncovered",
    ],
)
def test_invalid_docling_return_is_held(case):
    cues = segments()
    wire = media.carrier(cues)
    reply = simulated(cues, wire)
    rows, groups = reply["items"], reply["chunks"]
    if case == "lost":
        rows.pop()
    elif case == "duplicate":
        rows[5] = rows[4]
    elif case == "substitute":
        rows[4]["text"] = "cue: something else"
    elif case == "order":
        rows[4], rows[5] = rows[5], rows[4]
    elif case == "wrong_ref":
        rows[4]["id"] = "#/texts/123"
    elif case == "wrong_time":
        rows[0]["end_seconds"] = 1.0
    elif case == "wrong_escape":
        rows[2]["text"] = html.unescape(rows[2]["text"])
    elif case == "bad_chunk":
        groups[-1].append("#/texts/123")
    elif case == "reordered_chunks":
        groups[2], groups[3] = groups[3], groups[2]
    else:
        groups.pop()
    with pytest.raises(media.Held):
        media.checked_items(cues, wire, reply)


def test_exact_cue_and_transport_bounds():
    cues = [timeline.Segment(i * 2, i * 2 + 1, "x") for i in range(media.CUE_LIMIT + 1)]
    assert media.carrier_count(media.carrier(cues[:-1])) == media.CUE_LIMIT
    with pytest.raises(media.Held, match="cue_limit"):
        media.carrier(cues)
    one = timeline.Segment(0, 1001, "x")
    length = len(media.carrier([one]))
    largest = replace(one, text="x" * (media.VTT_LIMIT - length + 1))
    assert len(media.carrier([largest])) == media.VTT_LIMIT
    with pytest.raises(media.Held, match="vtt_limit"):
        media.carrier([replace(largest, text=largest.text + "x")])
    wire = media.carrier([one])
    for incorrect in (
        wire.replace(b"cue: ", b"NOTE "),
        wire.replace(b"clip-1", b"clip-2"),
        wire.replace(b"cue: x", b"cue: <b>external</b>"),
        wire[:-1],
        wire.replace(b"00:00:01.001", b"00:00:00.000"),
    ):
        with pytest.raises(media.Held):
            media.carrier_count(incorrect)


def test_native_source_projection_and_protected_recuts(tmp_path, monkeypatch):
    cfg, item, native = setup(tmp_path)
    monkeypatch.setattr(common, "read_worker", lambda cfg, k, w, **kw: simulated(segments(), w))
    result = prepare((cfg, item, native))
    assert (
        result.note is native.note
        and result.source_identity == native.source_identity
        and result.route == "whisper"
    )
    report = media.read_receipt(
        tmp_path, item["sha256"], 2, "unit1", result.note["markdown"], result.provenance
    )
    body = split_note(native.note["markdown"])[1].encode()
    assert report["status"] == "ready" and report["metrics"]["coalesced_proposals"] == len(TEXTS) - 1
    assert report["consumer"] == "not_run"
    assert body[report["protected"]["timing_appendix"][0] :].startswith(timeline.APPENDIX.encode())
    fragments = [body[r["start_byte"] : r["end_byte"]] for r in report["chunks"]]
    assert b"".join(fragments) == body and fragments[1].startswith(b"## Transcript\n")
    assert b"".join(body[r["start_byte"] : r["end_byte"]] for r in report["items"]) == body
    logical = "\n".join(TEXTS).encode()
    speech = [r for r in report["items"] if r["kind"] == "speech"]
    for i, r in enumerate(speech):
        loc = r["location"]
        assert logical[loc["logical_start_byte"] : loc["logical_end_byte"]].decode() == TEXTS[i]
        assert body[loc["spoken_start_byte"] : loc["spoken_end_byte"]].decode() == literal(TEXTS[i])
        assert (loc["cue"], loc["stream"], loc["start_ms"], loc["end_ms"]) == (
            i + 1,
            2,
            i * 1100,
            i * 1100 + 1001,
        )
    protected = report["protected"]
    with pytest.raises(media.Held, match="recut_unavailable"):
        media.project(len(body), protected, required_starts=[speech[1]["start_byte"]])
    span = protected["transcript_list"]
    assert media.project(len(body), protected, max_block_bytes=span[1] - span[0]) == report["chunks"]
    with pytest.raises(media.Held, match="protected_limit"):
        media.project(len(body), protected, max_block_bytes=span[1] - span[0] - 1)


@pytest.mark.parametrize(
    "change", ["swapped", "range", "row_cut", "omit_section", "edit_raw", "stale_unit", "stale_epoch"]
)
def test_receipt_reader_rejects_stale_or_substituted_evidence(tmp_path, monkeypatch, change):
    cfg, item, native = setup(tmp_path)
    monkeypatch.setattr(common, "read_worker", lambda cfg, k, w, **kw: simulated(segments(), w))
    passed = prepare((cfg, item, native))
    path = tmp_path / media.receipt_name(item["sha256"], 2, "unit1")
    report = json.loads(path.read_bytes())
    proof = copy.deepcopy(passed.provenance)
    if change == "edit_raw":
        path.write_bytes(path.read_bytes() + b" ")
    else:
        if change == "swapped":
            report["items"][6]["location"], report["items"][7]["location"] = (
                report["items"][7]["location"],
                report["items"][6]["location"],
            )
        elif change == "range":
            report["items"][2]["location"]["spoken_end_byte"] += 1
        elif change == "row_cut":
            report["chunks"][1]["start_byte"] = report["items"][3]["start_byte"]
        elif change == "omit_section":
            report["chunks"] = [
                dict(report["chunks"][0], end_byte=len(split_note(native.note["markdown"])[1].encode()))
            ]
        elif change == "stale_unit":
            report["unit"] = "previous"
        else:
            report["epoch"] = 1
        data = json.dumps(report).encode()
        path.write_bytes(data)
        # Exercise structural validation even if an exported report and its copied digest both changed.
        proof["comparison_media"]["receipt_sha256"] = media.digest(data)
    with pytest.raises(media.Held, match="receipt_invalid"):
        media.read_receipt(tmp_path, item["sha256"], 2, "unit1", native.note["markdown"], proof)


def test_native_refusals_egress_and_held_worker(tmp_path, monkeypatch):
    pack = setup(tmp_path)
    cfg, item, native = pack

    def unavailable(*args, **kwargs):
        raise common.ComparisonError("worker", "comparison_runtime_unavailable")

    monkeypatch.setattr(common, "read_worker", unavailable)
    result = prepare(pack)
    assert result.note is native.note
    bound = result.provenance["comparison_media"]
    assert (bound["status"], bound["reason"]) == ("held", "comparison_runtime_unavailable")
    assert (
        media.read_receipt(tmp_path, item["sha256"], 2, "unit1", native.note["markdown"], result.provenance)[
            "chunks"
        ]
        is None
    )
    monkeypatch.setattr(
        common, "read_worker", lambda *a, **k: pytest.fail("worker ran without eligible base/time")
    )
    for reason in (
        "no_speech",
        "media_no_audio",
        "media_not_configured",
        "source_changed",
        "media_cancelled",
    ):
        failed = door_steps.StepResult("failed", reason, route="whisper")
        assert prepare((cfg, item, failed)) is failed
    assert (
        prepare(pack, unit="short", deadline=monotonic() + 0.01).provenance["comparison_media"]["reason"]
        == "comparison_media_deadline"
    )
    assert media.trial_allowed(ModelRoles(whisper=("path", False)), item["sha256"])
    for roles in (
        ModelRoles(allowed_digest=item["sha256"]),
        ModelRoles(allowed_pages=frozenset({1})),
    ):
        assert not media.trial_allowed(roles, item["sha256"])


def test_marker_and_stale_attempt_never_accept_or_overwrite(tmp_path, monkeypatch):
    pack = setup(tmp_path, segments(["ordinary inline mdfy-v3-0-collision"]))
    monkeypatch.setattr(common, "read_worker", lambda *a, **kw: pytest.fail("marker reached backend"))
    result = prepare(pack)
    assert result.provenance["comparison_media"]["reason"] == "comparison_reserved_marker"
    before = list(tmp_path.glob("*.json"))

    def stale():
        raise RuntimeError("superseded")

    assert prepare(pack, unit="next", confirm=stale) is pack[2]
    assert list(tmp_path.glob("*.json")) == before
