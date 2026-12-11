"""Invented notes and answers for the staged passes (SPEC-074): `process_note` with injected answers per pass."""

from __future__ import annotations

import json

from kos_graph.extraction import model as model_mod, run as run_mod

from extraction_support import params


def roots(*items) -> str:
    return json.dumps({"items": list(items)}, ensure_ascii=False)


subtypes = links = roots


def proposal(ident, level, name, definition, quote, **more):
    return {"id": ident, "kind": "type_proposal", "level": level, "name": name, "definition": definition, "quote": quote, **more}


def subtype(ident, object_, type_):
    return {"id": ident, "kind": "subtype", "object": object_, "type": type_}


def staged_note(env, reader, raw, cid, answers: dict, *, epoch=1, file="F", modified="2026-11-03T12:00:00.000Z", again=False,
                **more):
    """One staged note run; `answers` maps a pass (`roots`, `subtypes:work`, `links`) to its answers, attempt 1 first."""
    more.setdefault("registry", env.reg)
    source = model_mod.StagedInjectedSource({k: v if isinstance(v, list) else [v] for k, v in answers.items()})
    p = params(env.store, source, reader, passes="staged", **more)
    outcome = run_mod.process_note(p, content_id=cid, note=raw, epoch=epoch, file=file, modified_at=modified, again=again)
    return p, outcome


def hand_off(env, p, outcome, today=None):
    import datetime as dt
    result = env.enter([outcome.batch], today=today or dt.date(2026, 11, 12), run=outcome.run)
    run_mod.complete_handoff(p, outcome, result)
    return result


def add_entry(store, entry_id, name, level, *, status="pending", parent=None, definition="A definition.", forms=(), merged_into=None,
              kind=None):
    """An inbox entry as a decision or a later slice would leave it (the tables of store step 3)."""
    from kos_graph.inbox.keys import proposal_keys
    n, latin, stem = proposal_keys(name)
    kind = kind or ("link_type" if level == "link" else "object_type")
    with store.tx():
        store.conn.execute(
            "INSERT INTO inbox_entries (entry_id, kind, level, parent, name, normalised, latin_key, stem_key, definition, origin, "
            "status, merged_into, created_at) VALUES (?,?,?,?,?,?,?,?,?,'model',?,?,'t')",
            (entry_id, kind, level, parent, name, n, latin, stem, definition, status, merged_into))
        for form in (name, *forms):
            fn, fl, fs = proposal_keys(form)
            store.conn.execute("INSERT OR IGNORE INTO inbox_forms (entry_id, form, normalised, latin_key, stem_key) VALUES (?,?,?,?,?)",
                               (entry_id, form, fn, fl, fs))


def add_instances(store, entry_id, *contents, quote=None, name=None):
    """One instance of the entry in a new `done` full run of each content (a run row is made for it). The run is the content's latest at that
    moment: called for several entries on one content, each call supersedes the earlier runs there, so only the last entry's instance counts
    in the latest readings and the others stand at zero there (their instances stay, for `notes_ever`)."""
    from kos_graph.extraction import persist
    for i, content in enumerate(contents):
        run = f"run-{entry_id}-{i}"
        with store.tx():
            persist.start_run(store, run=run, run_id="r", trigger="cli", content_id=content, note_content_id="sha256:n", epoch=1,
                              extractor_version="3", prompt_digest="d", registry_version="0.1", model="m", injected=False,
                              mode="staged")
            persist.finish_run(store, run, "done", None, {})
            store.conn.execute(
                "INSERT INTO inbox_instances (entry_id, run, item_key, content_id, note_content_id, kind, level, name, quote, quote_found) "
                "VALUES (?,?,?,?,?,'object','root',?,?,1)", (entry_id, run, "r.x", content, "sha256:n", name, quote))


def add_decision(store, entry_id, action="reject"):
    with store.tx():
        store.conn.execute("INSERT INTO inbox_decisions (entry_id, action, decided_by, basis, decided_at) VALUES (?,?,?,?,'t')",
                           (entry_id, action, "tester", "invented"))
