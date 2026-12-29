#!/bin/sh
# Double-click "Restore": the last resort after an update that left the web build folder half restored. It runs the same restore as the
# recovery, from whatever step it stopped at, and prints the status. Do not move files in that folder by hand. The window stays open.
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/update.conf"
python="${KWIZ_PYTHON:-python3}"
id="restore-$("$python" -c 'import uuid; print(uuid.uuid4())')"
mkdir -p "$KWIZ_STATE/updates/$id"
cp "$here/updater.py" "$KWIZ_STATE/updates/$id/updater.py"
cp "$here/ops.py" "$KWIZ_STATE/updates/$id/ops.py"
[ -f "$here/store_copy.py" ] && cp "$here/store_copy.py" "$KWIZ_STATE/updates/$id/store_copy.py"
[ -f "$here/care.py" ] && cp "$here/care.py" "$KWIZ_STATE/updates/$id/care.py"
"$python" "$KWIZ_STATE/updates/$id/updater.py" restore --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST"
code=$?
echo
if [ "$code" -eq 0 ]; then echo "Restore finished."; else echo "Restore did not finish (exit $code): see the status above."; fi
printf "Press Return to close this window. "
read -r _
exit "$code"
