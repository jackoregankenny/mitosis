#!/bin/sh
# Cross-build the Linux x86-64 monitor and guest agent.
set -eu
cd "$(dirname "$0")/.."
ROOT="$PWD/out/sys"; L="$ROOT/usr/lib/x86_64-linux-musl"
A=https://dl-cdn.alpinelinux.org/alpine/v3.25/main/x86_64
if [ ! -f "$L/libgcc.a" ]; then
  T=out/extract; mkdir -p "$T"
  mkdir -p out/dl "$L"
  for p in musl-dev-1.2.6-r7 compiler-rt-23.1.6-r0; do
    [ -f out/dl/$p.apk ] || curl -fsSL -o out/dl/$p.apk $A/$p.apk
    bsdtar -xf out/dl/$p.apk -C "$T" 2>/dev/null
    find "$T" -type l -delete
  done
  cp "$T"/usr/lib/*.o "$T"/usr/lib/*.a "$L/"
  # The linker asks for these parts of GCC by name. LLVM's runtime stands in for the one that matters.
  : > "$T/none.c"
  for o in crtbeginT crtend; do clang --target=x86_64-linux-musl -c "$T/none.c" -o "$L/$o.o"; done
  printf '!<arch>\n' > "$L/libgcc_eh.a"
  cp "$(find "$T" -name 'libclang_rt.builtins*.a' | head -1)" "$L/libgcc.a"
fi
LLD=$(command -v ld.lld || /bin/ls "$HOME"/.rustup/toolchains/*/lib/rustlib/*/bin/gcc-ld/ld.lld | head -1)
mkdir -p out/linux-x86_64
export PATH="$(dirname "$LLD"):$PATH" BLOOD_MUSL_SYSROOT="$ROOT"
./tools/blood build mitosis.x86pin.main --release --target x86_64-unknown-linux-musl -o out/linux-x86_64/pin
./tools/blood build mitosis.x86agent.main --release --target x86_64-unknown-linux-musl -o out/linux-x86_64/agent
dest=$PWD/out/linux-x86_64
export MITOSIS_SIGSYS="$dest/sigsys.o" MITOSIS_LLD="$LLD"
clang --target=x86_64-linux-musl -O2 -nostdinc -isystem out/extract/usr/include -c tools/sigsys.c -o "$MITOSIS_SIGSYS"
mkdir -p out/link-x86
command cp -f tools/link-monitor.sh out/link-x86/ld.lld
if [ "$(uname -s)" = Linux ]; then
  # The native driver resolves its own linker. Put the signal object in a
  # private copy of the target archive, leaving the shared sysroot untouched.
  local_root="$PWD/out/link-x86/sysroot"
  mkdir -p "$local_root/usr/lib/x86_64-linux-musl"
  command cp -f "$L"/*.a "$L"/*.o "$local_root/usr/lib/x86_64-linux-musl/"
  ar rcs "$local_root/usr/lib/x86_64-linux-musl/libc.a" "$MITOSIS_SIGSYS"
  export BLOOD_MUSL_SYSROOT="$local_root"
  command rm -f out/link-x86/ld.lld
fi
export PATH="$PWD/out/link-x86:$PATH"
for pair in x86:mitosis fc_x86:firecracker; do
  export MITOSIS_MAP="$dest/${pair#*:}.map"
  ./tools/blood build "mitosis.${pair%:*}.main" --release --target x86_64-unknown-linux-musl -o "$dest/${pair#*:}"
done
