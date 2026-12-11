"""`kos-graph index check` (SPEC-069, amendment 25): the stored aliases of Persons that the cross-script guard would refuse today.

It reads the store only. Nothing removes a failing alias: an alias in the Lake is an identity value, and taking one away is the owner's decision.
"""

from __future__ import annotations

from kos_graph.extraction import scriptguard


def check(store, registry) -> dict:
    """`{aliases_checked, aliases_failing, failing: [{object_id, lake_id, form}]}`. Each stored alias of a Person (subtypes included)
    that is in a different script from the Person's name is judged against the name and the aliases stored before it (`idx_keys` row
    order). A store below version 2 has no index and answers 0 and 0."""
    if store.schema_version < 2:
        return {"aliases_checked": 0, "aliases_failing": 0, "failing": []}
    checked, failing = 0, []
    for obj in store.q("SELECT object_id, type_key, name, lake_id FROM idx_objects ORDER BY rowid"):
        if not scriptguard.is_person(registry, obj["type_key"]):
            continue
        before = [obj["name"]]
        seen: set = set()                      # an alias is judged and counted once by its normalised key, in its first row's form
        for k in store.q("SELECT form_kind, form, norm_key FROM idx_keys WHERE object_id=? ORDER BY rowid", (obj["object_id"],)):
            if k["form_kind"] != "alias" or k["norm_key"] in seen:
                continue
            seen.add(k["norm_key"])
            if scriptguard.scripts_differ(k["form"], obj["name"]):
                checked += 1
                if not scriptguard.passes(k["form"], obj["name"], before):
                    failing.append({"object_id": obj["object_id"], "lake_id": obj["lake_id"], "form": k["form"]})
            before.append(k["form"])
    return {"aliases_checked": checked, "aliases_failing": len(failing), "failing": failing}
