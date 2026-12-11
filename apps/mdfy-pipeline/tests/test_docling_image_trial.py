"""Standalone-image trial bounds, original-unit provenance and outgoing request contract."""

import base64
import copy
import io
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image

from memory_os import visual_input
from memory_os.converters import docling_comparison as common, docling_image_trial as trial
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note


class AllowSynthetic:
    layer = "synthetic"

    def decide(self, provider, material, model, digest):
        return SimpleNamespace(allowed=True, pages=None, allows_ordinal=lambda n: True)


def recorded_roles():
    return ModelRoles(page_role=Role("deepseek/deepseek-v4.1-flash", "http://127.0.0.1:1", "", provider="test"),
                      policy=AllowSynthetic())


def source_image(count=1, *, size=(80, 40), distinct=True):
    frames = [Image.new("RGB", size, ((10 + i if distinct else 10), 40, 60)) for i in range(count)]
    out = io.BytesIO()
    if count == 1:
        frames[0].save(out, format="PNG")
    else:
        frames[0].save(out, format="TIFF", save_all=True, append_images=frames[1:])
    return out.getvalue()


def worker_reply(png, text="Independent local OCR"):
    with Image.open(io.BytesIO(png)) as im:
        w, h = im.size
    item = {"id": "#/texts/0", "kind": "paragraph", "text": text,
            "location": {"page": 1, "bbox": {"l": 1.2, "r": 5.8, "t": h - 1.2, "b": h - 5.8,
                                              "coord_origin": "BOTTOMLEFT"}}}
    return {"items": [item], "chunks": [[item["id"]]], "versions": dict(trial.PINS),
            "metrics": {"dimensions": [w, h], "ocr_cells": 1, "transport_sha256": trial.sha(png)}}


def run(tmp_path, data, roles=None, *, confirm=lambda: None, trace=lambda *a, **k: None):
    source = tmp_path / "blob"
    source.write_bytes(data)
    digest = trial.sha(data)
    cfg = common.Trial(tmp_path, tmp_path / "python", tmp_path / "tokenizer", trial.MODE)
    note, _, proof = trial.prepare(cfg, str(source), digest, 2, "unitA", roles or ModelRoles(), trace,
                                   confirm_attempt=confirm)
    receipt = trial.read_receipt(tmp_path, digest, 2, "unitA", note, proof)
    return note, receipt, proof


def test_pixel_boxes_have_independent_scales_and_explicit_origins():
    bbox = {"l": 10.1, "t": 58.8, "r": 50.1, "b": 19.2, "coord_origin": "BOTTOMLEFT"}
    assert trial.pixel_box(bbox, (100, 80), (300, 400)) == {
        "normalized_box": [10, 21, 51, 61], "displayed_box": [30, 106, 151, 304]}
    for bad in (dict(l=-1), dict(r=101), dict(t=10), dict(coord_origin="INVALID"), dict(r=float("nan"))):
        with pytest.raises(ValueError, match="geometry_invalid"):
            trial.pixel_box(bbox | bad, (100, 80), (300, 400))


def test_repeated_content_keeps_each_unit_and_empty_neighbor(tmp_path, monkeypatch):
    index = 0
    def worker(cfg, kind, png, **kwargs):
        nonlocal index
        index += 1
        reply = worker_reply(png)
        if index == 2:
            reply.update(items=[], chunks=[])
        return reply
    monkeypatch.setattr(common, "read_worker", worker)
    data = source_image(3, distinct=False)
    note, report, proof = run(tmp_path, data)
    assert report["reason"] is None
    header, body = split_note(note)
    assert [u["picture"] for u in header["pictures"]] == [1, 2, 3]
    assert body.count("Independent local OCR") == 2 and "Picture 2 not read" in body
    chunks = report["chunks"]
    assert [c["headings"] for c in chunks] == [["Picture 1"], ["Picture 2"], ["Picture 3"]]
    b = body.encode()
    assert b"".join(b[c["start_byte"]:c["end_byte"]] for c in chunks) == b
    for n, chunk in enumerate(chunks, 1):
        assert b[chunk["start_byte"]:].startswith(f"## Picture {n}".encode())
    ocr = [r for r in report["items"] if r["location"]["origin"] == "ocr"]
    assert [r["location"]["picture"] for r in ocr] == [1, 3]
    assert [r["location"]["docling_ref"] for r in ocr] == ["#/texts/0", "#/texts/0"]
    assert all(b[r["start_byte"]:r["end_byte"]].decode() == "Independent local OCR" for r in ocr)
    assert not any(e.get("requests") for e in report["image"]["visual"])
    for epoch, unit in ((1, "unitA"), (2, "unitB")):
        with pytest.raises(common.ComparisonError, match="receipt_invalid"):
            trial.read_receipt(tmp_path, trial.sha(data), epoch, unit, note, proof)
    target = tmp_path / f"{trial.sha(data)}.2.json"
    original = target.read_bytes()
    for field in ("range", "ordinal", "pixels"):
        changed = copy.deepcopy(report)
        if field == "range":
            changed["items"][0]["end_byte"] += 1
        elif field == "ordinal":
            changed["items"][0]["location"]["picture"] = 3
        else:
            changed["image"]["pixels"]["1"]["sha256"] = "0" * 64
        target.write_text(json.dumps(changed))
        with pytest.raises(common.ComparisonError, match="receipt_invalid"):
            trial.read_receipt(tmp_path, trial.sha(data), 2, "unitA", note, proof)
    target.write_bytes(original)


def test_scale_edge_and_summed_preflight_before_any_worker(tmp_path, monkeypatch):
    calls = []
    def worker(cfg, kind, png, **kwargs):
        calls.append(1)
        return worker_reply(png)
    monkeypatch.setattr(common, "read_worker", worker)
    run(tmp_path, source_image(size=(1733, 15)))
    assert calls == [1]
    with pytest.raises(common.ComparisonError, match="raster_limit"):
        run(tmp_path, source_image(size=(1734, 15)))
    # Each frame fits, their conservative full-frame allocations sum above the cap.
    with pytest.raises(common.ComparisonError, match="aggregate_limit"):
        run(tmp_path, source_image(2, size=(1300, 1100)))
    assert calls == [1]


def test_visual_uses_the_exact_frame_and_only_its_prior_accepted_scan(tmp_path, monkeypatch):
    replies = []
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p, "PRIVATE-OCR-SENTINEL"))
    def ask(self, system, user, schema, timeout, **kwargs):
        replies.append(user)
        if len(replies) <= 2:
            return {"text": f"Accepted scan number {len(replies)}", "claims": [], "credits": []}
        return {"kind": "scene", "summary": "", "prose": "Two blue rectangles.", "nodes": [], "edges": [],
                "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}
    monkeypatch.setattr(Role, "ask", ask)
    data = source_image(2)
    note, report, _ = run(tmp_path, data, recorded_roles())
    assert [e["outcome"] for e in report["image"]["visual"]] == ["accepted"] * 4
    assert "PRIVATE-OCR-SENTINEL" in note
    for i, request in enumerate(replies):
        n = i % 2 + 1
        assert "PRIVATE-OCR-SENTINEL" not in json.dumps(request)
        sent = base64.b64decode(request[1]["image_url"]["url"].split(",")[1], validate=True)
        expected = visual_input.normalize_picture(data, unit=n)
        assert sent == expected.data
        assert [x["text"] for x in request[2:]] == ([f"Accepted scan number {n}"] if i >= 2 else [])
        assert len(request) == (3 if i >= 2 else 2)
    assert all(e.get("requests") == 1 for e in report["image"]["visual"])


def test_inline_marker_and_zero_proposals_preserve_distinct_base(tmp_path, monkeypatch):
    roles = recorded_roles()
    monkeypatch.setattr(Role, "ask", lambda *a, **k: pytest.fail("reserved marker dispatched"))
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p, "literal mdfy-v3-0-marker"))
    note, report, _ = run(tmp_path, source_image(), roles)
    assert "mdfy-v3-0-marker" in note and report["reason"] == "comparison_reserved_marker"
    assert report["image"]["visual"] == []
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p) | {"chunks": []})
    note, report, _ = run(tmp_path, source_image())
    assert "Independent local OCR" in note and report["reason"] == "comparison_chunks_missing"


def test_changed_source_or_epoch_at_role_dispatch_is_not_sent(tmp_path, monkeypatch):
    from memory_os.reader import SourceError
    monkeypatch.setattr(common, "read_worker", lambda c,k,p,**kw: worker_reply(p))
    monkeypatch.setattr(Role, "ask", lambda *a, **k: pytest.fail("sent after identity changed"))
    obsolete = False
    def confirm():
        if obsolete:
            raise RuntimeError("superseded")
    def supersede(importance, event, **facts):
        nonlocal obsolete
        if event == "PAGE_MODEL_STARTED":
            obsolete = True
    with pytest.raises(common.ComparisonError, match="obsolete_unit"):
        run(tmp_path, source_image(), recorded_roles(), confirm=confirm, trace=supersede)
    def replace_source(importance, event, **facts):
        if event == "PAGE_MODEL_STARTED":
            (tmp_path / "blob").write_bytes(b"new source")
    with pytest.raises(SourceError, match="source_changed"):
        run(tmp_path, source_image(), recorded_roles(), trace=replace_source)
    assert not list(tmp_path.glob("*.json"))


def test_ordinal_binding_and_restricted_gate_precede_candidate(tmp_path, monkeypatch):
    data = source_image()
    key = trial.sha(data), 3, "conversion"
    png = visual_input.normalize_picture(data)
    frame = trial.Frame(*key, 1, trial.sha(png.data), png)
    for wrong in (replace(frame, picture=2), replace(frame, epoch=2), replace(frame, source="x"),
                  replace(frame, normalized=replace(png, data=png.data + b"changed"))):
        with pytest.raises(ValueError, match="binding_invalid"):
            trial.verified_frame(wrong, key, 1)
    restricted = ModelRoles(allowed_digest=key[0], allowed_pages=frozenset({1}))
    assert not trial.trial_allowed(restricted, key[0])
    monkeypatch.setattr(visual_input, "inspect_picture", lambda *a, **k: pytest.fail("restricted source opened"))
    with pytest.raises(common.ComparisonError, match="policy_invalid"):
        run(tmp_path, data, restricted)


def test_corrupt_headers_and_pixels_keep_distinct_outcomes(tmp_path, monkeypatch):
    monkeypatch.setattr(common, "read_worker", lambda *a, **k: pytest.fail("corrupt image reached worker"))
    with pytest.raises(common.ComparisonError, match="picture_unsupported"):
        run(tmp_path, b"unrecognized bytes")
    with pytest.raises(common.ComparisonError, match="empty_source"):
        run(tmp_path, b"")
    image = Image.new("RGB", (800, 600), (15, 25, 30))
    encoded = io.BytesIO()
    image.save(encoded, format="JPEG")
    note, report, _ = run(tmp_path, encoded.getvalue()[:2500])
    assert r"picture\_malformed" in note and report["image"]["unread"] == {"1": "picture_malformed"}
    assert report["metrics"]["worker_starts"] == 0


def test_denied_source_and_ordinal_exhaustion_and_abstention_have_no_context(monkeypatch):
    from time import monotonic

    data = source_image(2)
    key = (trial.sha(data), 1, "stable")
    roles = recorded_roles()
    session = visual_input.open_visual_session(roles, key[0])
    info, frames, _ = trial.stage_frames(data, key, session, lambda *a, **k: None, monotonic()+30)
    assert len(info.units) == 2
    sent = []

    def ask(self, system, user, schema, timeout):
        sent.append(user)
        if len(sent) == 1:
            # Blank scan refuses in the ordinary visual validation layer.
            return {"text": "", "claims": [], "credits": []}
        return {"kind": "scene", "summary": "", "prose": "A dark rectangle.", "nodes": [], "edges": [],
                "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}

    monkeypatch.setattr(Role, "ask", ask)
    restricted = ModelRoles(page_role=roles.page_role, allowed_digest=key[0], allowed_pages=frozenset({1}))
    def inspect(scope, start=0):
        session = visual_input.open_visual_session(scope, key[0])
        session.requests = start
        return trial.read_units(frames, key, scope, session, lambda: None, lambda *a, **kw: None)[1]

    outcomes = inspect(restricted)
    assert [e["outcome"] for e in outcomes if e["picture"] == 2] == ["visual_unit_not_authorized"] * 2
    assert len(sent) == 2 and len(sent[-1]) == 2 and outcomes[2]["context_sha256"] is None
    assert all(e["outcome"] == "source_not_authorized" for e in inspect(replace(restricted, allowed_digest="0"*64)))
    assert all(e["outcome"] == "model_budget" for e in inspect(roles, 16))
    assert len(sent) == 2


def test_remote_visual_role_requires_the_approved_flash_and_exact_fallbacks():
    route = ["wafer", "deepinfra"]
    options = {"order": route, "only": route, "allow_fallbacks": False}
    valid = Role("deepseek/deepseek-v4.1-flash", "https://openrouter.ai/api/v1", "",
                 {"provider": options})
    trial.check_recipient(valid)
    for invalid in (replace(valid, endpoint="https://example.invalid"),
                    replace(valid, name="another-model"),
                    replace(valid, request={"provider": options | {"allow_fallbacks": True}}),
                    replace(valid, request={"provider": options | {"only": ["wafer", "other"]}})):
        with pytest.raises(common.ComparisonError, match="recipient_invalid"):
            trial.check_recipient(invalid)
