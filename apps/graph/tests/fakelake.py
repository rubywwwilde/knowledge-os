"""A fake Lake for the tests: the app's MCP tools on plain Python data, recording every call it gets.

It follows the app's rules the module relies on: tools take IDs; a number or a date is one object per value; a text is a new
object on every call; an equal value commits nothing; `replace_value` keeps the old value's place; a property's partner
("<name> of") shows on its values; `get_properties` lists the supertypes' properties first.
"""

from __future__ import annotations

from decimal import Decimal

from kos_graph.errors import LakeRefused


class Crash(BaseException):
    """Raised by the fake after a chosen write, to stand for a process that died."""


class FakeLake:
    def __init__(self):
        self.n = 0
        self.objs: dict = {}
        self.supers: dict = {}
        self.fields: dict = {}   # type or object id -> [property ids]
        self.props: dict = {}
        self.rels: dict = {}     # object id -> [relation dicts]
        self.calls: list = []
        self.events = 0
        self.event_log: list = []
        self.client = None
        self.crash_after_event = None
        self.initialized = 0
        for sid, name, sup in [("system:object", "object", None), ("system:thing", "thing", "system:object"),
                               ("system:type", "type", "system:thing"), ("system:text", "text", "system:object"),
                               ("system:plaintext", "plaintext", "system:text"), ("system:number", "number", "system:object"),
                               ("system:date", "date", "system:object")]:
            self.objs[sid] = {"id": sid, "name": name, "typeIds": ["system:type"], "supertypeId": sup, "text": None,
                              "file": None, "trashed": False}
            self.supers[sid] = sup

    # ---- transport
    def initialize(self):
        self.initialized += 1

    def close(self):
        pass

    def call(self, tool, args):
        self.calls.append((tool, dict(args)))
        return getattr(self, "t_" + tool)(**args)

    def writes(self):
        return [c for c in self.calls if c[0] in ("create_type", "create_object", "create_property", "add_property",
                                                  "rename", "add_value", "replace_value", "remove_value", "set_type", "trash",
                                                  "restore")]

    # ---- helpers
    def _id(self, prefix="o"):
        self.n += 1
        return f"{prefix}{self.n}"

    def _view(self, oid):
        o = self.objs[oid]
        return dict(o)

    def _get(self, oid):
        if oid not in self.objs:
            raise LakeRefused(f"No object {oid}", tool="get_object")
        return self.objs[oid]

    def _commit(self, tool, args):
        self.events += 1
        self.event_log.append((tool, dict(args)))
        if self.crash_after_event is not None and self.events >= self.crash_after_event:
            self.crash_after_event = None
            raise Crash()

    def chain(self, tid):
        out = []
        while tid:
            out.append(tid)
            tid = self.supers.get(tid)
        return out

    def _recorded(self, oid):
        o = self.objs[oid]
        seen = []
        for t in o["typeIds"]:
            for c in reversed(self.chain(t)):
                for p in self.fields.get(c, []):
                    if p not in seen:
                        seen.append(p)
        for p in self.fields.get(oid, []):
            if p not in seen:
                seen.append(p)
        return seen

    def _values(self, oid, pid):
        return [{"relationId": r["id"], "object": self._view(r["value"])} for r in self.rels.get(oid, [])
                if r["prop"] == pid and not r["trashed"]]

    # ---- tools
    def t_get_object(self, id):
        o = self._get(id)
        rec = self._recorded(id)
        props = [{"propertyId": p, "name": self.props[p]["name"], "expectedTypeIds": self.props[p]["expected"],
                  "values": self._values(id, p)} for p in rec]
        extra = []
        for p in list(self.props):
            if p in rec:
                continue
            vals = self._values(id, p)
            if vals:
                extra.append({"propertyId": p, "name": self.props[p]["name"], "expectedTypeIds": self.props[p]["expected"],
                              "values": vals})
        for p, info in self.props.items():
            partner_of = info.get("partner_of")
            if not partner_of or p in rec:
                continue
            vals = [{"relationId": r["id"] + "~", "object": self._view(subj)} for subj, rs in self.rels.items() for r in rs
                    if r["prop"] == partner_of and r["value"] == id and not r["trashed"]]
            if vals:
                extra.append({"propertyId": p, "name": info["name"], "expectedTypeIds": [], "values": vals})
        return {"object": self._view(id), "properties": props, "extraProperties": extra}

    def t_list_objects(self, typeId="system:thing"):
        out = []
        for o in self.objs.values():
            if o["trashed"] or o["id"].startswith("system:") and typeId == "system:thing":
                continue
            if "system:type" in o["typeIds"] and typeId != "system:type":
                continue
            if any(typeId in self.chain(t) for t in o["typeIds"]) and o["id"] != typeId:
                out.append(self._view(o["id"]))
        return {"objects": out}

    def t_inbox_list(self, status=None):
        """The app's inbox listing: it answers `graph_not_set_up` while the server's own graph folder has no store (`graph_set_up` False)."""
        if not getattr(self, "graph_set_up", True):
            raise LakeRefused('{"_tag":"InboxRefused","reason":"graph_not_set_up"}', tool="inbox_list")
        return {"entries": []}

    def t_processing(self, fileIds=None, contentIds=None):
        return {"versions": []}                      # no file holds any content here: a fill or backfill finds no file name (SPEC-103 C)

    def t_list_types(self):
        return {"types": [self._view(o["id"]) for o in self.objs.values()
                          if "system:type" in o["typeIds"] and not o["trashed"]]}

    def t_get_properties(self, typeId):
        out = []
        for c in reversed(self.chain(typeId)):
            for p in self.fields.get(c, []):
                if p not in [x["propertyId"] for x in out] and not self.objs[p]["trashed"]:
                    out.append({"propertyId": p, "name": self.props[p]["name"], "expectedTypeIds": self.props[p]["expected"]})
        return {"properties": out}

    def t_create_type(self, name, supertypeId="system:thing"):
        self._get(supertypeId)
        tid = self._id("t")
        self.objs[tid] = {"id": tid, "name": name, "typeIds": ["system:type"], "supertypeId": supertypeId, "text": None,
                          "file": None, "trashed": False}
        self.supers[tid] = supertypeId
        self._commit("create_type", {"name": name})
        return self._view(tid)

    def t_create_object(self, name="", typeId="system:thing"):
        self._get(typeId)
        oid = self._id("o")
        self.objs[oid] = {"id": oid, "name": name, "typeIds": [typeId], "supertypeId": None, "text": None, "file": None,
                          "trashed": False}
        self._commit("create_object", {"name": name})
        return self._view(oid)

    def t_create_property(self, id, name, valueKind, expectedTypeId=None):
        self._get(id)
        kind = {"numbers": "system:number", "dates": "system:date", "texts": "system:text"}.get(valueKind)
        expected = [kind] if kind else ([expectedTypeId] if expectedTypeId else [])
        pid, partner = self._id("p"), self._id("p")
        for p, n, e in ((pid, name, expected), (partner, name + " of", [])):
            self.props[p] = {"name": n, "expected": e}
            self.objs[p] = {"id": p, "name": n, "typeIds": ["system:property"], "supertypeId": None, "text": None,
                            "file": None, "trashed": False}
        self.props[partner]["partner_of"] = pid
        self.fields.setdefault(id, []).append(pid)
        self._commit("create_property", {"name": name})
        return {"property": {"propertyId": pid, "name": name, "expectedTypeIds": expected}, "partnerPropertyId": partner}

    def t_add_property(self, id, propertyId):
        self._get(id)
        if propertyId not in self.props:
            raise LakeRefused("no property")
        if propertyId not in self.fields.setdefault(id, []):
            self.fields[id].append(propertyId)
            self._commit("add_property", {"id": id})
        return {"propertyId": propertyId, "name": self.props[propertyId]["name"], "expectedTypeIds": self.props[propertyId]["expected"]}

    def t_rename(self, id, name):
        self._get(id)["name"] = name
        self._commit("rename", {"id": id})
        return self._view(id)

    def t_set_type(self, id, typeId):
        """The app's `set_type`: the object's types are replaced by the one given; its values stay."""
        o = self._get(id)
        if typeId not in self.objs or "system:type" not in self.objs[typeId]["typeIds"]:
            raise LakeRefused(f"No type {typeId}", tool="set_type")
        o["typeIds"] = [typeId]
        self._commit("set_type", {"id": id, "typeId": typeId})
        return self._view(id)

    def _set_trashed(self, id, trashed):
        """A property goes to the trash and comes back with its partner."""
        self._get(id)["trashed"] = trashed
        for partner, info in self.props.items():
            if info.get("partner_of") and id in (partner, info["partner_of"]):
                self.objs[partner]["trashed"] = self.objs[info["partner_of"]]["trashed"] = trashed

    def t_trash(self, id):
        self._set_trashed(id, True)
        self._commit("trash", {"id": id})
        return self._view(id)

    def t_restore(self, id):
        o = self._get(id)
        if o["trashed"]:
            self._set_trashed(id, False)
            self._commit("restore", {"id": id})
        return self._view(id)

    def _value_object(self, value):
        if "objectId" in value:
            self._get(value["objectId"])
            if self.objs[value["objectId"]]["trashed"]:
                raise LakeRefused("trashed")
            return value["objectId"]
        if "number" in value:
            n = value["number"]
            try:
                Decimal(n)
            except Exception:
                raise LakeRefused("bad number") from None
            oid = "number:" + n
            self.objs.setdefault(oid, {"id": oid, "name": n, "typeIds": ["system:number"], "supertypeId": None, "text": None,
                                       "file": None, "trashed": False})
            return oid
        if "date" in value:
            oid = "date:" + value["date"]
            self.objs.setdefault(oid, {"id": oid, "name": value["date"], "typeIds": ["system:date"], "supertypeId": None,
                                       "text": None, "file": None, "trashed": False})
            return oid
        if len(value["text"]) > 4096:
            raise LakeRefused("too long")
        oid = self._id("x")
        self.objs[oid] = {"id": oid, "name": "", "typeIds": ["system:text", value["formatId"]], "supertypeId": None,
                          "text": value["text"], "file": None, "trashed": False}
        return oid

    def t_add_value(self, id, propertyId, value, after=None):
        self._get(id)
        if propertyId not in self.props:
            raise LakeRefused("no property")
        vo = self._value_object(value)
        for r in self.rels.get(id, []):
            if r["prop"] == propertyId and r["value"] == vo and not r["trashed"]:
                return {"relationId": r["id"], "value": self._view(vo)}
        r = {"id": self._id("r"), "prop": propertyId, "value": vo, "trashed": False}
        self.rels.setdefault(id, []).append(r)
        self._commit("add_value", {"id": id, "propertyId": propertyId})
        return {"relationId": r["id"], "value": self._view(vo)}

    def _rel(self, id, relationId):
        for r in self.rels.get(id, []):
            if r["id"] == relationId and not r["trashed"]:
                return r
        raise LakeRefused("not a value on the object")

    def t_replace_value(self, id, relationId, value):
        old = self._rel(id, relationId)
        vo = self._value_object(value)
        if vo == old["value"]:
            return {"relationId": old["id"], "value": self._view(vo)}
        for r in self.rels[id]:
            if r["prop"] == old["prop"] and r["value"] == vo and not r["trashed"]:
                r["trashed"] = True
        new = {"id": self._id("r"), "prop": old["prop"], "value": vo, "trashed": False}
        idx = self.rels[id].index(old)
        old["trashed"] = True
        self.rels[id].insert(idx, new)
        self._commit("replace_value", {"id": id})
        return {"relationId": new["id"], "value": self._view(vo)}

    def t_remove_value(self, id, relationId):
        self._rel(id, relationId)["trashed"] = True
        self._commit("remove_value", {"id": id})
        return self.t_get_object(id)

    # ---- conveniences for tests
    def find(self, name, type_id=None):
        return [o for o in self.objs.values() if o["name"] == name and (type_id is None or type_id in o["typeIds"])]

    def values_of(self, oid, prop_name):
        pid = next(p for p, i in self.props.items() if i["name"] == prop_name and p in self._recorded(oid) or
                   (i["name"] == prop_name and any(r["prop"] == p for r in self.rels.get(oid, []))))
        return [self.objs[r["value"]] for r in self.rels.get(oid, []) if r["prop"] == pid and not r["trashed"]]
