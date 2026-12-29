"""Statuses and the projection of the current links and values (SPEC-070), and the command `project`."""

from __future__ import annotations

from collections import defaultdict

from kos_graph import log, rules
from kos_graph.byhand import IN_TRASH, Place
from kos_graph.errors import LakeRefused
from kos_graph.session import Session, lake_key, payload, property_values, to_date


def _date_class(S: Session, relation: str) -> bool:
    c = S.reg.classes.get(relation)
    return bool(c and c.value_kind == "dates")


def fact(S: Session, r: dict) -> rules.A:
    """What the rules read of one assertion's row, with the status the row has."""
    return rules.A(r["key"], (r["value_kind"], r["value"]), to_date(r["valid_from"]), to_date(r["valid_to"]), r["time_kind"],
                   to_date(r["reference_date"]), r["entry_order"], r["status"], {"row": r}, date_class=_date_class(S, r["relation_key"]))


def load_group(S: Session, subject: str, relation: str, include_pending: bool = False, remade=frozenset()):
    """(active assertions, withdrawn rows) of one (subject, class)."""
    rows = S.store.q("SELECT * FROM asrt_assertions WHERE lake_marker=? AND subject_id=? AND relation_key=?"
                     + ("" if include_pending else " AND state='written'"), (S.marker, subject, relation))
    active, withdrawn = [], []
    for r in rows:
        if r["status"] == "withdrawn" and r["key"] not in remade:
            withdrawn.append(r)
            continue
        active.append(fact(S, r))
    return active, withdrawn


def single_valued(S: Session, relation: str) -> bool:
    c = S.reg.classes.get(relation)
    return bool(c and c.single_valued)


def compute_statuses(S: Session, subject: str, relation: str, remade=frozenset(), include_pending=False):
    """The statuses the rules give, without writing: (dict key -> status, active, withdrawn, Single or None)."""
    active, withdrawn = load_group(S, subject, relation, include_pending, remade)
    if relation in S.reg.classes and single_valued(S, relation):
        s = rules.single_group(active, S.today)
        return s.statuses, active, withdrawn, s
    return rules.many_statuses(active, S.today), active, withdrawn, None


def set_status(S: Session, row: dict, old: str, new: str, reason=None, entry=None, basis=None) -> None:
    status_prop = S.prop("status")
    view = S.client.get_object(row["lake_id"])
    values = property_values(view, status_prop)
    member = {"objectId": S.rid("member", "assertion_status." + new)}
    if values:
        S.writer.replace_value(row["lake_id"], values[0]["relationId"], member, kind="status", write_key=log.short(row["key"]))
    else:
        S.writer.add_value(row["lake_id"], status_prop, member, kind="status", write_key=log.short(row["key"]))
    S.store.set_status(row["key"], old, new, log.run_id(), reason, entry, basis)
    S.bump("status_changes")
    log.event(8, "project", "STATUS_CHANGED", key=log.short(row["key"]), old=old, new=new)


def look(S: Session, subject: str, relation: str, views: dict | None = None) -> Place | None:
    """The place as this entry finds it. Asked for before the entry changes a fact of it or its page: what a person did there is written down
    first, so that no cut between the two loses it or takes the program's own change for theirs. `views` keeps the pages read already."""
    if (subject, relation) not in S.places and relation in S.reg.classes:
        facts = [fact(S, r) for r in S.store.group_rows(S.marker, subject, relation)]
        place = S.places[subject, relation] = Place(S, subject, relation, single_valued(S, relation), facts, S.store.last_change(), S.batch)
        views = {} if views is None else views
        try:
            view = views.get(subject) or S.client.get_object(subject)
        except LakeRefused:                       # no such page: the projection says so, once the facts are as the note has them
            return place
        views[subject] = view
        place.see(property_values(view, S.class_property(relation)))
    return S.places.get((subject, relation))


def recompute(S: Session, pairs, remade=frozenset(), new_keys=frozenset()) -> None:
    """Bring statuses and the projection of the touched (subject, class) pairs up to date at today."""
    for subject, relation in sorted(pairs):
        views: dict = {}
        look(S, subject, relation, views)
        statuses, active, withdrawn, single = compute_statuses(S, subject, relation, remade)
        if single is not None:
            for a, b in single.pairs:
                if S.store.add_contradiction(a.key, b.key, log.run_id()):
                    keys = ",".join(sorted((log.short(a.key), log.short(b.key))))
                    log.event(9, "project", "CONTRADICTION_FOUND", subject=subject, **{"class": relation}, keys=keys)
                    S.contradictions.append({"subject": subject, "class": relation, "keys": sorted((a.key, b.key))})
        for a in active:
            new = statuses[a.key]
            if a.status != new:
                set_status(S, a.extra["row"], a.status, new)
                a.status = new
                views.clear()
            if a.key in remade:
                S.bump("remade")
                log.event(8, "enter", "ASSERTION_REMADE", key=log.short(a.key), status=new)
        if single is not None:
            wkey = single.winner.key if single.winner else None
            for a in active:
                if a.key in new_keys and a.key != wkey:
                    log.event(9, "project", "CLAIM_NOT_CURRENT", key=log.short(a.key),
                              reason=rules.not_current_reason(a, single, S.today), winner=log.short(wkey))
        project_group(S, subject, relation, active, withdrawn, single, S.places.pop((subject, relation), None), views.get(subject))


def project_group(S: Session, subject: str, relation: str, active, withdrawn, single, place: Place | None, view=None) -> None:
    """The page shows what the rules give, and never at the cost of a person's work: a value a person set stays, and in a class of one value
    the program's own steps back from it; what a person took away stays away, whatever the facts say. `view` is the page when it was read now."""
    if relation not in S.reg.classes:
        if relation in S.reg.object_types:
            log.event(9, "project", "PROJECTION_SKIPPED", subject=subject, **{"class": relation}, reason="type_set_by_identity")     # SPEC-074 Amendment 6
        else:
            log.event(9, "project", "PROJECTION_SKIPPED", subject=subject, **{"class": relation}, reason="class_not_in_registry")
        return
    pid = S.class_property(relation)
    view = view or S.client.get_object(subject)
    values = property_values(view, pid)
    place.see(values)                                 # once more: a person may have acted while this entry was at work
    writes = []

    def note(action, old=None, new=None, vk=None):
        fields = {"subject": subject, "class": relation, "action": action}
        if vk in ("number", "date"):
            if old is not None:
                fields["old"] = old
            if new is not None:
                fields["new"] = new
        log.event(8, "project", "PROJECTION_WRITTEN", **fields)
        S.bump("projection_writes")
        writes.append(action)

    def remove(v, vk):
        S.writer.remove_value(subject, v["relationId"], kind="projection")
        note("removed", old=lake_key(vk, v["object"]), vk=vk)

    def held(reason):
        log.event(9, "project", "PROJECTION_HELD", subject=subject, **{"class": relation}, reason=reason)

    def linkable(vk, want):
        """The Lake links no object that is in the trash."""
        return not view["object"].get("trashed") and (vk != "object" or S.object_info(want) is not None)

    if single is not None:
        if not active and not withdrawn:
            return
        if single.winner is not None and single.winner.key in single.contradicted:
            vk = single.winner.value[0]
            theirs = [v for v in values if place.by_hand(v)] if len(values) > 1 else []
            for v in values:
                if v not in (theirs or values[:1]):
                    remove(v, vk)
            S.bump("held")
            held("contradicted")
            return
        if single.winner is None and active:
            log.event(5, "project", "PROJECTION_UNCHANGED", subject=subject, **{"class": relation})
            return
        if single.value is None:
            vk, want = next((r["value_kind"] for r in withdrawn), None) or (active[0].value[0] if active else "object"), None
        else:
            vk, want = single.value
        standing = [v for v in values if want is not None and lake_key(vk, v["object"]) == want]
        theirs = [v for v in values if place.by_hand(v)]
        if any(v not in standing for v in theirs):
            for v in values:
                if v not in theirs:
                    remove(v, vk)
            held("set_by_hand")
            return
        if want is None or standing:
            for v in values:
                if v not in standing[:1]:
                    remove(v, vk)
        elif not values and place.hand:
            held("removed_by_hand")
            return
        elif not linkable(vk, want):
            for v in values:
                remove(v, vk)
            held(IN_TRASH)
            place.note((vk, want), IN_TRASH)
            return
        elif values:
            old = lake_key(vk, values[0]["object"])
            S.writer.replace_value(subject, values[0]["relationId"], payload(vk, want), kind="projection")
            note("replaced", old=old, new=want, vk=vk)
            for v in values[1:]:
                remove(v, vk)
        else:
            S.writer.add_value(subject, pid, payload(vk, want), kind="projection")
            note("added", new=want, vk=vk)
    else:
        by_value = defaultdict(list)
        for a in active:
            by_value[a.value].append(a)
        for r in withdrawn:
            by_value.setdefault((r["value_kind"], r["value"]), [])
        for (vk, want), group in sorted(by_value.items()):
            standing = [v for v in values if lake_key(vk, v["object"]) == want]
            shows = rules.multi_shows(group, S.today)
            if shows is None:
                continue
            if shows:
                if standing:
                    continue
                if place.taken_away((vk, want)):
                    held("removed_by_hand")
                elif not linkable(vk, want):
                    held(IN_TRASH)
                    place.note((vk, want), IN_TRASH)
                else:
                    S.writer.add_value(subject, pid, payload(vk, want), kind="projection")
                    note("added", new=want, vk=vk)
            elif standing and place.by_hand(standing[0]):
                held("set_by_hand")
            else:
                for v in standing:
                    remove(v, vk)
    if not writes:
        log.event(5, "project", "PROJECTION_UNCHANGED", subject=subject, **{"class": relation})


def run_project(S: Session) -> None:
    pairs = set(S.store.all_groups(S.marker))
    recompute(S, pairs)
