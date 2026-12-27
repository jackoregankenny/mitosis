#!/bin/sh
set -eu
./out/mitosis fork out/snap 2 'echo {} > /tmp/me; cat /tmp/me'
