"""Entering batches of claims: identity, resolved claims, assertions in the Lake, withdrawal, statuses (SPEC-070)."""

from __future__ import annotations

import datetime as dt
import time

from kos_graph import corrections, dates, emptied, fault, guard, log, retype, widening
from kos_graph.extraction import quotes
from kos_graph.claims import NUMBER, Batch, assertion_key, number_canonical, parse_batch
from kos_graph.errors import LakeRefused
from kos_graph.project import compute_statuses, look, recompute, set_status
from kos_graph.session import TIME_NAMES, Session, lake_key, payload, property_values

RESERVED = ("name", "aliases", "thing")
VALUE_OF = {"numbers": "number", "dates": "date", "texts": "text"}


class ClaimRefused(Exception):
    """`says` is what a claim refused only because a person put its object in the trash states (subject, relation, value kind, value)."""

    def __init__(self, reason: str, says: tuple | None = None):
        super().__init__(reason)
        self.reason = reason
        self.says = says


def source_text(row: dict) -> str:
    return (f"content={row['content_id']} epoch={row['note_epoch']} unit={row['unit'] or '-'} "
            f"bytes={row['byte_range'] or '-'} note={row['note_content_id'] or '-'} origin={row['origin']} "
            f"rule={row['rule'] or '-'} file={row['file']}")


# ---- identity

def _aliases_of(S: Session, lake_id: str) -> set:
    cache = S.__dict__.setdefault("_aliases", {})
    if lake_id not in cache:
        view = S.client.get_object(lake_id)
        cache[lake_id] = {v["object"]["text"] for v in property_values(view, S.rid("value_class", "aliases"))}
    return cache[lake_id]


def _add_aliases(S: Session, lake_id: str, names: list, lake_name: str) -> None:
    have = None
    added = 0
    for name in names:
        if name == lake_name:
            continue
        if have is None:
            have = _aliases_of(S, lake_id)
        if name in have:
            continue
        S.writer.add_value(lake_id, S.rid("value_class", "aliases"), payload("text", name), kind="identity")
        have.add(name)
        added += 1
    if added:
        S.bump("aliases_added", added)
        log.event(8, "enter", "ALIAS_ADDED", lake_id=lake_id, count=added)


def _rename(S: Session, d: dict, info: tuple) -> tuple:
    """SPEC-069 amendment 35: a declaration by Lake ID with `name` and `rename_from` renames the object only while its Lake name is
    exactly `rename_from`, so a name given since, in the app or by an earlier run, is never overwritten. Returns the object's info."""
    if "name" not in d or info[0] != d["rename_from"] or d["name"] == info[0]:
        return info
    S.writer.rename(d["lake_id"], d["name"], kind="identity")
    info = (d["name"], info[1])
    S._info[d["lake_id"]] = info
    log.event(8, "enter", "OBJECT_RENAMED", lake_id=d["lake_id"])
    return info


def _retype(S: Session, b: Batch, d: dict, info: tuple) -> tuple:
    """SPEC-074 Amendment 6, item 6: a declaration by Lake ID with `type` and `retype_from` gives the object the Lake type of `type`
    while its types are exactly `retype_from`'s; an object of `type` already is reported, any other type is left (`type_changed`)."""
    if "type" not in d:
        return info
    new, old, lake_id = d["type"], d["retype_from"], d["lake_id"]
    if new not in S.reg.object_types or (("object_type", new) not in S.ids):
        log.event(9, "enter", "INPUT_REFUSED", line=b.line, reason="unknown_type")
        return info
    report = S.__dict__.setdefault("retypes", [])
    # The Lake's own type IDs, those the registry does not map (a type the owner added in the app) included: the app's `set_type`
    # replaces every type, so the retype runs only while they are exactly OLD's, and any other ID is the owner's change (R5-1 B-3).
    type_ids = S.lake_type_ids(lake_id)
    if type_ids == [S.rid("object_type", new)]:
        report.append({"lake_id": lake_id, "type": new, "outcome": "already"})
        return info
    if type_ids != [S.rid("object_type", old)]:
        S.bump("retypes_skipped")
        log.event(8, "enter", "RETYPE_SKIPPED", lake_id=lake_id, reason="type_changed")
        return info
    S.writer.set_type(lake_id, S.rid("object_type", new), kind="identity")
    release, entry = retype.narrowing_origin(S.reg, new)
    row_id = retype.record(S.store, marker=S.marker, lake_id=lake_id, from_type=old, to_type=new, release=release, entry=entry,
                           run=S.run or log.run_id(), content_id=b.content_id, assertion_key=None)
    S.store.conn.commit()
    S.__dict__.setdefault("_retype_rows", {})[(lake_id, new)] = row_id
    info = (info[0], [new])
    S._info[lake_id] = info
    report.append({"lake_id": lake_id, "type": new, "outcome": "retyped"})
    S.bump("objects_retyped")
    log.event(8, "enter", "OBJECT_RETYPED", lake_id=lake_id, release=release, entry=entry or "-")
    widening.after_retype(S, lake_id, new)          # item 8: links the new type does not fit are kept and offered as widenings
    return info


def _named_lake_ids(S: Session, b: Batch) -> list:
    """The Lake objects a batch's declarations and claims name, through a Lake ID or a stored ref."""
    out = []
    specs = [d for d in b.objects] + [c.get(k) for c in b.claims for k in ("subject", "object") if isinstance(c.get(k), dict)]
    for spec in specs:
        if "lake_id" in spec:
            out.append(spec["lake_id"])
        elif "ref" in spec:
            row = S.store.get_ref(S.marker, spec["ref"])
            if row is not None:
                out.append(row["lake_id"])
    return out


def _identity(S: Session, b: Batch) -> dict:
    emptied.restore_named(S, _named_lake_ids(S, b), b.content_id)      # SPEC-069 amendment 37: a claim restores a trashed object first
    refs = {}
    for d in b.objects:
        if "lake_id" in d:
            info = S.object_info(d["lake_id"])
            if info is None:
                log.event(9, "enter", "INPUT_REFUSED", line=b.line, reason="object_not_found")
                continue
            info = _retype(S, b, d, info)            # SPEC-074 Amendment 6: restore (above), retype, rename, aliases
            info = _rename(S, d, info)
            _add_aliases(S, d["lake_id"], d.get("aliases", []), info[0])
            continue
        ref = d["ref"]
        row = S.store.get_ref(S.marker, ref)
        if row is None:
            with guard.creation(S.store, S.writer, "create_object", d["name"], S.rid("object_type", d["type"]), kind="identity") as made:
                lake_id = made["id"]
                S.store.put_ref(S.marker, ref, lake_id, d["type"], log.run_id())
            S._info[lake_id] = (d["name"], [d["type"]])
            S.__dict__.setdefault("_aliases", {})[lake_id] = set()
            S.bump("objects_created")
            log.event(8, "enter", "OBJECT_CREATED", lake_id=lake_id, type=d["type"])
        else:
            lake_id = row["lake_id"]
        refs[ref] = lake_id
        info = S.object_info(lake_id)
        if info is not None:                          # none: a person put it in the trash, where the Lake takes no value
            _add_aliases(S, lake_id, d.get("aliases", []) + [d["name"]], info[0])
    return refs


# ---- one claim

def _type_check(S, batch, ci, role, type_keys, expected) -> None:
    if expected and not any(S.reg.is_a(t, e) for t in type_keys for e in expected):
        log.event(6, "enter", "TYPE_UNEXPECTED", batch=batch, claim=ci, role=role)


def _in_trash(S: Session, lake_id: str) -> bool:
    """A person's trash: an object code trashed came back before any claim that names it is read (`emptied.restore_named`)."""
    if S.object_info(lake_id) is not None:
        return False
    try:
        return bool(S.client.get_object(lake_id)["object"].get("trashed"))
    except LakeRefused:
        return False


def _resolve_object(S: Session, spec: dict, refs: dict, used: dict):
    """(Lake ID, type keys) of the object a claim names; the types are None when it is in the trash."""
    (k, x), = spec.items()
    if k == "ref":
        row = S.store.get_ref(S.marker, x)
        if row is None:
            raise ClaimRefused("unknown_ref")
        used[x] = row["lake_id"]
        return row["lake_id"], None if _in_trash(S, row["lake_id"]) else [row["type_key"]]
    if k == "member":
        r = S.ids.get(("member", x))
        if r is None:
            raise ClaimRefused("unknown_member")
        return r["lake_id"], [S.reg.members[x].type]
    info = S.object_info(x)
    if info is None and not _in_trash(S, x):
        raise ClaimRefused("object_not_found")
    return x, info and info[1]


def resolve_claim(S: Session, b: Batch, bn: int, ci: int, claim: dict, refs: dict, used: dict) -> dict:
    relation = claim["relation"]
    if relation in RESERVED:
        raise ClaimRefused("reserved_relation")
    rel = S.reg.relation(relation)
    if rel is None:
        raise ClaimRefused("unknown_relation")
    rkind, target = rel
    obj, val = claim.get("object"), claim.get("value")
    vk, value = "member", ""
    if rkind == "membership":
        if obj or val:
            raise ClaimRefused("kind_mismatch")
        class_name = target.name
    else:
        class_name = target.name
        if target.value_kind == "objects":
            if not obj or val:
                raise ClaimRefused("kind_mismatch")
            vk = "object"
        else:
            vk = VALUE_OF[target.value_kind]
            if obj or not val or next(iter(val)) != vk:
                raise ClaimRefused("kind_mismatch")
            value = next(iter(val.values()))
            if vk == "number":
                try:
                    if not NUMBER.match(value):
                        raise ValueError
                    value = number_canonical(value)
                except ValueError:
                    raise ClaimRefused("invalid_number") from None
            elif vk == "text" and not 1 <= len(value) <= 4096:
                raise ClaimRefused("text_too_long" if value else "kind_mismatch")
    origin, quote, rule = claim.get("origin", "model"), claim.get("quote"), claim.get("rule")
    if quote is not None and len(quote) > 4096:
        raise ClaimRefused("quote_too_long")
    if (origin == "model" and quote is None) or (origin == "code" and not rule):
        raise ClaimRefused("quote_missing")
    br = claim.get("byte_range")
    if br is not None:
        if not (isinstance(br, list) and len(br) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in br)
                and 0 <= br[0] < br[1]):
            raise ClaimRefused("bad_byte_range")
    mentions = [(m["as_written"], m["kind"], m.get("reading")) for m in claim.get("time", [])]
    kinds = [m[1] for m in mentions]
    if len(mentions) > 2 or kinds.count("starts") > 1 or kinds.count("ends") > 1:
        raise ClaimRefused("too_many_mentions")
    if "holds_at" in kinds and len(kinds) > 1:
        raise ClaimRefused("holds_at_not_alone")
    for written, *_rest in mentions:                 # SPEC-069 amendment 39 (R5-S1): as written, else in the quote's plain view
        if quote is None or not quotes.mention_in(written, quote):
            raise ClaimRefused("as_written_not_in_quote")
    subject_id, subject_types = _resolve_object(S, claim["subject"], refs, used)
    object_id, object_types = None, []
    if obj:
        object_id, object_types = _resolve_object(S, obj, refs, used)
        value = object_id
    ref_date, ref_rule = dates.choose_reference(b.document_date, b.meeting_date, b.modified_at)
    unresolved = bool(claim.get("unresolved")) and vk == "date"           # SPEC-326 A1: a due date that names no single day, kept as written
    try:
        if vk == "date":
            written = val["date"]
            if quote is None or not quotes.mention_in(written, quote):
                raise ClaimRefused("as_written_not_in_quote")
            if unresolved:
                vk, value = "text", written
                log.event(4, "dates", "DATE_UNRESOLVED", batch=bn, claim=ci, precision=_unresolved_precision(written, ref_date, claim.get("reading")))
        if vk == "date":
            span = dates.resolve(written, dates.value_reference(mentions, ref_date), claim.get("reading"))
            if span.precision != dates.DAY:
                raise ClaimRefused("value_date_not_a_day")
            value = span.lo.isoformat()
        # A1/DEC-432: the doubt reaches the graph with unknown validity, not refused; so does a writing beside the day its own note gives
        # (`undated`): it names no day, so it neither outranks nor contradicts that day, and both stay to be seen
        if unresolved and not mentions and (ref_date is None or claim.get("undated")):
            # the precision the value really reached (the registry has no member for none, so that case keeps `day`: a deviation, see the task notes)
            reached = _unresolved_precision(written, ref_date, claim.get("reading"))
            iv = dates.Interval(None, None, "holds_at", reached if reached in (dates.MONTH, dates.YEAR) else dates.DAY)
        else:
            iv = dates.interval(mentions, ref_date)
    except dates.DateError as e:
        raise ClaimRefused(e.reason) from None
    resolved = iv.valid_from or iv.valid_to
    log.event(4, "dates", "DATE_RESOLVED", batch=bn, claim=ci, time_kind=iv.time_kind, precision=iv.precision,
              reference_rule=ref_rule,
              year_stated=int(bool(resolved) and any(dates.year_stated(w, resolved.year)
                                                     for w in ([m[0] for m in mentions] or [(val or {}).get("date") or ""]))))
    key, core = assertion_key(subject_id, relation, (vk, value), iv.valid_from, iv.valid_to, TIME_NAMES[iv.time_kind],
                              b.content_id)
    if subject_types is None or object_types is None:
        raise ClaimRefused("object_in_trash", (subject_id, relation, vk, value))
    if rkind != "membership":
        _type_check(S, bn, ci, "subject", subject_types, target.subject_types)
        if obj:
            _type_check(S, bn, ci, "object", object_types, target.object_types)
    return {
        "key": key, "core": core, "subject_id": subject_id, "relation_key": relation, "relation_kind": rkind,
        "value_kind": vk, "value": value, "valid_from": iv.valid_from.isoformat() if iv.valid_from else None,
        "valid_to": iv.valid_to.isoformat() if iv.valid_to else None, "time_kind": iv.time_kind, "precision": iv.precision,
        "as_written": " | ".join(m[0] for m in mentions) or (val["date"] if vk == "date" or unresolved else None), "mentioned": bool(mentions),
        "reference_date": ref_date.isoformat() if ref_date else None, "reference_rule": ref_rule, "origin": origin,
        "rule": rule, "file": b.file, "content_id": b.content_id, "note_epoch": b.note_epoch,
        "note_content_id": b.note_content_id, "unit": claim.get("unit"),
        "byte_range": f"{br[0]}-{br[1]}" if br else None, "quote": quote, "class_name": class_name,
    }


def _unresolved_precision(written: str, ref, reading) -> str:
    """The precision an unresolved due date reached, for the trace: `month`, `year`, or `none` when the grammar raised."""
    try:
        return dates.resolve(written, ref, reading).precision
    except dates.DateError:
        return "none"


# ---- the assertion in the Lake

def _display(S: Session, row: dict) -> str:
    if row["value_kind"] == "object":
        info = S.object_info(row["value"])
        text = info[0] if info else row["value"]
    elif row["value_kind"] == "member":
        text = "-"
    else:
        text = row["value"]
    return text[:80]


def _name(S: Session, row: dict, class_name: str) -> str:
    return (f"{log.short(row['key'])} · {class_name}: {_display(S, row)} "
            f"({row['valid_from'] or ''}–{row['valid_to'] or ''})")


def expected_values(S: Session, row: dict) -> list:
    """[(property key, add_value payload, (kind, comparable))] in the order of the Assertion table."""
    out = [("subject", payload("object", row["subject_id"]), ("object", row["subject_id"])),
           ("relation", payload("object", S.class_property(row["relation_key"])), ("object", S.class_property(row["relation_key"])))]
    if row["value_kind"] != "member":
        pk = "object" if row["value_kind"] == "object" else row["value_kind"]
        out.append((pk, payload(row["value_kind"], row["value"]), (row["value_kind"], row["value"])))
    for k in ("valid_from", "valid_to"):
        if row[k]:
            out.append((k, payload("date", row[k]), ("date", row[k])))
    member = lambda kind, key: payload("object", S.rid("member", f"{kind}.{key}"))
    out.append(("time_kind", member("time_kind", row["time_kind"]), ("object", S.rid("member", "time_kind." + row["time_kind"]))))
    out.append(("precision", member("date_precision", row["precision"]),
                ("object", S.rid("member", "date_precision." + row["precision"]))))
    if row["as_written"]:
        out.append(("as_written", payload("text", row["as_written"]), ("text", row["as_written"])))
    if row["reference_date"]:
        out.append(("reference_date", payload("date", row["reference_date"]), ("date", row["reference_date"])))
    out.append(("reference_rule", member("reference_rule", row["reference_rule"]),
                ("object", S.rid("member", "reference_rule." + row["reference_rule"]))))
    source = source_text(row)
    out.append(("source", payload("text", source), ("text", source)))
    if row["quote"] is not None:
        out.append(("quote", payload("text", row["quote"]), ("text", row["quote"])))
    out.append(("run", payload("text", row["run"]), ("text", row["run"])))
    out.append(("recorded_on", payload("date", row["recorded_on"]), ("date", row["recorded_on"])))
    out.append(("key", payload("text", row["key"]), ("text", row["key"])))
    out.append(("status", member("assertion_status", row["status"]),
                ("object", S.rid("member", "assertion_status." + row["status"]))))
    return out


def _property_for(S, pk):
    return S.prop(pk)


def write_assertion(S: Session, row: dict, class_name: str) -> str:
    """Create or resume the assertion's Lake object and fill every value; returns how it went."""
    started = time.perf_counter()
    key16 = log.short(row["key"])
    type_id = S.rid("object_type", "assertion")
    resumed, found, existing = row["state"] == "pending" and row.get("_resume", False), None, {}
    lake_id = row["lake_id"]
    separate = bool(guard.binding_mode(S.store))
    if resumed:
        if lake_id:
            view = S.client.get_object(lake_id)
            found = "by_id"
        elif not separate:
            hit = next((o for o in S.client.list_objects(type_id) if o["name"].startswith(key16 + " ·")), None)
            if hit:
                lake_id, found = hit["id"], "by_name"
                S.store.set_lake_id(row["key"], lake_id)
                view = S.client.get_object(lake_id)
        if found:
            for pk, _, _ in expected_values(S, row):
                existing[pk] = property_values(view, _property_for(S, pk))
    if not lake_id:
        with guard.creation(S.store, S.writer, "create_object", _name(S, row, class_name), type_id, kind="assertion", write_key=key16) as made:
            lake_id = made["id"]
            fault.after_object()
            S.store.set_lake_id(row["key"], lake_id)
        found = found or "created"
    added = removed = 0
    for pk, body, (vk, want) in expected_values(S, row):
        values = existing.get(pk, [])
        if pk == "status":
            present = values[:1]
            extra = []
        else:
            matching = [v for v in values if lake_key(vk, v["object"]) == want]
            present, extra = matching[:1], matching[1:]
        for v in extra:
            S.writer.remove_value(lake_id, v["relationId"], kind="assertion", write_key=key16)
            removed += 1
        if not present:
            S.writer.add_value(lake_id, _property_for(S, pk), body, kind="assertion", write_key=key16)
            added += 1
    S.store.set_written(row["key"])
    ms = int((time.perf_counter() - started) * 1000)
    if resumed:
        S.bump("resumed")
        log.event(8, "enter", "ASSERTION_RESUMED", key=key16, found=found, values_added=added)
        if removed:
            S.bump("repaired")
            log.event(8, "enter", "ASSERTION_REPAIRED", key=key16, removed=removed)
    else:
        S.bump("assertions_written")
        log.event(8, "enter", "ASSERTION_WRITTEN", key=key16, lake_id=lake_id, **{"class": row["relation_key"]},
                  values=added, ms=ms)
    return lake_id


# ---- withdrawal

def _cores_of_batch(S: Session, batch_id: int) -> set:
    return {r["core"] for r in S.store.q("SELECT a.core FROM asrt_made_by m JOIN asrt_assertions a ON a.key=m.key "
                                         "WHERE m.batch_id=?", (batch_id,))}


def _withdraw(S: Session, b: Batch, bn: int, batch_id: int, cores: set, touched: set, gone: list | None = None, still=frozenset()) -> None:
    """Withdraws the file's facts the batch no longer states: not among `cores`, nor one of the values in `still`, whatever its dates."""
    rows = S.store.q(
        "SELECT DISTINCT a.* FROM asrt_assertions a JOIN asrt_made_by m ON m.key=a.key JOIN asrt_batches x "
        "ON x.batch_id=m.batch_id WHERE x.lake_marker=? AND x.file=? AND a.status!='withdrawn' AND a.state='written'",
        (S.marker, b.file))
    for a in rows:
        if a["core"] in cores or (a["subject_id"], a["relation_key"], a["value_kind"], a["value"]) in still:
            continue
        others = S.store.q("SELECT x.batch_id, x.file FROM asrt_made_by m JOIN asrt_batches x ON x.batch_id=m.batch_id "
                           "WHERE m.key=? AND x.file!=? AND x.lake_marker=?", (a["key"], b.file, S.marker))
        held = False
        for o in others:
            later = S.store.q("SELECT batch_id FROM asrt_batches WHERE lake_marker=? AND file=? AND complete=1 "
                              "AND batch_id>?", (S.marker, o["file"], o["batch_id"]))
            if not any(a["core"] not in _cores_of_batch(S, x["batch_id"]) for x in later):
                held = True
                break
        if held:
            continue
        look(S, a["subject_id"], a["relation_key"], S.views)
        set_status(S, a, a["status"], "withdrawn")
        if gone is not None:
            gone.append(a)
        S.bump("withdrawn")
        log.event(8, "enter", "WITHDRAWN", key=log.short(a["key"]), batch=bn)
        touched.add((a["subject_id"], a["relation_key"]))


# ---- a batch

def _enter_batch(S: Session, bn: int, b: Batch) -> dict:
    ref_date, ref_rule = dates.choose_reference(b.document_date, b.meeting_date, b.modified_at)
    before = dict(S.counts)
    batch_id = S.store.add_batch(run_id=log.run_id(), lake_marker=S.marker, file=b.file, content_id=b.content_id,
                                 note_epoch=b.note_epoch, note_content_id=b.note_content_id, reference_rule=ref_rule,
                                 reference_date=ref_date.isoformat() if ref_date else None, complete=b.complete,
                                 claims=len(b.claims), digest=b.digest)
    S.batch, S.places, S.views = batch_id, {}, {}
    supported = emptied.supported_before(S.store, S.marker, b.file) if b.complete else set()
    log.event(7, "enter", "BATCH_RECEIVED", batch=bn, content_id=b.content_id, note_epoch=b.note_epoch,
              claims=len(b.claims), complete=b.complete, reference_rule=ref_rule)
    refs = _identity(S, b)
    used: dict = {}
    results: list = [None] * len(b.claims)
    plans = []
    refused = 0
    cores: set = set()             # the facts this batch states
    still: set = set()             # what its claims about an object in the trash state: no fact is made of them, so their dates are not settled
    unread = 0                     # refused claims whose fact is not known: an older fact may be the one they state
    for ci, claim in enumerate(b.claims):
        try:
            plans.append((ci, resolve_claim(S, b, bn, ci, claim, refs, used)))
        except ClaimRefused as e:
            refused += 1
            if e.says is None:
                unread += 1
            else:
                still.add(e.says)
            log.event(9, "enter", "CLAIM_REFUSED", batch=bn, claim=ci, reason=e.reason)
            results[ci] = {"claim": ci, "outcome": "refused", "detail": None, "reason": e.reason, "key": None,
                           "assertion": None}
    moved = corrections.apply(S, b, plans)
    log.event(7, "enter", "DATE_TRANSITIONS", batch=bn, count=len(moved))
    for (lake_id, type_key), row_id in S.__dict__.pop("_retype_rows", {}).items():    # the ledger row names its membership assertion
        key = next((p["key"] for _, p in plans if p["subject_id"] == lake_id and p["relation_key"] == type_key), None)
        if key is not None:
            S.store.conn.execute("UPDATE asrt_retypes SET assertion_key=? WHERE retype_id=? AND assertion_key IS NULL", (key, row_id))
    S.bump("claims", len(b.claims))
    S.bump("refused", refused)
    S.store.set_batch_refused(batch_id, refused)
    touched, new_keys, remade = set(), set(), set()
    todo = []
    seen_new: dict = {}
    for ci, p in plans:
        cores.add(p["core"])
        touched.add((p["subject_id"], p["relation_key"]))
        row = S.store.get_assertion(p["key"])
        if p["key"] in seen_new:
            row = None
            detail = "known"
        elif row is None:
            detail = "new"
        elif row["state"] == "pending":
            detail = "resume"
        elif row["status"] == "withdrawn":
            detail = "remade"
        else:
            detail = "known"
        if detail == "new":
            new_row = {**{k: v for k, v in p.items() if k != "class_name"}, "lake_marker": S.marker, "lake_id": None,
                       "state": "pending", "run": S.run or log.run_id(), "recorded_on": dt.datetime.now(dt.UTC).date().isoformat(),
                       "status": "current", "entry_order": S.store.next_entry()}
            place = look(S, p["subject_id"], p["relation_key"], S.views)
            with S.store.tx():
                S.store.insert_assertion(new_row)
                if place is not None:
                    place.claimed(p["key"], (p["value_kind"], p["value"]))
            seen_new[p["key"]] = new_row
            new_keys.add(p["key"])
            todo.append((ci, p, new_row, False))
        elif detail == "resume":
            row = dict(row)
            row["_resume"] = True
            row.update(note_content_id=p["note_content_id"])
            place = look(S, p["subject_id"], p["relation_key"], S.views)
            if place is not None:
                place.claimed(p["key"], (p["value_kind"], p["value"]))
            todo.append((ci, p, row, True))
            new_keys.add(p["key"])
        elif detail == "remade":
            remade.add(p["key"])
        S.store.made_by(p["key"], batch_id)
        results[ci] = {"claim": ci, "outcome": "unchanged" if detail == "known" else "recorded", "detail":
                       {"new": "written", "resume": "resumed", "remade": "remade", "known": "known"}[detail],
                       "reason": None, "key": p["key"], "assertion": row["lake_id"] if row else None}
        if detail == "known":
            S.bump("assertions_known")
            log.event(6, "enter", "ASSERTION_KNOWN", key=log.short(p["key"]))
    # the status a new assertion starts with is the one the rules give it with the whole batch in
    for subject, relation in sorted({(p["subject_id"], p["relation_key"]) for _, p, r, _ in todo}):
        statuses, *_ = compute_statuses(S, subject, relation, frozenset(remade), include_pending=True)
        for ci, p, row, _ in todo:
            if (p["subject_id"], p["relation_key"]) == (subject, relation) and p["key"] in statuses:
                row["status"] = statuses[p["key"]]
                S.store.conn.execute("UPDATE asrt_assertions SET status=? WHERE key=?", (row["status"], p["key"]))
    for ci, p, row, _ in todo:
        lake_id = write_assertion(S, row, p["class_name"])
        results[ci]["assertion"] = lake_id
    for ci, p in plans:
        if results[ci]["assertion"] is None:
            r = S.store.get_assertion(p["key"])
            results[ci]["assertion"] = r["lake_id"] if r else None
    for old_i, new_i in moved:                    # the evidence says "moved" only for claims whose rows were rewritten
        results[old_i]["moved_to"] = b.claims[new_i]["value"]["date"]
        results[new_i]["moved_from"] = b.claims[old_i]["value"]["date"]
    withdrawal = "not_complete"
    if not b.complete:
        log.event(9, "enter", "WITHDRAWAL_SKIPPED", batch=bn, reason="incomplete")
    elif unread:
        withdrawal = "skipped_refused_claims"
        log.event(9, "enter", "WITHDRAWAL_SKIPPED", batch=bn, reason="refused_claims")
    else:
        withdrawal = "done"
    gone: list = []
    if withdrawal == "done":
        _withdraw(S, b, bn, batch_id, cores, touched, gone, still)
    recompute(S, touched, frozenset(remade), frozenset(new_keys))
    if withdrawal == "done":                       # SPEC-069 amendment 37: after step 4, the objects left with no current assertion
        emptied.after_withdrawal(S, b, batch_id, gone, supported)
    S.bump("batches")
    delta = {k: S.counts[k] - before[k] for k in S.counts if S.counts[k] != before[k]}
    for result in results:
        log.event(7, "enter", "GRAPH_ASSERTION_RESULT", **log.assertion_identity(result["key"]), batch=bn, claim=result["claim"], key=log.short(result["key"]),
                  lake_id=log.holder(result["assertion"]), outcome=result["outcome"], action=result["detail"] or "-")
    log.event(8, "enter", "BATCH_DONE", batch=bn, **delta)
    return {"batch": bn, "refs": {**refs, **used}, "withdrawal": withdrawal, "claims": results}


def enter_batches(store, writer, registry, batches, today: dt.date, run: str | None = None) -> dict:
    """Enter batches in order; every event carries `run` when one is given. Returns the summary and per-claim results."""
    parsed = [b if isinstance(b, Batch) else parse_batch(b, i) for i, b in enumerate(batches, 1)]
    S = Session(store, writer, registry, today, run)
    log.set_run(run)
    started = time.perf_counter()
    try:
        out = [_enter_batch(S, n, b) for n, b in enumerate(parsed)]
    finally:
        log.set_run(None)
    summary = dict(S.counts)
    summary["contradictions"] = S.contradictions
    return {"run_id": log.run_id(), "outcome": "done", "summary": summary, "batches": out,
            "ms": int((time.perf_counter() - started) * 1000), "retypes": list(S.__dict__.get("retypes", []))}
