#!/bin/sh
# Double-click "Status": shows the last update, an interrupted one and its recovery, and why a repeating failure
# stopped the server. Runs the same recovery as "Update" when the marker is found.
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/update.conf"
python="${KWIZ_PYTHON:-python3}"
id="status-$("$python" -c 'import uuid; print(uuid.uuid4())')"
mkdir -p "$KWIZ_STATE/updates/$id"
cp "$here/updater.py" "$KWIZ_STATE/updates/$id/updater.py"
cp "$here/ops.py" "$KWIZ_STATE/updates/$id/ops.py"
[ -f "$here/store_copy.py" ] && cp "$here/store_copy.py" "$KWIZ_STATE/updates/$id/store_copy.py"
[ -f "$here/care.py" ] && cp "$here/care.py" "$KWIZ_STATE/updates/$id/care.py"
exec "$python" "$KWIZ_STATE/updates/$id/updater.py" status --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST" "$@"
