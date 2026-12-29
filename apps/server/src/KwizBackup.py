"""Offline maintenance for a single protected workspace. See kwiz-setup.md."""

from contextlib import ExitStack, closing
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unicodedata
import uuid

# Fixed file roles for format 1. Flat payload, no paths from a manifest.
HISTORY = 'sync.sqlite'
GRAPH = 'graph.sqlite'
WORKER = 'door.sqlite3'
PIPE = 'mdfy-pipeline'
READY = '.kwiz-setup.json'
STAMP = '.kwiz-stamp'
CONVERSION = '.kwiz-conversion.json'
GUARD = '.kwiz-restoring'
MANIFEST = 'manifest.json'
REGISTRY = 'mention-types.json'
FOLDERS = 'watched-folders.json'
NAMES = 'upload-names.sqlite'
FILES = 'watched-files.sqlite'
CONFIG = 'models.toml'
ROLES = {HISTORY: 'history', GRAPH: 'graph', REGISTRY: 'registry', WORKER: 'worker',
         NAMES: 'names', FILES: 'files', FOLDERS: 'folders', CONFIG: 'inert'}
# Same-build images only. Pin user_version and the ordered sqlite_schema
# (including indexes) so a new table, trigger or column requires review.
SCHEMAS = {
    NAMES: 'ded28c8aed11afc76d7375d05a9186a861a2b11888d3decf24a7d4b98a830bfe',
    HISTORY: '85e5fa9e3ef1541a1a452f3e9f44655a6bb726b0b7cfac05d6c323516c78a1c6',
    FILES: '1c58ba5071b00e99620ec9db31025ebd11706564a1b4f0f68e1e8384ad568eba',
    WORKER: 'fffd238062708ce02ab7df4bf3d8282a36835313cdbfb4b63fc298241e43208c',
    GRAPH: '67477257a6905734f1713b2252b9b775dbb54f6268e2e3b849bcab2f8cb4762c',
}
# The shape a store has until this build opens it for the first time. Only the backup and the restore take it, for a copy made before the
# update. The check after an update wants the shape above: the server's start brings every store in place to it, also one whose service is
# switched off, and changes no row of it.
EARLIER = {
    WORKER: 'b438e544613d2a90c8b825e685ad136575343ea934a5dc7ea4851a769764e238',
}
HEX = re.compile('[0-9a-f]{64}')
ROOTS = ('data', 'blob', 'graph')


def require(value):
    if not value:
        raise ValueError()


def unique(items):
    result = dict(items)
    require(len(items) == len(result))
    return result


def load(data):
    return json.loads(data, object_pairs_hook=unique)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def inspect(command, **params):
    # No shell or log forwarding. In particular a malformed file or child
    # exception must not send part of the private profile to the console.
    script = Path(__file__).with_name('KwizInspect.ts')
    result = subprocess.run(['node', script, command], input=encode(params), capture_output=True,
                            check=True, timeout=600)
    return load(result.stdout)


def regular(path, private=False):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1)
    if private:
        require(s.st_uid == os.getuid() and s.st_mode & 0o077 == 0)
    return s


def stream_digest(source):
    # The Mac launcher may run under Python 3.9. Never reopen a locked file.
    digest = hashlib.sha256()
    for block in iter(lambda: source.read(1024 * 1024), b''):
        digest.update(block)
    return digest.hexdigest()


def fingerprint(path, held=None):
    s = regular(path)
    if held and path in held:
        # POSIX record locks are lost if this process closes *any* handle
        # for the same inode. Reuse the locked descriptor until publication.
        f = held[path]
        require(os.path.samestat(s, os.fstat(f.fileno())))
        f.seek(0)
        digest = stream_digest(f)
    else:
        with path.open('rb') as f:
            digest = stream_digest(f)
    return (s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size, digest)


def directory(path, private=False):
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode))
    if private:
        require(s.st_uid == os.getuid() and s.st_mode & 0o077 == 0)
    return s.st_dev, s.st_ino


def flush(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data):
    with path.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    require(path.read_bytes() == data)


def copy(src, target):
    regular(src)
    with src.open('rb') as source, target.open('xb') as f:
        shutil.copyfileobj(source, f)
        f.flush()
        os.fsync(f.fileno())
    require(fingerprint(src)[-2:] == fingerprint(target)[-2:])


def shape(db):
    schema = db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name').fetchall()
    return sha(json.dumps((db.execute('PRAGMA user_version').fetchone(), schema)).encode())


def database(path, *, writable=False):
    regular(path)
    suffix = '?mode=rw' if writable else '?immutable=1'
    db = sqlite3.connect(path.as_uri() + suffix, uri=True, timeout=0)
    db.execute('PRAGMA trusted_schema=OFF')
    if path.name in SCHEMAS:
        require(shape(db) in (SCHEMAS[path.name], EARLIER.get(path.name)))
    require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
    require(not db.execute('PRAGMA foreign_key_check').fetchall())
    return closing(db)


def hold_writer(src, held, locks):
    """Hold SQLite writer exclusions, inspect only a disposable WAL-aware clone.

    Opening a source DB even read-only can create or change a shared-memory
    file. Keep file descriptors open for the duration of the operation.
    """
    for suffix, offset in [('', 0x40000001), ('-shm', 120), ('-wal', None)]:
        path = src.with_name(src.name + suffix)
        if suffix and not path.exists():
            continue
        regular(path)
        file = locks.enter_context(path.open('rb'))
        if offset is not None:
            # RESERVED_BYTE for rollback, WAL_WRITE_LOCK for the WAL index.
            fcntl.lockf(file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB, 1, offset)
        held[path] = file
    require(not src.with_name(src.name + '-journal').exists())


def freeze(src, target, temp, held):
    scratch = temp / src.name
    for suffix in ['', '-wal']:
        path = src.with_name(src.name + suffix)
        if path in held:
            held[path].seek(0)
            with scratch.with_name(scratch.name + suffix).open('xb') as f:
                shutil.copyfileobj(held[path], f)
    with database(scratch, writable=True) as db:
        require(db.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',))
    copy(scratch, target)


def inventory():
    require('KWIZ_CONVERSION' not in os.environ and 'KWIZ_READBACK' not in os.environ)
    plan = inspect('inventory')
    profile = Path(plan['binding']['path'])
    regular(profile)
    require(load(profile.read_bytes()) == plan['profile'])
    return plan


def disjoint(a, b):
    return a != b and a not in b.parents and b not in a.parents


def locations(plan, index, locks):
    roots = plan['binding']['roots']
    profile = plan['profile']
    parent = Path(profile['backups'][index])
    # Unlike a normal launch, the selected backup must have no overlap
    # even with another protected root. Compare ancestor identities too.
    matches = 0
    for item in roots:
        path = Path(item['path'])
        if path == parent:
            matches += 1
            continue
        require(not any(parent.samefile(p) for p in (path, *path.parents)))
        require(not any(path.samefile(p) for p in parent.parents))
    require(matches == 1)
    for key in ROOTS:
        fd = os.open(profile[key], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        locks.callback(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return parent


def relocated(plan, source):
    old, new = source['profile'], plan['profile']
    require({**old, **{k: new[k] for k in ROOTS}} == new and set(old) == set(new))
    original = source['state']['binding']
    roots = original['roots']
    targets = plan['binding']['roots']
    require(roots[4:] == targets[4:])
    require([r['path'] for r in roots[:4]] == [original['path'], *[old[k] for k in ROOTS]])
    require(HEX.fullmatch(original['hash']))
    for identifier in [*(r['id'] for r in roots), source['state']['graphFile'], source['state']['historyFile']]:
        require(re.fullmatch('[0-9]+:[0-9]+:-?[0-9]+', identifier))
    for previous in roots[:4]:
        former = Path(previous['path'])
        require(former.is_absolute() and '..' not in former.parts)
        for target in targets[:4]:
            current = Path(target['path'])
            normalize = lambda path: Path(unicodedata.normalize('NFD', str(path)).casefold())
            require(disjoint(normalize(former), normalize(current)))
            # The old roots need no longer exist. Block a renamed original
            # even as a parent of an otherwise fresh destination.
            require(previous['id'] != target['id'])
            for parent in current.parents:
                require(previous['id'].split(':')[:2] != list(map(str, directory(parent))))


def target_path(profile, name):
    if name in (GRAPH, REGISTRY):
        return Path(profile['graph']) / name
    if name == WORKER:
        return Path(profile['data']) / PIPE / name
    if name in ROLES:
        return Path(profile['data']) / name
    require(HEX.fullmatch(name))
    return Path(profile['blob']) / name


def payload(folder, *, published):
    directory(folder, private=True)
    result = {}
    for path in sorted(folder.iterdir()):
        name = path.name
        regular(path, private=True)
        if published and name == MANIFEST:
            continue
        require(name in ROLES or HEX.fullmatch(name))
        size, digest = fingerprint(path)[-2:]
        if name not in ROLES:
            require(name == digest)
        result[name] = dict(role=ROLES.get(name, 'blob'), size=size, sha256=digest)
    require({GRAPH, REGISTRY, HISTORY} <= result.keys())
    return result


def live_files(plan, state, held=None):
    profile = plan['profile']
    data = Path(profile['data'])
    require(not (data / GUARD).exists())
    files = [data / READY, *(Path(profile[k]) / STAMP for k in ROOTS)]
    names = []
    for name in ROLES:
        path = target_path(profile, name)
        if path.exists():
            names.append(name)
            files.append(path)
        if name in SCHEMAS:
            for suffix in ['-shm', '-wal', '-journal']:
                side = path.with_name(name + suffix)
                if side.exists():
                    require(path.exists())
                    files.append(side)
    worker = None
    if WORKER in names:
        files.extend([data / CONVERSION, data / PIPE / CONFIG])
        worker = load((data / CONVERSION).read_bytes())
        require(worker['stage'] == 'ready')
    else:
        require(not (data / PIPE).exists() and not (data / CONVERSION).exists())
    for path in Path(profile['blob']).iterdir():
        if path.name in (STAMP, 'incoming'):
            continue
        require(HEX.fullmatch(path.name))
        names.append(path.name)
        files.append(path)
    lake = data / 'lake' / state['backend'] / plan['workspace']
    directory(lake)
    log = lake / 'eventlog@6.db'
    [view] = lake.glob('state*@6.db')
    files.extend(lake.iterdir())
    return sorted(names), worker, log, view, {p: fingerprint(p, held) for p in files}


def checked_rows(folder, source, files, workspace, lake=None):
    """Verify every historical reference, not only the current versions."""
    state, profile = source['state'], source['profile']
    versions = 0
    receipts = 0
    folders = {}
    if CONFIG in files:
        require(re.fullmatch(b'version = 1\n\\[instance\\]\nlayer = "synthetic"\n?', (folder / CONFIG).read_bytes()))
    if FOLDERS in files:
        watches = load((folder / FOLDERS).read_bytes())
        require(set(watches) == {'folders'} and type(watches['folders']) is list)
        for watch in watches['folders']:
            require({'folderId', 'path', 'directory'} <= watch.keys() <= {'folderId', 'path', 'directory', 'asked'})
            require(type(watch.get('asked', False)) is bool and watch['path'] in profile['inputs'])
            require(watch['folderId'] not in folders and watch['path'] not in folders.values())
            root = next(r for r in state['binding']['roots'] if r['path'] == watch['path'])
            require(watch['directory'] == '@'.join(root['id'].split(':')[1:]))
            folders[watch['folderId']] = watch['path']
    with ExitStack() as stack:
        dbs = {name: stack.enter_context(database(folder / name)) for name in files if name in SCHEMAS}
        history = dbs[HISTORY]
        require(history.execute('SELECT store_id, backend_id FROM stores').fetchall() == [(workspace, state['backend'])])
        inode = int(state['historyFile'].split(':')[1])
        require(history.execute('SELECT id, inode FROM history_file').fetchall() == [(1, inode)])
        events = history.execute('SELECT store_id,seq_num,parent_seq_num,name,args,client_id,session_id FROM events ORDER BY seq_num')
        head = 0
        if lake:
            log, view = [stack.enter_context(database(p)) for p in lake]
            rows = log.execute('SELECT seqNumGlobal, parentSeqNumGlobal, name, argsJson, clientId, sessionId, seqNumClient, parentSeqNumClient FROM eventlog ORDER BY seqNumGlobal')
        for head, (store, seq, parent, name, raw, client, session) in enumerate(events, 1):
            require(store == workspace and seq == head and parent == head - 1)
            args = load(raw)
            if lake:
                n, p, kind, saved, who, sid, local, prior = next(rows)
                require((n, p, kind, load(saved), who, sid, local, prior) == (seq, parent, name, args, client, session, 0, 0))
            if name == 'v1.FileVersionStarted':
                digest = args['contentId'].removeprefix('sha256:')
                require(HEX.fullmatch(digest) and args['contentId'] == 'sha256:' + digest)
                require(type(args['size']) is int and files[digest]['size'] == args['size'])
                versions += 1
            if name == 'v1.FilePlacementStarted':
                require(args['folderId'] in folders)
        if lake:
            require(next(rows, None) is None)
            require(log.execute('SELECT head FROM __livestore_sync_status').fetchall() == [(head,)])
            require(view.execute('SELECT seqNumGlobal,seqNumClient FROM __livestore_state_head').fetchall() == [(head, 0)])
        if WORKER in dbs:
            for digest, path in dbs[WORKER].execute('SELECT sha256,source FROM items'):
                require(HEX.fullmatch(digest) and digest in files and path == profile['blob'] + '/' + digest)
                receipts += 1
    return dict(events=head, versions=versions, blobs=sum(n not in ROLES for n in files),
                receipts=receipts, folders=len(folders), files=len(files))


def rewrite(path, value):
    """Only adjust the physical fields. Verify every resulting table."""
    with database(path, writable=True) as db:
        with db:
            if path.name == HISTORY:
                db.execute('UPDATE stores SET backend_id=?', (value,))
                db.execute('UPDATE history_file SET inode=?', (path.stat().st_ino,))
            else:
                require(path.name == WORKER)
                db.execute("UPDATE items SET source=? || '/' || sha256", (value,))
        require(db.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',))
    flush(path)


def compare(original, restored, value):
    with database(original) as left, database(restored) as right:
        tables = left.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        for (table,) in tables:
            # Only pinned schemas reach here. Preserve storage order and
            # SQLite row IDs, including events and queue history.
            query = f'SELECT rowid,* FROM "{table}" ORDER BY rowid'
            if table == "fragment_metadata":
                query = "SELECT * FROM fragment_metadata ORDER BY content_id, note_content_id"
            before, after = left.execute(query), right.execute(query)
            cols = [c[0] for c in before.description]
            for row in before:
                expected = list(row)
                if original.name == HISTORY and table == 'stores':
                    expected[cols.index('backend_id')] = value
                if original.name == HISTORY and table == 'history_file':
                    expected[cols.index('inode')] = restored.stat().st_ino
                if original.name == WORKER and table == 'items':
                    expected[cols.index('source')] = value + '/' + row[cols.index('sha256')]
                require(tuple(expected) == next(after))
            require(next(after, None) is None)


def replay(folder, temp, source):
    scratch = temp / str(uuid.uuid4())
    scratch.mkdir()
    for name in (GRAPH, HISTORY, REGISTRY):
        copy(folder / name, scratch / name)
    rewrite(scratch / HISTORY, source['state']['backend'])
    expected = inspect('replay', scratch=str(scratch), profile=source['profile'],
                       state=source['state'], worker=source['conversion'] is not None)
    worker = source['conversion']
    if worker is not None:
        require(set(worker) == {'version', 'setup', 'stage', 'directory', 'db', 'file', 'policy'})
        require(worker['stage'] == 'ready' and worker['version'] == 1 and worker['policy'] == expected)
        require(worker['setup'] == source['state']['id'])
        for key in ('directory', 'db', 'file'):
            require(re.fullmatch('[0-9]+:[0-9]+:-?[0-9]+', worker[key]))


def validate(folder, temp, source, files, workspace, lake=None):
    require(set(source) == {'profile', 'state', 'conversion'})
    require((WORKER in files) == (source['conversion'] is not None))
    counts = checked_rows(folder, source, files, workspace, lake)
    replay(folder, temp, source)
    return counts


def image(plan, folder, temp, locks, audit):
    audit.step('binding')
    state = inspect('ready')
    profile = plan['profile']
    require(load((Path(profile['data']) / READY).read_bytes()) == state)
    require(plan['binding'] == state['binding'])
    graph = Path(profile['graph']) / 'graph.lock'
    if graph.exists():
        regular(graph)
        fcntl.flock(locks.enter_context(graph.open('rb')).fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    names, worker, log, view, prior = live_files(plan, state)
    source = dict(profile=profile, state=state, conversion=worker)
    audit.step('writers')
    held = {}
    for db in [log, view, *(target_path(profile, n) for n in names if n in SCHEMAS)]:
        hold_writer(db, held, locks)
    audit.step('copy')
    folder.mkdir()
    flush(folder.parent)
    captured = now()
    # Preserve the server copy only long enough to rule out a divergent tail.
    scratch = temp / 'raw'
    scratch.mkdir()
    for db in [log, view]:
        freeze(db, temp / db.name, scratch, held)
    for name in names:
        path = target_path(profile, name)
        if name in SCHEMAS:
            freeze(path, folder / name, scratch, held)
        else:
            copy(path, folder / name)
    flush(folder)
    audit.step('verify')
    files = payload(folder, published=False)
    counts = validate(folder, temp, source, files, plan['workspace'], (temp / log.name, temp / view.name))
    audit.fields.update(counts=counts)
    manifest = encode(dict(format=1, snapshot_id=folder.name, captured=captured, workspace=plan['workspace'],
                           source=source, files=files, counts=counts))
    audit.step('recheck')
    require(plan == inventory() and state == inspect('ready'))
    require(prior == live_files(plan, state, held)[-1])
    require(files == payload(folder, published=False))
    audit.step('publish')
    pending = folder / (MANIFEST + '.pending')
    write(pending, manifest)
    require(not (folder / MANIFEST).exists())
    pending.rename(folder / MANIFEST)
    flush(folder)
    audit.fields.update(captured=captured, manifest_sha256=sha(manifest))
    # Ancillary evidence only. A failed publication cannot invalidate a completed
    # snapshot or change the manifest consumed by restore. Keep one private
    # receipt per setup and destination, atomically replacing only our receipt.
    try:
        setup = str(uuid.UUID(state['id'], version=4))
        require(setup == state['id'])
        latest = folder.parent / ('.kwiz-verified-' + setup + '.json')
        temp_receipt = folder.parent / ('.kwiz-verified-' + folder.name + '.pending')
        write(temp_receipt, encode(dict(format=1, snapshot=folder.name, digest=sha(manifest),
                                        captured=captured, verified=now(), setup=setup,
                                        profile=plan['binding']['hash'], workspace=plan['workspace'])))
        if latest.exists():
            require(regular(latest, private=True).st_size <= 4096)
            require(load(latest.read_bytes())['setup'] == setup)
        temp_receipt.replace(latest)
        flush(folder.parent)
    except Exception:
        audit.fields.update(health_receipt='unavailable')


def empty(plan):
    profile = plan['profile']
    for key in ROOTS:
        root = Path(profile[key])
        directory(root, private=True)
        require(not any(root.iterdir()))


def receipt(folder, digest):
    directory(folder, private=True)
    path = folder / MANIFEST
    regular(path, private=True)
    data = path.read_bytes()
    require(sha(data) == digest)
    manifest = load(data)
    require(set(manifest) == {'format', 'snapshot_id', 'captured', 'workspace', 'source', 'files', 'counts'})
    require(type(manifest['format']) is int and manifest['format'] == 1 and manifest['snapshot_id'] == folder.name)
    require(encode(manifest) == data)
    return manifest


def publish(plan, folder, source, files, temp, digest, audit):
    profile = plan['profile']
    state = {**source['state'], 'backend': str(uuid.uuid4())}
    worker = WORKER in files
    stamp = inspect('stamp', state=state, worker=worker)
    data = Path(profile['data'])
    guard = data / GUARD
    audit.step('guard')
    require(plan == inventory())
    empty(plan)
    # Stamps protect all three roots from ordinary adoption. A single
    # durable guard blocks protected startup until final publication.
    write(guard, encode(dict(snapshot_id=folder.name)))
    flush(data)
    for key in ROOTS:
        root = Path(profile[key])
        write(root / STAMP, encode(stamp))
        flush(root)
    audit.step('copy')
    if worker:
        (data / PIPE).mkdir()
        write(data / PIPE / CONFIG, plan['policy'].encode())
    for name in [HISTORY, *sorted(files.keys() - {HISTORY})]:
        target = target_path(profile, name)
        copy(folder / name, target)
        if name == HISTORY:
            rewrite(target, state['backend'])
        if name == WORKER:
            rewrite(target, profile['blob'])
    binding = inspect('bind', state=state, worker=worker)
    if worker:
        write(data / CONVERSION, encode(binding['conversion']))
        flush(data / PIPE)
    write(data / READY, encode(binding['setup']))
    for key in ROOTS:
        flush(Path(profile[key]))
    audit.step('verify')
    restored = dict(profile=profile, state=binding['setup'], conversion=binding['conversion'])
    require(state['backend'] != source['state']['backend'])
    replay_source = temp / 'restored'
    replay_source.mkdir()
    for name in (HISTORY, GRAPH, REGISTRY):
        copy(target_path(profile, name), replay_source / name)
    replay(replay_source, temp, restored)
    audit.step('recheck')
    require(plan == inventory() and inspect('ready') == restored['state'])
    require(load((data / READY).read_bytes()) == restored['state'])
    require(load(guard.read_bytes()) == dict(snapshot_id=folder.name))
    require(receipt(folder, digest)['source'] == source and payload(folder, published=True) == files)
    destinations = {target_path(profile, name) for name in files}
    destinations.update([guard, data / READY, *(Path(profile[k]) / STAMP for k in ROOTS)])
    if worker:
        require(load((data / CONVERSION).read_bytes()) == restored['conversion'])
        destinations.update([data / PIPE, data / CONVERSION, data / PIPE / CONFIG])
    actual = {p for k in ROOTS for p in Path(profile[k]).rglob('*')}
    require(actual == destinations)
    for name, entry in files.items():
        target = target_path(profile, name)
        regular(target, private=True)
        if name in (HISTORY, WORKER):
            value = state['backend'] if name == HISTORY else profile['blob']
            compare(folder / name, target, value)
        else:
            require(fingerprint(target)[-2:] == (entry['size'], entry['sha256']))
    audit.step('publish')
    guard.unlink()
    flush(data)


def capture_time(captured):
    require(isinstance(captured, str) and captured.endswith('Z'))
    when = datetime.fromisoformat(captured[:-1] + '+00:00')
    require(when.isoformat(timespec='milliseconds').replace('+00:00', 'Z') == captured)
    return when


def recover(plan, folder, digest, limit, allow, temp, audit):
    audit.step('receipt')
    manifest = receipt(folder, digest)
    require(manifest['workspace'] == plan['workspace'])
    audit.step('age')
    captured = manifest['captured']
    when = capture_time(captured)
    age = (datetime.now(timezone.utc) - when).total_seconds()
    require(age >= 0)
    stale = age > limit
    audit.fields.update(age_seconds=round(age, 6), stale=stale, warning='stale' if stale else 'none')
    if stale and not allow:
        audit.step('stale')
        raise ValueError()
    require(stale == allow)
    audit.step('destination')
    source = manifest['source']
    relocated(plan, source)
    empty(plan)
    audit.step('payload')
    files = payload(folder, published=True)
    require(encode(files) == encode(manifest['files']))
    audit.step('validate')
    counts = validate(folder, temp, source, files, plan['workspace'])
    require(encode(counts) == encode(manifest['counts']))
    audit.fields.update(counts=counts)
    publish(plan, folder, source, files, temp, digest, audit)


class Audit:
    def __init__(self, restore):
        self.block = 'KWIZ_RESTORE' if restore else 'KWIZ_SNAPSHOT'
        self.fields = dict(operation_id=str(uuid.uuid4()), step='arguments', counts={})
        if restore:
            self.fields.update(age_seconds=None, stale=None, allow_stale=False)

    def step(self, name):
        self.fields.update(step=name)
        print(json.dumps(dict(timestamp=now(), block=self.block + '_STEP', **self.fields)), file=sys.stderr, flush=True)

    def result(self, success):
        step = self.fields['step']
        recovery = 'Keep all copies closed. Check the failed step and repeat in fresh space.'
        if step == 'stale':
            recovery = 'Find a newer backup or repeat with --allow-stale after reviewing the age.'
        record = dict(timestamp=now(), block=self.block, **self.fields,
                      outcome='complete' if success else 'refused',
                      reason='verified' if success else step + '_failed',
                      recovery='none' if success else recovery)
        print(json.dumps(record), flush=True)


def run(args, audit):
    command, index, *options = args
    require(re.fullmatch('0|[1-9][0-9]*', index))
    if command == 'snapshot':
        require(not options)
        snapshot_id = str(uuid.uuid4())
    else:
        require(command == 'restore')
        snapshot_id, digest, limit, *flags = options
        require(str(uuid.UUID(snapshot_id, version=4)) == snapshot_id)
        audit.fields.update(snapshot_id=snapshot_id)
        require(HEX.fullmatch(digest) and re.fullmatch('[1-9][0-9]*', limit))
        require(flags in ([], ['--allow-stale']))
        audit.fields.update(allow_stale=bool(flags))
    audit.fields.update(snapshot_id=snapshot_id)
    audit.step('inventory')
    plan = inventory()
    with ExitStack() as locks:
        audit.step('exclusive')
        backup = locations(plan, int(index), locks)
        folder = backup / snapshot_id
        require(plan == inventory())
        # Use a private scratch directory outside every store. Reject a
        # configured temporary path inside any inventoried location.
        scratch = Path(os.environ.get('TMPDIR', '/tmp')).resolve(strict=True)
        for item in plan['binding']['roots']:
            root = Path(item['path'])
            require(not any(root.samefile(p) for p in [scratch, *scratch.parents]))
        temp = Path(locks.enter_context(tempfile.TemporaryDirectory(dir=scratch)))
        # SPEC-324, B4: an ownership mark, so that the server's start removes this directory if the run was killed.
        # The instance is the digest of DATA_DIR as the server reads it; the start is this run's own.
        mark = temp / '.kwiz-scratch'
        mark.write_text(json.dumps(dict(
            kwiz=1, instance=sha(os.environ.get('DATA_DIR', '').encode())[:32], start=str(uuid.uuid4()), pid=os.getpid())))
        os.chmod(mark, 0o600)
        if command == 'snapshot':
            image(plan, folder, temp, locks, audit)
        else:
            recover(plan, folder, digest, int(limit), bool(flags), temp, audit)


if __name__ == '__main__':
    os.umask(0o077)
    audit = Audit(sys.argv[1:2] == ['restore'])
    try:
        run(sys.argv[1:], audit)
    except (Exception, KeyboardInterrupt):
        audit.result(False)
        sys.exit(1)
    audit.result(True)
