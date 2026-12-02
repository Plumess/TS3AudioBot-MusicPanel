#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
protocol="$here"
if [ ! -d "$here/musicpanel_protocol" ]; then
    protocol="$here/../protocol"
fi
export PYTHONPATH="$here:$protocol"
exec python3 -B -m musicpanel_ts6.linux "$@"
