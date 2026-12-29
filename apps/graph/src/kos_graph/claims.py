"""The claim hand-off `kos-graph.claims/1`: reading a file of batches, and the key of an assertion."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from kos_graph.dates import parse_iso
from kos_graph.errors import InputRefused

FORMAT = "kos-graph.claims/1"
SHA = re.compile(r"^sha256:[0-9a-f]{64}$")
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
TIME_KINDS = ("starts", "ends", "holds_at")
_SOURCE_FIELDS = {"file", "content_id", "note_epoch", "note_content_id", "reference", "complete"}
_REFERENCE_FIELDS = {"document_date", "meeting_date", "modified_at"}
_BATCH_FIELDS = {"format", "source", "objects", "claims"}
_CLAIM_FIELDS = {"origin", "subject", "relation", "object", "value", "time", "unit", "byte_range", "quote", "rule", "reading", "change", "unresolved", "undated"}
_DECLARATION_FIELDS = {"ref", "type", "name", "aliases", "lake_id", "rename_from", "retype_from"}
_VALUE_KINDS = {"number", "date", "text"}


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def number_canonical(text: str) -> str:
    """A number with no exponent, no `+`, no leading zeros, no trailing fractional zeros; `-0` as `0`."""
    try:
        d = Decimal(text)
    except InvalidOperation:
        raise ValueError(text) from None
    if d == 0:
        return "0"
    out = format(d.normalize(), "f")
    if "." in out:
        out = out.rstrip("0").rstrip(".")
    return out


def assertion_key(subject_id: str, relation_key: str, value: tuple, vf, vt, time_kind_name: str,
                  content_id: str) -> tuple[str, str]:
    """(key, core): `a1:` and `c1:` with the SHA-256 of the recipe; the core leaves the content ID out."""
    kind, v = value
    shown = ["member"] if kind == "member" else [kind, v]
    body = ["kos-graph.assertion/1", subject_id, relation_key, shown,
            vf.isoformat() if vf else None, vt.isoformat() if vt else None, time_kind_name]
    core = "c1:" + hashlib.sha256(canonical_json(body).encode()).hexdigest()
    key = "a1:" + hashlib.sha256(canonical_json(body + [content_id]).encode()).hexdigest()
    return key, core


@dataclass
class Batch:
    line: int
    file: str
    content_id: str
    note_epoch: int
    note_content_id: str | None
    document_date: dt.date | None
    meeting_date: dt.date | None
    modified_at: str | None
    complete: bool
    objects: list
    claims: list
    digest: str = ""


def _refuse(reason: str, line: int):
    raise InputRefused(reason, line=line)


def _is_str(v, lo=1, hi=None) -> bool:
    return isinstance(v, str) and len(v) >= lo and (hi is None or len(v) <= hi)


def _check_declaration(d, line: int) -> None:
    if not isinstance(d, dict):
        _refuse("bad_shape", line)
    if set(d) - _DECLARATION_FIELDS:
        _refuse("unknown_field", line)
    aliases = d.get("aliases", [])
    if not isinstance(aliases, list) or not all(_is_str(a, 1, 1000) for a in aliases):
        _refuse("bad_shape", line)
    if "lake_id" in d:
        if set(d) - {"lake_id", "aliases", "name", "rename_from", "type", "retype_from"} or not _is_str(d["lake_id"]):
            _refuse("bad_shape", line)
        # SPEC-074 Amendment 6: a known object of a narrowed type takes the narrowing type; both fields or neither
        if ("type" in d) != ("retype_from" in d):
            _refuse("bad_shape", line)
        if "type" in d and not (_is_str(d["type"], 1, 200) and _is_str(d["retype_from"], 1, 200)):
            _refuse("bad_shape", line)
        # SPEC-069 amendment 35: a known object may be renamed from one exact name to another; both fields or neither
        if ("name" in d) != ("rename_from" in d):
            _refuse("bad_shape", line)
        if "name" in d and not (_is_str(d["name"], 1, 1000) and _is_str(d["rename_from"], 1, 1000)):
            _refuse("bad_shape", line)
    else:
        if not (_is_str(d.get("ref"), 1, 256) and _is_str(d.get("type")) and _is_str(d.get("name"), 1, 1000)):
            _refuse("bad_shape", line)
        if set(d) - {"ref", "type", "name", "aliases"}:      # `retype_from` only beside a Lake ID
            _refuse("bad_shape", line)


def _check_ref(v, line: int, allow_member: bool) -> None:
    if not isinstance(v, dict) or len(v) != 1:
        _refuse("bad_shape", line)
    (k, x), = v.items()
    if k not in ("ref", "lake_id") + (("member",) if allow_member else ()) or not _is_str(x):
        _refuse("bad_shape", line)


def _check_claim(c, line: int) -> None:
    if not isinstance(c, dict):
        _refuse("bad_shape", line)
    if set(c) - _CLAIM_FIELDS:
        _refuse("unknown_field", line)
    if c.get("origin", "model") not in ("model", "code") or not _is_str(c.get("relation")):
        _refuse("bad_shape", line)
    _check_ref(c.get("subject"), line, False)
    if c.get("object") is not None:
        _check_ref(c["object"], line, True)
    v = c.get("value")
    if v is not None:
        if not isinstance(v, dict) or len(v) != 1 or next(iter(v)) not in _VALUE_KINDS or not isinstance(next(iter(v.values())), str):
            _refuse("bad_shape", line)
    t = c.get("time", [])
    if not isinstance(t, list):
        _refuse("bad_shape", line)
    for m in t:
        if not isinstance(m, dict) or set(m) - {"as_written", "kind", "reading"}:
            _refuse("bad_shape" if isinstance(m, dict) is False else "unknown_field", line)
        if not _is_str(m.get("as_written")) or m.get("kind") not in TIME_KINDS or not _is_reading(m.get("reading")):
            _refuse("bad_shape", line)
    if not _is_reading(c.get("reading")):
        _refuse("bad_shape", line)
    if "unresolved" in c and (c["unresolved"] is not True or not isinstance(v, dict) or next(iter(v), None) != "date"):
        _refuse("bad_shape", line)          # A1: only a date value that names no single day carries it
    if "undated" in c and (c["undated"] is not True or "unresolved" not in c or t):
        _refuse("bad_shape", line)          # A1: such a value beside the day its note gives; it states no time of its own
    move = c.get("change")
    if move is not None and (not isinstance(move, dict) or set(move) != {"previous_as_written", "modality"}
                             or not all(isinstance(v, str) for v in move.values())):
        _refuse("bad_shape", line)
    for name in ("unit", "quote", "rule"):
        if c.get(name) is not None and not isinstance(c[name], str):
            _refuse("bad_shape", line)
    if c.get("rule") is not None and (c.get("origin", "model") != "code" or not _is_str(c["rule"], 1, 64)):
        _refuse("bad_shape", line)
    if c.get("unit") is not None and not _is_str(c["unit"], 1, 128):
        _refuse("bad_shape", line)


def _is_reading(value) -> bool:
    """SPEC-326 B5: a date's reading `{year, month, day}` (each a whole number or null), or absent."""
    return value is None or (isinstance(value, dict) and set(value) <= {"year", "month", "day"}
                             and all(v is None or (isinstance(v, int) and not isinstance(v, bool)) for v in value.values()))


def parse_batch(obj, line: int) -> Batch:
    if not isinstance(obj, dict):
        _refuse("bad_shape", line)
    if obj.get("format") != FORMAT:
        _refuse("bad_format", line)
    if set(obj) - _BATCH_FIELDS:
        _refuse("unknown_field", line)
    s = obj.get("source")
    if not isinstance(s, dict):
        _refuse("bad_source", line)
    if set(s) - _SOURCE_FIELDS:
        _refuse("unknown_field", line)
    ref = s.get("reference", {})
    if not isinstance(ref, dict):
        _refuse("bad_source", line)
    if set(ref) - _REFERENCE_FIELDS:
        _refuse("unknown_field", line)
    epoch = s.get("note_epoch")
    note_cid = s.get("note_content_id")
    doc, meet = ref.get("document_date"), ref.get("meeting_date")
    mod = ref.get("modified_at")
    bad = (not _is_str(s.get("file"), 1, 512) or not (isinstance(s.get("content_id"), str) and SHA.match(s["content_id"]))
           or not (isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 0)
           or not (note_cid is None or (isinstance(note_cid, str) and SHA.match(note_cid)))
           or not isinstance(s.get("complete"), bool)
           or (doc is not None and parse_iso(doc) is None) or (meet is not None and parse_iso(meet) is None)
           or (mod is not None and not (isinstance(mod, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", mod)
                                         and parse_iso(mod[:10]))))
    if bad:
        _refuse("bad_source", line)
    objects, claims = obj.get("objects", []), obj.get("claims", [])
    if not isinstance(objects, list) or not isinstance(claims, list):
        _refuse("bad_shape", line)
    for d in objects:
        _check_declaration(d, line)
    for c in claims:
        _check_claim(c, line)
    digest = hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return Batch(line, s["file"], s["content_id"], epoch, note_cid, parse_iso(doc) if doc else None,
                 parse_iso(meet) if meet else None, mod, s["complete"], objects, claims, digest)


def read_batches(text: str) -> list[Batch]:
    """Read a whole file of JSON Lines; the first fault refuses the file."""
    batches = []
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            _refuse("not_json", n)
        batches.append(parse_batch(obj, n))
    return batches


def parse_batches(objs: list) -> list[Batch]:
    return [parse_batch(o, i) for i, o in enumerate(objs, 1)]
