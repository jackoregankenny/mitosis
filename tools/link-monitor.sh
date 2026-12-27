#!/bin/sh
set -eu
exec "$MITOSIS_LLD" "$@" "$MITOSIS_SIGSYS" "-Map=$MITOSIS_MAP"
