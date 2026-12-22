"""`history`: the values true on a date, from the assertions the Lake holds, with their sources. Reads only."""

from __future__ import annotations

import datetime as dt
import re
import time
from collections import defaultdict

from kos_graph import log, rules
from kos_graph.errors import InputRefused, LakeRefused
from kos_graph.session import lake_key, property_values, to_date

_SOURCE = re.compile(r"^content=(\S+) epoch=(\d+) unit=(\S*) bytes=(\S+) note=(\S+) origin=(\S+) rule=(\S+) file=(.*)$", re.S)
_FIELDS = ("subject", "relation", "object", "number", "date", "text", "valid_from", "valid_to", "time_kind", "precision",
           "as_written", "reference_date", "reference_rule", "source", "quote", "run", "recorded_on", "key", "status")


def parse_source(text: str) -> dict:
    m = _SOURCE.match(text or "")
    if not m:
        return {}
    content, epoch, unit, bytes_, note, origin, rule, file = m.groups()
    dash = lambda x: None if x == "-" else x
    br = None
    if bytes_ != "-":
        a, _, b = bytes_.partition("-")
        br = [int(a), int(b) if b else None]
    return {"content_id": content, "note_epoch": int(epoch), "unit": dash(unit), "byte_range": br,
            "note_content_id": dash(note), "origin": origin, "rule": dash(rule), "file": file}


def _read_assertion(S, lake_id: str) -> dict | None:
    view = S.client.get_object(lake_id)
    out = {"id": lake_id}
    for f in _FIELDS:
        vals = property_values(view, S.prop(("as_written" if f == "as_written" else f)))
        out[f] = vals[0]["object"] if vals else None
    return out


def _decode(S, raw: dict) -> dict:
    """Plain facts from the Lake's value objects of one assertion."""
    rel_id = raw["relation"]["id"]
    relation = S.class_by_property.get(rel_id) or S.type_by_id.get(rel_id)
    value = None
    if raw["object"] is not None:
        value = ("object", raw["object"]["id"])
    elif raw["number"] is not None:
        value = ("number", lake_key("number", raw["number"]))
    elif raw["date"] is not None:
        value = ("date", raw["date"]["name"])
    elif raw["text"] is not None:
        value = ("text", raw["text"]["text"])
    else:
        value = ("member", "")
    status = S.member_by_id.get(raw["status"]["id"], "").split(".")[-1] if raw["status"] else None
    tk = S.member_by_id.get(raw["time_kind"]["id"], "").split(".", 1)[-1] if raw["time_kind"] else "holds_at"
    return {
        "assertion": raw["id"], "relation": relation, "value": value, "status": status,
        "vf": to_date(raw["valid_from"]["name"]) if raw["valid_from"] else None,
        "vt": to_date(raw["valid_to"]["name"]) if raw["valid_to"] else None,
        "time_kind": tk, "precision": S.member_by_id.get(raw["precision"]["id"], "").split(".")[-1] if raw["precision"] else None,
        "as_written": raw["as_written"]["text"] if raw["as_written"] else None,
        "ref": to_date(raw["reference_date"]["name"]) if raw["reference_date"] else None,
        "reference_rule": S.member_by_id.get(raw["reference_rule"]["id"], "").split(".", 1)[-1] if raw["reference_rule"] else None,
        "source": parse_source(raw["source"]["text"] if raw["source"] else ""),
        "quote": raw["quote"]["text"] if raw["quote"] else None, "run": raw["run"]["text"] if raw["run"] else None,
        "recorded_on": raw["recorded_on"]["name"] if raw["recorded_on"] else None,
        "key": raw["key"]["text"] if raw["key"] else raw["id"],
    }


def _value_out(value):
    return value[1] if value[0] != "member" else None


def _source(d: dict) -> dict:
    s = d["source"]
    return {"assertion": d["assertion"], "key": d["key"], "content_id": s.get("content_id"), "note_epoch": s.get("note_epoch"),
            "unit": s.get("unit"), "byte_range": s.get("byte_range"), "note_content_id": s.get("note_content_id"),
            "file": s.get("file"), "origin": s.get("origin"), "rule": s.get("rule"), "quote": d["quote"],
            "as_written": d["as_written"], "reference_date": d["ref"].isoformat() if d["ref"] else None,
            "reference_rule": d["reference_rule"], "run": d["run"], "recorded_on": d["recorded_on"]}


def _entry(a: rules.A, sources: list) -> dict:
    d = a.extra["d"]
    return {"value": _value_out(a.value), "value_kind": a.value[0], "valid_from": a.vf.isoformat() if a.vf else None,
            "valid_to": a.vt.isoformat() if a.vt else None, "time_kind": a.kind, "precision": d["precision"],
            "status": d["status"], "sources": [_source(x.extra["d"]) for x in sources]}


def _ledgers(S) -> bool:
    """The store holds the retype and trash ledgers (step 7) and is bound to a Lake."""
    return S.store is not None and bool(S.store.marker) and (getattr(S.store, "schema_version", 0) or 0) >= 7


def read_history(S, object_id: str, as_of: dt.date, include_all: bool = False) -> dict:
    """`S` is a Session-like holder (client, reg, ids, maps); the answer of one object at one date."""
    started = time.perf_counter()
    try:
        view = S.client.get_object(object_id)
    except LakeRefused:
        raise InputRefused("object_not_found") from None
    obj = view["object"]
    in_trash = False
    if obj.get("trashed"):
        # An object code put in the trash is read with its withdrawn assertions and `trash_changes`, marked so (SPEC-069 amendment 37,
        # AC-29 (ii), R5-1 S-2); any other object in the trash is not found.
        from kos_graph import emptied
        if not (_ledgers(S) and emptied.in_trash(S.store, S.store.marker, object_id)):
            raise InputRefused("object_not_found")
        in_trash = True
    aliases = [v["object"]["text"] for v in property_values(view, S.rid("value_class", "aliases"))] \
        if ("value_class", "aliases") in S.ids else []
    partner = S.ids[("assertion_property", "assertion.subject")].get("partner_id")
    listed = []
    for group in (view["properties"], view["extraProperties"]):
        for p in group:
            if (partner and p["propertyId"] == partner) or (not partner and p["name"] == "Subject of"):
                listed = [v["object"]["id"] for v in p["values"]]
    decoded = [_decode(S, _read_assertion(S, a)) for a in listed]
    by_class = defaultdict(list)
    for d in decoded:
        a = rules.A(d["assertion"], d["value"], d["vf"], d["vt"], d["time_kind"], d["ref"], 0, d["status"], {"d": d},
                    date_class=bool(S.reg.classes.get(d["relation"]) and S.reg.classes[d["relation"]].value_kind == "dates"))
        by_class[d["relation"]].append(a)
    classes = []
    for relation, items in sorted(by_class.items(), key=lambda kv: str(kv[0])):
        cls = S.reg.classes.get(relation)
        single = bool(cls and cls.single_valued)
        name = cls.name if cls else (S.reg.object_types[relation].name if relation in S.reg.object_types else str(relation))
        active = [a for a in items if a.status != "withdrawn"]
        # the order of entry is not in the Lake; the key's order is a stable stand-in for ties after the dates
        for i, a in enumerate(sorted(active, key=lambda a: (a.extra["d"]["recorded_on"] or "", a.extra["d"]["run"] or "", a.key))):
            a.entry = i
        row = {"key": relation, "name": name, "single_valued": single, "values": [], "contradicted_by": [], "ended": None,
               "projected": []}
        if single:
            value, w, ended = rules.value_at(active, as_of)
            if w is not None:
                row["ended"] = ended.isoformat() if ended else None
                if value is not None:
                    row["values"].append(_entry(w, rules.support(active, as_of, w)))
                others = defaultdict(list)
                for a in active:
                    if rules.contradicts(w, a):
                        others[a.value].append(a)
                for v, group in others.items():
                    row["contradicted_by"].append(_entry(group[0], group))
        else:
            by_value = defaultdict(list)
            for a in active:
                by_value[a.value].append(a)
            for v, group in sorted(by_value.items()):
                if rules.winner(group, as_of) and rules.multi_holds(group, as_of):
                    w = rules.winner(group, as_of)
                    row["values"].append(_entry(w, [a for a in group if rules.known(a, as_of)]))
        if cls is not None and (("value_class" if cls.kind == "value" else "link_class", relation) in S.ids):
            vk = "object" if cls.value_kind == "objects" else {"numbers": "number", "dates": "date", "texts": "text"}[cls.value_kind]
            pv = property_values(view, S.class_property(relation))
            row["projected"] = [lake_key(vk, v["object"]) for v in pv]
        classes.append(row)
    out = {"run_id": log.run_id(), "as_of": as_of.isoformat(),
           "object": {"id": object_id, "name": obj["name"], "aliases": aliases, **({"in_trash": True} if in_trash else {})},
           "classes": classes}
    marker = S.store.marker if S.store is not None else None
    if marker and _ledgers(S):                       # a store below step 7 has no ledgers to read (R5-1 S-4)
        from kos_graph import emptied, retype
        out["type_changes"] = retype.type_changes(S.store, marker, object_id)          # SPEC-074 Amendment 6, item 7
        out["trash_changes"] = emptied.trash_changes(S.store, marker, object_id)       # SPEC-069 amendment 37 (S-1)
        keys = [d["key"] for d in decoded]
        out["status_changes"] = [                                                     # Amendment 6, item 8: the reason of a withdrawal
            {"key": r["key"], "class": r["relation_key"], "old": r["old"], "new": r["new"], "at": r["at"], "run": r["run_id"],
             "reason": r["reason"], "entry": r["entry"], "basis": r["basis"]}
            for r in S.store.q("SELECT c.*, a.relation_key FROM asrt_status_changes c JOIN asrt_assertions a ON a.key=c.key "
                               "WHERE a.lake_marker=? AND c.reason IS NOT NULL AND c.key IN (%s) ORDER BY c.rowid" % ",".join("?" * len(keys)),
                               (marker, *keys))] if keys else []
    if include_all:
        out["all"] = [{"assertion": d["assertion"], "class": d["relation"], "value": _value_out(d["value"]),
                       "status": d["status"], "valid_from": d["vf"].isoformat() if d["vf"] else None,
                       "valid_to": d["vt"].isoformat() if d["vt"] else None} for d in decoded]
    log.event(9, "history", "HISTORY_READ", object=object_id, as_of=as_of.isoformat(), assertions=len(decoded),
              classes=len(classes), ms=int((time.perf_counter() - started) * 1000))
    return out


def format_lines(out: dict) -> str:
    lines = [f"{out['object']['name']} ({out['object']['id']}) on {out['as_of']}"]
    for c in out["classes"]:
        lines.append(f"  {c['name']} [{c['key']}]" + (" (single-valued)" if c["single_valued"] else ""))
        for v in c["values"]:
            lines.append(f"    {v['value']}  {v['valid_from'] or '..'} - {v['valid_to'] or '..'}  {v['status']}  "
                         f"sources: {len(v['sources'])}")
        for v in c["contradicted_by"]:
            lines.append(f"    contradicted by {v['value']}  {v['status']}")
        if c["ended"]:
            lines.append(f"    ended {c['ended']}")
        if c["projected"]:
            lines.append(f"    in the Lake now: {', '.join(map(str, c['projected']))}")
    return "\n".join(lines)
