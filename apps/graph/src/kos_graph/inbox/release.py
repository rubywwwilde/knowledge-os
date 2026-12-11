"""The open release: what the accepted and merged entries bring, as the entries a release holds, and the rows `types apply` writes
(SPEC-074 "The registry in two levels, with releases", "The preview and the apply").

A release holds entries of four kinds (`object_type`, `link_class`, `type_alias`, `widen`), in an order a composition can follow:
object types parent first, link classes, aliases, widenings; then, made by code (`by_code`), the widenings of `mentioned_in`,
`same_as` and `possibly_same_as` to each new root. The release only adds.
"""

from __future__ import annotations

import json

from kos_graph.inbox import read, service
from kos_graph.store import now_iso

CODE_WIDENED = ("mentioned_in", "same_as", "possibly_same_as")
BY_CODE = "by_code"


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _decision_of(store, entry_id: str, action: str) -> str:
    row = store.one("SELECT decision_id FROM inbox_decisions WHERE entry_id=? AND action=? ORDER BY decision_id DESC",
                    (entry_id, action))
    return str(row["decision_id"]) if row else "-"


def _norm(text: str) -> str:
    return " ".join(str(text).casefold().split())


def release_entries(store, registry) -> list:
    """The entries of the open release, in composition order: `[{kind, key, entry, decision}]`. `registry` is the registry before
    the release (it tells which aliases a type already has). Empty when nothing is open."""
    ids = service.open_release(store)
    objects, links, aliases, widens = [], [], [], []
    for entry_id in ids:
        row = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (entry_id,))
        if row["status"] == "accepted":
            f = service.accepted_fields(store, entry_id)
            if not f:
                continue
            decision = _decision_of(store, entry_id, "accept")
            if f["kind"] == "object_type":
                objects.append({"kind": "object_type", "key": f["key"], "decision": decision, "entry_id": entry_id,
                                "entry": {"key": f["key"], "name": f["name"], "parent": f["parent"],
                                          "aliases": list(f.get("aliases") or []), "definition": f.get("definition") or "",
                                          **({"narrows": list(f["narrows"])} if f.get("narrows") else {})}})     # SPEC-074 Amendment 6
            elif f["kind"] == "link_class":
                links.append({"kind": "link_class", "key": f["key"], "decision": decision, "entry_id": entry_id,
                              "entry": {"key": f["key"], "name": f["name"], "subject_types": list(f["domain"]),
                                        "object_types": list(f["range"]), "single_valued": False,
                                        "aliases": list(f.get("aliases") or []), "definition": f.get("definition") or ""}})
            else:
                body = {"subject_types": list(f.get("domain") or []), "object_types": list(f.get("range") or [])}
                if f.get("definition"):
                    body["definition"] = f["definition"]
                widens.append({"kind": "widen", "key": f["key"], "entry": body, "decision": decision, "entry_id": entry_id})
        else:                                         # merged into a registry type: its forms become that type's aliases
            target = row["merged_into"]
            known = registry.object_types.get(target) if row["kind"] == "object_type" else registry.classes.get(target)
            held = {_norm(known.name), *(_norm(a) for a in known.aliases)} if known is not None else set()
            decision = _decision_of(store, entry_id, "merge")
            if row["kind"] == "link_type" and read.entry_inverse(store, row):
                continue            # SPEC-074 Amendment 4: an inverse merge adds no alias (its forms name the reverse relation)
            for form in dict.fromkeys([row["name"], *read.forms_of(store, entry_id)]):
                if _norm(form) not in held:
                    held.add(_norm(form))
                    aliases.append({"kind": "type_alias", "key": target, "entry": {"alias": form}, "decision": decision,
                                    "entry_id": entry_id})
    objects.sort(key=lambda e: e["entry"]["parent"] != "thing")          # parents first (stable)
    code = []
    for e in objects:
        if e["entry"]["parent"] == "thing":
            for cls in CODE_WIDENED:
                if cls in registry.classes:
                    code.append({"kind": "widen", "key": cls, "entry": {"subject_types": [e["key"]], "object_types": []},
                                 "decision": BY_CODE, "entry_id": e["entry_id"]})
    return objects + links + aliases + widens + code


def hypothetical(registry, entries: list) -> dict | None:
    """The release `types apply` would make from `entries`, as the composition takes a release; None when nothing is open."""
    if not entries:
        return None
    number = registry.release_count + 1
    return {"number": number, "version": f"{registry.files_version}.{number}", "files_version": registry.files_version,
            "applied_at": now_iso(), "entries": [dict(e) for e in entries]}


def counts(entries: list) -> dict:
    return {"object_types": sum(1 for e in entries if e["kind"] == "object_type"),
            "link_classes": sum(1 for e in entries if e["kind"] == "link_class"),
            "widens": sum(1 for e in entries if e["kind"] == "widen"),
            "aliases": sum(1 for e in entries if e["kind"] == "type_alias"),
            "by_code": sum(1 for e in entries if e["decision"] == BY_CODE)}


def write_release(store, release: dict, entry_ids: list, command: str, digest: str) -> None:
    """The release row, its entries and each decided entry's status `applied` with its release, in one transaction."""
    with store.tx():
        store.conn.execute("INSERT INTO reg_releases (release, version, files_version, applied_at, command, preview_digest) "
                           "VALUES (?,?,?,?,?,?)", (release["number"], release["version"], release["files_version"],
                                                    release["applied_at"], command, digest))
        for order, e in enumerate(release["entries"], 1):
            store.conn.execute("INSERT INTO reg_entries (release, ord, kind, key, entry_json, decision) VALUES (?,?,?,?,?,?)",
                               (release["number"], order, e["kind"], e["key"], canonical(e["entry"]), e["decision"]))
        for entry_id in entry_ids:
            store.conn.execute("UPDATE inbox_entries SET status='applied', release=? WHERE entry_id=?",
                               (release["number"], entry_id))
