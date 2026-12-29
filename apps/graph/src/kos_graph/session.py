"""What a writing command holds while it works: store, Lake, registry, the day, counters and the reads they share."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from kos_graph.claims import number_canonical
from kos_graph.errors import LakeRefused

TIME_NAMES = {"starts": "starts", "ends": "ends", "holds_at": "holds at", "starts_and_ends": "starts and ends"}
COUNTERS = ("batches", "claims", "refused", "objects_created", "aliases_added", "assertions_written", "assertions_known",
            "resumed", "repaired", "remade", "withdrawn", "status_changes", "projection_writes", "held",
            "objects_trashed", "objects_restored", "empty_kept",          # SPEC-069 amendment 37
            "objects_retyped", "retypes_skipped")                          # SPEC-074 Amendment 6


class Session:
    def __init__(self, store, writer, registry, today: dt.date | None = None, run: str | None = None, client=None):
        self.store = store
        self.writer = writer
        self.client = client if client is not None else writer.client
        self.reg = registry
        self.marker = store.marker
        self.ids = store.registry_ids(self.marker)
        self.today = today
        self.run = run
        self.counts = dict.fromkeys(COUNTERS, 0)
        self.contradictions: list = []
        self.batch: int | None = None            # the batch being entered
        self.places: dict = {}                   # (subject, class) -> the place as this entry found it, until its page is brought up to date
        self.views: dict = {}                    # the pages this batch read for it
        self._info: dict = {}
        self.type_by_id = {r["lake_id"]: k for (kind, k), r in self.ids.items() if kind == "object_type"}
        self.class_by_property = {r["lake_id"]: k for (kind, k), r in self.ids.items() if kind in ("link_class", "value_class")}
        self.member_by_id = {r["lake_id"]: k for (kind, k), r in self.ids.items() if kind == "member"}

    def rid(self, kind: str, key: str) -> str:
        return self.ids[(kind, key)]["lake_id"]

    def prop(self, key: str) -> str:
        return self.rid("assertion_property", "assertion." + key)

    def class_property(self, relation_key: str) -> str:
        c = self.reg.classes.get(relation_key)
        if c is None and relation_key != "aliases":
            return self.rid("object_type", relation_key)
        return self.rid("value_class" if relation_key == "aliases" or c.kind == "value" else "link_class", relation_key)

    def object_info(self, lake_id: str, fresh: bool = False):
        """(name, type keys) of an object; None when the Lake has none or it is in the trash."""
        if not fresh and lake_id in self._info:
            return self._info[lake_id]
        try:
            view = self.client.get_object(lake_id)
        except LakeRefused:
            return None
        obj = view["object"]
        info = None if obj.get("trashed") else (obj["name"], [self.type_by_id[t] for t in obj["typeIds"] if t in self.type_by_id])
        self._info[lake_id] = info
        return info

    def lake_type_ids(self, lake_id: str) -> list | None:
        """Every type ID the Lake shows on an object, read now (those the registry does not map included); None when it has none."""
        try:
            return list(self.client.get_object(lake_id)["object"]["typeIds"])
        except LakeRefused:
            return None

    def bump(self, name: str, n: int = 1) -> None:
        self.counts[name] += n


def payload(vk: str, v: str) -> dict:
    return {"object": {"objectId": v}, "number": {"number": v}, "date": {"date": v},
            "text": {"text": v, "formatId": "system:plaintext"}}[vk]


def lake_key(vk: str, obj: dict):
    """The comparable form of a value object the Lake shows."""
    if vk == "object":
        return obj["id"]
    if vk == "number":
        try:
            return number_canonical(obj["name"])
        except ValueError:
            return obj["name"]
    if vk == "date":
        return obj["name"]
    return obj["text"]


def property_values(view: dict, property_id: str) -> list:
    for group in (view["properties"], view["extraProperties"]):
        for p in group:
            if p["propertyId"] == property_id:
                return p["values"]
    return []


def to_date(text):
    return dt.date.fromisoformat(text) if text else None


def decimal_of(text):
    try:
        return Decimal(text)
    except InvalidOperation:
        return None
