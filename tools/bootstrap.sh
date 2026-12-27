#!/bin/sh
# Installs the pinned Blood release inside this checkout. Touches nothing outside it.
set -eu
VER=0.0.23
SHA=f211878a859e2c230a952092a10b07979783afc18d68ab321f4ea927c3e34355
case "$(uname -sm)" in
  "Darwin arm64") platform=macos-arm64 ;;
  "Linux aarch64") platform=linux-arm64; SHA=d91624e00ac7560d213b17b6e0e44bd147710971a15a4fbd6985bf6efb506d7e ;;
  "Linux x86_64") platform=linux-x86_64; SHA=22bc7b4896607dfc0d69dab91db54416b94367b81646e77d12054f682866ec9a ;;
  *) echo "Use Apple silicon or Linux on arm64 or x86-64" >&2; exit 1 ;;
esac
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TC="$ROOT/.toolchain"
TGZ="$TC/dl/blood-$VER-$platform.tar.gz"
mkdir -p "$TC/dl"
[ -f "$TGZ" ] || curl -fsSL -o "$TGZ" "https://github.com/anomalyco/blood/releases/download/v$VER/$(basename "$TGZ")"
echo "$SHA  $TGZ" | shasum -a 256 -c -
if [ ! -x "$TC/blood/blood" ]; then
  mkdir -p "$TC/blood"
  tar -xzf "$TGZ" -C "$TC/blood"
fi
"$ROOT/tools/blood" --version
