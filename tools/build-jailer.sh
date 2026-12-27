#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
LLD=$(command -v ld.lld || /bin/ls "$HOME"/.rustup/toolchains/*/lib/rustlib/*/bin/gcc-ld/ld.lld | head -1)
export PATH="$(dirname "$LLD"):$PATH"
mkdir -p out/linux-arm64 out/linux-x86_64
# The C libraries come from the other build scripts, which fetch them.
sysroot() { # folder architecture script
  [ -f "$1/usr/lib/$2-linux-musl/libgcc.a" ] || { echo "no C library for $2 in $1. Run $3 first${4:-}" >&2; exit 1; }
  export BLOOD_MUSL_SYSROOT="$1"
}
sysroot "${MITOSIS_CACHE:-$HOME/.cache/mitosis}/musl" aarch64 tools/build-linux.sh
./tools/blood build mitosis.jailer.main --release --target aarch64-unknown-linux-musl -o out/linux-arm64/jailer
sysroot "${X86_SYSROOT:-$PWD/out/sys}" x86_64 tools/build-x86.sh ", or set X86_SYSROOT"
./tools/blood build mitosis.jailer.main --release --target x86_64-unknown-linux-musl -o out/linux-x86_64/jailer
