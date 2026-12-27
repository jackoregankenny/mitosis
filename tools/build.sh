#!/bin/sh
# Builds and signs. macOS only lets a program create machines if it carries the hypervisor entitlement.
set -eu
cd "$(dirname "$0")/.."
mkdir -p out
./tools/blood build mitosis.main --release -o out/mitosis
codesign -s - --entitlements tools/entitlements.plist -f out/mitosis
