#!/bin/sh
# Double-click "Status": shows the last update, an interrupted one and its recovery, and why a repeating failure
# stopped the server. Runs the same recovery as "Update" when the marker is found.
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/update.conf"
id="status-$(python3 -c 'import uuid; print(uuid.uuid4())')"
mkdir -p "$KWIZ_STATE/updates/$id"
cp "$here/updater.py" "$KWIZ_STATE/updates/$id/updater.py"
cp "$here/ops.py" "$KWIZ_STATE/updates/$id/ops.py"
exec python3 "$KWIZ_STATE/updates/$id/updater.py" status --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST"
