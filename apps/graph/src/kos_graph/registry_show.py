"""`kos-graph registry show`: the composed registry of a store, read only (SPEC-074 "The registry in two levels", item 8)."""

from __future__ import annotations

from kos_graph.extraction.registry_view import definition_of


def _type_row(reg, t) -> dict:
    return {"key": t.key, "name": t.name, "parent": t.parent, "aliases": list(t.aliases), "since": t.since,
            "definition": definition_of(reg, t.key)}


def _class_row(reg, c) -> dict:
    row = {"key": c.key, "name": c.name, "kind": c.kind, "domain": list(c.subject_types), "range": list(c.object_types),
           "single_valued": c.single_valued, "since": c.since, "aliases": list(c.aliases),
           "definition": definition_of(reg, c.key)}
    if c.kind == "value":
        row["value_kind"] = c.value_kind
    return row


def describe(reg, store_version: int) -> dict:
    roots = []
    for r in reg.roots():
        roots.append({**_type_row(reg, r), "subtypes": [_type_row(reg, t) for t in reg.subtypes(r.key)]})
    return {"store_version": store_version, "version": reg.version, "files_version": reg.files_version,
            "files": [dict(f) for f in reg.file_set],
            "releases": [{"release": r["number"], "version": r["version"], "files_version": r["files_version"],
                          "applied_at": r["applied_at"],
                          "entries": [{"kind": e["kind"], "key": e["key"], "entry": e["entry"], "decision": e["decision"]}
                                      for e in r["entries"]]} for r in reg.releases],
            "roots": roots,
            "pass_roots": [t.key for t in reg.pass_roots()],
            "widenings": [{"release": r["number"], "since": r["version"], "class": e["key"],
                           "subject_types": list((e["entry"] or {}).get("subject_types") or []),
                           "object_types": list((e["entry"] or {}).get("object_types") or []),
                           "by_code": e["decision"] == "by_code"}
                          for r in reg.releases for e in r["entries"] if e["kind"] == "widen"],
            "made_by_code": sorted(t.key for t in reg.object_types.values() if not reg.staged_extractable(t) and not t.system),
            "link_classes": [_class_row(reg, c) for c in reg.classes.values() if c.kind == "link"],
            "value_classes": [_class_row(reg, c) for c in reg.classes.values() if c.kind == "value"],
            "shadowed": reg.shadowed, "roots_over": reg.roots_over}


def words(d: dict) -> str:
    lines = [f"Registry {d['version']} (files {d['files_version']}, {len(d['releases'])} release(s))"]
    for f in d["files"]:
        lines.append(f"File {f['file_id']} sha256 {f['sha256']}")
    for r in d["releases"]:
        lines.append(f"Release {r['release']} (version {r['version']}, on files {r['files_version']}, {r['applied_at']}): "
                     + ", ".join(f"{e['kind']} {e['key']}" for e in r["entries"]))
    for r in d["roots"]:
        lines.append(f"Root {r['name']} [{r['key']}] since {r['since']}: {r['definition']}")
        for s in r["subtypes"]:
            lines.append(f"  Subtype {s['name']} [{s['key']}] since {s['since']}: {s['definition']}")
    lines.append("Pass roots: " + ", ".join(d["pass_roots"]))
    for w in d["widenings"]:
        lines.append(f"Widening of {w['class']} since {w['since']} (release {w['release']}"
                     f"{', by code' if w['by_code'] else ''}): adds domain {', '.join(w['subject_types']) or '-'}, "
                     f"range {', '.join(w['object_types']) or '-'}")
    for c in d["link_classes"]:
        lines.append(f"Link {c['name']} [{c['key']}] ({', '.join(c['domain'])} -> {', '.join(c['range']) or 'any'}) "
                     f"since {c['since']}: {c['definition']}")
    for c in d["value_classes"]:
        lines.append(f"Value {c['name']} [{c['key']}] ({', '.join(c['domain'])}; {c.get('value_kind')}) since {c['since']}: "
                     f"{c['definition']}")
    return "\n".join(lines)


def _q(text) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _arr(values) -> str:
    return "[" + ", ".join(_q(v) for v in values) + "]"


def toml(reg) -> str:
    """The composed registry in the registry file format; definitions stand as comments before their entries."""
    out = ['format = "kos-graph.registry/1"', f"version = {_q(reg.version)}", ""]

    def note(key):
        text = definition_of(reg, key)
        if text:
            out.append("# " + text.replace("\n", " "))

    for t in reg.ordered_types():
        note(t.key)
        out += ["[[object_type]]", f"key = {_q(t.key)}", f"name = {_q(t.name)}", f"parent = {_q(t.parent)}",
                f"aliases = {_arr(t.aliases)}", f"since = {_q(t.since)}", f"system = {'true' if t.system else 'false'}", ""]
    for c in reg.classes.values():
        note(c.key)
        out += ["[[link_class]]" if c.kind == "link" else "[[value_class]]", f"key = {_q(c.key)}", f"name = {_q(c.name)}",
                f"subject_types = {_arr(c.subject_types)}"]
        if c.kind == "value":
            out.append(f"value_kind = {_q(c.value_kind)}")
        if c.object_types:
            out.append(f"object_types = {_arr(c.object_types)}")
        out += [f"single_valued = {'true' if c.single_valued else 'false'}", f"aliases = {_arr(c.aliases)}",
                f"since = {_q(c.since)}", ""]
    for m in reg.members.values():
        out += ["[[member]]", f"key = {_q(m.key)}", f"type = {_q(m.type)}", f"name = {_q(m.name)}", f"since = {_q(m.since)}", ""]
    return "\n".join(out)
