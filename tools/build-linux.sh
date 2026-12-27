#!/bin/sh
# Build the guest agent and the ARM64 Linux monitor with both command lines.
# Needs clang and ld.lld (Rust ships one). The C library comes from Alpine.
set -eu
cd "$(dirname "$0")/.."
CACHE="${MITOSIS_CACHE:-$HOME/.cache/mitosis}"
# Outside the checkout: Blood refuses a package folder with symbolic links in it.
ROOT="$CACHE/musl"; L="$ROOT/usr/lib/aarch64-linux-musl"
A=https://dl-cdn.alpinelinux.org/alpine/v3.25/main/aarch64
if [ ! -f "$L/libgcc.a" ]; then
  T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
  mkdir -p guest/dl "$L"
  for p in musl-dev-1.2.6-r7 compiler-rt-23.1.6-r0; do
    [ -f guest/dl/$p.apk ] || curl -fsSL -o guest/dl/$p.apk $A/$p.apk
    bsdtar -xf guest/dl/$p.apk -C "$T" 2>/dev/null
  done
  cp "$T"/usr/lib/*.o "$T"/usr/lib/*.a "$L/"
  # The linker asks for these parts of GCC by name. LLVM's runtime stands in for the one that matters.
  : > "$T/none.c"
  for o in crtbeginT crtend; do clang --target=aarch64-linux-musl -c "$T/none.c" -o "$L/$o.o"; done
  printf '!<arch>\n' > "$L/libgcc_eh.a"
  cp "$(find "$T" -name 'libclang_rt.builtins*.a' | head -1)" "$L/libgcc.a"
fi
LLD=$(command -v ld.lld || /bin/ls "$HOME"/.rustup/toolchains/*/lib/rustlib/*/bin/gcc-ld/ld.lld | head -1)
mkdir -p out/linux-arm64
export PATH="$(dirname "$LLD"):$PATH" BLOOD_MUSL_SYSROOT="$ROOT"
./tools/blood build mitosis.agent.main --release --target aarch64-unknown-linux-musl -o out/agent
headers="$CACHE/guest-sys/usr/include"
if [ ! -f "$headers/signal.h" ]; then
  mkdir -p guest/dl
  [ -f guest/dl/musl-dev-1.2.6-r7.apk ] || curl -fsSL -o guest/dl/musl-dev-1.2.6-r7.apk "$A/musl-dev-1.2.6-r7.apk"
  headers="$PWD/out/musl-headers/usr/include"
  mkdir -p out/musl-headers
  bsdtar -xf guest/dl/musl-dev-1.2.6-r7.apk -C out/musl-headers usr/include
fi
export MITOSIS_SIGSYS="$PWD/out/linux-arm64/sigsys.o" MITOSIS_LLD="$LLD"
clang --target=aarch64-linux-musl -O2 -nostdinc -isystem "$headers" -c tools/sigsys.c -o "$MITOSIS_SIGSYS"
mkdir -p out/link
cp tools/link-monitor.sh out/link/ld.lld
if [ "$(uname -s)" = Linux ]; then
  # The native driver resolves its own linker. Put the signal object in a
  # private copy of the target archive, leaving the shared sysroot untouched.
  local_root="$PWD/out/link/sysroot"
  mkdir -p "$local_root/usr/lib/aarch64-linux-musl"
  command cp -f "$L"/*.a "$L"/*.o "$local_root/usr/lib/aarch64-linux-musl/"
  ar rcs "$local_root/usr/lib/aarch64-linux-musl/libc.a" "$MITOSIS_SIGSYS"
  export BLOOD_MUSL_SYSROOT="$local_root"
  command rm -f out/link/ld.lld
fi
export PATH="$PWD/out/link:$PATH" MITOSIS_MAP="$PWD/out/linux-arm64/mitosis.map"
./tools/blood build mitosis.linux.main --release --target aarch64-unknown-linux-musl -o out/linux-arm64/mitosis
export MITOSIS_MAP="$PWD/out/linux-arm64/firecracker.map"
./tools/blood build mitosis.fc_linux.main --release --target aarch64-unknown-linux-musl -o out/linux-arm64/firecracker
unset MITOSIS_MAP
export PATH="${PATH#*:}"
./tools/blood build mitosis.pin.main --release --target aarch64-unknown-linux-musl -o out/linux-arm64/pin
