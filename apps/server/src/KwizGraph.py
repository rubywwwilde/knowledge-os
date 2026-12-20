"""Private server child. One local graph step over stdin, no model or Lake client."""
import json
from pathlib import Path
import sys
from uuid import uuid7

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'graph' / 'src'))
from kos_graph import registry, registry_show
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import keys_of, normalise
from kos_graph.store import Store


def check(condition):
    if not condition:
        raise ValueError('graph mismatch')


def run(job):
    step = job['step']
    owner = job['owner']
    name, aliases = owner['name'], owner['aliases']
    forms = [('name', name), *(('alias', a) for a in aliases)]
    keys = [normalise(form) for _, form in forms]
    check(all(keys) and len(set(keys)) == len(keys))
    if step == 'validate':
        return {}
    state = job['state']
    graph = job['graph']
    if step == 'prepare':
        check(not (Path(graph) / 'graph.sqlite').exists())
    store = Store.open(graph, write=step in ('prepare', 'owner', 'commit'))
    try:
        store_id = store.meta('store_id')
        if step == 'prepare':
            check(store_id and not store.marker and not any(store.info()['counts'].values()))
            return {'store': store_id, 'person': str(uuid7())}
        check(store_id == state['store'])
        person = state['person']
        rows = store.conn.execute('SELECT object_id, name, type_key, owner, run FROM idx_objects').fetchall()
        if not rows:
            check(state['stage'] == 'owner' and not store.marker and not any(store.info()['counts'].values()))
            if step == 'inspect':
                return {'missing': True}
            check(step == 'owner')
            with store.tx():
                ObjectIndex(store).add_object('person', name, aliases, run=state['id'], owner=True, object_id=person)
            return {}
        check(rows == [(person, name, 'person', 1, state['id'])])
        actual = store.conn.execute('SELECT object_id, form_kind, form, norm_key, latin_key, run FROM idx_keys ORDER BY rowid')
        check(actual.fetchall() == [(person, kind, form, *keys_of(form), state['id']) for kind, form in forms])
        pair = store.marker, store.meta('test_lake_marked_at')
        if pair == (None, None):
            check(state['stage'] not in ('export', 'ready'))
            if step == 'commit':
                check(state['stage'] == 'commit')
                with store.tx():
                    store.set_meta('test_lake_marker', state['marker'])
                    store.set_meta('test_lake_marked_at', state['time'])
            else:
                check(step == 'inspect')
            return {}
        check(state['stage'] in ('commit', 'export', 'ready') and pair == (state['marker'], state['time']))
        if step == 'export':
            reg = registry.compose_for_store(store, [], False, writing=False).registry
            return {'registry': {'run_id': str(uuid7()), **registry_show.describe(reg, store.schema_version)}}
        check(step == 'inspect')
        return {'bound': True}
    finally:
        store.close()


print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
