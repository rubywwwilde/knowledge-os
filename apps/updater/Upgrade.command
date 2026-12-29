#!/bin/sh
# Finder opens the picker. Explicit arguments, including MCP stdio, go through unchanged.
set -eu
here="$(CDPATH= cd "$(dirname "$0")" && pwd -P)"
if [ "$#" -eq 0 ]; then
    printf '%s\n' 'Knowledge OS · Поиск установок на этом Mac…'
fi
# This interpreter also runs the installed launcher after future restarts.
exec "${KWIZ_PYTHON:-/usr/bin/python3}" -B "$here/legacy_upgrade.py" "$@"
