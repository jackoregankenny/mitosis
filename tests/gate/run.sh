#!/bin/bash
set -eu
cd "$(dirname "$0")"
if test -f prepared.sha256; then sha256sum --quiet -c prepared.sha256; fi
export PYTHONDONTWRITEBYTECODE=1
exec timeout -k 8 1490 python3 gate.py "$@"
