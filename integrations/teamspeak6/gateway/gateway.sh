#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export PYTHONPATH="$here:$here/../protocol"
exec "${MUSICPANEL_PYTHON:-python3}" -B -m musicpanel_gateway.gateway "$@"
