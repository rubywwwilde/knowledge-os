#!/bin/sh
# Double-click "Update": copies the updater into the state directory under a new update ID and runs that copy, so a
# half-checked-out clone never runs it. Reads `update.conf` beside this file (clone, state, plist, package folder).
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/update.conf"
python="${KWIZ_PYTHON:-python3}"
id="$("$python" -c 'import uuid; print(uuid.uuid4())')"
mkdir -p "$KWIZ_STATE/updates/$id"
cp "$here/updater.py" "$KWIZ_STATE/updates/$id/updater.py"
cp "$here/launcher.py" "$KWIZ_STATE/updates/$id/launcher.py"
cp "$here/ops.py" "$KWIZ_STATE/updates/$id/ops.py"
[ -f "$here/store_copy.py" ] && cp "$here/store_copy.py" "$KWIZ_STATE/updates/$id/store_copy.py"
[ -f "$here/care.py" ] && cp "$here/care.py" "$KWIZ_STATE/updates/$id/care.py"
[ -f "$here/release.py" ] && cp "$here/release.py" "$KWIZ_STATE/updates/$id/release.py"
[ -f "$here/ops.json" ] && [ ! -f "$KWIZ_STATE/ops.json" ] && cp "$here/ops.json" "$KWIZ_STATE/ops.json"
exec "$python" "$KWIZ_STATE/updates/$id/updater.py" update --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST" --package "$KWIZ_PACKAGE" --update-id "$id"
